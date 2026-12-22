"""Supplier-facing meal inquiries, with draft prices isolated from ERPNext quotations."""

import json
import re
from datetime import date
from decimal import Decimal
from hashlib import sha256
from html import escape
from urllib.parse import urlencode

import frappe
from frappe.utils import cint, flt, getdate, nowdate
from frappe.website.utils import build_response
from erpnext.accounts.party import get_party_account_currency
from erpnext.buying.doctype.request_for_quotation.mapper import create_supplier_quotation, get_quotable_rfq

from tongjianyun.business_roles import SUPPLIER
from tongjianyun.meal_order_quotation import ORDER_FIELD

ROOT = "/meal-supplier"
RFQ = "Request for Quotation"
DRAFT = "Tongjianyun Supplier Quote Draft"
DISPATCH = "Tongjianyun Canteen Purchase Dispatch"
DECIMAL = re.compile(r"[0-9]{1,12}(?:\.[0-9]+)?\Z")


def _suppliers(user=None):
    user = user or frappe.session.user
    if user == "Guest" or not {SUPPLIER, "Supplier"}.intersection(frappe.get_roles(user)):
        return []
    if frappe.get_cached_value("User", user, "user_type") != "Website User":
        return []
    # ERPNext releases differ on whether get_parents_for_user accepts an explicit user.
    # The login redirect must resolve the incoming identity, even before the session switches.
    names = frappe.get_all("Portal User", filters={
        "parenttype": "Supplier", "parentfield": "portal_users", "user": user,
    }, pluck="parent")
    if not names:
        return []
    return frappe.get_all("Supplier", filters={"name": ["in", names], "disabled": 0},
                          fields=["name", "supplier_name"], order_by="supplier_name asc, name asc")


def _supplier_scope(supplier=None):
    records = _suppliers()
    if not records or (supplier and (not isinstance(supplier, str) or supplier not in {row.name for row in records})):
        frappe.throw("请使用本供应商的门户账号办理。", frappe.PermissionError)
    return records, supplier or records[0].name


def _address(supplier=None, *, rfq=None, tab=None):
    params = {key: value for key, value in (("supplier", supplier), ("rfq", rfq), ("tab", tab)) if value}
    return ROOT + ("?" + urlencode(params) if params else "")


def _meal_requests(requests):
    if not requests:
        return set()
    return set(frappe.get_all(DISPATCH, filters={"material_request": ["in", tuple(requests)], "docstatus": 1},
                              pluck="material_request", distinct=True))


def _meal_orders(orders):
    if not orders:
        return set()
    return set(frappe.get_all("Purchase Order", filters={"name": ["in", tuple(orders)],
        "custom_meal_week": ["is", "set"], "docstatus": ["<", 2]}, pluck="name"))


def _is_meal_rfq(rfq):
    if order := rfq.get(ORDER_FIELD):
        if _meal_orders({order}):
            return True
    sources = {row.material_request for row in rfq.items}
    return bool(sources and all(sources) and sources.issubset(_meal_requests(sources)))


def _allowed_companies(supplier):
    from tongjianyun.canteen_ops import common as c
    if c.restricted_supplier():
        return c.allowed_values("Company") if supplier in c.allowed_values("Supplier") else set()
    return None


def _invitations(supplier):
    names = frappe.get_all("Request for Quotation Supplier", filters={"supplier": supplier, "docstatus": 1},
                           pluck="parent", distinct=True)
    if not names:
        return []
    fields = ["name", "company", "transaction_date", "schedule_date", "custom_tjy_quote_deadline",
              "custom_tjy_inquiry_closed", "custom_tjy_awarded_quote"]
    if frappe.get_meta(RFQ).has_field(ORDER_FIELD):
        fields.append(ORDER_FIELD)
    rfqs = frappe.get_all(RFQ, filters={"name": ["in", names], "docstatus": 1}, fields=fields)
    rows = frappe.get_all("Request for Quotation Item", filters={"parent": ["in", names], "parenttype": RFQ},
                          fields=["parent", "material_request", "schedule_date", "item_name", "item_code"],
                          order_by="idx asc")
    by_rfq = {}
    for row in rows:
        by_rfq.setdefault(row.parent, []).append(row)
    meal_requests = _meal_requests({row.material_request for row in rows if row.material_request})
    meal_orders = _meal_orders({row.get(ORDER_FIELD) for row in rfqs if row.get(ORDER_FIELD)})
    result = []
    companies = _allowed_companies(supplier)
    for rfq in rfqs:
        if companies is not None and rfq.company not in companies:
            continue
        items = by_rfq.get(rfq.name, [])
        sources = {row.material_request for row in items}
        if items and (rfq.get(ORDER_FIELD) in meal_orders or sources.issubset(meal_requests)):
            rfq.row_count = len(items)
            rfq.due_date = min((row.schedule_date for row in items if row.schedule_date), default=rfq.schedule_date)
            rfq.preview = list(dict.fromkeys(row.item_name or row.item_code for row in items))[:4]
            result.append(rfq)
    return result


def _quotations(supplier, names, *, lock=False):
    if not names:
        return {}
    quote = frappe.qb.DocType("Supplier Quotation")
    item = frappe.qb.DocType("Supplier Quotation Item")
    rfq = frappe.qb.DocType(RFQ)
    query = (frappe.qb.from_(quote).join(item).on(item.parent == quote.name)
              .join(rfq).on(rfq.name == item.request_for_quotation)
              .select(item.request_for_quotation, quote.name, quote.docstatus, quote.modified)
              .where((item.request_for_quotation.isin(tuple(names))) & (quote.supplier == supplier)
                     & (quote.company == rfq.company) & (quote.docstatus < 2))
              .orderby(quote.modified, order=frappe.qb.desc))
    linked = (query.limit(1).for_update() if lock else query.distinct()).run(as_dict=True)
    result = {}
    for row in linked:
        result.setdefault(row.request_for_quotation, row)
    return result


def _pending_orders(supplier):
    from tongjianyun.canteen_ops import common as c
    fields = ["name", "company", "schedule_date", "per_received"]
    scope = {}
    if c.restricted_supplier():
        companies = c.allowed_values("Company")
        if supplier not in c.allowed_values("Supplier") or not companies:
            return []
        scope = {"company": ["in", list(companies)]}
    return frappe.get_all("Purchase Order",
        filters={**scope, "supplier": supplier, "docstatus": 1, "custom_meal_week": ["is", "set"],
                 "per_received": ["<", 100], "status": ["not in", ["Closed", "Completed", "On Hold"]]},
        fields=fields, order_by="schedule_date asc, name asc")


def _delivery_cards(orders, supplier):
    from tongjianyun.canteen_ops import common as c, supplier_progress

    if not orders or not c.restricted_supplier() or supplier not in c.allowed_values("Supplier"):
        return
    if not frappe.has_permission(c.DELIVERY, "read"):
        return
    by_name = {o.name: o for o in orders}
    batches = frappe.get_list(c.DELIVERY, filters={"supplier": supplier, "docstatus": ["<", 2],
        "purchase_order": ["in", list(by_name)]}, fields=["name", "company", "purchase_order",
        "progress", "expected_on"], order_by="expected_on, creation desc", limit_page_length=0)
    inspections = _inspections([b.name for b in batches])
    for b in batches:
        order = by_name[b.purchase_order]
        if b.company != order.company or not frappe.has_permission(c.DELIVERY, "read", doc=b.name):
            continue
        status = inspections.get(b.name) or b.progress
        step = supplier_progress.handoff(status)
        order.setdefault("batches", []).append(dict(name=b.name, progress=status, date=b.expected_on,
            role=step["role"] if step else "园方", label=step["label"] if step else status))


def _batch(supplier, name, *, write=False):
    from tongjianyun.canteen_ops import common as c, purchasing

    _supplier_scope(supplier)
    c.permission(c.restricted_supplier() and supplier in c.allowed_values("Supplier") and bool(name))
    # Scope the lookup before taking a lock. Recheck the locked records on every edit.
    filters = {"name": name, "supplier": supplier, "docstatus": ["<", 2]}
    c.permission(frappe.get_list(c.DELIVERY, filters=filters, pluck="name", limit_page_length=1))
    doc = c.linked(c.DELIVERY, name, "write" if write else "read")
    if write:
        c.lock_company(doc.company)
        doc = c.linked(c.DELIVERY, name, "write", lock=True)
    c.permission(doc.supplier == supplier and doc.company in c.allowed_values("Company") and doc.docstatus < 2)
    if write:
        order = purchasing.delivery_order(doc)
        c.require(order.status not in purchasing.FINAL_ORDER_STATES, "采购订单已结束或暂停，请刷新。")
    else:
        order = frappe.get_doc(purchasing.ORDER, doc.purchase_order)
        c.permission(order.docstatus in (1, 2) and purchasing.order_site(order, strict=False) == doc.canteen)
    c.permission(order.supplier == supplier and order.company == doc.company)
    return doc, order


def _inspections(names):
    """Return only a handoff state for the supplier's visible batches, never the school's receipt data."""
    from tongjianyun.canteen_ops import common as c

    if not names:
        return {}
    rows = frappe.get_all(c.RECEIVING, filters={"delivery": ["in", names], "docstatus": ["<", 2]},
                          fields=["delivery", "docstatus"])
    return {r.delivery: "已验收" if r.docstatus else "验收中" for r in rows}


@frappe.whitelist(methods=["GET"])
def delivery_detail(supplier: str, name: str):
    from tongjianyun.canteen_ops import supplier_progress, purchasing

    doc, order = _batch(supplier, name)
    titles = {row.name: row.item_name or row.item_code for row in order.items}
    rows = [dict(id=i.name, code=i.item_code, title=titles.get(i.order_item) or i.item_code,
                 qty=i.quantity, unit=frappe._(i.uom), lot=i.lot_number or i.receipt_trace_no,
                 made=i.manufactured_on, expires=i.expires_on) for i in doc.items]
    inspection = _inspections([doc.name]).get(doc.name)
    return dict(name=doc.name, order=order.name, company=doc.company, expected=doc.expected_on,
                overdue=bool(doc.expected_on and str(doc.expected_on) < frappe.utils.today()),
                modified=str(doc.modified), progress=inspection or doc.progress,
                step=dict(instruction="园方" + inspection + "，本批次由园方跟进。") if inspection
                else supplier_progress.handoff(doc.progress),
                reason=doc.progress_note if doc.progress == "拒接" else None, items=rows,
                writable=doc.has_permission("write") and not inspection and order.docstatus == 1
                and order.status not in purchasing.FINAL_ORDER_STATES,
                can_ship=doc.has_permission("submit") if doc.docstatus == 0 else False)


@frappe.whitelist(methods=["POST"])
def update_delivery(supplier: str, name: str, modified: str, target: str, note: str = "", groups=None, agreed_day: str = ""):
    from tongjianyun.canteen_ops import common as c, delivery_lots, purchasing

    doc, _ = _batch(supplier, name, write=True)
    c.require(str(doc.modified) == modified, "批次已更新，请刷新后核对进度。")
    c.require(not _inspections([doc.name]), "园方已开始验收，请刷新后查看进度。")
    if target == "批号":
        c.require(doc.progress in ("已接单", "备货", "分拣"), "请接单后、发货前补录批号。")
        delivery_lots.apply_lots_bulk(name, modified, groups)
    else:
        c.require(target in purchasing.PROGRESS.get(doc.progress, set()), "请按当前进度办理。")
        note = note.strip()
        c.require(len(note) <= 300, "说明请控制在 300 字以内。")
        purchasing.advance_delivery(name, target, note or None, agreed_day)
    return name


def dashboard(supplier, tab):
    from tongjianyun.canteen_ops.inquiry_board import accepting
    invitations = _invitations(supplier)
    names = [row.name for row in invitations]
    quotations = _quotations(supplier, names)
    from tongjianyun.canteen_ops.quotation_review import returned
    back = returned([q.name for q in quotations.values() if not q.docstatus])
    drafts = set(frappe.get_all(DRAFT, filters={"supplier": supplier, "request_for_quotation": ["in", names]},
                                pluck="request_for_quotation")) if names else set()
    pending, sent = [], []
    for row in sorted(invitations, key=lambda row: (str(row.due_date or "9999-12-31"), row.name)):
        open_for_bids = accepting(row)
        row.pop("custom_tjy_awarded_quote", None)
        row.pop("custom_tjy_inquiry_closed", None)
        row.url = _address(supplier, rfq=row.name)
        if existing := quotations.get(row.name):
            if existing.name in back and open_for_bids:
                row.state = "退回待修改"
                pending.append(row)
                continue
            row.state = "园方已确认" if existing.docstatus == 1 else "已退回" if existing.name in back else "已报送"
            row.quote = existing.name
            row.updated = existing.modified
            sent.append(row)
        elif open_for_bids:
            row.state = "报价草稿" if row.name in drafts else "待报价"
            pending.append(row)
    pending.sort(key=lambda row: (str(row.get("custom_tjy_quote_deadline") or "9999-12-31"),
                                  str(row.due_date or "9999-12-31"), row.name))
    sent.sort(key=lambda row: row.updated, reverse=True)
    orders = _pending_orders(supplier)
    _delivery_cards(orders, supplier)
    return {"pending": pending, "sent": sent, "deliveries": orders,
            "tab": tab if tab in {"sent", "delivery"} else "work"}


def _draft_key(rfq, supplier):
    return sha256(json.dumps([rfq, supplier], ensure_ascii=False).encode()).hexdigest()


def _read_draft(rfq, supplier, *, lock=False):
    name = frappe.db.get_value(DRAFT, _draft_key(rfq, supplier), 'name', for_update=lock)
    return frappe.get_doc(DRAFT, name, for_update=lock) if name else None


def _currency_and_precision(rfq, supplier):
    currency = (frappe.get_cached_value("Supplier", supplier, "default_currency")
                or get_party_account_currency("Supplier", supplier, rfq.company))
    quote = frappe.new_doc("Supplier Quotation")
    quote.currency = currency
    return currency, quote.precision("rate", "items")


def _rfq(name, supplier, *, lock=False):
    from tongjianyun.tongjianyun_supplier.access import enforce
    enforce(supplier, "quote")
    rfq = frappe.get_doc(RFQ, name, for_update=True) if lock else get_quotable_rfq(name, supplier)
    companies = _allowed_companies(supplier)
    if companies is not None and rfq.company not in companies:
        frappe.throw("请核对合作学校授权。", frappe.PermissionError)
    if rfq.docstatus != 1 or supplier not in {row.supplier for row in rfq.suppliers}:
        frappe.throw("该询价未向本供应商开放。", frappe.PermissionError)
    if not _is_meal_rfq(rfq):
        frappe.throw("该询价不在食堂供应商门户办理。", frappe.PermissionError)
    return rfq


def _minimum_validity(transaction_date=None):
    site_date = getdate(nowdate())
    return max(site_date, getdate(transaction_date)) if transaction_date else site_date


def _checked_validity(value, *, required=False, transaction_date=None):
    if not value:
        if required:
            frappe.throw("请填写报价有效期。")
        return None
    try:
        if not isinstance(value, str) or not re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", value):
            raise ValueError
        validity = date.fromisoformat(value)
    except ValueError:
        frappe.throw("报价有效期格式不正确，请重新选择日期。")
    if validity < _minimum_validity(transaction_date):
        frappe.throw("报价有效期不能早于今天或该报价单的报价日期。")
    return validity


def _can_supply_validity(quote, rfq_name):
    return (
        quote.docstatus == 0
        and quote.owner == frappe.session.user
        and not quote.valid_till
        and {row.request_for_quotation for row in quote.items} == {rfq_name}
    )


def quote_details(name, supplier):
    from tongjianyun.canteen_ops.inquiry_board import accepting
    rfq = _rfq(name, supplier)
    currency, precision = _currency_and_precision(rfq, supplier)
    existing = _quotations(supplier, [name]).get(name)
    draft = _read_draft(name, supplier) if not existing else None
    rates = json.loads(draft.rates_json or "{}") if draft else {}
    notes = draft.notes if draft else ""
    validity = draft.valid_till if draft else None
    min_validity = _minimum_validity()
    can_supply_validity = False
    correction = None
    if existing:
        doc = frappe.get_doc("Supplier Quotation", existing.name)
        validity = doc.valid_till
        min_validity = _minimum_validity(doc.transaction_date)
        from tongjianyun.canteen_ops.quotation_review import revision
        correction = revision(doc)
        can_supply_validity = not correction and _can_supply_validity(doc, name)
        rates = {row.request_for_quotation_item: format(flt(row.rate), f".{precision}f") for row in doc.items
                 if row.request_for_quotation == name}
        if correction:
            draft = _read_draft(name, supplier)
            if draft:
                rates = json.loads(draft.rates_json or "{}")
                validity = draft.valid_till
                notes = draft.notes
            else:
                notes = frappe.utils.strip_html(doc.terms or "")
            existing = None
    rows = [{"id": row.name, "number": f"R{row.idx:03}", "code": row.item_code,
             "label": row.item_name or row.item_code, "qty": flt(row.qty),
             "raw_unit": row.uom, "factor": flt(row.conversion_factor),
             "unit": frappe._(row.uom), "schedule": str(row.schedule_date or rfq.schedule_date or ""),
             "rate": rates.get(row.name, "")} for row in rfq.items]
    return {"name": rfq.name, "company": rfq.company, "date": str(rfq.transaction_date),
            "currency": currency, "precision": precision, "rows": rows, "notes": notes or "",
            "revision": cint(draft.revision) if draft else 0, "quote": existing,
            "valid_till": str(validity or ""), "min_valid_till": str(min_validity),
            "can_supply_validity": can_supply_validity and not rfq.get("custom_tjy_inquiry_closed"),
            "ended": not accepting(rfq), "deadline": rfq.get("custom_tjy_quote_deadline"),
            "correction": correction,
            "state": "退回待修改" if correction else "园方已确认" if existing and existing.docstatus else "已报送" if existing
                     else "询价已结束" if not accepting(rfq) else "报价草稿" if draft else "待报价",
            "overdue": sum(1 for row in rows if row["schedule"] and row["schedule"] < str(rfq.transaction_date))}


@frappe.whitelist(methods=["POST"])
def save_quote(name, supplier, prices, revision=0, notes="", send=0, valid_till=None, correction=None):
    _records, supplier = _supplier_scope(supplier)
    rfq = _rfq(name, supplier, lock=True)
    from tongjianyun.tongjianyun_supervision import admission_rules
    admission_rules.rfq(rfq, [supplier])
    existing = _quotations(supplier, [name], lock=True).get(name)
    from tongjianyun.canteen_ops import quotation_review as review
    original = None
    if existing:
        original = frappe.get_doc("Supplier Quotation", existing.name, for_update=True)
        change = review.revision(original)
        if not change:
            return {"quote": existing.name}
        if change["token"] != correction or original.supplier != supplier:
            frappe.throw("报价已更新，请刷新后核对园方退回意见。")
    elif correction:
        frappe.throw("原报价状态已变化，请刷新后再试。")
    draft = _read_draft(name, supplier, lock=True)
    from tongjianyun.canteen_ops.inquiry_board import accepting
    if not accepting(rfq):
        frappe.throw("询价已结束，无法继续填报。")
    version = cint(draft.revision) if draft else 0
    if version != cint(revision):
        frappe.throw("这份草稿已在另一个页面更新。请刷新页面后再试。")
    if not isinstance(notes, str) or len(notes) > 1500:
        frappe.throw("报价备注请控制在 1500 字以内。")
    validity = _checked_validity(valid_till, required=bool(cint(send)))
    values = frappe.parse_json(prices)
    items = {row.name: row for row in rfq.items}
    if not isinstance(values, dict) or not values.keys() <= items.keys():
        frappe.throw("报价明细和询价单不一致，请刷新页面。")
    currency, precision = _currency_and_precision(rfq, supplier)
    cleaned = {}
    for key, value in values.items():
        if value is None or value == "":
            continue
        if not isinstance(value, str) or len(value) > 14 + precision or not DECIMAL.fullmatch(value):
            frappe.throw(f"明细 R{items[key].idx:03} 的单价格式不正确。")
        price = Decimal(value)
        if -price.as_tuple().exponent > precision:
            frappe.throw(f"明细 R{items[key].idx:03} 的单价最多保留 {precision} 位小数。")
        cleaned[key] = format(price, "f")
    if cint(send):
        if len(items) != len(cleaned) or not items:
            frappe.throw("请填写所有食材的单价后再报送。")
        if original:
            _checked_validity(valid_till, required=True, transaction_date=original.transaction_date)
            quotation = review.resubmit(original, rfq, cleaned, validity, notes)
            if draft:
                draft.delete(ignore_permissions=True)
            return {"quote": quotation}
        quotation = create_supplier_quotation({
            "name": rfq.name, "supplier": supplier, "currency": currency,
            "terms": escape(notes).replace("\n", "<br>"),
            "items": [{"name": row.name, "idx": row.idx, "qty": row.qty, "rate": cleaned[row.name]}
                      for row in rfq.items],
        })
        document = frappe.get_doc("Supplier Quotation", quotation)
        document.valid_till = validity
        document.save(ignore_permissions=True)
        if draft:
            draft.delete(ignore_permissions=True)
        return {"quote": quotation}
    if not draft:
        draft = frappe.get_doc({"doctype": DRAFT, "draft_key": _draft_key(name, supplier),
                               "request_for_quotation": name, "supplier": supplier})
    draft.update({"rates_json": json.dumps(cleaned), "notes": notes, "revision": version + 1,
                  "valid_till": validity})
    draft.save(ignore_permissions=True)
    return {"revision": draft.revision}


@frappe.whitelist(methods=["POST"])
def supply_validity(name, supplier, valid_till):
    _records, supplier = _supplier_scope(supplier)
    rfq = _rfq(name, supplier, lock=True)
    if rfq.get("custom_tjy_inquiry_closed"):
        frappe.throw("询价已关闭。")
    existing = _quotations(supplier, [name], lock=True).get(name)
    if not existing:
        frappe.throw("请先提交报价。")
    quote = frappe.get_doc("Supplier Quotation", existing.name, for_update=True)
    value = _checked_validity(valid_till, required=True, transaction_date=quote.transaction_date)
    if quote.valid_till and getdate(quote.valid_till) == value and quote.owner == frappe.session.user:
        return {"valid_till": str(value)}
    if not _can_supply_validity(quote, name):
        frappe.throw("这张报价已由园方处理，报价有效期请联系园方确认。", frappe.PermissionError)
    quote.valid_till = value
    quote.save(ignore_permissions=True)
    return {"valid_till": str(quote.valid_till)}


def website_home(user):
    from tongjianyun.business_roles import PARENT
    if user not in ("Administrator", "Guest") and PARENT in frappe.get_roles(user):
        return "/family_center"
    from tongjianyun.canteen_ops import common as c
    vendors = _suppliers(user)
    if vendors and c.restricted_supplier(user) and c.allowed_values("Company", user):
        if any(row.name in c.allowed_values("Supplier", user) for row in vendors):
            return ROOT
    return ROOT if any(_invitations(row.name) for row in vendors) else None


class SupplierPortalRedirect:
    """Open meal RFQs from old invitation links in the meal supplier portal."""

    def __init__(self, path, http_status_code=None):
        self.path = path
        self.location = None

    def can_render(self):
        request = getattr(frappe.local, "request", None)
        if not request or request.method not in {"GET", "HEAD"}:
            return False
        path = request.path.rstrip("/")
        if path != "/rfq" and not path.startswith("/rfq/"):
            return False
        name = path.removeprefix("/rfq/") if path != "/rfq" else None
        if name and "/" in name:
            return False
        for supplier in _suppliers():
            if name:
                if not frappe.db.exists("Request for Quotation Supplier",
                        {"parent": name, "supplier": supplier.name, "docstatus": 1}):
                    continue
                rfq = frappe.get_doc(RFQ, name)
                if rfq.docstatus != 1 or not _is_meal_rfq(rfq):
                    continue
            elif not _invitations(supplier.name):
                continue
            self.location = _address(supplier.name, rfq=name)
            return True
        return False

    def render(self):
        return build_response(self.path, "", 302, {"Location": self.location, "Cache-Control": "private, no-store"})
