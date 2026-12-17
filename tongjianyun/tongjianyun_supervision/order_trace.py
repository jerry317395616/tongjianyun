"""Read-only projections rooted in authorized school meal orders, never arbitrary link names."""

from collections import defaultdict

from frappe.utils import flt
from tongjianyun.canteen_ops import common as c
from tongjianyun.canteen_ops.purchase_order_board import project
from tongjianyun.tongjianyun_supervision import (
    regional_board as board,
    meal_prices as prices,
)


def children(parent, names, fields, doctype=None):
    if not names:
        return []
    return board._rows(
        doctype or parent + " Item",
        dict(parenttype=parent, parentfield="items", parent=board._inside(names)),
        "name parent item_code " + fields,
    )


def _belongs(row, order):
    return order and (row.company, row.canteen, row.supplier) == (
        order.company,
        order.site,
        order.supplier,
    )


def progress(orders, items, detailed=False):
    """Keep school order status rules. Only count evidence linked to the same batch and line."""
    if not orders:
        return [], {}
    by_order, manifests = defaultdict(list), defaultdict(list)
    batches = {}
    for b in board._rows(
        c.DELIVERY,
        dict(purchase_order=board._inside(orders), docstatus=1),
        "name company supplier canteen purchase_order expected_on progress progress_at resolved_issue_key",
    ):
        order = orders.get(b.purchase_order)
        if order and order.site and _belongs(b, order):
            batches[b.name] = b
            by_order[b.purchase_order].append(b)
    links = {i.name: i for rows in items.values() for i in rows}
    valid = {}
    for m in children(c.DELIVERY, batches, "order_item quantity uom"):
        line = links.get(m.order_item)
        b = batches.get(m.parent)
        if b and line and (line.parent, line.item_code, line.uom) == (b.purchase_order, m.item_code, m.uom):
            valid[m.name] = m
            manifests[m.parent].append(m)
    receipts = {}
    if batches:
        for r in board._rows(
            c.RECEIVING,
            dict(delivery=board._inside(batches), docstatus=1),
            "name company supplier canteen delivery arrived_at received_at docstatus",
        ):
            b = batches.get(r.delivery)
            if b and b.progress != "拒接" and _belongs(r, orders[b.purchase_order]):
                receipts[r.delivery] = r
    by_receipt = {r.name: r for r in receipts.values()}
    checks, events, inspections = {}, [], defaultdict(list)
    for row in children(
        c.RECEIVING,
        by_receipt,
        "delivery_item uom expected_qty accepted_qty rejected_qty reason evidence_status",
    ):
        m = valid.get(row.delivery_item)
        r = by_receipt.get(row.parent)
        if not m or not r or (m.parent, m.item_code, m.uom) != (r.delivery, row.item_code, row.uom):
            continue
        checks[m.name] = row
        if detailed:
            inspections[m.order_item].append(
                dict(
                    batch=m.parent,
                    receipt=r.name,
                    expected=m.quantity,
                    accepted=row.accepted_qty,
                    rejected=row.rejected_qty,
                    reason=row.reason,
                    evidence=row.evidence_status,
                )
            )
    for order in orders.values():
        order.results = project(order, items[order.name], by_order[order.name], manifests, receipts, checks)
        order.stage = {"采购中": "待配送", "待入库": "待验收", "待确认": "草稿"}.get(order.stage, order.stage)
        if any(flt(line.returned_qty) > 0 for line in items[order.name]):
            order.issues.append("含退货")
        order.batch_count = len(by_order[order.name])
        if not detailed:
            continue
        for b in by_order[order.name]:
            receipt = receipts.get(b.name)
            events.append(
                dict(
                    batch=b.name,
                    expected=b.expected_on,
                    progress=b.progress,
                    changed=b.progress_at,
                    receipt=receipt.name if receipt else None,
                    checked=receipt.received_at if receipt else None,
                    arrived=receipt.arrived_at if receipt else None,
                    count=len(manifests[b.name]),
                    rejected=sum(
                        flt(checks[m.name].rejected_qty) > 0 for m in manifests[b.name] if m.name in checks
                    ),
                )
            )
    return sorted(events, key=lambda e: str(e["expected"])), inspections


def sources(order, lines):
    """Verify both the child-to-child link and its owning school before showing a reference."""
    company = order.company

    def parents(doctype, names, **filters):
        return prices._indexed(
            doctype,
            {n for n in names if n},
            "company transaction_date docstatus",
            company=company,
            **filters,
        )

    requests = parents("Material Request", (i.material_request for i in lines))
    quotes = parents(
        "Supplier Quotation",
        (i.supplier_quotation for i in lines),
        supplier=order.supplier,
    )

    def linked(doctype, docs, field, extra=""):
        wanted = {i.get(field) for i in lines if i.get(field)}
        return {r.name: r for r in children(doctype, docs, extra) if r.name in wanted}

    mr = linked("Material Request", requests, "material_request_item")
    sq = linked(
        "Supplier Quotation",
        quotes,
        "supplier_quotation_item",
        "request_for_quotation request_for_quotation_item",
    )
    rfqs = parents("Request for Quotation", (r.request_for_quotation for r in sq.values()))
    rfq = {r.name: r for r in children("Request for Quotation", rfqs, "idx")}
    refs = {}

    def add(label, docs, name, item, code):
        doc = docs.get(name)
        if not doc or not item or item.parent != name or item.item_code != code or doc.company != company:
            return False
        refs[label, name] = dict(kind=label, name=name, day=doc.transaction_date, state=doc.docstatus)
        return True

    for line in lines:
        add(
            "采购申请",
            requests,
            line.material_request,
            mr.get(line.material_request_item),
            line.item_code,
        )
        q = sq.get(line.supplier_quotation_item)
        if add("供应商报价", quotes, line.supplier_quotation, q, line.item_code):
            add(
                "食材询价",
                rfqs,
                q.request_for_quotation,
                rfq.get(q.request_for_quotation_item),
                line.item_code,
            )
    result = list(refs.values())
    result.sort(
        key=lambda r: (
            ["采购申请", "食材询价", "供应商报价"].index(r["kind"]),
            r["name"],
        )
    )
    return result


def movements(order, lines):
    """Signed movement history. Include returns referencing receipt items even without a PO link."""
    dt = "Purchase Receipt"
    line_map = {r.name: r for r in lines}
    scope = dict(company=order.company, supplier=order.supplier, docstatus=1)
    fields = "name parent item_code qty uom purchase_order purchase_order_item purchase_receipt_item"
    match = dict(parenttype=dt, parentfield="items")
    raw = board._rows(dt + " Item", dict(match, purchase_order=order.name), fields)
    docs = prices._indexed(dt, {r.parent for r in raw}, "posting_date is_return return_against", **scope)

    def linked(row):
        i = line_map.get(row.purchase_order_item)
        return i and i.item_code == row.item_code and row.parent in docs and row.purchase_order == order.name

    incoming = {r.name: r for r in raw if linked(r) and not docs[r.parent].is_return}
    accepted = {r.name: r for r in raw if linked(r)}
    if incoming:
        extra = board._rows(
            dt + " Item",
            dict(match, purchase_receipt_item=board._inside(incoming)),
            fields,
        )
        docs.update(
            prices._indexed(
                dt,
                {r.parent for r in extra},
                "posting_date is_return return_against",
                is_return=1,
                **scope,
            )
        )
        for row in extra:
            src = incoming.get(row.purchase_receipt_item)
            doc = docs.get(row.parent)
            if (
                src
                and doc
                and doc.is_return
                and doc.return_against == src.parent
                and row.item_code == src.item_code
                and row.purchase_order in ("", None, order.name)
                and row.purchase_order_item in ("", None, src.purchase_order_item)
            ):
                row.purchase_order_item = src.purchase_order_item
                accepted[row.name] = row
    return sorted(
        [
            dict(
                name=r.parent,
                day=docs[r.parent].posting_date,
                kind="退货" if docs[r.parent].is_return else "入库",
                idx=line_map[r.purchase_order_item].idx,
                title=line_map[r.purchase_order_item].item_name or r.item_code,
                code=r.item_code,
                qty=r.qty,
                unit=r.uom,
            )
            for r in accepted.values()
        ],
        key=lambda e: (str(e["day"]), e["name"], e["idx"]),
    )
