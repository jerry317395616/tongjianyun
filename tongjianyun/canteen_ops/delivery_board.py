"""Permission-scoped batch management and delivery/receiving projections."""
from collections import Counter, defaultdict
from hashlib import sha256
from html import escape, unescape
import json

import frappe
from frappe.utils import cint, flt, getdate, strip_html

from tongjianyun.canteen_ops import purchasing
from tongjianyun.canteen_ops.common import (
    CANTEEN, DELIVERY, RECEIVING, linked, lock_company, permission, records, require, restricted_supplier,
)
from tongjianyun.canteen_ops.desk_labels import lookup_labels

FIELDS = ["name", "company", "supplier", "canteen", "purchase_order", "expected_on", "docstatus",
          "progress", "creation", "progress_at", "resolved_issue_key"]
STAGES = {"待接单": "待接单", "已接单": "备货中", "备货": "备货中", "分拣": "备货中",
          "配送": "配送中", "到货": "已送达", "拒接": "已拒接"}


def _children(doctype, parents, fields):
    grouped = defaultdict(list)
    if parents:
        for row in frappe.get_all(doctype + " Item", filters={"parent": ["in", list(parents)],
                                  "parenttype": doctype, "parentfield": "items"},
                                  fields=["parent", *fields], order_by="parent, idx"):
            grouped[row.parent].append(row)
    return grouped


def _receipts(names):
    # Submitted quantities are visible to the delivery's supplier via delivery_acceptance.
    fields = ["name", "delivery", "docstatus"]
    results = frappe.get_all(RECEIVING, filters={"delivery": ["in", names], "docstatus": 1}, fields=fields)
    if frappe.has_permission(RECEIVING, "read"):
        results += records(RECEIVING, {"delivery": ["in", names], "docstatus": 0}, fields)
    return {row.delivery: row for row in sorted(results, key=lambda row: row.docstatus)}


def _recorded(line):
    if line.get("custom_tjy_pending_quantity") not in (None, ""):
        return False
    return (flt(line.accepted_qty) == flt(line.expected_qty)
            or (line.reason or "").strip() not in ("", "待现场核对"))


def _stocked_lines(batches):
    # Only use the line keys for visible batches. No other PO data is returned.
    parents = {b.purchase_order for b in batches if b.purchase_order}
    return {
        (order, item.name)
        for order, items in _children("Purchase Order", parents, ["name", "qty", "received_qty", "docstatus"]).items()
        for item in items if item.docstatus == 1 and purchasing.line_received(item)
    }


def _project(row, lines, receipt, checks, today, stocked=None):
    cancelled = row.docstatus == 2
    stage = "已取消" if cancelled else STAGES.get(row.progress, row.progress or "待接单")
    checked = [line for line in checks if _recorded(line) or receipt.docstatus == 1]
    rejected = [line for line in checked if flt(line.rejected_qty) > 0]
    short = [line for line in checked if flt(line.accepted_qty) + flt(line.rejected_qty) < flt(line.expected_qty) - 1e-9]
    state = "待验收" if row.docstatus == 1 else "未验收"
    if receipt:
        state = ("验收有异常" if rejected or short else "已验收") if receipt.docstatus else "验收中"
    issues = []
    if not cancelled:
        if row.progress == "拒接":
            issues.append("供应商拒接")
        elif row.expected_on and getdate(row.expected_on) < today and row.progress != "到货" and not receipt:
            issues.append("配送逾期")
        if short:
            issues.append("数量异常")
        if rejected:
            issues.append("食材拒收")
    key = ""
    if issues:
        parts = [issues, str(row.expected_on), receipt.name if receipt else "",
                 [(r.delivery_item, flt(r.accepted_qty), flt(r.rejected_qty), r.reason) for r in short + rejected]]
        key = sha256(json.dumps(parts, ensure_ascii=False).encode()).hexdigest()
    manifest = {line.name: line.order_item for line in lines if line.get("name")} if stocked else {}
    discrepancies = {r.delivery_item for r in short + rejected}
    replenished = bool(
        discrepancies and receipt and receipt.docstatus == 1 and stocked and not cancelled
        and row.progress != "拒接"
        and all((row.purchase_order, manifest.get(item)) in stocked for item in discrepancies)
    )
    return dict(stage=stage, acceptance=state, total=len(lines), done=len(checked), issues=issues,
                replenished=replenished, covered_rejections=len(rejected) if replenished else 0,
                pending=bool(key and key != row.resolved_issue_key and not replenished), issue_key=key)


def _summaries(rows, query):
    names = [r.name for r in rows]
    manifests = _children(DELIVERY, names, ["name", "order_item", "item_code"])
    receipts = _receipts(names)
    checks = _children(RECEIVING, [r.name for r in receipts.values()],
                       ["delivery_item", "expected_qty", "accepted_qty", "rejected_qty", "reason", "custom_tjy_pending_quantity"])
    titles = lookup_labels({"Supplier": {r.supplier for r in rows}, CANTEEN: {r.canteen for r in rows}})
    order_items = {i.order_item for lines in manifests.values() for i in lines if i.order_item}
    item_names = {}
    if query and order_items:
        item_names = {i.name: i.item_name for i in frappe.get_all("Purchase Order Item",
                      filters={"parent": ["in", list({r.purchase_order for r in rows})],
                               "name": ["in", list(order_items)]}, fields=["name", "item_name"])}
    today = getdate()
    stocked = _stocked_lines(rows) if checks else set()
    for row in rows:
        lines = manifests[row.name]
        receipt = receipts.get(row.name)
        row.update(_project(row, lines, receipt, checks[receipt.name] if receipt else [], today, stocked))
        row.supplier_title = titles.get("Supplier", {}).get(row.supplier) or row.supplier
        row.canteen_title = titles.get(CANTEEN, {}).get(row.canteen) or row.canteen
        if query:
            values = [row.name, row.purchase_order, row.supplier, row.supplier_title]
            values.extend(i.item_code for i in lines)
            values.extend(item_names.get(i.order_item) for i in lines)
            if not any(query in str(value or "").casefold() for value in values):
                continue
        row.pop("resolved_issue_key", None)
        row.pop("issue_key", None)
        yield row


def _scope(filters):
    filters = frappe.parse_json(filters) if filters else []
    require(isinstance(filters, list) and all(isinstance(f, list) and len(f) == 4 and f[0] == DELIVERY
            and f[1] in set(FIELDS + ["modified", "owner", "package_reference"]) - {"resolved_issue_key"}
            for f in filters), "请使用配送批次的筛选字段。")
    return filters


@frappe.whitelist()
def board(filters=None, search="", day=None, canteen=None, stage=None, acceptance=None, tab=None,
          offset=0, limit=20):
    scope = _scope(filters)
    if day:
        scope.append([DELIVERY, "expected_on", "=", getdate(day)])
    if canteen:
        scope.append([DELIVERY, "canteen", "=", canteen])
    size = cint(limit) if cint(limit) in (10, 20, 50, 100) else 20
    offset = max(0, cint(offset))
    counts, options, alerts, page = Counter(), {}, [], []
    total = start = 0
    query = str(search or "").strip().casefold()
    while True:
        rows = frappe.get_list(DELIVERY, filters=scope, fields=FIELDS, order_by="creation desc, name desc",
                               limit_start=start, limit_page_length=250)
        if not rows:
            break
        for row in _summaries(rows, query):
            options[row.canteen] = row.canteen_title
            if (stage and row.stage != stage) or (acceptance and row.acceptance != acceptance):
                continue
            tags = {"全部", row.stage, row.acceptance}
            if row.stage in ("备货中", "配送中"):
                tags.add("备货 / 配送中")
            if row.pending:
                tags.add("异常待处理")
                if len(alerts) < 3:
                    alerts.append(dict(name=row.name, issues=row.issues))
            counts.update(tags)
            if tab and tab not in tags:
                continue
            if offset <= total < offset + size:
                page.append(row)
            total += 1
        if len(rows) < 250:
            break
        start += len(rows)
    return dict(rows=page, total=total, counts=dict(counts), alerts=alerts, canteens=options,
                create=bool(not restricted_supplier() and frappe.has_permission(DELIVERY, "create")
                            and frappe.has_permission("Purchase Order", "read")),
                export=frappe.has_permission(DELIVERY, "export"))


def _detail_state(doc):
    receipt = _receipts([doc.name]).get(doc.name)
    check_doc = frappe.get_doc(RECEIVING, receipt.name) if receipt else None
    checks = check_doc.items if check_doc else []
    state = _project(doc, doc.items, receipt, checks, getdate(), _stocked_lines([doc]) if checks else None)
    return state, check_doc, {c.delivery_item: c for c in checks}


@frappe.whitelist()
def detail(name):
    doc = linked(DELIVERY, name)
    state, receipt, by_line = _detail_state(doc)
    doc.onload()
    names = (doc.get_onload() or {}).get("delivery_item_names", {})
    labels = lookup_labels({"Supplier": [doc.supplier], CANTEEN: [doc.canteen]})
    can_read_receipt = bool(receipt and receipt.has_permission("read"))
    lines = []
    for line in doc.items:
        check = by_line.get(line.name)
        recorded = bool(check and (_recorded(check) or receipt.docstatus))
        lines.append(dict(id=line.name, title=names.get(line.item_code) or line.item_code, quantity=line.quantity, unit=line.uom,
                          accepted=check.accepted_qty if recorded else None, rejected=check.rejected_qty if recorded else None,
                          reason=check.reason if recorded and can_read_receipt else None,
                          verified=bool(check and can_read_receipt and check.evidence_verified),
                          short=bool(recorded and flt(check.accepted_qty) + flt(check.rejected_qty) < flt(line.quantity) - 1e-9)))
    history = [dict(at=doc.creation, text="创建批次")]
    for v in frappe.get_all("Version", filters={"ref_doctype": DELIVERY, "docname": name},
                            fields=["creation", "data"], order_by="creation"):
        for change in (frappe.parse_json(v.data) or {}).get("changed", []):
            if len(change) >= 3 and change[0] == "progress":
                history.append(dict(at=v.creation, text=str(change[2])))
    for comment in frappe.get_all("Comment", filters={"reference_doctype": DELIVERY, "reference_name": name,
                                  "comment_type": "Info", "content": ["like", "异常已处理%"]},
                                  fields=["creation", "content"], order_by="creation"):
        history.append(dict(at=comment.creation, text=unescape(strip_html(comment.content))))
    if receipt and (can_read_receipt or receipt.docstatus):
        if can_read_receipt:
            history.append(dict(at=receipt.creation, text="开始验收"))
        if receipt.docstatus:
            history.append(dict(at=receipt.received_at or receipt.modified, text="验收已提交"))
    if doc.progress_at and doc.progress != "待接单" and not any(r["text"] == doc.progress for r in history):
        history.append(dict(at=doc.progress_at, text=doc.progress))
    return dict(**state, name=name, progress=doc.progress, docstatus=doc.docstatus, order=doc.purchase_order,
                supplier=labels.get("Supplier", {}).get(doc.supplier) or doc.supplier,
                canteen=labels.get(CANTEEN, {}).get(doc.canteen) or doc.canteen, date=doc.expected_on,
                reference=doc.package_reference, note=doc.progress_note, lines=lines,
                evidence=[dict(title=r.evidence_type, number=r.reference_no, url=r.attachment) for r in doc.evidence],
                history=sorted(history, key=lambda r: str(r["at"])), receipt=receipt.name if can_read_receipt else None,
                receipt_version=str(receipt.modified) if can_read_receipt else None,
                edit_receipt=bool(can_read_receipt and not receipt.docstatus and receipt.has_permission("write")),
                submit_receipt=bool(can_read_receipt and not receipt.docstatus and receipt.has_permission("submit")),
                can_receive=bool(not receipt and doc.docstatus == 1 and doc.progress in ("配送", "到货")
                                 and frappe.has_permission(RECEIVING, "create")),
                can_write=doc.has_permission("write"), can_submit=doc.has_permission("submit"),
                incomplete=any(not ((r.receipt_trace_no or r.lot_number) and r.manufactured_on and r.expires_on)
                               for r in doc.items))


@frappe.whitelist(methods=["POST"])
def resolve_issue(name, issue_key, note):
    scope = linked(DELIVERY, name, "write")
    lock_company(scope.company)
    doc = linked(DELIVERY, name, "write", lock=True)
    state, _, _ = _detail_state(doc)
    require(state["issue_key"] and state["issue_key"] == issue_key, "异常情况已变化，请刷新后重新核对。")
    if not state["pending"]:
        return
    note = str(note or "").strip()
    require(0 < len(note) <= 500, "请填写 1 至 500 字的实际处理结果。")
    doc.db_set("resolved_issue_key", issue_key)
    doc.add_comment("Info", "异常已处理（" + "、".join(state["issues"]) + "）：" + escape(note))


@frappe.whitelist(methods=["POST"])
def advance_selected(names, target, agreed_day=None):
    names = _selection(names)
    require(target in ("已接单", "配送", "到货"), "请选择批量配送操作。")
    for name in sorted(names):
        purchasing.advance_delivery(name, target, agreed_day=agreed_day)
    return len(names)


def _selection(values):
    values = frappe.parse_json(values)
    require(isinstance(values, list) and 0 < len(values) <= 100
            and all(isinstance(v, str) and 0 < len(v) <= 140 for v in values), "每次请选择 1 至 100 项。")
    return list(dict.fromkeys(values))


@frappe.whitelist(methods=["POST"])
def from_orders(orders, agreed_day=None):
    permission(not restricted_supplier() and frappe.has_permission(DELIVERY, "create"))
    return [purchasing.create_delivery(order, agreed_day) for order in sorted(_selection(orders))]


@frappe.whitelist(methods=["POST"])
def inspect_item(name, receipt, modified, line, accepted, rejected, reason=None, verified=0):
    doc = _locked_receipt(name, receipt, modified, "write")
    row = next((r for r in doc.items if r.delivery_item == line), None)
    require(row, "请选择本批次中的食材。")
    row.custom_tjy_pending_quantity = ""
    row.accepted_qty, row.rejected_qty = purchasing.decimal(accepted), purchasing.decimal(rejected)
    row.reason = str(reason or "").strip()
    row.evidence_verified = cint(verified) == 1
    if row.accepted_qty < purchasing.decimal(row.expected_qty):
        require(row.reason and row.reason != "待现场核对", "请填写实际短送或拒收原因。")
    doc.save()


def _locked_receipt(name, receipt, modified, action):
    delivery = linked(DELIVERY, name)
    lock_company(delivery.company)
    doc = linked(RECEIVING, receipt, action, lock=True)
    require(doc.delivery == name and doc.docstatus == 0, "请选择本批次尚未提交的验收单。")
    require(str(doc.modified) == modified, "验收单已更新，请刷新抽屉后重新核对。", frappe.TimestampMismatchError)
    return doc


@frappe.whitelist(methods=["POST"])
def submit_receipt(name, receipt, modified):
    _locked_receipt(name, receipt, modified, "submit").submit()
