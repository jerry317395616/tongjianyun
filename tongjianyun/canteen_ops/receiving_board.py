"""Receiving queue, inspection drafts and read-only receipt history."""

from collections import Counter, defaultdict

import frappe
from tongjianyun.role_controls import needs_independent_receipt
from frappe.model import get_permitted_fields
from frappe.utils import cint, flt, getdate

from tongjianyun.canteen_ops import delivery_board
from tongjianyun.canteen_ops.common import (
    CANTEEN,
    DELIVERY,
    RECEIVING,
    attached_file,
    decimal,
    linked,
    permission,
    records,
    require,
    restricted_supplier,
)
from tongjianyun.canteen_ops.desk_labels import lookup_labels

OBSERVED = "custom_tjy_pending_quantity"
HOLD = "custom_tjy_inspection_hold"
PHOTO = "custom_tjy_inspection_photo"
ITEM = RECEIVING + " Item"
CHECKS = [
    "expected_qty",
    "accepted_qty",
    "rejected_qty",
    "reason",
    "item_code",
    "delivery_note_exception",
    OBSERVED,
    HOLD,
]
RECORD = [
    "name",
    "docstatus",
    "delivery",
    "company",
    "canteen",
    "supplier",
    "arrived_at",
    "received_at",
    "modified",
    "purchase_receipt",
]


def install():
    from frappe.custom.doctype.custom_field.custom_field import create_custom_fields

    fields = [
        dict(fieldname=OBSERVED, label="待质检实收数量", fieldtype="Data"),
        dict(
            fieldname=HOLD,
            label="异常跟进",
            fieldtype="Select",
            options="\n暂存异常\n待补货",
        ),
        dict(fieldname=PHOTO, label="明细现场照片", fieldtype="Attach Image"),
    ]
    missing = [
        dict(f, no_copy=1, module="Tongjianyun", read_only=1)
        for f in fields
        if not frappe.get_meta(ITEM).has_field(f["fieldname"])
    ]
    if missing:
        create_custom_fields({ITEM: missing}, update=False)


def access():
    permission(not restricted_supplier() and frappe.has_permission(RECEIVING, "read"))


def observed(row):
    value = row.get(OBSERVED)
    return value is not None and value != ""


def checked(row, submitted=False):
    return submitted or (not observed(row) and delivery_board._recorded(row))


def exceptional(row, submitted=False):
    if row.get(HOLD) or row.get("delivery_note_exception"):
        return True
    if observed(row) and row.get(OBSERVED) != "待清点":
        return abs(flt(row.get(OBSERVED)) - flt(row.expected_qty)) > 1e-9
    return bool(
        checked(row, submitted)
        and (
            flt(row.rejected_qty) > 0
            or flt(row.accepted_qty) + 1e-9 < flt(row.expected_qty)
        )
    )


def validate_line(doc, row):
    if observed(row):
        require(
            (row.get(OBSERVED) == "待清点" or decimal(row.get(OBSERVED)) >= 0)
            and not (row.accepted_qty or row.rejected_qty),
            "待质检实收数量不能与已确认的合格或拒收数量并存。",
        )
    require(
        not row.get(HOLD) or row.get(HOLD) in ("暂存异常", "待补货"),
        "请选择有效的异常处理方式。",
    )
    if row.get(PHOTO):
        attached_file(doc, row.get(PHOTO), image=True)


def require_decisions(doc):
    for row in doc.items:
        require(not observed(row), f"第 {row.idx} 行已清点，请先确认质量结果。")
        require(
            not row.get(HOLD), f"第 {row.idx} 行仍有暂存异常或待补货事项，请先处理。"
        )


def filters_for_receipt(value):
    filters = frappe.parse_json(value) if value else []
    fields = set(get_permitted_fields(RECEIVING)) | {
        "name",
        "owner",
        "docstatus",
        "modified",
        "creation",
    }
    require(
        isinstance(filters, list)
        and all(
            isinstance(f, list) and len(f) == 4 and f[0] == RECEIVING and f[1] in fields
            for f in filters
        ),
        "请使用验收单的筛选条件。",
    )
    return filters


@frappe.whitelist()
def board(
    filters=None,
    search="",
    canteen=None,
    tab="auto",
    issues_only=0,
    period=None,
    offset=0,
    limit=20,
):
    access()
    scope = filters_for_receipt(filters)
    receipts = records(RECEIVING, scope, RECORD, order_by="arrived_at desc, name desc")
    checks = delivery_board._children(RECEIVING, [r.name for r in receipts], CHECKS)
    batch_fields = [
        "name",
        "company",
        "canteen",
        "supplier",
        "progress",
        "expected_on",
        "progress_at",
        "purchase_order",
    ]
    batches = (
        records(
            DELIVERY,
            {"docstatus": 1, "progress": ["in", ["配送", "到货"]]},
            batch_fields,
        )
        if frappe.has_permission(DELIVERY, "read")
        else []
    )
    batch_map = {b.name: b for b in batches}
    occupied = (
        set(
            frappe.get_all(
                RECEIVING,
                filters={"delivery": ["in", list(batch_map)], "docstatus": ["<", 2]},
                pluck="delivery",
            )
        )
        if batches
        else set()
    )
    lines = delivery_board._children(DELIVERY, list(batch_map), ["item_code"])
    labels = lookup_labels(
        {
            CANTEEN: {r.canteen for r in [*receipts, *batches]},
            "Supplier": {r.supplier for r in [*receipts, *batches]},
        }
    )
    rows = []
    for receipt in receipts:
        items = checks[receipt.name]
        b = batch_map.get(receipt.delivery)
        issues = sum(exceptional(x, receipt.docstatus == 1) for x in items)
        done = sum(checked(x, receipt.docstatus == 1) for x in items)
        rows.append(
            frappe._dict(
                name=receipt.delivery,
                receipt=receipt.name,
                state=receipt.docstatus,
                company=receipt.company,
                canteen=receipt.canteen,
                supplier=receipt.supplier,
                at=receipt.arrived_at,
                received_at=receipt.received_at,
                expected=b.expected_on if b else None,
                progress=b.progress if b else None,
                issues=issues,
                done=done,
                total=len(items),
                kinds=len({x.item_code for x in items}),
                good=sum(
                    flt(x.accepted_qty) > 0 and not flt(x.rejected_qty) for x in items
                ),
                stock=receipt.purchase_receipt,
            )
        )
    for b in batches:
        if b.name in occupied:
            continue
        # With native receipt filters, a delivery without a receipt can only match shared dimensions.
        if any(f[1] not in ("canteen", "supplier", "company") for f in scope):
            continue
        if scope:
            delivery_filters = [[DELIVERY, f[1], f[2], f[3]] for f in scope]
            if not frappe.get_list(
                DELIVERY,
                filters=[*delivery_filters, [DELIVERY, "name", "=", b.name]],
                pluck="name",
                limit_page_length=1,
            ):
                continue
        items = lines[b.name]
        rows.append(
            frappe._dict(
                name=b.name,
                receipt=None,
                state=0,
                company=b.company,
                canteen=b.canteen,
                supplier=b.supplier,
                at=b.progress_at if b.progress == "到货" else None,
                expected=b.expected_on,
                progress=b.progress,
                issues=0,
                done=0,
                total=len(items),
                kinds=len({x.item_code for x in items}),
                good=0,
            )
        )
    counts = Counter()
    sites = {}
    search = (search or "").strip().casefold()
    result = {"current": [], "history": []}
    today = getdate()
    for r in rows:
        r.site = labels.get(CANTEEN, {}).get(r.canteen) or r.canteen
        r.vendor = labels.get("Supplier", {}).get(r.supplier) or r.supplier
        sites[r.canteen] = r.site
        if canteen and canteen != r.canteen:
            continue
        if search and not any(
            search in str(v or "").casefold()
            for v in (r.name, r.receipt, r.company, r.site, r.vendor, r.stock)
        ):
            continue
        group = "current" if r.state == 0 else "history"
        counts[group] += 1
        if r.state == 0 and r.issues:
            counts["issues"] += 1
        if r.state == 1 and r.received_at:
            day = getdate(r.received_at)
            counts["today"] += int(day == today)
            if (day.year, day.month) == (today.year, today.month):
                counts["inspected"] += r.total
                counts["good"] += r.good
        if period in ("today", "month"):
            if r.state != 1 or not r.received_at:
                continue
            if (period == "today" and day != today) or (
                period == "month" and (day.year, day.month) != (today.year, today.month)
            ):
                continue
        if cint(issues_only) and not r.issues:
            continue
        r.stage = (
            "已取消"
            if r.state == 2
            else "已验收"
            if r.state == 1
            else "异常待处理"
            if r.issues
            else "部分验收"
            if r.done
            else "验收中"
            if r.receipt
            else "待验收"
        )
        result[group].append(r)
    if tab not in result:
        tab = "current" if result["current"] or not result["history"] else "history"
    size = cint(limit) if cint(limit) in (10, 20, 50, 100) else 20
    values = sorted(
        result[tab],
        key=lambda r: (str(r.at or r.expected or ""), r.receipt or r.name),
        reverse=True,
    )
    start = max(0, min(cint(offset), max(0, (len(values) - 1) // size) * size))
    return dict(
        rows=values[start : start + size],
        tab=tab,
        offset=start,
        total=len(values),
        counts=dict(counts),
        sites=sites,
        create=frappe.has_permission(RECEIVING, "create"),
        export=frappe.has_permission(RECEIVING, "export"),
    )


@frappe.whitelist()
def detail(name, receipt=None):
    access()
    doc = linked(RECEIVING, receipt) if receipt else None
    if doc:
        require(doc.delivery == name, "验收单与配送批次不匹配。")
    delivery = (
        linked(DELIVERY, name)
        if not doc or frappe.has_permission(DELIVERY, "read", doc=name)
        else None
    )
    if not doc:
        require(
            delivery.docstatus == 1 and delivery.progress in ("配送", "到货"),
            "该配送批次尚不能验收。",
        )
        matches = records(
            RECEIVING, {"delivery": name, "docstatus": ["<", 2]}, ["name"]
        )
        if matches:
            return detail(name, matches[0].name)
    base = doc or delivery
    labels = lookup_labels({CANTEEN: [base.canteen], "Supplier": [base.supplier]})
    manifest = {r.name: r for r in delivery.items} if delivery else {}
    info = {}
    if doc:
        doc.onload()
        info = (doc.get_onload() or {}).get("inspection", {})
    items = doc.items if doc else delivery.items
    codes = {r.item_code for r in items}
    catalog = (
        {
            x.name: x
            for x in records(
                "Item",
                {"name": ["in", list(codes)]},
                ["name", "item_name", "image", "stock_uom"],
            )
        }
        if codes and frappe.has_permission("Item", "read")
        else {}
    )
    barcodes = defaultdict(list)
    factors = defaultdict(dict)
    if catalog:
        for b in frappe.get_all(
            "Item Barcode",
            filters={"parenttype": "Item", "parent": ["in", list(catalog)]},
            fields=["parent", "barcode", "uom"],
        ):
            barcodes[b.parent].append(b)
        for u in frappe.get_all(
            "UOM Conversion Detail",
            filters={"parenttype": "Item", "parent": ["in", list(catalog)]},
            fields=["parent", "uom", "conversion_factor"],
        ):
            factors[u.parent][u.uom] = flt(u.conversion_factor)
    rows = []
    for item in items:
        key = item.delivery_item if doc else item.name
        lot = manifest.get(key)
        catalog_item = catalog.get(item.item_code) or frappe._dict()
        done = bool(doc and checked(item, doc.docstatus == 1))
        staged = bool(doc and observed(item))
        actual = (
            None
            if staged and item.get(OBSERVED) == "待清点"
            else flt(item.get(OBSERVED))
            if staged
            else flt(item.accepted_qty) + flt(item.rejected_qty)
            if done
            else None
        )
        line = (info.get("by_line") or {}).get(key, {})
        aliases = []
        unit_factor = factors[item.item_code].get(item.uom) or (
            1 if item.uom == catalog_item.stock_uom else None
        )
        for barcode in barcodes[item.item_code]:
            u = barcode.uom or catalog_item.stock_uom
            f = factors[item.item_code].get(u) or (
                1 if u == catalog_item.stock_uom else None
            )
            aliases.append(
                dict(
                    value=barcode.barcode,
                    unit=u,
                    increment=f / unit_factor
                    if f and unit_factor
                    else 1
                    if u == item.uom
                    else None,
                )
            )
        rows.append(
            dict(
                id=key,
                code=item.item_code,
                title=catalog_item.item_name
                or info.get("names", {}).get(item.item_code)
                or item.item_code,
                image=catalog_item.image,
                expected=item.expected_qty if doc else item.quantity,
                unit=item.uom,
                lot=item.lot_number,
                trace=item.receipt_trace_no,
                made=lot.manufactured_on if lot else None,
                expires=item.expires_on,
                actual=actual,
                accepted=flt(item.accepted_qty) if doc else 0,
                rejected=flt(item.rejected_qty) if doc else 0,
                result=(
                    "待检查"
                    if not done or staged
                    else "部分拒收"
                    if item.rejected_qty and item.accepted_qty
                    else "拒收"
                    if item.rejected_qty
                    else "未到货"
                    if not actual
                    else "合格"
                ),
                reason=(item.reason if doc and item.reason != "待现场核对" else "") or "",
                verified=bool(doc and item.evidence_verified),
                evidence=item.evidence_status if doc else None,
                issues=line.get("issues", []),
                covered=line.get("notes_covering_all_rules", []),
                note_exception=item.delivery_note_exception if doc else None,
                gross=flt(item.gross_weight) if doc else 0,
                tare=flt(item.tare_weight) if doc else 0,
                weight=bool(doc and item.record_weight),
                hold=item.get(HOLD) if doc else "",
                photo=item.get(PHOTO) if doc else None,
                aliases=aliases,
            )
        )
    policy = info.get("policy") or {}
    return dict(
        name=name,
        receipt=doc.name if doc else None,
        state=doc.docstatus if doc else 0,
        company=base.company,
        site=labels.get(CANTEEN, {}).get(base.canteen) or base.canteen,
        vendor=labels.get("Supplier", {}).get(base.supplier) or base.supplier,
        at=doc.arrived_at
        if doc
        else delivery.progress_at
        if delivery.progress == "到货"
        else None,
        expected=delivery.expected_on if delivery else None,
        lines=rows,
        modified=str(doc.modified) if doc else None,
        policy=policy,
        notes=info.get("delivery_notes", []),
        note=doc.verified_delivery_note if doc else None,
        photo=doc.photo if doc else None,
        position=doc.position if doc else None,
        stock=doc.purchase_receipt
        if doc
        and doc.purchase_receipt
        and frappe.has_permission("Purchase Receipt", "read", doc=doc.purchase_receipt)
        else None,
        writable=bool(doc and not doc.docstatus and doc.has_permission("write")),
        submit=bool(
            doc
            and not doc.docstatus
            and doc.has_permission("submit")
            and not (
                needs_independent_receipt(policy.get("require_dual_review"))
                and doc.inspector == frappe.session.user
            )
        ),
        printable=bool(doc and doc.has_permission("print")),
        inspector=doc.inspector if doc else None,
        reviewer=doc.reviewer if doc else None,
    )


@frappe.whitelist(methods=["POST"])
def save(name, receipt, modified, changes=None, proof=None, submit=0):
    access()
    doc = delivery_board._locked_receipt(
        name, receipt, modified, "submit" if cint(submit) else "write"
    )
    changes = frappe.parse_json(changes) if changes else []
    proof = frappe.parse_json(proof) if proof else {}
    require(
        isinstance(changes, list) and isinstance(proof, dict), "验收数据格式不正确。"
    )
    if changes or proof:
        doc.check_permission("write")
    rows = {x.delivery_item: x for x in doc.items}
    seen = set()
    for edit in changes:
        require(
            isinstance(edit, dict)
            and edit.get("id") in rows
            and edit["id"] not in seen,
            "请核对本批次的验收明细。",
        )
        row = rows[edit["id"]]
        seen.add(edit["id"])
        apply_line(row, edit)
    allowed = {"verified_delivery_note", "photo", "position", "accuracy", "location_at"}
    require(set(proof) <= allowed, "请使用本单的现场凭证字段。")
    doc.update(proof)
    if cint(submit):
        doc.submit()
    elif changes or proof:
        doc.save()
    return dict(
        receipt=doc.name, stock=doc.purchase_receipt, modified=str(doc.modified)
    )


def apply_line(row, edit):
    raw = edit.get("actual")
    actual = decimal(raw) if raw not in (None, "") else None
    result = edit.get("result")
    require(
        result in ("待检查", "合格", "部分拒收", "拒收", "未到货"), "请选择质量结果。"
    )
    require(actual is None or actual >= 0, "实收数量不能为负数。")
    reason = str(edit.get("reason") or "").strip()
    row.set(HOLD, edit.get("hold") or "")
    row.set(PHOTO, edit.get("photo") or None)
    row.record_weight = int(bool(cint(edit.get("weight"))))
    row.gross_weight = decimal(edit.get("gross")) if row.record_weight else 0
    row.tare_weight = decimal(edit.get("tare")) if row.record_weight else 0
    row.evidence_verified = cint(edit.get("verified")) == 1
    if "note_exception" in edit:
        row.delivery_note_exception = str(edit["note_exception"] or "").strip()
    if result == "待检查":
        row.set(OBSERVED, str(actual) if actual is not None else "")
        row.accepted_qty = row.rejected_qty = 0
        row.reason = reason or "待现场核对"
        # A note alone must never turn a still-unchecked line into a submitted shortage.
        if reason and actual is None:
            row.set(OBSERVED, "待清点")
        return
    require(
        actual is not None and actual <= decimal(row.expected_qty),
        "请核对实收数量，超出随货量须先处理配送差异。",
    )
    require(
        (actual == 0) == (result == "未到货"),
        "零实收请选择未到货，有实物请选择相应质量结果。",
    )
    rejected = (
        actual
        if result == "拒收"
        else decimal(edit.get("rejected"))
        if result == "部分拒收"
        else 0
    )
    if result == "部分拒收":
        require(0 < rejected < actual, "部分拒收量须大于零且小于实收数量。")
    row.set(OBSERVED, "")
    row.rejected_qty = rejected
    row.accepted_qty = actual - rejected
    require(
        row.accepted_qty == decimal(row.expected_qty)
        or bool(reason and reason != "待现场核对"),
        "短送或拒收须填写原因。",
    )
    row.reason = reason


@frappe.whitelist(methods=["POST"])
def scale_readings(name, receipt):
    """Return the last net sample for each authorized delivery line, never mutate a draft."""
    from datetime import timedelta
    from json import loads
    from tongjianyun.tongjianyun_cockpit.access import READING

    access()
    doc = linked(RECEIVING, receipt, "write")
    require(doc.delivery == name and not doc.docstatus, "请先打开可编辑的验收草稿。")
    ids = {item.delivery_item for item in doc.items if item.delivery_item}
    weights = {}
    for row in frappe.get_all(
        READING,
        filters=dict(company=doc.company, canteen=doc.canteen, kind="智能电子秤",
                     day=(">=", getdate(doc.creation) - timedelta(days=7))),
        fields=["observed", "payload"], order_by="observed desc, creation desc", limit_page_length=0,
    ):
        data = loads(row.payload)
        if data.get("purpose", "采购") != "采购":
            continue
        key = data.get("reference")
        if key in ids and key not in weights and data.get("kg"):
            weights[key] = dict(kg=data["kg"], at=str(row.observed))
    return weights
