"""Read-only fulfilment evidence for staff. Inputs are permission-filtered parent documents."""
from collections import defaultdict
from datetime import date, datetime, time, timedelta

import frappe
from frappe.utils import flt, get_datetime, getdate

from tongjianyun.canteen_ops import common as c, delivery_board, inquiry_board, service_flow as flow

STAGES = ("已接单", "备货", "分拣", "配送", "到货")


def policy(canteen):
    """Optional per-canteen agreement. Never impose a default SLA on past deliveries."""
    settings = frappe.conf.get("tjy_delivery_cutoffs") or {}
    rule = settings.get(canteen) if isinstance(settings, dict) else None
    return rule if isinstance(rule, dict) else {}


def deadlines(row, rule):
    limits = {}
    if not rule or not row.get("creation"):
        return limits
    try:
        created = get_datetime(row.creation)
        if created.date() < date.fromisoformat(rule["effective_from"]):
            return limits
        hours = rule.get("accept_hours")
        if type(hours) in (int, float) and hours > 0:
            limits["已接单"] = created + timedelta(hours=hours)
        if rule.get("dispatch_by") and row.get("expected_on"):
            dispatch = datetime.combine(getdate(row.expected_on), time.fromisoformat(rule["dispatch_by"]))
            if not dispatch.tzinfo and dispatch >= created:
                limits["配送"] = dispatch
    except (ValueError, TypeError, KeyError, OverflowError):
        return {}
    return limits


def events(batches):
    """Only extract progress transitions, never send version contents or authors."""
    times = defaultdict(dict)
    visible = [b.name for b in batches if b.get("progress")]
    if visible:
        for v in frappe.get_all("Version", filters={"ref_doctype": c.DELIVERY, "docname": ["in", visible]},
                                fields=["docname", "creation", "data"], order_by="creation"):
            for change in (frappe.parse_json(v.data) or {}).get("changed", []):
                if len(change) >= 3 and change[0] == "progress" and change[2] in STAGES:
                    times[v.docname].setdefault(change[2], v.creation)
    for b in batches:
        if b.get("progress_at") and b.progress in STAGES:
            times[b.name].setdefault(b.progress, b.progress_at)
    return times


def delayed(row, limits, now):
    progress = row.get("progress")
    if progress == "拒接" or not progress:
        return ""
    if progress == "待接单" and limits.get("已接单", now) < now:
        return "接单超时"
    if progress not in ("配送", "到货") and limits.get("配送", now) < now:
        return "发货超时"
    return ""


def _children(dt, rows, fields, parentfield="items"):
    from frappe.model import get_permitted_fields
    if not rows:
        return defaultdict(list)
    meta = frappe.get_meta(dt)
    table = meta.get_field(parentfield)
    if table.permlevel and table.permlevel not in meta.get_permlevel_access(permission_type="read"):
        return defaultdict(list)
    item = table.options
    allowed = set(get_permitted_fields(item, parenttype=dt, ignore_virtual=True))
    if not set(fields).issubset(allowed | {"name"}):
        return defaultdict(list)
    grouped = defaultdict(list)
    for line in frappe.get_all(item, filters={"parent": ["in", [r.name for r in rows]],
                               "parenttype": dt, "parentfield": parentfield},
                               fields=["parent", *fields], order_by="parent, idx"):
        grouped[line.parent].append(line)
    return grouped


def inquiries(rows):
    rfqs = rows[flow.RFQ]
    if not rfqs:
        return []
    invitations = _children(flow.RFQ, rfqs, ["supplier"], "suppliers")
    quotes = {q.name: q for q in rows[flow.QUOTE] if q.get("status") not in ("Stopped", "Cancelled")}
    from tongjianyun.canteen_ops.quotation_review import returned
    pending = [q.name for q in quotes.values() if not q.docstatus]
    back = returned(pending) if pending else set()
    replies = defaultdict(list)
    for name, lines in _children(flow.QUOTE, list(quotes.values()), ["request_for_quotation"]).items():
        q = quotes[name]
        for rfq in {line.request_for_quotation for line in lines}:
            replies[rfq, q.get("supplier")].append(q)
    order_quotes = _children(flow.ORDER, rows[flow.ORDER], ["supplier_quotation"])
    result = []
    for doc in rfqs:
        partners = []
        for supplier in dict.fromkeys(r.supplier for r in invitations[doc.name] if r.supplier):
            bids = replies[doc.name, supplier]
            awarded = doc.get(inquiry_board.AWARD)
            valid = {q.name for q in bids if q.docstatus == 1}
            orders = [o for o in rows[flow.ORDER] if o.get("supplier") == supplier and (
                o.name == doc.get("custom_tjy_source_order")
                or any(i.supplier_quotation in valid for i in order_quotes[o.name]))]
            status = ("已下单" if any(o.docstatus == 1 for o in orders) else "订单待确认" if orders else
                      "已选定" if awarded in valid else "已报价" if valid else
                      "待供应商重报" if bids and all(q.name in back for q in bids) else "报价待审核" if bids else
                      "尚未发起" if not doc.docstatus else "未见报价")
            partners.append(dict(supplier=supplier, status=status, replied=bool(valid),
                                 orders=[o.name for o in orders]))
        if partners:
            result.append(dict(name=doc.name, submitted=bool(doc.docstatus), deadline=doc.get(inquiry_board.CUTOFF),
                               closed=bool(doc.get(inquiry_board.CLOSED)), suppliers=partners,
                               replies=sum(p["replied"] for p in partners)))
    return result


def enrich(rows, site, *, summary=False):
    """Enrich only on the server, once per visible document type for the whole week."""
    batches = rows[c.DELIVERY]
    times = defaultdict(dict) if summary else events(batches)
    lines = defaultdict(list) if summary else _children(c.DELIVERY, batches, ["name", "item_code", "quantity", "uom", "order_item"])
    checks = _children(c.RECEIVING, [r for r in rows[c.RECEIVING] if r.docstatus == 1],
                       ["delivery_item", "expected_qty", "accepted_qty", "rejected_qty", "reason",
                        "custom_tjy_pending_quantity"])
    details = _children(flow.ORDER, rows[flow.ORDER], ["name", "item_name", "qty", "received_qty", "uom"])
    rule = policy(site.name)
    for b in batches:
        b.update(dict(times=times[b.name], lines=lines[b.name], limits=deadlines(b, rule)))
    for r in rows[c.RECEIVING]:
        r.checks = checks[r.name]
    for o in rows[flow.ORDER]:
        o.lines = details[o.name]
    return inquiries(rows)


def _time(value):
    return str(value)[:16] if value else None


def _batch(b, receipt, order, now):
    stage = b.get("progress")
    arrived = bool(receipt or (stage == "到货" and b.docstatus == 1))
    times = dict(b.get("times") or {})
    if receipt and receipt.get("arrived_at"):
        times["到货"] = receipt.arrived_at
    step = len(STAGES) if arrived else STAGES.index(stage) + 1 if stage in STAGES else 0
    limits = b.get("limits") or {}
    timeline = [dict(label=label, done=i < step, at=_time(times.get(label)), due=_time(limits.get(label)))
                for i, label in enumerate(STAGES)]
    checks = (receipt.get("checks") or []) if receipt else []
    state = delivery_board._project(b, [], receipt, checks, now.date())
    risks = state["issues"] if state["pending"] else []
    late = delayed(b, limits, now)
    if late and not arrived:
        risks = [*risks, late]
    audit = {r.delivery_item: r for r in checks}
    names = {i.name: i.item_name for i in order.get("lines") or []} if order else {}
    items = []
    for line in b.get("lines") or []:
        check = audit.get(line.name)
        items.append(dict(title=names.get(line.order_item) or line.item_code, qty=line.quantity, uom=line.uom,
                          accepted=check.accepted_qty if check else None, rejected=check.rejected_qty if check else None))
    return dict(name=b.name, order=order.name if order else None, planned=str(b.expected_on or ""),
                status="已到货" if arrived else stage or "未见进度", arrived=arrived,
                reason=b.get("progress_note") if stage == "拒接" else None, risks=risks,
                resolved=bool(state["issues"] and not state["pending"]),
                late_arrival=bool(times.get("到货") and b.get("expected_on")
                                  and getdate(times["到货"]) > getdate(b.expected_on)),
                timeline=timeline, items=items, received=bool(receipt), stocked=bool(receipt and receipt.get("purchase_receipt")))


def grouped(rows, now):
    """Do not expose links or contacts from an inaccessible purchase order."""
    orders = {o.name: o for o in rows[flow.ORDER] if o.docstatus == 1}
    receipts = {r.delivery: r for r in rows[c.RECEIVING] if r.docstatus == 1 and r.get("delivery")}
    groups = defaultdict(lambda: dict(orders=[], batches=[]))
    scheduled = defaultdict(float)
    for b in rows[c.DELIVERY]:
        if b.progress != "拒接" and b.name not in receipts:
            for line in b.get("lines") or []:
                scheduled[b.purchase_order, line.order_item] += flt(line.quantity)
    for order in orders.values():
        missing = [i for i in order.get("lines") or [] if
                   flt(i.qty) - flt(i.received_qty) - scheduled[order.name, i.name] > 1e-9]
        remaining = len(missing) if order.get("lines") else None
        if order.get("status") in ("Closed", "Completed", "On Hold"):
            remaining = 0
        contact = " ".join(str(order.get(f)) for f in ("contact_display", "contact_mobile") if order.get(f))
        groups[order.get("supplier")]["orders"].append(dict(name=order.name, contact=contact, remaining=remaining,
            planned=str(order.schedule_date or ""), received=order.get("per_received")))
    for b in rows[c.DELIVERY]:
        o = orders.get(b.get("purchase_order"))
        if o and o.get("supplier") != b.get("supplier"):
            o = None
        group = groups[b.get("supplier")]
        group["batches"].append(_batch(b, receipts.get(b.name), o, now))
    result = []
    for supplier, group in groups.items():
        batches = group["batches"]
        batches.sort(key=lambda b: (not b["risks"], b["arrived"], b["planned"], b["name"]))
        active = [b for b in batches if b["status"] != "拒接"]
        result.append(dict(supplier=supplier, **group, total=len(active), arrived=sum(b["arrived"] for b in active),
                           alerts=sum(bool(b["risks"]) for b in batches)))
    return sorted(result, key=lambda g: (-g["alerts"], g["supplier"] or ""))
