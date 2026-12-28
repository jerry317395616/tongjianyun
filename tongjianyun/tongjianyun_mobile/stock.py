"""Native procurement, returns, reconciliation and stock documents for one kitchen."""

from contextvars import ContextVar
from datetime import timedelta
import json
import frappe
from frappe.utils import getdate
from tongjianyun.canteen_ops import common as c, receiving_board as receive, purchasing
from tongjianyun.ingredient_library import MARKER
from tongjianyun.tongjianyun_school import registers
from tongjianyun.tongjianyun_supervision import food_scope
from tongjianyun.tongjianyun_cockpit.access import text
from tongjianyun.nutrition_math import mass_in_grams
from . import access as a, journal as j


_creating_request = ContextVar('tjy_creating_request', default=None)


def catalog(ctx, codes=None):
    c.permission(a.CAT not in ctx.denied)
    filters = {MARKER: 1, "disabled": 0, "is_stock_item": 1}
    if codes is not None:
        filters["name"] = ["in", codes]
    # Pick lists expose only standard active ingredients. Never expose buying prices or other schools' terms.
    out = {
        r.name: dict(
            name=r.item_name,
            unit=r.stock_uom,
            grams=float(mass_in_grams(r.stock_uom) or 0),
        )
        for r in frappe.get_list(
            "Item",
            filters=filters,
            fields=["name", "item_name", "stock_uom"],
            limit_page_length=0,
        )
    }
    blocked = food_scope.blocked(ctx.co)
    return {k: v for k, v in out.items() if k not in blocked}


def balances(ctx):
    if not ctx.stores:
        return []
    from .supplement import usable
    traced = usable(ctx)
    rows = frappe.get_all(
        "Bin", filters={"warehouse": ["in", list(ctx.stores)]},
        fields=("item_code stock_uom warehouse actual_qty reserved_qty modified reserved_qty_for_production "
                "reserved_qty_for_sub_contract reserved_qty_for_production_plan").split(),
        order_by="item_code",
    )
    free = {}
    if rows:
        from tongjianyun.meal_stock_claims import build_claim_context, physical_pools
        scope = frappe._dict(company=ctx.co, name=None, week_start=getdate())
        # Week claims apply to the raw store. Kitchen movements are reconciled
        # against the daily issue, never interpreted as a second raw issue.
        raw = frappe.db.get_value(c.CANTEEN, ctx.id, "raw_warehouse")
        bins = {(r.item_code, raw): r for r in rows if r.warehouse == raw}
        if bins:
            try:
                claims = build_claim_context(scope, [code for code, _ in bins], [raw])
                _, free, _ = physical_pools(claims, bins)
            except (frappe.PermissionError, frappe.ValidationError):
                # Production may be out of scope. Never infer an issuable balance in that case.
                frappe.clear_last_message()
    return [
        dict(
            traceable=float(traced.get((r.warehouse, r.item_code), 0)),
            issuable=float(min(free[r.item_code, r.warehouse], traced.get((r.warehouse, r.item_code), 0)))
                     if (r.item_code, r.warehouse) in free else None,
            code=r.item_code,
            unit=r.stock_uom,
            store=r.warehouse,
            qty=r.actual_qty,
            reserved=r.reserved_qty,
            at=str(r.modified)[:19],
        )
        for r in rows
    ]


def cart(ctx, d, kind):
    lines = d.get("lines")
    c.require(
        isinstance(lines, list)
        and 1 <= len(lines) <= 200
        and all(isinstance(x, dict) for x in lines),
        "请添加 1 至 200 条食材",
    )
    store = text(d.get("store"), 140, True)
    c.permission(store in ctx.stores, "请选择本食堂仓库")
    codes = [text(x.get("code"), 140, True) for x in lines]
    c.require(len(set(codes)) == len(codes), "同一食材请合并数量")
    foods = catalog(ctx, codes)
    c.require(set(codes) == set(foods), "食材已停用、不可用或无权访问")
    data = []
    for item, code in zip(lines, codes):
        unit = foods[code]["unit"]
        c.require(item.get("unit") == unit, "请核对食材库存单位")
        purpose = {"in": "入库", "out": "出库", "count": "盘点"}.get(kind)
        if not purpose:
            c.require(not item.get("reading"), "申请数量请直接填写")
        amount = j.weigh(ctx, item, purpose, code, unit)
        data.append(
            dict(
                item_code=code,
                qty=amount,
                uom=unit,
                stock_uom=unit,
                conversion_factor=1,
            )
        )
    return store, data


def created(doc, stage="待复核"):
    return dict(
        id=doc.name,
        type=doc.doctype,
        state=stage,
        seal=seal(frappe.get_doc(doc.doctype, doc.name)) if not doc.docstatus else "",
    )


def request(ctx, k, d):
    c.require(ctx.day == ctx.today, "请使用当天日期提交申请")
    store, items = cart(ctx, d, k)
    reason = text(d.get("reason"), 140, True)
    if k == "issue":
        result = []
        for row in items:
            key = registers.save(
                ctx.co,
                ctx.id,
                k,
                str(ctx.day),
                {
                    "食材": row["item_code"],
                    "库房": store,
                    "申请量": str(row["qty"]),
                    "单位": row["uom"],
                    "用途": reason,
                },
            )
            version = str(frappe.db.get_value(a.school.ENTRY, key, "modified"))
            registers.change(ctx.co, ctx.id, k, key, version, "提交")
            result.append(key)
        return dict(
            type=a.school.ENTRY,
            id=result[0],
            ids=result,
            state=f"已送审 {len(result)} 条",
        )
    due = getdate(text(d.get("due"), 10, True))
    c.require(
        due >= ctx.today and due <= ctx.today + timedelta(days=365), "请核对需用日期"
    )
    doc = frappe.new_doc(a.MR)
    doc.update(
        dict(
            material_request_type="Purchase",
            company=ctx.co,
            transaction_date=ctx.today,
            schedule_date=due,
            set_warehouse=store,
            title=reason,
        )
    )
    for row in items:
        doc.append("items", dict(row, warehouse=store, schedule_date=due))
    # Request-only staff can send a constrained draft. Only a separate native approver can submit it.
    token = _creating_request.set(doc)
    try:
        doc.insert(ignore_permissions=True)
    finally:
        _creating_request.reset(token)
    c.require(
        doc.docstatus == 0 and all(r.warehouse == store for r in doc.items),
        "申请仓库不匹配",
    )
    return created(doc, "已送审")


def dispatch(ctx, k, d):
    c.require(ctx.day == ctx.today, "出库请在当日办理")
    key = text(d.get("key"), 140, True)
    doc = registers.get_record(ctx, key, "issue", True)
    c.require(
        doc.state == "已审核" and str(doc.modified) == d.get("version"),
        "申请已更新，请刷新",
    )
    values = json.loads(doc.payload)["values"]
    c.require(
        values["库房"] in ctx.stores and not json.loads(doc.payload).get("entry"),
        "已生成出库单或仓库不可用",
    )
    if d.get("op") == "核对并关联":
        from . import bridge

        c.permission("issue" in ctx.actions and "dispatch" in ctx.actions)
        name = bridge.reconcile_issue(ctx.co, ctx.id, key, d["version"], d.get("entry"))
        return dict(id=name, type=a.ST, state="已关联历史出库", issue=key)
    amount = j.weigh(ctx, d, "出库", doc.name, values["单位"])
    c.require(
        c.decimal(amount) == c.decimal(values["申请量"]),
        "实际领用量与已审核申请不一致，请重新申请",
    )
    name = registers.stock_draft(ctx.co, ctx.id, "issue", key, d["version"])
    stock = frappe.get_doc(a.ST, name)
    if d.get("photo"):
        j.attach(stock, d["photo"])
    stock.check_permission("submit")
    stock.submit()
    return created(stock, "已出库")


def native_date(doc, ctx):
    doc.set_posting_time = 1
    doc.posting_date = ctx.day
    doc.posting_time = ctx.now.strftime("%H:%M:%S")


def correction_requests(ctx, store, items, lines):
    """Lock the same applications used by normal dispatch before creating a correction."""
    requests = {}
    for item, line in zip(items, lines, strict=True):
        key = text(line.get("issue"), 140, True)
        c.require(key not in requests, "不可重复选择同一申请")
        requests[key] = (item, line)
    docs = []
    for key in sorted(requests):
        item, line = requests[key]
        doc = registers.get_record(ctx, key, "issue", True)
        v = json.loads(doc.payload)["values"]
        c.require(str(doc.modified) == line.get("version") and getdate(doc.day) <= ctx.day,
                  "申请已更新或申请日期晚于补录日，请重新选择")
        c.require(v["库房"] == store and v["食材"] == item["item_code"] and v["单位"] == item["uom"]
                  and c.decimal(v["申请量"]) == c.decimal(item["qty"]),
                  "补录库房、食材、单位和数量须与原申请一致")
        docs.append(doc)
    registers.require_unissued(ctx, docs)
    return docs


def movement(ctx, k, d):
    c.require(ctx.day <= ctx.today, "不得提前登记库存操作")
    store, items = cart(ctx, d, k)
    reason = text(d.get("reason"), 200, True)
    if k == "count":
        c.require(ctx.day == ctx.today, "盘点须在当日登记")
        # The count remains accessible even if the clerk may not post Stock Reconciliation.
        system = {r["code"]: r["qty"] for r in balances(ctx) if r["store"] == store}
        return dict(
            id=d["uid"],
            type="实盘",
            state="已盘点",
            store=store,
            reason=reason,
            lines=[
                dict(
                    code=r["item_code"],
                    qty=r["qty"],
                    unit=r["uom"],
                    book=system.get(r["item_code"], 0),
                )
                for r in items
            ],
        )
    incoming = k == "in"
    applications = [] if incoming else correction_requests(ctx, store, items, d["lines"])
    purpose = "Material Receipt" if incoming else "Material Issue"
    doc = frappe.new_doc(a.ST)
    doc.update(
        dict(
            company=ctx.co,
            stock_entry_type=purpose,
            purpose=purpose,
            remarks=(a.LABELS[k] if incoming else "补录出库（按申请）") + " · " + reason,
        )
    )
    native_date(doc, ctx)
    for row, item in zip(items, d["lines"]):
        if incoming:
            row.update(
                t_warehouse=store,
                basic_rate=float(j.qty(item.get("rate"))),
                set_basic_rate_manually=1,
            )
        else:
            row.update(s_warehouse=store)
        doc.append("items", row)
    doc.set_missing_values()
    if not incoming:
        from tongjianyun.canteen_ops.inventory import consumption_lot_warnings
        for detail in doc.items:
            detail.transfer_qty = detail.qty * detail.conversion_factor
        warnings = consumption_lot_warnings(doc)
        if warnings:
            frappe.throw(next(iter(warnings.values())))
    from .proofs import mobile_target

    c.permission(document_stores(doc) == {store})
    with mobile_target(doc, ctx):
        doc.insert()
    result = dict(created(doc), _proof=j.attach(doc, d.get("photo")))
    if applications:
        result["issues"] = [req.name for req in applications]
        for req in applications:
            registers.bind_issue(ctx, req, doc.name, "关联补录出库待复核")
    return result


def opening_balance(company):
    """Use ERPNext's opening account only when the school has one unambiguous leaf."""
    if frappe.db.exists("Stock Ledger Entry", {"company": company}):
        return None
    choices = frappe.get_all("Account", filters=dict(
        company=company, account_type="Temporary", is_group=0, disabled=0,
        report_type="Balance Sheet", root_type=["in", ["Asset", "Liability"]],
    ), pluck="name", limit_page_length=2)
    return choices[0] if len(choices) == 1 else ""


def reconcile(ctx, doc):
    c.permission(
        frappe.has_permission(a.SC, "create") and "DocType:" + a.SC not in ctx.denied
    )
    c.require(str(doc.work_date) == str(ctx.today), "历史盘点不可直接调整当前库存")
    data = json.loads(doc.payload)["result"]
    store = data["store"]
    c.permission(store in ctx.stores)
    system = {r["code"]: r["qty"] for r in balances(ctx) if r["store"] == store}
    rec = frappe.new_doc(a.SC)
    account = opening_balance(ctx.co)
    c.require(account != "", "本校尚无库存流水，请财务先核对期初临时开账科目，再生成调整草稿。")
    rec.update(dict(company=ctx.co, purpose="Opening Stock" if account else "Stock Reconciliation"))
    if account:
        rec.expense_account = account
    native_date(rec, ctx)
    for row in data["lines"]:
        code = row["code"]
        c.require(system.get(code, 0) == row["book"], "账面数量已经变化，请重新盘点")
        if row["book"] != row["qty"]:
            rec.append("items", dict(item_code=code, warehouse=store, qty=row["qty"]))
    c.require(rec.items, "账实相符，无需调整")
    rec.insert()
    return created(rec, "待库存复核")


def original(ctx, key, lock=False):
    key = text(key, 140, True)
    c.permission(
        frappe.db.exists(a.PR, dict(name=key, company=ctx.co, is_return=0, docstatus=1))
    )
    source = frappe.get_doc(a.PR, key, for_update=lock)
    source.check_permission("read")
    c.permission(
        source.company == ctx.co
        and not source.is_return
        and source.docstatus == 1
        and all(r.warehouse in ctx.stores for r in source.items)
    )
    return source


def return_options(ctx, source):
    """Show receipt-specific limits. ERPNext and stock posting still recheck each return."""
    from tongjianyun.canteen_ops import inventory

    movements = inventory.live_movements(
        ctx.co, canteen=ctx.id, item_codes={r.item_code for r in source.items}, until=ctx.today,
    )
    balances, _ = inventory.lot_balances(movements)
    lots = {m.native_line: m for m in movements if m.source_type == a.PR and m.source == source.name}
    result = []
    for r in source.items:
        lot = lots.get(r.name)
        factor = c.decimal(r.conversion_factor or 1)
        remaining = c.decimal(r.qty) - abs(c.decimal(r.returned_qty)) / factor
        if lot:
            remaining = min(remaining, balances[(r.warehouse, lot.lot_key, lot.receiving)] / factor)
        result.append(dict(id=r.name, idx=r.idx, code=r.item_code, title=r.item_name or r.item_code,
                           unit=r.uom, qty=r.qty, store=r.warehouse, remaining=max(0, float(remaining)),
                           lot=(lot.lot_number or lot.receipt_trace_no) if lot else r.batch_no))
    return result


def returns(ctx, k, d):
    from erpnext.controllers.sales_and_purchase_return import make_return_doc

    source = original(ctx, d.get("key"), True)
    c.require(ctx.day == ctx.today, "退库请在当日办理")
    from .proofs import mobile_target

    target = frappe.new_doc(a.PR)
    target.company = ctx.co
    target.supplier = source.supplier
    with mobile_target(target, ctx):
        doc = make_return_doc(a.PR, source.name, target_doc=target)
    c.permission(doc is target and doc.company == ctx.co and doc.is_return
                 and doc.return_against == source.name and doc.supplier == source.supplier)
    wanted = text(d.get("line"), 140, True)
    line = next((r for r in doc.items if r.purchase_receipt_item == wanted), None)
    c.require(line and line.warehouse in ctx.stores, "请核对原始收货行")
    amount = j.weigh(ctx, d, "退库", wanted, line.uom)
    c.require(amount <= abs(line.qty), "数量超过可退数量")
    line.qty = -amount
    line.received_qty = -amount
    line.stock_qty = -amount * line.conversion_factor
    doc.set("items", [line])
    doc.remarks = text(d.get("reason"), 240, True)
    doc.calculate_taxes_and_totals()
    with mobile_target(doc, ctx):
        doc.insert()
    proof = j.attach(doc, d["photo"]) if d.get("photo") else None
    return dict(created(doc), _proof=proof)


def document_stores(doc):
    if doc.doctype == a.ST:
        return {
            w for line in doc.items for w in (line.s_warehouse, line.t_warehouse) if w
        }
    return {line.warehouse for line in doc.items}


def seal(doc):
    amounts = ["qty", "conversion_factor"]
    if doc.doctype == a.PR:
        amounts.extend(["rate", "received_qty", "rejected_qty"])
    if doc.get("purpose") == "Material Receipt":
        amounts.append("basic_rate")
    return a.digest(
        doc.company,
        doc.doctype,
        doc.get("supplier"),
        doc.get("posting_date"),
        doc.get("schedule_date"),
        doc.get("return_against"),
        doc.get("purpose"),
        doc.get("material_request_type"),
        [
            [
                str(line.get(f) or "")
                for f in (
                    "item_code",
                    "warehouse",
                    "s_warehouse",
                    "t_warehouse",
                    "uom",
                    "purchase_receipt_item",
                )
            ]
            + [float(line.get(f) or 0) for f in amounts]
            for line in doc.get("items")
        ],
    )


def verified_request_sites(docs):
    """Match the original request, never a subsequent review event."""
    if not docs or not frappe.db.table_exists(a.DT):
        return {}
    records = frappe.get_all(
        a.DT, filters=dict(record_type=a.MR, kind="request", reference=["in", list(docs)]),
        fields=["reference", "company", "actor", "canteen", "payload"], order_by="creation asc, name asc",
    )
    originals = {}
    for row in records:
        originals.setdefault(row.reference, row)
    if not originals:
        return {}
    sites = {s.name: s for s in frappe.get_all(
        c.CANTEEN, filters={"name": ["in", list({r.canteen for r in originals.values()})]},
        fields=["name", "company", "raw_warehouse", "kitchen_warehouse"],
    )}
    verified = {}
    for name, row in originals.items():
        doc, site = docs[name], sites.get(row.canteen)
        if not site or doc.owner != row.actor or doc.company != row.company or site.company != doc.company:
            continue
        stores = {site.raw_warehouse, site.kitchen_warehouse} - {None, ""}
        items = doc.get("items")
        if not items or any(line.warehouse not in stores for line in items):
            continue
        try:
            original = json.loads(row.payload)["result"]["seal"]
        except (ValueError, TypeError, KeyError):
            continue
        if original == seal(doc):
            verified[name] = site.name
    return verified


def is_mobile_request(doc):
    if doc.doctype != a.MR or doc.material_request_type != "Purchase":
        return False
    if doc.is_new():
        return _creating_request.get() is doc
    return doc.name in verified_request_sites({doc.name: doc})


def check_free_issue(doc):
    """Mobile corrections must never consume ingredients assigned to a meal week."""
    from tongjianyun.meal_stock_claims import (
        EPSILON, build_claim_context, physical_pools, _rows,
    )

    codes = sorted({r.item_code for r in doc.items})
    stores = sorted({r.s_warehouse for r in doc.items})
    scope = frappe._dict(company=doc.company, name=None, week_start=getdate())
    claims = build_claim_context(scope, codes, stores, for_update=True, exclude_entry=doc.name)
    rows = _rows(
        "SELECT * FROM `tabBin` WHERE warehouse IN %s AND item_code IN %s ORDER BY item_code,name",
        (stores, codes), True,
    )
    _, free, _ = physical_pools(claims, {(r.item_code, r.warehouse): r for r in rows})
    for r in doc.items:
        key = (r.item_code, r.s_warehouse)
        free[key] = free.get(key, 0) - c.decimal(r.transfer_qty)
        c.require(free[key] >= -EPSILON,
                  f"{r.item_name or r.item_code} 可用库存不足，请核对食谱预留。周食谱领料请从厨房日领料办理。")


def guard(doc, method=None):
    if not doc.name or not frappe.db.table_exists(a.DT):
        return
    row = frappe.db.get_value(
        a.DT,
        dict(
            record_type=doc.doctype,
            reference=doc.name,
            kind=["in", ["in", "out", "request", "return"]],
        ),
        ["actor", "payload", "company", "canteen"],
        as_dict=True,
        order_by="creation asc",
    )
    if row:
        c.permission(
            row.actor != frappe.session.user, "请由其他授权人员独立复核移动单据"
        )
        c.require(
            json.loads(row.payload)["result"]["seal"] == seal(doc),
            "原始移动单据已变化，请核对后重新登记",
        )
        if doc.doctype == a.ST and doc.purpose == "Material Receipt":
            c.require(doc.flags.get("tjy_verified_receipt"), "请在移动作业中逐项核验批次、日期和票证后提交。")
        if doc.doctype == a.ST and doc.purpose == "Material Issue":
            issues = json.loads(row.payload)["result"].get("issues")
            if issues is not None:
                bound = frappe.get_all(a.school.ENTRY, filters=dict(company=row.company, canteen=row.canteen,
                    name=["in", issues], kind="issue", state="已审核"), pluck="payload")
                c.require(len(bound) == len(issues) == len(doc.items)
                          and all(json.loads(v).get("entry") == doc.name for v in bound),
                          "原申请关联已变化，请停止复核并核对出库单")
            check_free_issue(doc)


def approve(ctx, k, d):
    task = a.checked(ctx, a.DT, d.get("job"), True)
    c.permission(task.kind == k and task.actor != ctx.actor)
    if k == "count":
        c.require(
            not frappe.db.exists(
                a.DT, dict(ctx.filters, kind="adjusted", reference=task.name)
            ),
            "已生成调整单",
        )
        result = reconcile(ctx, task)
        j.log(
            ctx,
            a.digest("adjust", task.name),
            "adjusted",
            "",
            dict(id=task.name, doc=result["id"]),
        )
        return result
    dt = {"request": a.MR, "return": a.PR, "in": a.ST, "out": a.ST}[k]
    c.permission(task.record_type == dt and "DocType:" + dt not in ctx.denied)
    doc = frappe.get_doc(dt, task.reference, for_update=True)
    doc.check_permission("read")
    doc.check_permission("submit")
    c.permission(doc.company == ctx.co and document_stores(doc) <= set(ctx.stores))
    c.require(str(doc.modified) == d.get("version"), "单据已更新")
    if k == "in":
        from .supplement import verify
        return verify(ctx, task, doc, d)
    c.require(not doc.docstatus, "单据已更新")
    doc.submit()
    return created(doc, "已提交")


def display_status(status):
    return {
        "Draft": "草稿", "Submitted": "已提交", "Pending": "待采购", "Partially Ordered": "部分下单",
        "Ordered": "已下单", "Partially Received": "部分收货", "Received": "已收货",
        "To Receive and Bill": "待收货、待开票", "To Receive": "待收货", "To Bill": "待开票",
        "Completed": "已完成", "On Hold": "已暂停", "Closed": "已关闭", "Cancelled": "已取消",
        "Stopped": "已停止", "Issued": "已出库", "Partially Issued": "部分出库",
    }.get(status, status)


def orders(ctx, *, start=None):
    # A week can only resolve to one school canteen. Keep per-order ACLs.
    from tongjianyun.tongjianyun_cockpit import business
    from tongjianyun.tongjianyun_supervision import regional_board as board

    def headers_for(**filters):
        return frappe.get_list(
            a.PO,
            filters=dict(company=ctx.co, **filters),
            fields="name custom_meal_week supplier_name status schedule_date currency grand_total transaction_date".split(),
            order_by="transaction_date desc, name desc",
            limit_page_length=0,
        )

    headers = headers_for(transaction_date=["between", [start, ctx.day]] if start else ctx.day)
    if not start and ctx.day == ctx.today:
        headers.extend(headers_for(
            docstatus=1, per_received=["<", 100], transaction_date=["<", ctx.today],
            status=["not in", sorted(purchasing.FINAL_ORDER_STATES)],
        ))
    sites = business.kitchens(ctx)
    result = []
    for h in headers:
        if h.custom_meal_week:
            week = frappe.db.get_value(
                c.WEEK,
                dict(company=ctx.co, name=h.custom_meal_week),
                "name company custom_tjy_canteen raw_material_warehouse kitchen_warehouse".split(),
                as_dict=True,
            )
            if not week or board._menu_site(week, sites) != ctx.id:
                continue
        doc = frappe.get_doc(a.PO, h.name)
        if not h.custom_meal_week and (
            not doc.items or not document_stores(doc) <= set(ctx.stores)
        ):
            continue
        result.append(
            dict(
                id=h.name,
                title=h.supplier_name or h.name,
                state=display_status(h.status),
                fields={
                    "下单日期": str(h.transaction_date or ""),
                    "预计到货": str(h.schedule_date or ""),
                    "金额": str(h.grand_total) + " " + str(h.currency),
                },
                lines=[
                    dict(
                        code=r.item_code,
                        title=r.item_name,
                        qty=r.qty,
                        unit=r.uom,
                        price=r.rate,
                        due=str(r.schedule_date),
                    )
                    for r in doc.items
                ],
            )
        )
    return result


def history(ctx):
    out = []
    visible = set(ctx.stores) | set(ctx.get("loss_stores") or {})
    for dt in (a.PR, a.ST, a.SC):
        if "DocType:" + dt in ctx.denied or not frappe.has_permission(dt, "read"):
            continue
        for rec in frappe.get_list(
            dt,
            filters=dict(company=ctx.co, posting_date=ctx.day, docstatus=1),
            fields=["name"],
            limit_page_length=0,
        ):
            doc = frappe.get_doc(dt, rec.name)
            title = (
                ("退库" if doc.is_return else "入库")
                if dt == a.PR
                else "盘点"
                if dt == a.SC
                else {
                    "Material Issue": (
                        "隔离报损" if doc.items and doc.items[0].s_warehouse
                        and doc.items[0].s_warehouse == ctx.site.get("quarantine_warehouse") else "出库"
                    ),
                    "Material Receipt": "入库",
                    "Material Transfer": "调拨",
                }.get(doc.purpose, doc.purpose)
            )
            rows = []
            for row in doc.items:
                stores = (
                    {row.s_warehouse, row.t_warehouse}
                    if dt == a.ST
                    else {row.warehouse}
                )
                if not stores.intersection(visible):
                    continue
                rows.append(
                    dict(
                        title=row.item_name or row.item_code,
                        code=row.item_code,
                        qty=row.qty,
                        unit=row.get("uom") or row.get("stock_uom"),
                        store="、".join(sorted(stores.intersection(visible))),
                        line=row.name,
                    )
                )
            if rows:
                out.append(
                    dict(
                        id=doc.name,
                        title=title,
                        purchase=dt == a.PR and not doc.is_return,
                        state="已过账",
                        fields={
                            "时间": str(doc.posting_time)[:8],
                            "经办人": doc.owner,
                            "供应商": doc.get("supplier_name") or "—",
                        },
                        lines=rows,
                    )
                )
    return out


def open_receipt(ctx, k, d):
    token = text(d.get("token"), 100, True)
    key = frappe.db.get_value(
        c.DELIVERY,
        dict(ctx.filters, qr_token=token.removeprefix("TGY-MEAL:"), docstatus=1),
        "name",
    )
    c.permission(key, "请核对随货码及所属食堂")
    name = purchasing.receiving_from_code(token, key)
    return dict(type=c.RECEIVING, id=name, state="已打开验收单")


def deliveries(ctx):
    records = frappe.get_list(
        c.RECEIVING,
        filters=dict(ctx.filters, docstatus=0),
        fields=["name", "delivery", "inspector", "modified"],
        limit_page_length=0,
    )
    open_ids = {r.delivery for r in records}
    out = [
        dict(
            title=r.delivery,
            id=r.name,
            state="验收中",
            fields={"验收员": r.inspector, "更新时间": str(r.modified)[:16]},
            inspect=True,
        )
        for r in records
    ]
    done = set(
        frappe.get_all(
            c.RECEIVING, filters=dict(ctx.filters, docstatus=1), pluck="delivery"
        )
    )
    for row in frappe.get_list(
        c.DELIVERY,
        filters=dict(ctx.filters, docstatus=1, progress=["in", ["配送", "到货"]]),
        fields="name expected_on supplier".split(),
        limit_page_length=0,
    ):
        if row.name not in done | open_ids:
            out.append(
                dict(
                    title=row.supplier,
                    id=row.name,
                    state="待扫码",
                    fields={"预计送达": str(row.expected_on)},
                )
            )
    return out


def inspection(ctx, key):
    doc = a.checked(ctx, c.RECEIVING, key)
    data = receive.detail(doc.delivery, doc.name)
    result = {
        k: data[k]
        for k in (
            "name",
            "receipt",
            "modified",
            "writable",
            "submit",
            "note",
            "position",
            "vendor",
            "notes",
        )
    }
    result["has_photo"] = bool(doc.photo)
    result["lines"] = [
        {
            k: r.get(k)
            for k in (
                "id",
                "code",
                "title",
                "unit",
                "expected",
                "actual",
                "result",
                "lot",
                "verified",
                "reason",
                "rejected",
                "issues",
                "aliases",
                "weight",
                "gross",
                "tare",
                "hold",
                "note_exception",
            )
        }
        for r in data["lines"]
    ]
    return result


def accept(ctx, k, d):
    c.require(ctx.day == ctx.today, "验收请在当日办理")
    if d.get("op") == "scan":
        return open_receipt(ctx, k, d)
    doc = a.checked(ctx, c.RECEIVING, d.get("key"), True)
    c.require(
        str(doc.modified) == d.get("version") and not doc.docstatus,
        "验收单已更新，请刷新",
    )
    if d.get("op") == "post":
        result = receive.save(doc.delivery, doc.name, str(doc.modified), submit=1)
        return dict(
            type=c.RECEIVING,
            id=doc.name,
            state="验收已提交",
            receipt=result.get("stock"),
        )
    doc.check_permission("write")
    rows = {r.delivery_item: r for r in doc.items}
    changes = []
    c.require(
        d.get("op") == "save" and isinstance(d.get("lines"), list) and d["lines"],
        "请核对验收内容",
    )
    for line in d["lines"]:
        key = line.get("id")
        c.require(key in rows, "验收行已变更")
        row = rows[key]
        edit = {
            f: line.get(f)
            for f in (
                "id",
                "actual",
                "result",
                "reason",
                "rejected",
                "verified",
                "note_exception",
                "hold",
            )
        }
        edit.update(
            photo=row.get(receive.PHOTO),
            weight=row.record_weight,
            gross=row.gross_weight,
            tare=row.tare_weight,
        )
        if line.get("reading"):
            edit["actual"] = j.weigh(
                ctx, dict(line, qty=line.get("actual")), "采购", key, row.uom
            )
            raw = json.loads(frappe.db.get_value(j.READING, line["reading"], "payload"))
            if mass_in_grams(row.uom) and not line.get("override"):
                factor = 1000 / float(mass_in_grams(row.uom))
                edit.update(
                    weight=1,
                    gross=raw.get("gross_kg", raw["kg"]) * factor,
                    tare=raw.get("tare_kg", 0) * factor,
                )
        changes.append(edit)
    proof = {}
    if d.get("photo"):
        proof["photo"] = j.attach(doc, d["photo"])
    if d.get("note"):
        proof["verified_delivery_note"] = text(d["note"], 140, True)
    if d.get("position"):
        proof.update(
            position=text(d["position"], 100, True),
            accuracy=float(j.qty(d["accuracy"])),
            location_at=ctx.now,
        )
    receive.save(
        doc.delivery, doc.name, str(doc.modified), changes=changes, proof=proof
    )
    return dict(id=doc.name, type=c.RECEIVING, state="已保存现场验收")
