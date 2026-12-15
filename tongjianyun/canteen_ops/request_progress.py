"""Business progress derived from the documents for a meal purchase request."""

from collections import defaultdict

import frappe
from frappe.utils import flt, getdate

from tongjianyun.business_admin import ROLE as BUSINESS_ADMIN
from tongjianyun.business_admin import allowed_companies
from tongjianyun.canteen_ops import purchasing
from tongjianyun.canteen_ops.procurement_state import EPSILON, outstanding as _outstanding
from tongjianyun.canteen_ops.common import DISPATCH, WEEK
from tongjianyun import meal_purchasing

MR, RFQ, QUOTE, PO = purchasing.REQUEST, purchasing.RFQ, purchasing.QUOTE, purchasing.ORDER
ROLES = {"Purchase Manager", "System Manager", "采购经办员"}


def _parents(doctype, names, fields):
    if not names:
        return {}
    return {row.name: row for row in frappe.get_all(doctype, filters={"name": ["in", tuple(names)]}, fields=fields)}


def _visible(doctype, names):
    if not names or not frappe.has_permission(doctype, "read"):
        return set()
    return set(frappe.get_list(doctype, filters={"name": ["in", tuple(names)]}, pluck="name", limit_page_length=0))


def _children(doctype, field, names, fields, **filters):
    if not names:
        return []
    return frappe.get_all(doctype, filters={field: ["in", tuple(names)], **filters}, fields=fields)


def _by(rows, key):
    grouped = defaultdict(list)
    for row in rows:
        grouped[row.get(key)].append(row)
    return grouped


def _outstanding_rows(lines):
    return {row.name: row for row in lines if _outstanding(row) > EPSILON}


def _quote_candidate(quote, lines, remaining, reserved, today):
    if (quote.docstatus != 1 or not quote.valid_till or getdate(quote.valid_till) < today
            or getdate(quote.transaction_date) > today or quote.status in {"Expired", "Stopped", "Ordered"}):
        return None
    available = defaultdict(list)
    for row in lines:
        if row.material_request_item in remaining and row.material_request_item not in reserved:
            available[row.material_request_item].append(row)
    matched = []
    for key, candidates in available.items():
        if len(candidates) != 1:
            continue
        row, source = candidates[0], remaining[key]
        if (row.item_code == source.item_code and row.uom == source.uom and flt(row.rate) > 0
                and (row.get("net_rate") is None or flt(row.net_rate) > 0)
                and flt(row.conversion_factor) == flt(source.conversion_factor)
                and flt(row.qty) * flt(row.conversion_factor) + EPSILON >= _outstanding(source)):
            matched.append(source)
    if not matched:
        return None
    return {"name": quote.name, "supplier": quote.supplier_name or quote.supplier, "rows": len(matched),
            "past_due": sum(bool(row.schedule_date and getdate(row.schedule_date) < today) for row in matched),
            "source_rows": [row.name for row in matched]}


def _select(request, lines, week, dispatches, inquiries, quotes, quote_lines, orders, order_lines, visible, caps, today):
    remaining = _outstanding_rows(lines)
    requested = len(lines)
    partial = bool(remaining and any(_outstanding(row) + EPSILON < flt(row.stock_qty) for row in lines))
    dispatch = next(iter(sorted(dispatches, key=lambda row: row.docstatus, reverse=True)), None)
    dispatch_name = dispatch.name if dispatch and dispatch.name in visible[DISPATCH] else None
    draft_order = next((row for row in orders if row.docstatus == 0), None)
    open_order = next((row for row in orders if row.docstatus == 1 and row.name in visible[PO]), None)
    draft_names = {row.name for row in orders if row.docstatus == 0}
    reserved = {row.material_request_item for row in order_lines if row.parent in draft_names}
    confirmed = [row for row in quotes if row.docstatus == 1]
    back = [row for row in quotes if row.name in caps.get("returned", ())]
    waiting = [row for row in quotes if row.docstatus == 0 and row not in back]
    active_inquiry = next((row for row in inquiries if row.docstatus == 1), None)
    inquiry = next((row for row in inquiries if row.name in visible[RFQ]), None)
    quote = next((row for row in [*confirmed, *waiting] if row.name in visible[QUOTE]), None)
    eligible = [item for row in confirmed
                if (item := _quote_candidate(row, quote_lines[row.name], remaining, reserved, today))]
    choices = [item for item in eligible if item["name"] in visible[QUOTE]]
    can_make = caps["order"] and week in visible[WEEK] and bool(choices)
    ready = bool(eligible)

    closed = request.docstatus == 2 or request.status in {"Stopped", "Cancelled"}
    can_submit = request.name in caps["submit"]
    can_dispatch = caps["dispatch"] and week in visible[WEEK]
    can_quote = caps["inquiry"] and bool(dispatch_name)
    can_review = any(row.name in caps["review"] for row in waiting)
    if closed:
        stage = "已停止" if request.status == "Stopped" else "已取消"
        step, group, next_step, role, action = 0, "closed", "查看记录", "", None
    elif request.docstatus == 0 and (request.get("custom_tjy_request_review") or request.get("custom_meal_superseded_by")):
        stage = request.get("custom_tjy_request_review") or "已替代"
        step, group, next_step, role, action = 0, "closed", "查看申请记录", "", None
    elif request.docstatus == 0:
        stage = "待审核并下发"
        step, group, next_step, role, action = 0, "active", "审核通过并下发", "园务负责人或采购主管", "request" if can_submit else None
    elif requested and not remaining:
        stage = "已下单"
        step, group, next_step, role, action = 5, "done", "查看订单与配送", "采购经办员", "order" if open_order else None
    elif draft_order:
        order_name = draft_order.name
        priced = all(row.supplier_quotation for row in order_lines if row.parent == order_name)
        if frappe.parse_json(draft_order.custom_meal_quote_snapshot or "{}").get("confirmed"):
            status, next_step, role = "待提交", "提交采购订单", "园务负责人或采购主管"
            action = "draft_order" if order_name in caps["orders_submit"] else None
        elif priced:
            status, next_step, role = "待复核", "复核订单草稿", "另一位有复核权限的负责人"
            action = "draft_order" if order_name in caps["orders_review"] else None
        else:
            status, next_step, role = "待应用报价", "应用供应商报价", "采购经办员"
            action = "draft_order" if order_name in caps["orders_edit"] else None
        stage = ("部分已下单 · " if partial else "订单草稿 · ") + status
        step, group = 4, "active"
    elif ready:
        stage = "部分已下单 · 可继续下单" if partial else "报价已确认 · 待下单"
        step, group, next_step, role, action = 4, "active", "生成采购订单草稿", "采购经办员", "make_order" if can_make else None
    elif waiting:
        stage = "部分已下单 · 待审核余量报价" if partial else "报价已报送 · 待审核"
        step, group, next_step, role, action = 3, "active", "审核供应商报价", "园务负责人或采购主管", "review_quote" if can_review else None
    elif back:
        stage, step, group = "等待供应商重新报价", 3, "active"
        next_step, role, action = "核对退回意见，等待供应商重报", "采购经办员", "review_inquiry" if inquiry else None
    elif partial or confirmed:
        stage = "部分已下单" if partial else "报价已确认 · 待核对"
        step, group, next_step, role, action = 3, "active", "核对剩余明细与报价", "采购经办员", "review_inquiry" if inquiry else None
    elif active_inquiry:
        stage = "等待供应商报价"
        step, group, next_step, role, action = 2, "active", "跟进供应商报价", "采购经办员", "inquiry" if inquiry else None
    elif inquiries:
        stage = "询价草稿 · 待提交"
        step, group, next_step, role, action = 2, "active", "提交食材询价", "采购经办员", "inquiry" if inquiry and inquiry.name in caps["rfqs_submit"] else None
    elif dispatch and dispatch.docstatus == 1:
        stage = "已下发 · 待询价"
        step, group, next_step, role, action = 2, "active", "生成食材询价单", "采购经办员", "make_inquiry" if can_quote else None
    elif dispatch:
        stage = "下发草稿 · 待确认"
        step, group, next_step, role, action = 1, "active", "确认采购下发", "园务负责人或采购主管", "dispatch" if dispatch.name in caps["dispatches_submit"] else None
    else:
        stage = "申请已提交 · 待下发"
        step, group, next_step, role, action = 1, "active", "下发食堂采购", "园务负责人或采购主管", "prepare_dispatch" if can_dispatch else None

    chosen_review = next((row.name for row in waiting if row.name in caps["review"]), None)
    return {
        "name": request.name, "title": request.title, "company": request.company,
        "transaction_date": request.transaction_date, "schedule_date": request.schedule_date,
        "docstatus": request.docstatus, "stage": stage, "step": step, "group": group, "action": action,
        "next_step": next_step, "role": role, "total_rows": requested, "pending_rows": len(remaining),
        "confirmed_quotes": len(confirmed), "received_quotes": len(waiting),
        "draft_orders": sum(row.docstatus == 0 for row in orders),
        "links": {"dispatch": dispatch_name, "inquiry": inquiry.name if inquiry else None,
                  "quote": chosen_review if action == "review_quote" else quote.name if quote else None,
                  "order": draft_order.name if draft_order and draft_order.name in visible[PO] else
                           open_order.name if open_order else None},
        "quotes": [{key: val for key, val in row.items() if key != "source_rows"} for row in choices] if can_make else [],
    }


def _progress(requests):
    if not requests:
        return []
    names = {row.name for row in requests}
    lines = _children("Material Request Item", "parent", names,
        ["name", "parent", "production_plan", "item_code", "uom", "conversion_factor",
         "stock_qty", "ordered_qty", "received_qty", "schedule_date"], parenttype=MR)
    plans = _parents("Production Plan", {row.production_plan for row in lines if row.production_plan},
                     ["name", "custom_meal_week"])
    dispatches = _children(DISPATCH, "material_request", names,
        ["name", "company", "material_request", "meal_week", "docstatus"], docstatus=["<", 2])
    rfq_items = _children("Request for Quotation Item", "material_request", names,
                           ["parent", "material_request"], parenttype=RFQ)
    inquiry_docs = _parents(RFQ, {row.parent for row in rfq_items}, ["name", "docstatus", "company"])
    quote_items = _children("Supplier Quotation Item", "material_request", names,
        ["parent", "material_request", "material_request_item", "request_for_quotation", "item_code", "uom",
         "rate", "net_rate", "qty", "conversion_factor"], parenttype=QUOTE)
    quote_docs = _parents(QUOTE, {row.parent for row in quote_items},
        ["name", "docstatus", "company", "supplier_name", "supplier", "status", "valid_till", "transaction_date"])
    order_items = _children("Purchase Order Item", "material_request", names,
                            ["parent", "material_request", "material_request_item", "supplier_quotation"], parenttype=PO)
    order_docs = _parents(PO, {row.parent for row in order_items}, ["name", "docstatus", "company", "owner", "custom_meal_quote_snapshot"])
    week_names = {row.custom_meal_week for row in plans.values() if row.custom_meal_week}
    week_names.update(row.meal_week for row in dispatches if row.meal_week)
    visible = {WEEK: _visible(WEEK, week_names), DISPATCH: _visible(DISPATCH, {row.name for row in dispatches}),
               RFQ: _visible(RFQ, inquiry_docs), QUOTE: _visible(QUOTE, quote_docs), PO: _visible(PO, order_docs)}

    def capable(doctype, candidates, action):
        return {name for name in candidates if frappe.has_permission(doctype, action, doc=name)}

    roles = set(frappe.get_roles())
    operator = bool(ROLES & roles)
    reviewer = bool({"Purchase Manager", "System Manager"} & roles)
    companies = allowed_companies() if {BUSINESS_ADMIN, "童健云管理员"} & roles else set()
    draft_orders = [row for row in order_docs.values() if row.docstatus == 0 and row.name in visible[PO]]
    from tongjianyun.canteen_ops.quotation_review import returned
    caps = {"returned": returned([name for name in visible[QUOTE] if not quote_docs[name].docstatus]),
            "order": frappe.has_permission(PO, "create"),
            "dispatch": frappe.has_permission(DISPATCH, "create") and frappe.has_permission(WEEK, "read"),
            "inquiry": frappe.has_permission(RFQ, "create"),
            "submit": capable(MR, (row.name for row in requests if row.docstatus == 0 and row.owner != frappe.session.user
                                  and meal_purchasing._can_review(row.company)), "submit"),
            "review": capable(QUOTE, (row.name for row in quote_docs.values() if row.docstatus == 0 and row.name in visible[QUOTE]), "submit"),
            "orders_edit": capable(PO, (row.name for row in draft_orders if operator or row.company in companies), "write"),
            "orders_review": capable(PO, (row.name for row in draft_orders
                                          if (reviewer or row.company in companies) and row.owner != frappe.session.user), "write"),
            "orders_submit": capable(PO, (row.name for row in draft_orders if reviewer or row.company in companies), "submit"),
            "rfqs_submit": capable(RFQ, (row.name for row in inquiry_docs.values() if row.docstatus == 0 and row.name in visible[RFQ]), "submit"),
            "dispatches_submit": capable(DISPATCH, (row.name for row in dispatches if row.docstatus == 0 and row.name in visible[DISPATCH]), "submit")}
    by_line, by_dispatch = _by(lines, "parent"), _by(dispatches, "material_request")
    by_inquiry, by_quote, by_order = (_by(rows, "material_request") for rows in (rfq_items, quote_items, order_items))
    result = []
    today = getdate()
    for request in requests:
        detail = by_line[request.name]
        handoff = [row for row in by_dispatch[request.name] if row.company == request.company]
        weeks = {plans[row.production_plan].custom_meal_week for row in detail
                 if row.production_plan in plans and plans[row.production_plan].custom_meal_week}
        week = next(iter(weeks)) if len(weeks) == 1 else handoff[0].meal_week if handoff and not weeks else None
        if not week:
            continue

        def related(children, parents):
            return [parents[name] for name in sorted({row.parent for row in children}, reverse=True)
                    if name in parents and parents[name].docstatus < 2 and parents[name].company == request.company]

        inquiries = related(by_inquiry[request.name], inquiry_docs)
        valid_links = {row.name for row in inquiries}
        offer_lines = [row for row in by_quote[request.name] if not row.request_for_quotation or row.request_for_quotation in valid_links]
        quotes = related(offer_lines, quote_docs)
        orders = related(by_order[request.name], order_docs)
        can_operate = operator or request.company in companies
        request_caps = dict(caps, order=can_operate and caps["order"], inquiry=can_operate and caps["inquiry"])
        result.append(_select(request, detail, week, handoff, inquiries, quotes,
                              _by(offer_lines, "parent"), orders, by_order[request.name], visible, request_caps, today))
    return result


REQUEST_FIELDS = ["name", "title", "company", "docstatus", "status", "transaction_date", "schedule_date",
                  "owner", "custom_tjy_request_review", "custom_meal_superseded_by"]


@frappe.whitelist(methods=["GET"])
def detail(name):
    requests = frappe.get_list(MR, filters={"name": name, "material_request_type": "Purchase"},
                               fields=REQUEST_FIELDS, limit_page_length=1)
    result = _progress(requests)
    return result[0] if result else None


@frappe.whitelist(methods=["POST"])
def list_status(names):
    names = frappe.parse_json(names)
    if not isinstance(names, list) or len(names) > 80 or any(not isinstance(name, str) or len(name) > 140 for name in names):
        frappe.throw("请刷新采购申请列表后重试。")
    if not names:
        return {}
    requests = frappe.get_list(MR, filters={"name": ["in", names], "material_request_type": "Purchase"},
                               fields=REQUEST_FIELDS, limit_page_length=0)
    fields = ("stage", "group", "action", "role", "next_step", "total_rows", "pending_rows")
    return {row["name"]: {field: row[field] for field in fields} for row in _progress(requests)}


@frappe.whitelist(methods=["POST"])
def make_order(name, quotation, arrival_date=None):
    request = frappe.get_doc(MR, name)
    request.check_permission("read")
    meal_purchasing._operator(request.company)
    if request.docstatus != 1 or request.status == "Stopped" or request.material_request_type != "Purchase":
        frappe.throw("采购申请已结束，请刷新后核对。")
    week, _ = meal_purchasing._request_scope(request)
    if not week:
        frappe.throw("这张申请没有可下单的膳食周计划。")
    quote = frappe.get_doc(QUOTE, quotation)
    quote.check_permission("read")
    if quote.company != request.company:
        frappe.throw("报价须属于本园所。")
    lines = [row for row in quote.items if row.material_request == name]
    candidate = _quote_candidate(quote, lines, _outstanding_rows(request.items), set(), getdate())
    if not candidate:
        frappe.throw("这份报价没有可下单明细，请核对有效期、价格和未下单数量。")
    if candidate["past_due"] and (not arrival_date or getdate(arrival_date) < getdate()):
        frappe.throw("部分需用日期已过，请填写与供应商确认的预计到货日。")
    draft = meal_purchasing.create_purchase_order_draft(
        week.name, quote.supplier, candidate["source_rows"], material_request=name,
        past_due_arrival=arrival_date if candidate["past_due"] else None,
    )
    if draft["created"]:
        meal_purchasing.apply_supplier_quotation(draft["purchase_order"], quote.name)
    return draft
