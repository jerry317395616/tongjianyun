"""Only move counted, expired lots to quarantine. Loss requires separate approval."""

import json
from collections import defaultdict

import frappe
from frappe.utils import getdate

from tongjianyun.canteen_ops import common as c, inventory
from tongjianyun.tongjianyun_cockpit.access import text
from tongjianyun.tongjianyun_school import registers
from . import access as a, journal, stock
from .proofs import mobile_target


def _eligible(ctx, actor, result):
    return bool(
        ctx.day == ctx.today
        and ctx.actor != actor
        and "count" in ctx.actions
        and "loss" in ctx.actions
        and result.get("store") == ctx.site.raw_warehouse in ctx.stores
        and ctx.site.get("quarantine_warehouse") in ctx.loss_stores
        and result.get("lines")
        and all(c.decimal(r["qty"]) == c.decimal(r["book"]) for r in result["lines"])
        and registers.stock_allowed(ctx)
        and frappe.has_permission(a.ST, "submit")
    )


def _plan(lines, rows):
    counted = {i["code"]: c.decimal(i["qty"]) for i in lines}
    seen = defaultdict(lambda: c.ZERO)
    lots = []
    for row in rows:
        code = row["item_code"]
        if code not in counted:
            continue
        if not row.get("lot_key"):
            return []
        seen[code] += c.decimal(row["posted_qty"])
        if row["stage"] == "已过期":
            lots.append(
                dict(
                    code=code,
                    lot=row["lot_number"] or row["receipt_trace_no"],
                    key=row["lot_key"],
                    source=row["source"],
                    expiry=str(row["expires_on"]),
                    qty=row["posted_qty"],
                )
            )
    if any(abs(seen[k] - v) > inventory.EPSILON for k, v in counted.items()):
        return []
    return sorted(lots, key=lambda x: (x["code"], x["expiry"], x["key"], x["source"]))


def _preview(ctx, task, result):
    if not _eligible(ctx, task.actor, result):
        return []
    site = c.linked(c.CANTEEN, ctx.id)
    if not c.active_policy(ctx.id, ctx.today, required=False):
        return []
    return _plan(result["lines"], inventory.inventory_rows(site, {"warehouse": result["store"]}, ctx.today))


def offer(ctx, task, result, out):
    reference = frappe.db.get_value(
        a.DT, dict(ctx.filters, kind="isolate", request_key=a.digest("isolate", task.name)), "reference"
    )
    if reference:
        out["fields"]["隔离调拨单"] = reference
        return
    lots = _preview(ctx, task, result)
    if lots:
        out.update(actions=["隔离过期批次"], version=a.digest(task.name, lots))
        out["fields"]["待隔离"] = f"{len(lots)} 批 → {ctx.site.quarantine_warehouse}"
        details = defaultdict(list)
        for i in lots:
            details[i["code"]].append(f"{i['lot']}（{i['expiry']} 到期）待隔离 {i['qty']}")
        out["lines"] = [
            dict(r, due="、".join(f"{v} {r['unit']}" for v in details[r["code"]])) for r in result["lines"]
        ]
        out["fields"]["复核说明"] = "展开明细核对批号。确认后仅将过期量调入隔离仓，报损另行审批。"


def _insert(ctx, doc, kind, key, lots):
    ctx = frappe._dict({**ctx, "actor": frappe.session.user, "day": ctx.today})
    with mobile_target(doc, ctx):
        doc.insert()
    journal.log(
        ctx,
        a.digest(kind, key),
        kind,
        "",
        dict(
            type=a.ST,
            id=doc.name,
            original=key,
            seal=stock.seal(frappe.get_doc(a.ST, doc.name)),
            lots=lots,
        ),
    )


def transfer(ctx, data):
    c.lock_company(ctx.co)
    task = a.checked(ctx, a.DT, data.get("job"), True)
    c.require(
        task.kind == "count"
        and task.record_type == "实盘"
        and getdate(task.work_date) == ctx.today
        and task.reference == data.get("key"),
        "请核对今日原料仓实盘记录",
    )
    result = json.loads(task.payload)["result"]
    c.permission(_eligible(ctx, task.actor, result), "须由其他有权人员复核当日实盘")
    c.require(
        not frappe.db.exists(a.DT, {"request_key": a.digest("isolate", task.name)}), "本次盘点已办理隔离"
    )
    lots = _preview(ctx, task, result)
    c.require(lots and data.get("version") == a.digest(task.name, lots), "库存已变化，请重新核对批次和实盘")
    note = text(data.get("note"), 200, True)
    source, dest = result["store"], ctx.site.quarantine_warehouse
    frappe.get_doc("Warehouse", dest).check_permission("read")
    doc = frappe.new_doc(a.ST)
    doc.update(
        dict(
            company=ctx.co,
            stock_entry_type="Material Transfer",
            purpose="Material Transfer",
            from_warehouse=source,
            to_warehouse=dest,
            posting_date=ctx.today,
            remarks=f"过期隔离 · 实盘 {task.reference} · {note}",
        )
    )
    quantities = defaultdict(lambda: c.ZERO)
    for lot in lots:
        quantities[lot["code"]] += c.decimal(lot["qty"])
    for row in result["lines"]:
        if row["code"] in quantities:
            doc.append(
                "items",
                dict(
                    item_code=row["code"],
                    qty=float(quantities[row["code"]]),
                    s_warehouse=source,
                    t_warehouse=dest,
                    uom=row["unit"],
                    stock_uom=row["unit"],
                    conversion_factor=1,
                ),
            )
    doc.set_missing_values()
    _insert(ctx, doc, "isolate", task.name, lots)
    doc.submit()
    return dict(type=a.ST, id=doc.name, state="已隔离，待另行报损")


def insert_loss(ctx, application, doc):
    c.lock_company(ctx.co)
    c.require(
        application.kind == "loss"
        and application.state == "已审核"
        and application.company == ctx.co
        and application.canteen == ctx.id
        and len(doc.items) == 1
        and doc.items[0].s_warehouse == ctx.site.quarantine_warehouse,
        "请核对隔离仓损耗申请",
    )
    _insert(ctx, doc, "isolated_loss", application.name, [])


def authorize(doc):
    """Before submit, resolve only server-issued links. Never rely on user-entered remarks."""
    if not frappe.db.table_exists(a.DT):
        return
    job = frappe.db.get_value(
        a.DT,
        dict(
            company=doc.company,
            record_type=a.ST,
            reference=doc.name,
            kind=["in", ["isolate", "isolated_loss"]],
        ),
        ["actor", "kind", "canteen", "payload"],
        as_dict=True,
        for_update=True,
    )
    if not job:
        return
    proof = json.loads(job.payload)
    c.require(
        stock.seal(doc) == proof["seal"] and getdate(doc.posting_date) <= getdate(),
        "库存单已变化，请核对原始审批与日期",
    )
    ctx = registers.context(doc.company, job.canteen)
    c.require(c.active_policy(ctx.id, doc.posting_date, required=False), "请核对食堂库存规则")
    c.permission(
        registers.stock_allowed(ctx)
        and ctx.site.quarantine_warehouse in registers.options(ctx, "loss")["store"]
    )
    if job.kind == "isolate":
        task = a.checked(ctx, a.DT, proof["original"], True)
        c.permission(task.kind == "count" and task.actor != frappe.session.user)
    else:
        req = registers.get_record(ctx, proof["original"], "loss", True)
        data = json.loads(req.payload)
        v = data["values"]
        c.permission(
            job.actor != frappe.session.user and req.person != frappe.session.user,
            "隔离报损必须由其他授权人员复核出库",
        )
        c.require(
            req.state == "已审核"
            and data.get("entry") == doc.name
            and doc.purpose == "Material Issue"
            and len(doc.items) == 1
            and not doc.items[0].t_warehouse
            and doc.items[0].item_code == v["食材"]
            and doc.items[0].uom == v["单位"]
            and doc.items[0].s_warehouse == v["库房"] == ctx.site.quarantine_warehouse
            and c.decimal(doc.items[0].transfer_qty) == c.decimal(v["损耗量"]),
            "隔离损耗与审核依据不符",
        )
    return job.kind, job.canteen, proof["lots"]


def verify_lots(proof, actual, day):
    c.require(actual and all(r[4] < day for r in actual), "仅可办理已过期的可追溯批次")
    if proof[0] == "isolate":
        planned = [
            (r["code"], r["key"], r["source"], c.decimal(r["qty"]), getdate(r["expiry"])) for r in proof[2]
        ]
        c.require(sorted(planned) == sorted(actual), "批次结存与实盘不符，请重新盘点")
