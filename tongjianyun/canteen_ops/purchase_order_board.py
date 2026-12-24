"""Meal order list and drawer. Quantities follow order lines, including split deliveries."""
from collections import Counter, defaultdict
from decimal import Decimal

import frappe
from frappe.model import get_permitted_fields
from frappe.utils import cint, flt, getdate

from tongjianyun.canteen_ops import purchasing
from tongjianyun.canteen_ops.common import CANTEEN, DELIVERY, DISPATCH, RECEIVING, WEEK, linked, permission, records, require
from tongjianyun.canteen_ops.delivery_board import _children
from tongjianyun.canteen_ops.ui import order_delivery_status

ORDER = "Purchase Order"
FIELDS = ["name", "supplier", "supplier_name", "company", "custom_meal_week", "schedule_date",
          "transaction_date", "creation", "grand_total", "currency", "docstatus", "status", "per_billed"]
ORDER_LINES = ["name", "item_code", "item_name", "qty", "uom", "received_qty", "schedule_date"]
EPSILON = 1e-9


def visible(dt, filters, fields):
    return records(dt, filters, fields) if frappe.has_permission(dt, "read") else []


def project(order, items, batches, manifests, receipts, checks):
    arrived, rejected, shortages = defaultdict(float), set(), set()
    awaiting, in_transit = [], []
    warnings = set()
    for batch in batches:
        if batch.progress == "拒接":
            if not batch.resolved_issue_key:
                warnings.add("供应商拒接")
            continue
        if batch.progress == "配送":
            in_transit.append(batch.name)
        receipt = receipts.get(batch.name)
        if batch.progress != "到货" and not receipt:
            continue
        if not receipt or not receipt.docstatus:
            awaiting.append(batch.name)
        for line in manifests[batch.name]:
            check = checks.get(line.name)
            if receipt and receipt.docstatus and check:
                delivered = flt(check.accepted_qty) + flt(check.rejected_qty)
                if flt(check.rejected_qty) > 0:
                    rejected.add(line.order_item)
                if delivered + EPSILON < flt(line.quantity):
                    shortages.add(line.order_item)
            else:
                delivered = flt(line.quantity)
            arrived[line.order_item] += delivered

    lines = []
    replenished = {item.name for item in items if item.name in rejected | shortages
                   and purchasing.line_received(item)}
    rejected -= replenished
    shortages -= replenished
    for item in items:
        received = flt(item.received_qty)
        quantity = flt(item.qty)
        onsite = received if item.name in replenished else max(received, arrived[item.name])
        result = "待到货"
        if item.name in rejected or item.name in shortages:
            result = "拒收" if item.name in rejected else "数量不符"
        elif received + EPSILON >= quantity:
            result = "已补齐" if item.name in replenished else "合格"
        elif onsite > received + EPSILON:
            result = "待验收"
        elif received:
            result = "部分入库"
        lines.append(dict(code=item.item_code, title=item.item_name or item.item_code, qty=quantity, unit=item.uom,
                          arrived=onsite, received=received, result=result, due=str(item.schedule_date or "")))
        if (order.docstatus == 1 and order.status not in ("Closed", "Completed", "On Hold")
                and quantity > onsite + EPSILON and item.schedule_date and getdate(item.schedule_date) < getdate()):
            warnings.add("到货逾期")
    if shortages or rejected:
        warnings.add("验收异常")
    done = sum(line["qty"] > 0 and line["arrived"] + EPSILON >= line["qty"] for line in lines)
    stocked = bool(lines) and all(line["received"] + EPSILON >= line["qty"] for line in lines)
    billed = flt(order.per_billed)
    invoice = "已开票" if billed >= 100 - EPSILON else "部分开票" if billed > 0 else "未开票"
    if order.docstatus == 2:
        stage = "已取消"
    elif order.docstatus == 0:
        stage = "待确认"
    elif order.status in ("On Hold", "Closed"):
        stage = {"On Hold": "已暂停", "Closed": "已关闭"}[order.status]
    elif stocked:
        stage = "已完成" if invoice == "已开票" else "待开票"
    elif awaiting:
        stage = "待入库"
    elif in_transit:
        stage = "待到货"
    else:
        stage = "采购中"
    order.update(dict(stage=stage, invoice=invoice, done=done, total=len(lines), issues=sorted(warnings),
                      exceptions=len(rejected | shortages), replenished=len(replenished), transit=in_transit, awaiting=awaiting))
    return lines


def enrich(orders, *, detailed=False):
    names = [r.name for r in orders]
    items = _children(ORDER, names, ORDER_LINES)
    batches = visible(DELIVERY, {"purchase_order": ["in", names], "docstatus": ["<", 2]},
                      ["name", "purchase_order", "progress", "progress_at", "creation", "resolved_issue_key"])
    batch_ids = [b.name for b in batches]
    manifests = _children(DELIVERY, batch_ids, ["name", "order_item", "quantity"])
    receipts = visible(RECEIVING, {"delivery": ["in", batch_ids], "docstatus": ["<", 2]},
                       ["name", "delivery", "docstatus", "purchase_receipt", "received_at"]) if batches else []
    checks = _children(RECEIVING, [r.name for r in receipts], ["delivery_item", "accepted_qty", "rejected_qty"])
    checks = {line.delivery_item: line for group in checks.values() for line in group}
    receipt_map = {r.delivery: r for r in receipts}
    grouped = defaultdict(list)
    for b in batches:
        grouped[b.purchase_order].append(b)
    weeks = visible(WEEK, {"name": ["in", list({r.custom_meal_week for r in orders})]},
                    ["name", "title", "custom_tjy_canteen", "raw_material_warehouse", "kitchen_warehouse", "company"])
    weeks = {w.name: w for w in weeks}
    sites = visible(CANTEEN, {"company": ["in", list({r.company for r in orders})]},
                    ["name", "canteen_name", "raw_warehouse", "kitchen_warehouse", "company"])
    for order in orders:
        week = weeks.get(order.custom_meal_week)
        candidates = [s for s in sites if week and s.company == week.company and (
            s.name == week.custom_tjy_canteen if week.custom_tjy_canteen else
            s.raw_warehouse == week.raw_material_warehouse and (not week.kitchen_warehouse or s.kitchen_warehouse == week.kitchen_warehouse))]
        site = candidates[0] if len(candidates) == 1 else None
        order.week_title = (week and week.title) or order.custom_meal_week
        order.canteen, order.canteen_title = (site.name, site.canteen_name) if site else (None, None)
        lines = project(order, items[order.name], grouped[order.name], manifests, receipt_map, checks)
        if detailed:
            order.lines = lines
            order.batches = [dict(name=b.name, progress=b.progress, at=b.progress_at,
                                  receipt=receipt_map[b.name].name if b.name in receipt_map else None,
                                  stock_receipt=receipt_map[b.name].purchase_receipt if b.name in receipt_map else None)
                             for b in sorted(grouped[order.name], key=lambda b: b.creation)]
        yield order


@frappe.whitelist()
def board(filters=None, search="", supplier=None, canteen=None, start=None, end=None, stage=None,
          invoice=None, issues_only=0, offset=0, limit=20):
    filters = frappe.parse_json(filters) if filters else []
    allowed = set(get_permitted_fields(ORDER)) | {"name", "modified", "creation", "owner", "docstatus"}
    require(isinstance(filters, list) and all(isinstance(f, list) and len(f) == 4 and f[0] == ORDER and
            f[1] in allowed for f in filters), "请使用采购订单筛选条件。")
    scope = [*filters, [ORDER, "custom_meal_week", "is", "set"]]
    if start and end:
        require(getdate(start) <= getdate(end), "到货日期范围的结束日须在开始日之后或为同一天。")
    for field, op, value in [("schedule_date", ">=", start), ("schedule_date", "<=", end)]:
        if value:
            scope.append([ORDER, field, op, getdate(value)])
    if supplier:
        require(isinstance(supplier, str), "请选择供应商。")
        scope.append([ORDER, "supplier", "=", supplier])
    offset = max(0, cint(offset))
    limit = cint(limit) if cint(limit) in (10, 20, 50, 100) else 20
    search = str(search or "").strip().casefold()
    rows, counts, suppliers, sites = [], Counter(), {}, {}
    total = page_start = 0
    while True:
        page = frappe.get_list(ORDER, filters=scope, fields=FIELDS, order_by="creation desc, name desc",
                               limit_start=page_start, limit_page_length=200)
        if not page:
            break
        for row in enrich(page):
            suppliers[row.supplier] = row.supplier_name or row.supplier
            if row.canteen:
                sites[row.canteen] = row.canteen_title
            if supplier and supplier != row.supplier or canteen and canteen != row.canteen:
                continue
            if search and not any(search in str(v or "").casefold() for v in (
                    row.name, row.supplier, row.supplier_name, row.week_title, row.custom_meal_week)):
                continue
            if invoice and invoice != row.invoice or cint(issues_only) and not row.issues:
                continue
            tags = {"全部", row.stage}
            if row.stage in ("采购中", "待到货"):
                tags.add("采购 / 配送中")
            counts.update(tags)
            if stage and stage not in tags:
                continue
            if offset <= total < offset + limit:
                rows.append(row)
            total += 1
        if len(page) < 200:
            break
        page_start += len(page)
    return dict(rows=rows, total=total, counts=dict(counts), suppliers=suppliers, canteens=sites,
                export=frappe.has_permission(ORDER, "export"), create=frappe.has_permission(ORDER, "create"))


def meal_order(name, action="read"):
    doc = linked(ORDER, name, action)
    require(doc.custom_meal_week, "请选择膳食采购订单。")
    return doc


def amount_check(items):
    """Display-only audit. Never substitute recomputed totals for ERP document amounts."""
    raw = posted = Decimal(0)
    zeros = 0
    for r in items:
        value = Decimal(str(r.qty or 0)) * Decimal(str(r.rate or 0))
        booked = Decimal(str(r.amount or 0))
        raw += value
        posted += booked
        zeros += int(bool(value) and not booked)
    return dict(raw=format(raw.normalize(), "f") if raw else "0", posted=str(posted),
                delta=str(raw - posted), zeros=zeros)


@frappe.whitelist()
def detail(name):
    doc = meal_order(name)
    order = next(enrich([frappe._dict({field: doc.get(field) for field in FIELDS})], detailed=True))
    if {"qty", "rate", "amount"}.issubset(get_permitted_fields("Purchase Order Item", parenttype=ORDER)):
        order.amount_check = amount_check(doc.items)
    order.can_write = doc.has_permission("write") and doc.status not in purchasing.FINAL_ORDER_STATES
    delivery = order_delivery_status(name)
    order.can_ship = delivery.get("can_create", False)
    order.overdue = delivery.get("overdue", False)
    order.can_receive = bool(frappe.has_permission(RECEIVING, "create"))
    for b in order.batches:
        b["can_arrive"] = b["progress"] == "配送" and frappe.has_permission(DELIVERY, "write", doc=b["name"])
    # Link only to submitted or draft documents visible to this viewer.
    for dt, key in [("Purchase Receipt", "stock_records"), ("Purchase Invoice", "invoices")]:
        order[key] = (frappe.get_list(dt, filters=[[dt + " Item", "purchase_order", "=", name],
                             [dt, "docstatus", "<", 2]], fields=["name", "docstatus", "posting_date"], distinct=True,
                             order_by="posting_date desc, name desc", limit_page_length=0)
                      if frappe.has_permission(dt, "read") else [])
    stock_names = {r.name for r in order.stock_records}
    order.statements = (frappe.get_list("Tongjianyun Canteen Reconciliation", filters=[
        ["Tongjianyun Canteen Reconciliation Item", "purchase_receipt", "in", list(stock_names)],
        ["Tongjianyun Canteen Reconciliation", "docstatus", "<", 2]], fields=["name", "docstatus"],
        distinct=True, limit_page_length=0) if stock_names and frappe.has_permission("Tongjianyun Canteen Reconciliation", "read") else [])
    return order


@frappe.whitelist(methods=["POST"])
def remind(name):
    doc = meal_order(name, "write")
    require(doc.docstatus == 1 and doc.status not in purchasing.FINAL_ORDER_STATES and flt(doc.per_received) < 100,
            "只能催办已确认且尚未收齐的采购订单。")
    purchasing.lock_company(doc.company)
    doc = frappe.get_doc(ORDER, name, for_update=True)
    require(doc.docstatus == 1 and doc.status not in purchasing.FINAL_ORDER_STATES and flt(doc.per_received) < 100,
            "订单状态已更新，请刷新后重试。")
    requests = list({i.material_request for i in doc.items if i.material_request})
    dispatches = visible(DISPATCH, {"company": doc.company, "material_request": ["in", requests], "docstatus": 1},
                         ["name", "assigned_to"]) if requests else []
    buyers = set()
    for dispatch in dispatches:
        buyer = dispatch.assigned_to
        if not buyer:
            continue
        permission(frappe.db.get_value("User", buyer, "enabled"), "采购受理人已停用。")
        if doc.has_permission("read", user=buyer):
            ref_type, ref_name = ORDER, name
            message = f"采购催办：请核对订单 {name} 的预计到货时间并跟进配送。"
        else:
            permission(frappe.has_permission(DISPATCH, "read", doc=dispatch.name, user=buyer),
                       "采购受理人须能读取本次采购下发记录。")
            ref_type, ref_name = DISPATCH, dispatch.name
            message = f"到货催办：请通过下发记录 {ref_name} 核对采购进度，并跟进尚未到货的食材。"
        values = dict(reference_type=ref_type, reference_name=ref_name, allocated_to=buyer,
                      status="Open", description=message)
        if not frappe.db.exists("ToDo", values):
            frappe.get_doc(dict(doctype="ToDo", **values)).insert()
        buyers.add(buyer)
    require(buyers, "请先在采购下发记录中确定受理人。")
    return len(buyers)


@frappe.whitelist(methods=["POST"])
def mark_arrived(name, batches):
    doc = meal_order(name)
    batches = frappe.parse_json(batches)
    require(isinstance(batches, list) and 0 < len(batches) <= 100 and all(isinstance(b, str) for b in batches),
            "请选择本订单配送中的批次。")
    purchasing.lock_company(doc.company)
    require(doc.docstatus == 1 and doc.status not in purchasing.FINAL_ORDER_STATES, "订单当前不能登记到货。")
    for key in sorted(set(batches)):
        b = linked(DELIVERY, key, "write", lock=True)
        require(b.purchase_order == name and b.docstatus == 1 and b.progress in ("配送", "到货"),
                "请选择本订单已发货的配送批次。")
        purchasing.advance_delivery(key, "到货")
