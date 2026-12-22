"""Independent batch verification of a mobile Material Receipt, never a second receipt."""
from datetime import date
import json

import frappe
from frappe.utils import getdate

from tongjianyun.canteen_ops import common as c, inventory as inv
from tongjianyun.tongjianyun_cockpit.access import text
from tongjianyun.tongjianyun_supervision import admission_rules
from . import access as a, journal as j


def vendors(ctx):
    if "DocType:Supplier" in ctx.denied or not frappe.has_permission("Supplier", "read"):
        return {}
    ids = set(frappe.get_all(c.CREDENTIAL, filters=dict(company=ctx.co, canteen=ctx.id, docstatus=1,
        subject_kind="供应商", from_date=["<=", ctx.day], to_date=[">=", ctx.day]), pluck="supplier"))
    if not ids:
        return {}
    blocked = admission_rules.unavailable(ctx.co, ids, ctx.id, ctx.day)
    return {v.name: v.supplier_name or v.name for v in frappe.get_list("Supplier", filters={"disabled": 0, "name": ["in", list(ids)]},
            fields=["name", "supplier_name"], limit_page_length=0) if v.name not in blocked}


def dates(data, posted, today):
    try:
        made = date.fromisoformat(data.get("made"))
        expires = date.fromisoformat(data.get("expires"))
    except (TypeError, ValueError):
        frappe.throw("请按批次标签填写生产及到期日期。")
    c.require(made <= posted <= today <= expires, "生产日期不能晚于入库日期，到期日不能早于今天。")
    return made, expires


def verify(ctx, task, doc, data):
    from .stock import seal, created, catalog

    legacy = data.get("op") == "补全批次"
    c.require(doc.purpose == "Material Receipt" and doc.docstatus == int(legacy)
              and task.record_type == a.ST and task.reference == doc.name and doc.owner == task.actor
              and getdate(task.work_date) == ctx.day == getdate(doc.posting_date), "请核对原始入库申请、过账日期与状态。")
    payload = json.loads(task.payload)
    c.require(payload["result"].get("seal") == seal(doc), "原始入库单已变化，请核对后重试。")
    c.attached_file(doc, payload.get("proof"), required=True, image=True)
    c.lock_company(ctx.co)
    c.require(not c.locked_rows(c.LOT_MOVEMENT, dict(source_type=a.ST, source=doc.name), ["name"]),
              "此单已生成批次，不可重复登记。")
    vendor = text(data.get("supplier"), 140, True)
    c.require(vendor in vendors(ctx), "请选择本食堂已准入且入库日证照有效的供应商。")
    admission_rules.check(ctx.co, [vendor], ctx.id, on=ctx.day)
    reason = text(data.get("note"), 200, True)
    lots = data.get("lots")
    codes = {x.item_code for x in doc.items}
    c.require(isinstance(lots, dict) and len(doc.items) == len(lots) == len(codes) and codes == set(catalog(ctx, list(codes))),
              "请逐行核对在用食材及批次。多个批次应分别登记。")
    moves = inv.live_movements(ctx.co, canteen=ctx.id, item_codes=codes, lock=True)
    balances, details = inv.lot_balances(moves)
    prepared = []
    for i, row in enumerate(doc.items):
        lot = lots.get(str(i))
        c.require(isinstance(lot, dict) and lot.get("checked") == 1, "请逐项确认数量、票证、质量及批号。")
        number = text(lot.get("number"), 100, True)
        made, expires = dates(lot, ctx.day, ctx.today)
        for item in details.values():
            if (item.supplier, item.item_code, item.lot_number) == (vendor, row.item_code, number):
                c.require((getdate(item.manufactured_on), getdate(item.expires_on)) == (made, expires),
                          "同一供应商的同一食材批号已有不同生产或到期日期。")
        qty = c.decimal(row.transfer_qty)
        c.require(row.t_warehouse in ctx.stores and not row.s_warehouse and qty > 0, "请核对入库仓和数量。")
        if legacy:
            physical = c.decimal(frappe.db.get_value("Bin", {"warehouse":row.t_warehouse, "item_code":row.item_code},
                                                    "actual_qty", for_update=True) or 0)
            traced = sum(max(n, c.ZERO) for (warehouse, *key), n in balances.items()
                         if warehouse == row.t_warehouse and details[tuple(key)].item_code == row.item_code)
            c.require(physical - traced + inv.EPSILON >= qty, "未关联批次的实存量不足，请核对盘点和历史出库，不能自动补齐。")
        trace = "SUP-" + a.digest(doc.name, row.name)[:22].upper()
        prepared.append(frappe._dict(supplier=vendor, lot_key="MEAL-" + trace, lot_source="补录核验",
            receipt_trace_no=trace, lot_number=number, item_code=row.item_code, manufactured_on=made,
            expires_on=expires, receiving=None, supplement=doc.name))
    proof = j.attach(doc, data.get("photo"))
    if not legacy:
        doc.flags.tjy_verified_receipt = True
        doc.submit()
    for row, lot in zip(doc.items, prepared):
        inv._append(ctx.co, ctx.id, lot, doc, row.name, c.decimal(row.transfer_qty), to_wh=row.t_warehouse)
    return dict(created(doc, "已核验批次"), _proof=proof, note=reason, supplier=vendor)


def usable(ctx):
    moves = inv.live_movements(ctx.co, canteen=ctx.id, until=ctx.day)
    balances, lots = inv.lot_balances(moves)
    out = {}
    for (warehouse, *key), qty in balances.items():
        item = lots[tuple(key)]
        if qty > 0 and getdate(item.manufactured_on) <= ctx.day and getdate(item.expires_on) >= ctx.day:
            index = (warehouse, item.item_code)
            out[index] = out.get(index, c.ZERO) + qty
    return out
