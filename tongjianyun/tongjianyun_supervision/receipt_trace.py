"""Trace an authorized Purchase Receipt to inspected lots, returns and private originals.

Names of child rows, not ingredient names, identify links between documents. No raw attachment
URL is returned to the browser.
"""

import base64
from collections import defaultdict

import frappe
from frappe.utils import getdate

from tongjianyun.canteen_ops import common as c
from tongjianyun.tongjianyun_supervision import (
    directory,
    meal_prices as prices,
    order_trace,
    regional_board as board,
    workforce,
)

PR = "Purchase Receipt"
TICKET = c.DELIVERY + " Evidence"
EPS = c.decimal("0.000001")


def returns(docs, lines):
    result = defaultdict(list)
    if not docs:
        return result
    refs = {
        r.name: r
        for r in board._rows(
            PR,
            dict(return_against=board._inside(docs), is_return=1, docstatus=1),
            "name posting_date company supplier return_against",
        )
        if r.return_against in docs
        and (r.company, r.supplier) == (docs[r.return_against].company, docs[r.return_against].supplier)
    }
    for r in order_trace.children(
        PR, refs, "purchase_receipt_item purchase_order purchase_order_item qty uom stock_qty stock_uom"
    ):
        doc = refs.get(r.parent)
        line = lines.get(r.purchase_receipt_item)
        if not doc or not line or (line.parent, line.item_code) != (doc.return_against, r.item_code):
            continue
        if (r.purchase_order and r.purchase_order != line.purchase_order) or (
            r.purchase_order_item and r.purchase_order_item != line.purchase_order_item
        ):
            continue
        if r.stock_uom != line.stock_uom or c.decimal(r.stock_qty) >= 0:
            continue
        result[line.name].append(
            dict(
                name=doc.name,
                day=doc.posting_date,
                code=r.item_code,
                title=line.item_name,
                qty=r.qty,
                unit=r.uom,
                stock=r.stock_qty,
                stock_unit=r.stock_uom,
                idx=line.idx,
            )
        )
    return result


def _receiving(docs, lines, orders):
    events = board._rows(
        c.RECEIVING,
        dict(purchase_receipt=board._inside(docs), docstatus=1),
        "name company canteen supplier purchase_receipt inspector reviewer delivery arrived_at received_at photo verified_delivery_note",
    )
    batches = prices._indexed(
        c.DELIVERY,
        {e.delivery for e in events if e.delivery},
        "company canteen supplier purchase_order progress",
        docstatus=1,
    )
    allowed = {(line.parent, line.purchase_order) for line in lines.values()}
    accepted = {}
    for e in events:
        b = batches.get(e.delivery)
        doc = docs.get(e.purchase_receipt)
        if not doc or not b or b.progress == "拒接" or (doc.name, b.purchase_order) not in allowed:
            continue
        order = orders[b.purchase_order]
        if order.site and order_trace._belongs(e, order) and order_trace._belongs(b, order):
            e.order = b.purchase_order
            accepted[e.name] = e
    return accepted


def _inspection(events):
    batches = {e.delivery for e in events.values()}
    manifest = {
        r.name: r
        for r in order_trace.children(
            c.DELIVERY, batches, "order_item uom lot_number receipt_trace_no manufactured_on expires_on"
        )
    }
    # Fully rejected ingredients have no receipt line. Verify them against this delivery's PO instead.
    source = prices._indexed(
        "Purchase Order Item",
        {m.order_item for m in manifest.values() if m.order_item},
        "parent item_code uom",
        parenttype="Purchase Order",
        parentfield="items",
    )
    rows = defaultdict(list)
    fields = "delivery_item idx uom expected_qty accepted_qty rejected_qty reason evidence_status batch_no evidence_verified"
    for r in order_trace.children(c.RECEIVING, events, fields):
        e = events.get(r.parent)
        m = manifest.get(r.delivery_item)
        if not e or not m or (m.parent, m.item_code, m.uom) != (e.delivery, r.item_code, r.uom):
            continue
        ordered = source.get(m.order_item)
        if not ordered or (ordered.parent, ordered.item_code, ordered.uom) != (e.order, r.item_code, r.uom):
            continue
        rows[e.name].append(
            dict(
                idx=r.idx,
                code=r.item_code,
                unit=r.uom,
                expected=r.expected_qty,
                accepted=r.accepted_qty,
                rejected=r.rejected_qty,
                reason=r.reason,
                evidence=r.evidence_status,
                batch=m.lot_number or m.receipt_trace_no,
                lot=m.lot_number,
                trace=m.receipt_trace_no,
                made=m.manufactured_on,
                expires=m.expires_on,
                verified=bool(r.evidence_verified),
                order_item=m.order_item,
            )
        )
    return rows


def _movements(docs, lines, events):
    found = defaultdict(list)
    for m in board._rows(
        c.LOT_MOVEMENT,
        dict(source=board._inside(docs), source_type=PR),
        "name source native_line company canteen supplier receiving item_code to_warehouse quantity lot_number receipt_trace_no manufactured_on expires_on",
    ):
        line = lines.get(m.native_line)
        event = events.get(m.receiving)
        if (
            not line
            or not event
            or (m.company, m.supplier, m.canteen) != (event.company, event.supplier, event.canteen)
        ):
            continue
        if (m.source, m.item_code, m.to_warehouse) != (line.parent, line.item_code, line.warehouse):
            continue
        if (event.purchase_receipt, event.order) != (line.parent, line.purchase_order):
            continue
        found[line.name].append(m)
    return found


def _files(dt, parents):
    if not parents:
        return []
    return board._rows(
        "File",
        dict(attached_to_doctype=dt, attached_to_name=board._inside(parents), is_private=1, is_folder=0),
        "name attached_to_name file_url owner creation",
    )


def _evidence(events, lines):
    """Only explicit evidence and photos, never arbitrary attachments on another document."""
    links = defaultdict(list)
    parents = {e.delivery: e for e in events.values()}
    owner_files = {}
    for dt, owners in ((c.DELIVERY, parents), (c.RECEIVING, events)):
        for f in _files(dt, owners):
            if f.attached_to_name in owners and str(f.file_url or "").startswith("/private/files/"):
                owner_files[dt, f.attached_to_name, f.file_url] = f
    if parents:
        codes = {(i.parent, i.item_code) for i in lines.values()}
        for t in board._rows(
            TICKET,
            dict(parenttype=c.DELIVERY, parentfield="evidence", parent=board._inside(parents)),
            "name parent evidence_type item_code lot_number reference_no valid_until attachment added_by added_at",
        ):
            event = parents.get(t.parent)
            if not event or (t.item_code and (event.purchase_receipt, t.item_code) not in codes):
                continue
            links[event.purchase_receipt].append(
                dict(
                    kind=t.evidence_type,
                    ticket=t.name,
                    added_by=t.added_by,
                    added_at=t.added_at,
                    code=t.item_code,
                    lot=t.lot_number,
                    number=t.reference_no,
                    until=t.valid_until,
                    source=t.parent,
                    binding=(c.DELIVERY, t.parent, t.attachment),
                )
            )
    for event in events.values():
        if event.photo:
            links[event.purchase_receipt].append(
                dict(
                    kind="验收现场照片",
                    ticket=event.name,
                    photo=True,
                    source=event.name,
                    binding=(c.RECEIVING, event.name, event.photo),
                )
            )
    for group in links.values():
        for item in group:
            attachment = owner_files.get(item["binding"])
            item["file"] = attachment.name if attachment else None
            if attachment:
                item["added_by"] = item.get("added_by") or attachment.owner
                item["added_at"] = item.get("added_at") or attachment.creation
    return links


def enrich(docs, lines, orders):
    if not docs:
        return
    back = returns(docs, lines)
    events = _receiving(docs, lines, orders)
    checks = _inspection(events)
    movements = _movements(docs, lines, events)
    files = _evidence(events, lines)
    users = prices._indexed(
        "User", {k for e in events.values() for k in (e.inspector, e.reviewer) if k}, "full_name"
    )

    def person(name):
        return users[name].full_name if name in users else None

    for doc in docs.values():
        doc.receiving = []
        doc.files = files[doc.name]
        doc.returns = []
        doc.issues = set()
        if doc.docstatus == 1 and any(not f["file"] for f in doc.files):
            doc.issues.add("票证原件待核对")
    for e in events.values():
        doc = docs[e.purchase_receipt]
        items = sorted(checks[e.name], key=lambda r: r["idx"])
        doc.receiving.append(
            dict(
                name=e.name,
                delivery=e.delivery,
                order=e.order,
                site=e.canteen,
                verified_note=e.verified_delivery_note,
                inspector=person(e.inspector),
                reviewer=person(e.reviewer),
                arrived=e.arrived_at,
                checked=e.received_at,
                lines=items,
            )
        )
        if not items:
            doc.issues.add("验收明细待核对")
        if any(r["evidence"] != "已核对" for r in items):
            doc.issues.add("票证待核对")
        if any(
            c.decimal(r["rejected"]) or abs(c.decimal(r["expected"]) - c.decimal(r["accepted"])) > EPS
            for r in items
        ):
            doc.issues.add("验收数量差异")
    for line in lines.values():
        doc = docs[line.parent]
        doc.returns.extend(back[line.name])
        line.returned = -sum((c.decimal(r["stock"]) for r in back[line.name]), c.ZERO)
        line.lots = []
        if doc.docstatus != 1:
            continue
        if line.returned > c.decimal(line.stock_qty) + EPS:
            doc.issues.add("退货数量待核对")
        if not doc.receiving:
            doc.issues.add("缺少关联验收")
        if not movements[line.name]:
            doc.issues.add("批次待核对")
        elif abs(sum(c.decimal(m.quantity) for m in movements[line.name]) - c.decimal(line.stock_qty)) > EPS:
            doc.issues.add("批次数量差异")
        for m in movements[line.name]:
            made = getdate(m.manufactured_on) if m.manufactured_on else None
            end = getdate(m.expires_on) if m.expires_on else None
            if not (
                made
                and end
                and doc.posting_date
                and made <= getdate(doc.posting_date) <= end
                and (m.lot_number or m.receipt_trace_no)
            ):
                doc.issues.add("批号或效期待核对")
            line.lots.append(
                dict(
                    batch=m.lot_number,
                    trace=m.receipt_trace_no,
                    manufactured=made,
                    expires=end,
                    days=(end - made).days if made and end and end >= made else None,
                    qty=m.quantity,
                    receipt=m.receiving,
                )
            )


def _content(key, binding):
    dt, name, url = binding
    attachment = frappe.get_doc("File", key)
    c.permission(
        attachment.is_private
        and not attachment.is_folder
        and (attachment.attached_to_doctype, attachment.attached_to_name, attachment.file_url)
        == (dt, name, url)
        and url.startswith("/private/files/")
    )
    c.require((attachment.file_size or 0) <= workforce.MAX_BYTES, "原件超过 12 MB。")
    raw = attachment.get_content()
    mime = workforce._mime(raw)
    return raw, mime


def original(key, binding, receipt, company):
    raw, mime = _content(key, binding)
    directory._event("入库票证·下载", receipt, key, company)
    return dict(mime=mime, content=base64.b64encode(raw).decode("ascii"))


def preview(key, binding, receipt, company, page):
    from tongjianyun.tongjianyun_supervision.ticket_preview import render

    raw, mime = _content(key, binding)
    result = render(raw, mime, page)
    directory._event("入库票证·预览", receipt, key, company)
    return result
