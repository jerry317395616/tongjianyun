"""One weekly canteen workflow. Follow operational links; leave posting to their owning forms."""
from datetime import timedelta

import frappe
from frappe.utils import getdate, flt, escape_html

from tongjianyun.business_admin import can_manage, is_business_admin
from tongjianyun import business_roles as roles
from tongjianyun.canteen_ops import common as c, home_tasks, meal_operations as ops
from tongjianyun.canteen_ops.finance import STATEMENT_ITEM
from tongjianyun.canteen_ops.service_calendar import effective_dates, confirmed_suspension_dates, online_dates
from tongjianyun.canteen_ops.task_menus import WeekMenus
from tongjianyun.canteen_ops.term_projects import _covered_by_stock

SERVICE = "Tongjianyun Weekly Meal Service"
ROLE_DUTIES = {role: roles.DUTIES[role] for role in (*roles.CORE_ROLES, roles.SUPPLIER)}
REQUEST, ORDER = "Material Request", "Purchase Order"
RFQ, QUOTE = "Request for Quotation", "Supplier Quotation"
RECEIPT, INVOICE, STOCK = "Purchase Receipt", "Purchase Invoice", "Stock Entry"
LABELS = {
    SERVICE: "本周供餐", c.TERM: "学期项目", c.TASK: "每周任务", c.WEEK: "周食谱",
    ops.PUBLIC: "食谱公示", REQUEST: "采购申请", ORDER: "采购订单", RFQ: "询价",
    QUOTE: "供应商报价", c.DELIVERY: "配送批次", c.RECEIVING: "扫码验收", RECEIPT: "采购收货",
    c.DAY: "逐餐供餐与日结", STOCK: "库存单", ops.DELIVERY: "成品交接", c.SAMPLE: "食品留样",
    c.COMPANION: "陪餐评价", ops.HANDOVER: "特殊餐交接", ops.FEEDBACK: "班级反馈",
    ops.SAFETY: "安全检查", ops.OPINION: "家长意见", c.FINDING: "监管整改",
    c.STATEMENT: "供应商对账单", INVOICE: "采购发票", c.VOUCHER: "当周凭证申请",
}
EXTRA_FIELDS = {
    SERVICE: ["workflow_state", "stock_route"], c.TERM: ["project_title"], c.TASK: ["task_kind", "assigned_to"],
    c.DAY: ["meal_date"], ORDER: ["supplier", "per_received"], c.DELIVERY: ["supplier", "progress"],
    ops.DELIVERY: ["service_date", "meal_type", "result", "publication"], c.FINDING: ["progress"],
    c.STATEMENT: ["supplier", "from_date", "to_date"], INVOICE: ["status"], STOCK: ["custom_meal_kitchen_day"],
}

# Additional columns are requested only for the interactive tracker. A task deadline
# belongs to its own kind, not to every downstream record sharing the same week.
TRACK_FIELDS = {
    c.TERM: ("responsible_user",), c.TASK: ("due_date", "confirmed_at"),
    c.WEEK: ("kitchen_reconciled", "kitchen_reconciled_at", "review_pending"),
    c.DAY: ("approved_at", "approved_by"), c.DELIVERY: ("expected_on", "progress_at", "progress_note", "purchase_order",
                                                        "creation", "resolved_issue_key"),
    c.RECEIVING: ("delivery", "received_at", "arrived_at", "inspector", "purchase_receipt"),
    REQUEST: ("per_ordered",), ORDER: ("schedule_date", "status", "contact_display", "contact_mobile"),
    RFQ: ("custom_tjy_source_order", "custom_tjy_quote_deadline", "custom_tjy_awarded_quote", "custom_tjy_inquiry_closed"),
    QUOTE: ("supplier", "status"),
    ops.DELIVERY: ("receiver", "arrived_at"), ops.HANDOVER: ("received_by", "confirmed_at"),
    c.SAMPLE: ("operator", "sampled_at", "disposed_at"),
    c.FINDING: ("assigned_to", "due_date"), c.STATEMENT: ("supplier_confirmed_at",),
    SERVICE: ("return_reason", "archive_recheck"), ops.PUBLIC: ("public_revision",),
}
TASK_STEPS = {
    "编排周食谱": "编排周食谱", "食谱审核": "审核食谱与公示", "准备采购": "库存核对与采购申请",
    "逐餐供餐与日结": "厨房执行与日结", "周核销": "本周核验",
    "供餐方菜单公示": "登记并公示供餐方菜单", "到园成品交接": "到园成品交接",
}
PEOPLE = {
    c.TASK: ("assigned_to", "责任人"), c.TERM: ("responsible_user", "项目负责人"),
    c.FINDING: ("assigned_to", "整改责任人"), c.RECEIVING: ("inspector", "验收员"),
    c.DAY: ("approved_by", "日结复核人"), c.SAMPLE: ("operator", "留样人"),
    ops.DELIVERY: ("receiver", "现场确认人"), ops.HANDOVER: ("received_by", "接餐人"),
}
EVENTS = {
    c.TASK: ("confirmed_at", "实际完成"), c.DAY: ("approved_at", "日结复核"),
    c.RECEIVING: ("received_at", "验收登记"), ops.HANDOVER: ("confirmed_at", "特殊餐交接"),
    ops.DELIVERY: ("arrived_at", "实际到园"), c.SAMPLE: ("sampled_at", "留样"),
    c.STATEMENT: ("supplier_confirmed_at", "供应商确认"),
}


def monday_of(value):
    day = getdate(value)
    return day - timedelta(days=day.weekday())


def one_of(values):
    return ("in", list(set(values) - {None, ""}))


def active(**filters):
    return {"docstatus": ("<", 2), **filters}


def keys(doctype, filters, field="name"):
    if any(isinstance(value, tuple) and value[0] == "in" and not value[1] for value in filters.values()):
        return []
    return list(dict.fromkeys(value for value in frappe.get_all(doctype, filters=filters, pluck=field, limit_page_length=0) if value))


def by(dt, field, values, output="name", **scope):
    return keys(dt, active(**{field: one_of(values), **scope}), output)


def children(dt, parenttype, field, values, output):
    return by(dt, field, values, output, parenttype=parenttype)


weekly_permission_query = ops.permission_query(SERVICE)


def site_for_user(name):
    c.permission(isinstance(name, str) and bool(name) and bool(home_tasks.visible(c.CANTEEN, {"name": name, "disabled": 0})))
    site = c.linked(c.CANTEEN, name)
    if is_business_admin():
        c.permission(can_manage(site.company))
    return site


def weekly_links(site, monday):
    scope = {"company": site.company, "canteen": site.name}
    end = monday + timedelta(days=6)
    dated = {"service_date": ("between", [monday, end]), **scope}
    links = {}
    links[SERVICE] = keys(SERVICE, active(week_start=monday, **scope)) if frappe.db.exists("DocType", SERVICE) else []
    links[c.TERM] = keys(c.TERM, active(from_date=("<=", end), to_date=(">=", monday), **scope))
    links[c.TASK] = keys(c.TASK, active(week_start=monday, **scope))
    outside = site.service_mode == "园外供餐"
    chosen, _ = WeekMenus(site.company, [monday]).match(site.name, monday) if not outside else (None, [])
    links[c.WEEK] = [chosen.name] if chosen else []
    links[ops.PUBLIC] = keys(ops.PUBLIC, active(week_start=monday, meal_week=("is", "not set"), **scope)) if outside else by(ops.PUBLIC, "meal_week", links[c.WEEK], **scope)
    links[ops.DELIVERY] = by(ops.DELIVERY, "publication", links[ops.PUBLIC], **scope) if outside else []
    weeks = links[c.WEEK]
    company = {"company": site.company}
    plans = by("Production Plan", "custom_meal_week", weeks, **company)
    requests = set(by(c.WEEK, "name", weeks, "material_request"))
    changes = by("Meal Plan Adjustment", "meal_week", weeks)
    requests.update(by("Meal Plan Adjustment", "name", changes, "material_request"))
    requests.update(by(REQUEST, "custom_meal_adjustment", changes))
    requests.update(children("Material Request Item", REQUEST, "production_plan", plans, "parent"))
    links[REQUEST] = by(REQUEST, "name", requests, **company)
    links[ORDER] = by(ORDER, "custom_meal_week", weeks, **company)
    source_orders = children("Purchase Order Item", ORDER, "material_request", links[REQUEST], "parent")
    links[ORDER] = sorted(set(links[ORDER]) | set(by(ORDER, "name", source_orders, **company)))
    orders = links[ORDER]
    request_rfqs = children("Request for Quotation Item", RFQ, "material_request", links[REQUEST], "parent")
    links[RFQ] = sorted(set(by(RFQ, "custom_tjy_source_order", orders, **company)) | set(by(RFQ, "name", request_rfqs, **company)))
    quotes = set(children("Purchase Order Item", ORDER, "parent", orders, "supplier_quotation"))
    quotes.update(children("Supplier Quotation Item", QUOTE, "request_for_quotation", links[RFQ], "parent"))
    links[QUOTE] = by(QUOTE, "name", quotes, **company)
    links[c.DELIVERY] = by(c.DELIVERY, "purchase_order", orders, **scope)
    links[c.RECEIVING] = by(c.RECEIVING, "delivery", links[c.DELIVERY], **scope)
    receipts = by(c.RECEIVING, "name", links[c.RECEIVING], "purchase_receipt", **scope)
    receipts = by(RECEIPT, "name", receipts, **company)
    links[RECEIPT] = receipts + by(RECEIPT, "return_against", receipts, **company)
    statements = children(STATEMENT_ITEM, c.STATEMENT, "purchase_receipt", receipts, "parent")
    links[c.STATEMENT] = by(c.STATEMENT, "name", statements, **scope)
    invoices = keys(STATEMENT_ITEM, active(parenttype=c.STATEMENT, parent=one_of(links[c.STATEMENT]), purchase_receipt=one_of(receipts)), "purchase_invoice")
    if outside and links[ops.DELIVERY]:
        from tongjianyun.canteen_ops.weekly_settlement import HANDOVER_FIELD, invoice_rows
        if frappe.get_meta("Purchase Invoice Item").has_field(HANDOVER_FIELD):
            invoices += [line.parent for lines in invoice_rows(links[ops.DELIVERY]).values() for line in lines]
    links[INVOICE] = by(INVOICE, "name", invoices, **company)
    links[c.DAY] = by(c.DAY, "meal_week", weeks, **company)
    links[STOCK] = sorted(set(by(STOCK, "custom_meal_kitchen_day", links[c.DAY], **company)) |
                          set(by(STOCK, "custom_meal_week", weeks, **company)))
    for dt in (c.SAMPLE, c.COMPANION):
        links[dt] = sorted(set(by(dt, "meal_day", links[c.DAY], **scope) + by(dt, "external_handover", links[ops.DELIVERY], **scope)))
    links[ops.FEEDBACK] = sorted(set(by(ops.FEEDBACK, "meal_week", weeks, **scope) + by(ops.FEEDBACK, "publication", links[ops.PUBLIC], **scope)))
    for dt in (ops.HANDOVER, ops.SAFETY):
        links[dt] = keys(dt, active(**dated))
    links[ops.OPINION] = by(ops.OPINION, "publication", links[ops.PUBLIC], **scope)
    links[c.VOUCHER] = keys(c.VOUCHER, active(posting_date=("between", [monday, end]), **scope))
    findings = set()
    for dt in (ops.OPINION, ops.SAFETY):
        findings.update(by(dt, "name", links[dt], "finding"))
    for dt in (c.RECEIVING, c.DELIVERY, ops.SAFETY, ops.OPINION, ops.DELIVERY, c.DAY, c.WEEK, c.SAMPLE, c.COMPANION, ops.FEEDBACK, ops.HANDOVER, ORDER, RECEIPT, c.STATEMENT, c.VOUCHER):
        findings.update(by(c.FINDING, "source", links[dt], source_type=dt, **scope))
    links[c.FINDING] = by(c.FINDING, "name", findings, **scope)
    return links


def readable(links, *, tracking=False):
    result = {}
    for dt, names in links.items():
        result[dt] = []
        if not names or not frappe.has_permission(dt, "read"):
            continue
        columns = EXTRA_FIELDS.get(dt, [])
        if tracking and dt in TRACK_FIELDS:
            from frappe.model import get_permitted_fields
            allowed = set(get_permitted_fields(dt, ignore_virtual=True))
            columns = [f for f in (*columns, *TRACK_FIELDS[dt]) if f in allowed]
        fields = ["name", "docstatus", *columns]
        for row in home_tasks.visible(dt, {"name": one_of(names)}, fields):
            if frappe.has_permission(dt, "read", doc=row.name):
                # Keep both the original detail string and the new tracking events
                # inside the same field boundary even if the list adds link fields.
                if tracking and dt in TRACK_FIELDS:
                    row = frappe._dict({field: row.get(field) for field in fields})
                result[dt].append(row)
    return result


def record(dt, row):
    status = "已提交" if row.docstatus else "草稿" if frappe.get_meta(dt).is_submittable else "已登记"
    detail = [str(row[f]) for f in EXTRA_FIELDS.get(dt, []) if row.get(f) and f not in ("per_received", "custom_meal_kitchen_day", "publication")]
    return dict(doctype=dt, name=row.name, label=LABELS[dt], status=status, detail=" · ".join(detail))


def stage(title, role, instruction, rows, *types, status=None):
    refs = [record(dt, r) for dt in types for r in rows.get(dt, [])]
    return dict(title=title, role=role, instruction=instruction, records=refs,
                status=status or (f"{len(refs)} 份可见记录" if refs else "暂无可见记录"))


def weekly_stages(site, monday, rows, *, milestones=None):
    out = []
    def add(title, role, text, *types, status=None):
        out.append(stage(title, role if isinstance(role, str) else " · ".join(role), text, rows, *types, status=status))
    external = site.service_mode == "园外供餐"
    add("学期安排与本周任务", roles.DIRECTOR, "核对供餐日历，打开任务查看负责人、期限和办理依据。", c.TERM, c.TASK)
    menu = frappe.get_doc(c.WEEK, rows[c.WEEK][0].name) if rows[c.WEEK] else None
    if milestones is not None and menu:
        visible_menu = rows[c.WEEK][0]
        milestones["编排周食谱"] = bool(menu.docstatus == 1 or visible_menu.get("review_pending"))
        milestones["审核食谱与公示"] = menu.docstatus == 1
        milestones["本周核验"] = bool(menu.docstatus == 1 and visible_menu.get("kitchen_reconciled")
                                     and visible_menu.get("kitchen_reconciled_at"))
    if not external:
        add("编排周食谱", roles.HEALTH, "确定餐次、菜品和人数，核对采购需求后送审。", c.WEEK,
            status="已完成编排" if menu and menu.docstatus == 1 else "已送审" if menu and menu.review_pending else
                   "退回待修改" if menu and menu.review_return_note else "继续编排" if menu else "待创建食谱")
        add("审核食谱与公示", roles.DIRECTOR, "核对送审菜单，审核通过后办理公示。", c.WEEK, ops.PUBLIC)
    else:
        add("登记并公示供餐方菜单", roles.HEALTH, "核对供餐方菜单，按公示餐次办理交接。", ops.PUBLIC)
    if external:
        pubs = [r for r in rows[ops.PUBLIC] if r.docstatus == 1]
        if milestones is not None:
            milestones["登记并公示供餐方菜单"] = len(pubs) == 1
        status = "待核对供餐菜单"
        if len(pubs) == 1:
            publication = frappe.get_doc(ops.PUBLIC, pubs[0].name)
            from tongjianyun.canteen_ops.meal_portion_check import portion_totals
            visible = [frappe.get_doc(ops.DELIVERY, m.name) for m in rows[ops.DELIVERY]
                       if m.docstatus == 1 and m.result == "接收" and m.publication == pubs[0].name]
            totals = portion_totals(publication.meals, visible)
            if milestones is not None:
                milestones["到园成品交接"] = bool(totals and not any(totals.values()))
            status = f"可见记录中已交接 {sum(not issue for issue in totals.values())} / {len(totals)} 餐" if totals else "公示未列餐次"
            if milestones is not None:
                milestones["外送餐次"] = (sum(not issue for issue in totals.values()), len(totals))
        add("到园成品交接", (roles.SUPPLIER, roles.RECEIVER), "按餐确认实收份数，拒收后跟进补送。", ops.DELIVERY, status=status)
    else:
        covered = menu and menu.docstatus == 1 and _covered_by_stock(menu.procurement_snapshot) and not rows[REQUEST]
        add("库存核对与采购申请", (roles.STOCK, roles.BUYER, roles.DIRECTOR), "库存主管确认备料或转入采购，采购经办员按缺口制单，由园务负责人审核。", REQUEST,
            status="已核对 · 无需采购" if covered else None)
        add("下单与供应商报价", (roles.BUYER, roles.SUPPLIER, roles.DIRECTOR), "采购经办员发起询价，供应商在门户报价，园务负责人核价并审批订单。", ORDER, RFQ, QUOTE)
        orders = [r for r in rows[ORDER] if r.docstatus == 1]
        rejected = keys("Tongjianyun Canteen Receiving Item", {"parenttype": c.RECEIVING, "parent": one_of([r.name for r in rows[c.RECEIVING] if r.docstatus]), "docstatus": 1, "rejected_qty": (">", 0)})
        closed = sum(flt(r.per_received) >= 100 for r in orders)
        shipping = f"已收齐 {closed} / {len(orders)} 单" if orders else None
        if rejected:
            shipping = f"{shipping or '验收记录'} · 有 {len(rejected)} 行拒收记录"
        if milestones is not None:
            milestones["拒收记录"] = len(rejected)
        add("分批配送与验收入库", (roles.BUYER, roles.SUPPLIER, roles.RECEIVER, roles.STOCK), "采购员建立配送批次，供应商接单并备货配送，验收员核对称量与票证，库管员复核入库。", c.DELIVERY, c.RECEIVING, RECEIPT, status=shipping)
        expected = online_dates(menu, effective_dates(menu)) if menu and menu.docstatus == 1 else set()
        closed_days = {getdate(r.meal_date) for r in rows[c.DAY] if r.docstatus == 1 and r.get("meal_date")}
        if milestones is not None:
            milestones["供餐日"] = (len(expected & closed_days), len(expected))
            milestones["库存覆盖"] = bool(covered and not rows[ORDER])
            milestones["厨房执行与日结"] = bool(expected and expected <= closed_days)
            milestones["库存核对与采购申请"] = bool(covered or (menu and menu.docstatus == 1 and
                any(r.name == menu.material_request and r.docstatus == 1 for r in rows[REQUEST])))
        add("厨房执行与日结", (roles.KITCHEN, roles.STOCK), "按日领料、登记各餐实际人数、耗用与余料，再独立复核日结。", c.DAY, STOCK,
            status=f"已日结 {len(expected & closed_days)} / {len(expected)} 个线上应供日" if expected else None)
    add("随餐登记", (roles.HEALTH, roles.TEACHER) if external else (roles.KITCHEN, roles.HEALTH, roles.TEACHER), "厨房留样、保健陪餐和核对特殊餐，班级教师登记本班反馈与接餐结果。", c.SAMPLE, c.COMPANION, ops.HANDOVER, ops.FEEDBACK)
    add("安全检查与整改", (roles.SAFETY, roles.DIRECTOR), "检查和家长意见中的问题跟随原整改记录，办理后可回看结果。", ops.SAFETY, ops.OPINION, c.FINDING)
    state = rows[SERVICE][0].workflow_state if rows[SERVICE] else None
    add("本周核验", (roles.RECEIVER, roles.DIRECTOR) if external else (roles.KITCHEN, roles.STOCK, roles.DIRECTOR), "园外按应供餐次核对接收凭据。" if external else "从周食谱办理厨房周核销，核对日结及库存、采购来源。",
        SERVICE, *( () if external else (c.WEEK,) ), status=state or ("厨房已周核销" if menu and menu.kitchen_reconciled else "核对本周依据"))
    add("对账与财务", (roles.SUPPLIER, roles.FINANCE, roles.DIRECTOR), "对账按收货明细归周，同一张月结单可关联多个供餐周。当周凭证按记账日列示。财务经办员送交归档，园务负责人复核。" if not external else "园外按接收份数、合同单价与财务发票核对，按账期跟踪结清，再由财务经办员送交归档。", c.STATEMENT, INVOICE, c.VOUCHER)
    by_title = {item["title"]: item for item in out}
    def offer(title, action):
        by_title[title].setdefault("actions", []).append(action)
    scope = {"company": site.company, "canteen": site.name}
    if not external:
        planning_task = next((r for r in rows[c.TASK] if r.task_kind == "编排周食谱"), None)
        assigned = planning_task and planning_task.get("assigned_to") == frappe.session.user
        planning_action = dict(kind="menu", task=planning_task.name, label="编排周食谱") if assigned else None
        if menu:
            offer("编排周食谱", planning_action if planning_action and not menu.docstatus else home_tasks.form(c.WEEK, menu.name, "办理周食谱"))
            offer("审核食谱与公示", home_tasks.form(c.WEEK, menu.name, "查看本周食谱"))
            if menu.docstatus == 1:
                offer("库存核对与采购申请", home_tasks.form(c.WEEK, menu.name, "查看采购需求与操作"))
                if not frappe.db.exists(ops.PUBLIC, {**scope, "meal_week":menu.name, "docstatus":("<",2)}) and frappe.has_permission(ops.PUBLIC, "create"):
                    offer("审核食谱与公示", dict(kind="new", doctype=ops.PUBLIC, label="编制公示", defaults={**scope, "week_start": str(monday), "meal_week":menu.name}))
            for order in orders:
                if flt(order.per_received) < 100 and order.supplier and frappe.has_permission(c.DELIVERY, "create"):
                    offer("分批配送与验收入库", home_tasks.form(ORDER, order.name, "查看配送安排 · " + order.name))
        elif frappe.has_permission(c.WEEK, "create"):
            selected, options = WeekMenus(site.company, [monday]).match(site.name, monday)
            if not selected and not options:
                if planning_action:
                    offer("编排周食谱", planning_action)
                elif not planning_task and not frappe.db.exists(c.TASK, {**scope, "week_start":monday, "task_kind":"编排周食谱","docstatus":["<",2]}):
                    offer("编排周食谱", dict(kind="new", doctype=c.WEEK, label="编排周食谱", defaults={"company":site.company,
                      "custom_tjy_canteen":site.name, "week_start":str(monday), "raw_material_warehouse":site.raw_warehouse, "kitchen_warehouse":site.kitchen_warehouse}))
    elif not rows[ops.PUBLIC] and frappe.has_permission(ops.PUBLIC, "create"):
        if not frappe.db.exists(ops.PUBLIC, {**scope, "week_start":monday, "docstatus":("<",2), "meal_week":("is","not set")}):
            offer("登记并公示供餐方菜单", dict(kind="new", doctype=ops.PUBLIC, label="登记供餐方菜单", defaults={**scope, "week_start":str(monday)}))
    return out


def _candidate_weeks(doc):
    """Reverse the same document links as the forward view, including statement line ownership."""
    dt, name = doc.doctype, doc.name
    monday = doc.get("week_start")
    date = doc.get("service_date") or doc.get("meal_date") or doc.get("posting_date")
    if dt in (SERVICE, c.TASK, ops.PUBLIC, c.WEEK):
        return {getdate(monday)} if monday else set()
    if dt == c.TERM:
        first = monday_of(doc.from_date)
        return {first + timedelta(weeks=i) for i in range((getdate(doc.to_date) - first).days // 7 + 1)}
    if dt in (c.DAY, ops.DELIVERY, c.SAMPLE, c.COMPANION, ops.HANDOVER, ops.FEEDBACK, ops.SAFETY, ops.OPINION, c.VOUCHER):
        return {getdate(date) - timedelta(days=getdate(date).weekday())} if date else set()
    orders, receipts, kitchens, requests, week_names = [], [], [], [], set()
    if dt == c.FINDING:
        sources = [(dt2, n) for dt2 in (ops.OPINION, ops.SAFETY) for n in by(dt2, "finding", [name])]
        if doc.source_type in LABELS and doc.source_type != c.FINDING and doc.source:
            sources.append((doc.source_type, doc.source))
        return {week for kind, key in set(sources) if frappe.db.exists(kind, key)
                for week in _candidate_weeks(frappe.get_doc(kind, key))}
    if dt == c.STATEMENT:
        receipts = [row.purchase_receipt for row in doc.items]
    elif dt == INVOICE:
        receipts = children(STATEMENT_ITEM, c.STATEMENT, "purchase_invoice", [name, doc.get("return_against")], "purchase_receipt")
        handovers = [r.get("custom_tjy_meal_handover") for r in doc.items]
        outside_dates = by(ops.DELIVERY, "name", handovers, "service_date")
        if outside_dates and not receipts:
            return {monday_of(day) for day in outside_dates}
    elif dt == RECEIPT:
        receipts = [doc.return_against or name]
    elif dt == REQUEST:
        requests = [name]
    elif dt == ORDER:
        orders = [name]
    elif dt == RFQ:
        orders = [doc.custom_tjy_source_order]
        requests = [row.material_request for row in doc.items if row.material_request]
    elif dt == QUOTE:
        rfqs = children("Supplier Quotation Item", QUOTE, "parent", [name], "request_for_quotation")
        orders = by(RFQ, "name", rfqs, "custom_tjy_source_order")
        requests = children("Request for Quotation Item", RFQ, "parent", rfqs, "material_request")
        orders += children("Purchase Order Item", ORDER, "supplier_quotation", [name], "parent")
    elif dt == STOCK:
        kitchens = [doc.custom_meal_kitchen_day]
    deliveries = by(c.RECEIVING, "purchase_receipt", receipts, "delivery")
    if dt == c.DELIVERY:
        deliveries.append(name)
    elif dt == c.RECEIVING:
        deliveries.append(doc.delivery)
    orders += by(c.DELIVERY, "name", deliveries, "purchase_order")
    week_names.update(by(ORDER, "name", orders, "custom_meal_week"))
    week_names.update(by(c.DAY, "name", kitchens, "meal_week"))
    if requests:
        plans = children("Material Request Item", REQUEST, "parent", requests, "production_plan")
        week_names.update(by("Production Plan", "name", plans, "custom_meal_week"))
        week_names.update(by(c.WEEK, "material_request", requests))
        week_names.update(by("Meal Plan Adjustment", "material_request", requests, "meal_week"))
    return {getdate(day) for day in by(c.WEEK, "name", week_names, "week_start")}


@frappe.whitelist(methods=["GET"])
def sources(doctype, name):
    c.permission(isinstance(doctype, str) and doctype in LABELS and isinstance(name, str) and bool(name))
    doc = c.linked(doctype, name)
    if is_business_admin():
        c.permission(can_manage(doc.company))
    sites = home_tasks.visible(c.CANTEEN, {"disabled": 0, "company": doc.company}, ["name", "canteen_name", "company", "service_mode"])
    if doc.get("canteen"):
        sites = [s for s in sites if s.name == doc.canteen]
    result = []
    if doc.docstatus == 2:
        return result
    for week in sorted(_candidate_weeks(doc), reverse=True):
        for site in sites:
            if not frappe.has_permission(c.CANTEEN, "read", doc=site.name):
                continue
            if doctype == c.TERM or name in weekly_links(site, week).get(doctype, []):
                result.append(dict(canteen=site.name, label=site.canteen_name, week=str(week)))
    return result


def resources():
    from urllib.parse import urlencode
    from tongjianyun.standard_recipe_setup import DISH_OPTIONS
    from tongjianyun.canteen_ops.navigation import GROUPS, INGREDIENT_URL
    groups = []
    for title, _, entries in GROUPS:
        items = []
        for kind, key, label, _ in entries:
            if kind in ("Report", "Page"):
                if not frappe.db.exists(kind, key, cache=True):
                    continue
                resource = frappe.get_cached_doc(kind, key)
                if not resource.is_permitted():
                    continue
                if kind == "Report" and (resource.disabled or not frappe.has_permission(resource.ref_doctype, "report")):
                    continue
            elif not frappe.has_permission("Item" if key == INGREDIENT_URL else key, "read"):
                continue
            if key == "Item":
                kind, key = "URL", "/desk/膳食与食堂/item/view/list?" + urlencode(DISH_OPTIONS)
            items.append(dict(kind=kind, key=key, label=label))
        if items:
            groups.append(dict(title=title, items=items))
    return groups


def _people(rows):
    from tongjianyun.canteen_ops.desk_labels import lookup_labels

    users = {r.get(field) for dt, (field, _) in PEOPLE.items() for r in rows.get(dt, ()) if r.get(field)}
    labels = lookup_labels({"User": users}).get("User", {})
    result = {key: label for key, label in labels.items() if frappe.has_permission("User", "read", doc=key)}
    if frappe.session.user in users:
        result[frappe.session.user] = "本人"
    return result


def _track_record(ref, row, users, receipts, title, today, fulfilled):
    dt = ref["doctype"]
    field, label = PEOPLE.get(dt, (None, None))
    if field and row.get(field) in users:
        ref.update(person=users[row[field]], person_label=label)
    if dt == c.TASK:
        # The original detail includes the raw account ID. Only use the readable display name.
        ref.update(detail=row.task_kind, status="已办结" if row.docstatus == 1 else
                   "原单已满足任务要求" if fulfilled else "待确认办结")
    if dt in (c.TASK, c.FINDING) and row.get("due_date"):
        due = str(row.due_date)
        pending = row.docstatus == 0 and not fulfilled if dt == c.TASK else row.progress in ("待整改", "待复核")
        ref.update(planned=due, plan_label="计划完成" if dt == c.TASK else "整改期限",
                   overdue=bool(pending and due < today))
    if dt == c.FINDING and row.progress in ("待整改", "待复核"):
        ref["reason"] = "整改待园务复核" if row.progress == "待复核" else "整改措施和凭证待提交"
    if dt == ORDER and row.get("schedule_date"):
        ref.update(planned=str(row.get("next_due") or row.schedule_date), plan_label="预计到货")
        if (row.docstatus == 1 and row.get("per_received") is not None and flt(row.per_received) < 100
                and row.get("status") not in ("Closed", "Completed", "On Hold") and ref["planned"] < today):
            ref.update(reason="已过预计到货日，订单尚未收齐。", overdue=True)
    if dt == c.DELIVERY:
        if row.get("expected_on"):
            ref.update(planned=str(row.expected_on), plan_label="预计到货")
        receipt = receipts.get(row.name)
        if receipt and receipt.get("arrived_at"):
            ref.update(actual=str(receipt.arrived_at)[:16], event="实际到货")
        elif not receipt and row.progress == "拒接":
            ref["reason"] = "供应商已拒接，需重新安排配送"
        elif not receipt and row.docstatus == 1 and (row.progress in ("到货", "配送") or (ref.get("planned") or today) < today):
            late = bool(ref.get("planned") and ref["planned"] < today)
            ref["reason"] = "已过预计到货日，未见已提交验收" if late else "未见已提交验收，请核对到货"
    if dt == SERVICE:
        if row.get("archive_recheck"):
            ref["reason"] = "归档依据发生变化，需重新核验"
        elif row.get("return_reason"):
            ref["reason"] = "退回意见 · " + str(row.return_reason).strip()[:120]
    if row.docstatus == 1:
        field, event = EVENTS.get(dt, (None, None))
        if dt == c.WEEK and title == "本周核验" and row.get("kitchen_reconciled"):
            field, event = "kitchen_reconciled_at", "厨房周核销"
        if dt == c.SAMPLE and row.get("disposed_at"):
            field, event = "disposed_at", "留样处置"
        if field and row.get(field):
            ref.update(actual=str(row[field])[:16], event=event)
    if ref.get("overdue"):
        ref["reason"] = "已过计划日 · " + ref.get("reason", f"{row.task_kind}任务尚未确认办结" if dt == c.TASK else "待核对整改")


def _track_steps(steps, rows, today, milestones, *, external=False):
    """Join only rows that passed both list and document permissions in readable()."""
    users = _people(rows)
    lookup = {(dt, r.name): r for dt, values in rows.items() for r in values}
    receipts = {r.delivery: r for r in rows.get(c.RECEIVING, ()) if r.docstatus == 1 and r.get("delivery")}
    mapping = dict(TASK_STEPS)
    if external:
        # Before separate assignments were enabled these two kinds served both paths.
        mapping.update({"食谱审核": "登记并公示供餐方菜单", "逐餐供餐与日结": "到园成品交接"})
    for step in steps:
        title = step["title"]
        tasks = [record(c.TASK, t) for t in rows.get(c.TASK, ()) if mapping.get(t.task_kind) == title]
        refs = step["records"]
        refs[:0] = tasks
        for ref in refs:
            row = lookup[ref["doctype"], ref["name"]]
            fulfilled = ref["doctype"] == c.TASK and milestones.get(mapping.get(row.task_kind))
            _track_record(ref, row, users, receipts, title, today, fulfilled)
        # The opening step is an index of all tasks. Count pending work at its owning stage.
        relevant = [ref for ref in refs if ref["doctype"] != c.TASK or tasks]
        issues = [ref for ref in relevant if ref.get("reason")]
        overdue = [ref for ref in issues if ref.get("overdue")]
        owners = [ref for ref in relevant if ref["doctype"] in (c.TERM, c.TASK, c.FINDING)]
        people = list(dict.fromkeys(ref["person"] for ref in owners if ref.get("person")))
        pending = [t for t in tasks if t["status"] == "待确认办结"]
        dates = sorted(t["planned"] for t in pending or tasks if t.get("planned"))
        finished = [t["actual"] for t in tasks if t.get("actual")]
        tracking = dict(people=people, planned=dates[0] if dates else None,
                        actual=max(finished) if finished and len(finished) == len(tasks) else None,
                        task_count=len(tasks), overdue=bool(overdue), attention=False, reason="",
                        next_step=step["instruction"])
        if issues:
            first = (overdue or issues)[0]
            tracking.update(attention=True, reason=first["reason"], focus=first["name"], focus_type=first["doctype"])
            if first["doctype"] == c.FINDING:
                tracking["next_step"] = ("请由独立复核人核对整改凭证并记录复核意见。" if first["detail"] == "待复核"
                                         else "请整改责任人补齐处理说明和凭证，再提交复核。")
        elif title == "编排周食谱" and step["status"] == "退回待修改":
            tracking.update(attention=True, reason="食谱已退回，请在周食谱查看退回意见并修改。")
        elif pending:
            tracking.update(attention=True, reason="、".join(t["detail"] for t in pending) + "任务待确认办结。",
                            focus=pending[0]["name"], focus_type=c.TASK)
        elif any(ref["status"] == "草稿" and ref["doctype"] not in (SERVICE, c.WEEK) for ref in relevant):
            tracking.update(attention=True, reason="有可见草稿，请核对原单是否已具备提交条件。")
        elif not refs and "无需新申请" not in step["status"] and "无需采购" not in step["status"]:
            tracking["reason"] = "未见可读原单，请核对本周适用范围与查看权限。"
        step["tracking"] = tracking


def next_due(items, fallback):
    from tongjianyun.canteen_ops.purchasing import line_received
    return min((getdate(i.schedule_date or fallback) for i in items if not line_received(i)), default=fallback)


def _week_evidence(canteen, week):
    site = site_for_user(canteen)
    monday = getdate(week)
    monday -= timedelta(days=monday.weekday())
    links = weekly_links(site, monday)
    rows = readable(links, tracking=True)
    milestones = {}
    steps = weekly_stages(site, monday, rows, milestones=milestones)
    from tongjianyun.canteen_ops import home
    today = str(getdate())
    today_in_week = monday <= getdate(today) <= monday + timedelta(days=6)
    loader = home._external if site.service_mode == "园外供餐" else home._internal
    meals = loader(site, monday, [today], today)[0][today] if today_in_week else []
    work = home.personal_work(site, today, meals)
    local = {(dt, row.name) for dt, records in rows.items() for row in records}
    def relevant(task):
        action = task["action"]
        if action.get("kind") == "new" and action.get("doctype") == ops.PUBLIC:
            source = action.get("defaults") or {}
            return (source.get("canteen") == site.name and source.get("company") == site.company
                    and str(source.get("week_start")) == str(monday))
        pair = action_source(action)
        return pair in local
    mine = [t for t in work["todos"] if relevant(t)]
    waiting = [t for t in work["waiting"] if relevant(t)]
    parent = rows[SERVICE][0] if rows[SERVICE] else None
    if rows[c.WEEK] and not rows[REQUEST] and not rows[ORDER]:
        doc = frappe.get_doc(c.WEEK, rows[c.WEEK][0].name)
        if doc.docstatus == 1 and _covered_by_stock(doc.procurement_snapshot):
            for step in steps:
                if step["title"] in ("下单与供应商报价", "分批配送与验收入库"):
                    step["status"] = "按已审核食谱无需新申请，实物以备料核对为准"
    if parent and parent.stock_route:
        for step in steps:
            if step["title"] == "库存核对与采购申请":
                step["status"] = parent.stock_route
    # An order header usually carries the first delivery date, including already stocked days.
    from tongjianyun.canteen_ops import supplier_progress
    orders = [o for o in rows[ORDER] if o.docstatus == 1 and o.get("schedule_date") and flt(o.per_received) < 100]
    due_lines = supplier_progress._children(ORDER, orders, ["qty", "received_qty", "schedule_date"])
    for order in orders:
        order.next_due = next_due(due_lines[order.name], order.schedule_date)
    _track_steps(steps, rows, today, milestones, external=site.service_mode == "园外供餐")
    if not links[ops.PUBLIC] and frappe.has_permission(ops.PUBLIC, "read"):
        cancelled = home_tasks.visible(ops.PUBLIC, dict(company=site.company, canteen=site.name, week_start=monday, docstatus=2))
        milestones["公示撤回"] = any(frappe.has_permission(ops.PUBLIC, "read", doc=d.name) for d in cancelled)
    if links[REQUEST] or links[ORDER]:
        milestones["库存覆盖"] = False
    # Missing link permissions must never turn partial evidence into a completed batch.
    for dt in (REQUEST, ORDER, c.DELIVERY, c.RECEIVING):
        if len(rows[dt]) < len(links[dt]):
            milestones.setdefault("partial", set()).add(dt)
    return site, monday, rows, milestones, steps, mine, waiting


@frappe.whitelist(methods=["GET"])
def overview(canteen, week):
    site, monday, rows, _, steps, mine, waiting = _week_evidence(canteen, week)
    parent = rows[SERVICE][0] if rows[SERVICE] else None
    approval = bool(frappe.db.exists("Workflow", {"name": "本周供餐", "document_type": SERVICE, "is_active": 1}))
    weekly_actions = []
    if approval:
        if parent and not parent.docstatus and frappe.has_permission(SERVICE, "write", doc=parent.name):
            term = frappe.db.get_value(SERVICE, parent.name, "term_project")
            weekly_actions.append(dict(kind="prepare", term=term, label="办理本周供餐 · "+parent.workflow_state))
        elif parent:
            weekly_actions.append(home_tasks.form(SERVICE, parent.name, "查看本周总单"))
        elif not parent and frappe.has_permission(SERVICE, "create"):
            for term in rows[c.TERM]:
                if term.docstatus == 1:
                    weekly_actions.append(dict(kind="prepare", term=term.name, label="建立本周总记录 · "+(term.project_title or term.name)))
    return dict(canteen=site.name, company=site.company, label=site.canteen_name, week=str(monday), end=str(monday + timedelta(days=6)),
                mode=site.service_mode, steps=steps, resources=resources(), mine=mine, waiting=waiting,
                role_duties=[dict(role=role, duty=duty) for role, duty in ROLE_DUTIES.items()],
                approvals=approval, weekly_actions=weekly_actions,
                preview_terms=[dict(name=r.name, title=r.project_title or r.name) for r in rows[c.TERM] if r.docstatus == 1],
                can_design="System Manager" in c.roles() and frappe.has_permission("Workflow", "read", doc="本周供餐"))


def _review_source(doctype, name, director_review, *, lock=False):
    if director_review and not frappe.has_permission(doctype, "read", doc=name):
        label = LABELS[doctype]
        frappe.throw(f"当前账号缺少关联{label}的读取权限。请园所管理员打开对应{label}，通过右侧「分享」"
                     "向本次园方负责人开放读取权限，再回到本周供餐办理核验。",
                     frappe.PermissionError, title="周核验缺少来源资料")
    return c.linked(doctype, name, lock=lock)


def _amendment_source(scope, term, requested=None):
    cancelled = c.locked_rows(SERVICE, {**scope, "docstatus": 2}, ["name", "term_project", "amended_from", "workflow_state"])
    if not cancelled:
        c.require(not requested, "请选择同一园所、食堂和周次的已撤销归档原单。")
        return None
    replaced = {row.amended_from for row in cancelled}
    latest = [row for row in cancelled if row.name not in replaced]
    c.require(len(latest) == 1 and latest[0].workflow_state == "已撤销归档" and latest[0].term_project == term,
              "请先核对本周最近一次撤销的归档记录和所属学期。")
    source = latest[0].name
    c.require(not requested or requested == source, "请从本周最近一次撤销的归档总单办理修订。")
    c.permission(frappe.has_permission(SERVICE, "read", doc=source) and frappe.has_permission(SERVICE, "amend", doc=source), "请由有周总单修订权限的经办员办理。")
    return source


def validate_service(doc, method=None):
    """Recheck the underlying evidence in the same transaction as any native transition."""
    from tongjianyun import meal_kitchen
    from tongjianyun.canteen_ops.outside_meals import delivery_evidence
    c.permission(bool(frappe.db.exists("Workflow", {"name": "本周供餐", "document_type": SERVICE, "is_active": 1})),
                 "本周供餐总审批尚未启用。可从工作台查看进度及办理原单。")
    site = site_for_user(doc.canteen)
    monday = getdate(doc.week_start)
    c.require(site.company == doc.company and monday.weekday() == 0, "请选择本园食堂及供餐周的周一。")
    c.lock_company(site.company)
    duplicates = c.locked_rows(SERVICE, {"company": site.company, "canteen": site.name, "week_start": monday,
        "docstatus": ("<", 2), "name": ("!=", doc.name or "")}, ["name"])
    c.require(not duplicates, "本食堂已有同一周的总记录，请打开原记录。")
    before = doc.get_doc_before_save()
    previous = before.workflow_state if before else "准备中"
    state = doc.workflow_state or "准备中"
    if before:
        c.require(all(before.get(k) == doc.get(k) for k in ("company", "canteen", "term_project", "amended_from"))
                  and getdate(before.week_start) == monday, "已建立的周总记录不能更换园所、食堂、学期、周次或修订来源。")
        if previous != "准备中":
            c.require(before.service_mode == site.service_mode, "供餐方式已变更，请先核对本周已办理记录。")
    else:
        c.require(state == "准备中", "周总记录须从准备中开始。")
        source = _amendment_source(dict(company=doc.company, canteen=doc.canteen, week_start=monday),
                                   doc.term_project, doc.amended_from)
        c.require(not source or doc.amended_from == source, "本周已有撤销的归档，请从原单点击「建立或打开修订稿」。")
    doc.service_mode = site.service_mode
    doc.review_requested_by = before.review_requested_by if before else None
    director_review = previous in ("待周核验", "待归档复核") and bool(set(roles.ADMIN_ROLES) & c.roles())
    term = _review_source(c.TERM, doc.term_project, director_review)
    c.require(term.company == site.company and term.canteen == site.name and term.docstatus == 1
              and getdate(term.from_date) <= monday + timedelta(days=6) and getdate(term.to_date) >= monday,
              "请选择覆盖本周的已提交学期项目。")
    doc.menu_ready = doc.service_ready = doc.week_verified = 0
    doc.stock_route = doc.pending_kitchen_day = None
    doc.evidence_note = ""
    if site.service_mode == "园外供餐":
        pub, totals = delivery_evidence(site.company, site.name, monday)
        expected = set(totals)
        doc.menu_ready = int(bool(pub and expected))
        missing = sorted(key for key, issue in totals.items() if issue)
        doc.service_ready = doc.week_verified = int(bool(expected and not missing and max(day for day, _ in expected) <= getdate()))
        if not doc.menu_ready:
            doc.evidence_note = "请核对本周唯一有效的供餐方食谱公示和应供餐次。"
        elif missing:
            day, meal = missing[0]
            doc.evidence_note = f"{day} {meal} · {totals[day, meal]}。请核对交接、补送或经批准的减餐。"
        else:
            doc.evidence_note = "应收餐次已全部接收。" if doc.service_ready else "请在最后一个应供餐日结束后送核。"
    else:
        match, _ = WeekMenus(site.company, [monday], lock=True).match(site.name, monday)
        doc.evidence_note = "请先核对本食堂、本周的食谱归属并完成食谱审核。"
        if state == "周食谱编排中":
            doc.evidence_note = "请从本周食谱完成编排并送审。"
            if match and match.review_return_note:
                doc.evidence_note = "退回原因：" + match.review_return_note
        restoring = previous in ("准备中", "周食谱编排中") and state == "供餐执行中"
        if restoring:
            c.require(doc.amended_from and match and match.docstatus == 1, "修订周须关联原归档和本周已审核的食谱。")
            _amendment_source(dict(company=doc.company, canteen=doc.canteen, week_start=monday), doc.term_project, doc.amended_from)
        elif state != previous and "周食谱编排中" in (previous, state) and previous != "准备中":
            pending = state == "待食谱审核"
            c.require(match and match.docstatus == 0 and bool(match.review_pending) == pending,
                      "请先在本食堂的周食谱上办理送审、退回或修改。")
            from tongjianyun.canteen_ops.menu_handoff import assignments
            pair = assignments(frappe.get_doc(c.WEEK, match.name))
            c.permission(pair and (frappe.session.user == pair[0] if pending else frappe.session.user in pair),
                         "请由本周任务指定的人员办理。")
        if previous == "待食谱审核" and state == "待库存核对":
            c.require(match and match.docstatus == 1, "本食堂的周食谱尚未审核提交。")
        if match and match.docstatus == 1:
            week = _review_source(c.WEEK, match.name, director_review, lock=True)
            doc.menu_ready = 1
            planned = effective_dates(week, lock=True)
            expected = online_dates(week, planned, service=doc, lock=True)
            days = c.locked_rows(c.DAY, {"meal_week": week.name, "company": site.company, "docstatus": ("<", 2)},
                                 ["name", "meal_date", "docstatus"])
            closed = {getdate(r.meal_date) for r in days if r.docstatus == 1}
            missing = sorted(expected - closed)
            suspended = confirmed_suspension_dates(week, lock=True) if not expected else set()
            covered = expected or suspended
            doc.service_ready = int(bool(covered and not missing and max(covered) <= getdate()))
            if missing:
                day = missing[0]
                doc.evidence_note = f"{day}（周{'一二三四五六日'[day.weekday()]}）尚未日结。"
                doc.pending_kitchen_day = next((r.name for r in days if getdate(r.meal_date) == day), None)
            elif suspended:
                doc.evidence_note = "线上执行期间的停餐依据已核实。" if doc.service_ready else "最后一个计划供餐日结束后可送核。"
            elif planned and not expected:
                doc.evidence_note = "线上执行期间没有应供餐日，请从本周总单核对历史供餐记录。"
            elif not expected:
                doc.evidence_note = "本周未找到有效供餐日，请核对实际供餐安排。"
            elif not doc.service_ready:
                doc.evidence_note = "请在最后一个应供餐日结束后送核。"
            else:
                doc.evidence_note = "线上应供日均已日结，请办理厨房周核销。"
            if state in ("待库存核对", "采购与备料中") or previous in ("待库存核对", "采购与备料中"):
                from tongjianyun.canteen_ops.weekly_service_stock import readiness
                if suspended:
                    doc.stock_route, stock_note = "全周已备齐", "线上执行期间的食谱均已停餐，无备料需求。"
                else:
                    doc.stock_route, stock_note = readiness(week, site, expected, days)
                if state == "供餐执行中":
                    doc.evidence_note += " " + stock_note
                else:
                    doc.evidence_note = stock_note
            if week.kitchen_reconciled and doc.service_ready:
                try:
                    meal_kitchen.verify_week_kitchen_reconciled(week, lock=True)
                except frappe.ValidationError as error:
                    # A changed proof must block final approval but still allow a return for correction.
                    frappe.clear_last_message()
                    doc.evidence_note = f"请复查厨房周核销。{error}"
                else:
                    doc.week_verified = 1
                    doc.evidence_note = ("线上停餐及厨房周核销依据已复核。" if suspended else
                                         "线上应供日均已日结，厨房周核销依据已复核。")
    doc.archive_recheck = before.get("archive_recheck") if before else 0
    doc.archive_ready = 0
    doc.archive_requested_by = before.get("archive_requested_by") if before else None
    doc.archive_proof = before.get("archive_proof") if before else None
    if state in ("待全部办结", "待归档复核", "已归档") or previous == "待归档复核":
        from tongjianyun.canteen_ops.weekly_obligations import assess
        checklist = assess(doc, site)
        doc.archive_ready = int(checklist.complete and doc.week_verified)
        pending = [r for r in checklist.public_rows() if r["missing"]]
        doc.evidence_note = ("待办理：" + "、".join(r["features"][0] for r in pending)) if pending else doc.evidence_note
        if previous != state and state == "已归档":
            c.require(doc.archive_ready, doc.evidence_note)
            doc.archive_proof = checklist.digest()
    if state != previous:
        from frappe.model.workflow import is_transition_condition_satisfied
        workflow = frappe.get_cached_doc("Workflow", "本周供餐")
        transition = next((r for r in workflow.transitions if r.state == previous and r.next_state == state
                           and r.allowed in c.roles()), None)
        c.permission(bool(transition), "请由本环节授权人员执行有效的流程动作。")
        if state == "周食谱编排中" and previous == "准备中" and not {roles.BUYER, roles.ADMIN} & c.roles():
            c.permission(frappe.db.exists(c.TASK, {"term_project":term.name, "week_start":monday, "task_kind":"编排周食谱",
                         "assigned_to":frappe.session.user, "docstatus":["<",2]}), "请由本周编排责任人开始。")
        if previous == "待周核验":
            c.permission(doc.review_requested_by and frappe.session.user not in (doc.owner, doc.review_requested_by),
                         "本周须由创建人、送核人以外的园方负责人独立核验。")
            if state != "供餐已核验":
                c.require((doc.return_reason or "").strip(), "请填写本次退回原因。")
        c.require(is_transition_condition_satisfied(transition, doc), escape_html(doc.evidence_note or "当前依据不满足该流程动作。"))
        if previous == "待归档复核":
            c.permission(doc.archive_requested_by and frappe.session.user not in (doc.owner, doc.archive_requested_by),
                         "归档须由创建人、归档送核人以外的园方负责人复核。")
            if state == "待全部办结":
                c.require((doc.return_reason or "").strip(), "请填写退回原因。")
        if state == "待归档复核":
            doc.archive_requested_by, doc.return_reason = frappe.session.user, None
        if state == "待周核验":
            doc.review_requested_by, doc.return_reason = frappe.session.user, None
    c.require((doc.docstatus == 1) == (state == "已归档"), "请通过本周供餐工作流办理最终提交。")

def action_source(action):
    kind = action.get("kind")
    if kind == "form":
        return action.get("doctype"), action.get("name")
    for field, dt in (("week", c.WEEK), ("publication", ops.PUBLIC), ("delivery", c.DELIVERY), ("day", c.DAY)):
        if action.get(field):
            return dt, action[field]
    return None


@frappe.whitelist(methods=["POST"])
def prepare_week(canteen, week, term_project, amended_from=None):
    """Create once or refresh the native weekly document when that workflow is active."""
    c.permission(frappe.db.exists("Workflow", {"name": "本周供餐", "document_type": SERVICE, "is_active": 1}),
                 "周总审批暂未启用。")
    site = site_for_user(canteen)
    monday = getdate(week)
    c.require(monday.weekday() == 0, "请选择本周的周一。")
    common_scope = {"company": site.company, "canteen": site.name, "week_start": monday}
    c.lock_company(site.company)
    names = c.locked_rows(SERVICE, {**common_scope, "docstatus": ("<", 2)}, ["name"])
    c.require(len(names) <= 1, "本周有重复总记录，请先核对。")
    if names:
        doc = c.linked(SERVICE, names[0].name, lock=True)
        c.require(doc.term_project == term_project, "已有周总记录的学期与所选学期不同，请核对归属。")
        if amended_from:
            c.require(doc.amended_from == amended_from, "本周已有其他修订记录，请从当前周总单查看。")
            return doc.name
        if not doc.docstatus and doc.has_permission("write"):
            doc.save()
        return doc.name
    c.permission(frappe.has_permission(SERVICE, "create"))
    source = _amendment_source(common_scope, term_project, amended_from)
    return frappe.get_doc({"doctype": SERVICE, **common_scope, "term_project": term_project, "amended_from": source,
                           "service_mode": site.service_mode, "workflow_state": "准备中"}).insert().name


def _stock_snapshot(doc, site, week, shortages=None):
    from tongjianyun.canteen_ops.weekly_service_stock import readiness

    days = frappe.get_all(c.DAY, filters={"company": site.company, "meal_week": week.name, "docstatus": ("<", 2)},
                          fields=["name", "meal_date", "docstatus"])
    planned = effective_dates(week)
    dates = online_dates(week, planned, service=doc)
    if planned and not dates:
        status, note = "全周已备齐", "线上执行期间没有需备料的供餐日。"
    elif not dates and confirmed_suspension_dates(week):
        status, note = "全周已备齐", "已审核食谱全部停餐，无备料需求。"
    else:
        status, note = readiness(week, site, dates, days, shortages=shortages, lock=False)
    return status, note


def queue_stock_refresh(doc, method=None):
    """Read committed bins and lot movements, including returns and cancellations."""
    if doc.doctype == c.DAY:
        stores = [doc.get("kitchen_warehouse")]
    else:
        stores = [r.get(k) for r in doc.get("items") or []
                  for k in ("warehouse", "s_warehouse", "t_warehouse", "rejected_warehouse")]
    stores = sorted(set(filter(None, stores)))
    if stores and doc.get("company"):
        frappe.enqueue("tongjianyun.canteen_ops.service_flow.refresh_stock_evidence",
                       queue="default", enqueue_after_commit=True, company=doc.company, stores=stores)


def refresh_stock_evidence(company, stores):
    """Update derived evidence only. Workflow actions still require a human and a locked recheck."""
    if not stores or not frappe.db.exists("Workflow", {"name": "本周供餐", "document_type": SERVICE, "is_active": 1}):
        return
    sites = frappe.get_all(c.CANTEEN, filters={"company": company, "disabled": 0},
        or_filters={"raw_warehouse": ["in", stores], "kitchen_warehouse": ["in", stores]},
        pluck="name")
    if not sites:
        return
    filters = dict(company=company, canteen=["in", sites], docstatus=0, workflow_state=["in", sorted(_STOCK_STAGES)])
    for name in frappe.get_all(SERVICE, filters=filters, pluck="name", order_by="name asc"):
        doc = frappe.get_doc(SERVICE, name, for_update=True)
        if (doc.company != company or doc.canteen not in sites or doc.docstatus
                or doc.workflow_state not in _STOCK_STAGES or doc.service_mode not in _IN_HOUSE):
            continue
        site = frappe.get_doc(c.CANTEEN, doc.canteen)
        monday = getdate(doc.week_start)
        match, _ = WeekMenus(company, [monday]).match(site.name, monday)
        if not match or match.docstatus != 1:
            continue
        week = frappe.get_doc(c.WEEK, match.name)
        if week.company != company or site.company != company or site.service_mode != doc.service_mode:
            continue
        status, note = _stock_snapshot(doc, site, week)
        if (status, note) != (doc.stock_route, doc.evidence_note):
            frappe.db.set_value(SERVICE, name, {"stock_route": status, "evidence_note": note})
            frappe.clear_document_cache(SERVICE, name)


@frappe.whitelist()
def stock_shortages(name):
    """Show this canteen's weekly allocation without reserving or posting any stock."""
    doc = c.linked(SERVICE, name)
    site = site_for_user(doc.canteen)
    c.require(doc.company == site.company and doc.docstatus == 0 and site.service_mode != "园外供餐"
              and doc.workflow_state in ("待库存核对", "采购与备料中"), "请从正在核对库存或备料的周单查看缺口。")
    monday = getdate(doc.week_start)
    match, _ = WeekMenus(site.company, [monday]).match(site.name, monday)
    c.require(match and match.docstatus == 1, "请先核对已提交的本周食谱。")
    week = c.linked(c.WEEK, match.name)
    shortages = []
    status, note = _stock_snapshot(doc, site, week, shortages)
    codes = {row["item_code"] for row in shortages}
    labels = dict(frappe.get_all("Item", filters={"name": ("in", sorted(codes))},
                                 fields=["name", "item_name"], as_list=True)) if codes else {}
    for row in shortages:
        row["item_name"] = labels.get(row["item_code"]) or row["item_code"]
    return {"week": week.name, "today": getdate(), "status": status, "note": note, "rows": shortages}


@frappe.whitelist(methods=["POST"])
def pending_day(name):
    from tongjianyun.meal_kitchen import get_kitchen_day

    doc = c.linked(SERVICE, name)
    site = site_for_user(doc.canteen)
    c.require(site.company == doc.company and site.service_mode != "园外供餐" and doc.workflow_state == "供餐执行中",
              "请从园内供餐执行中的周总记录办理日结。")
    c.lock_company(site.company)
    match, _ = WeekMenus(site.company, [getdate(doc.week_start)], lock=True).match(site.name, getdate(doc.week_start))
    c.require(match and match.docstatus == 1, "请先核对已提交的本周食谱。")
    week = c.linked(c.WEEK, match.name)
    rows = c.locked_rows(c.DAY, {"company": site.company, "meal_week": week.name, "docstatus": ("<", 2)},
                         ["name", "meal_date", "docstatus"])
    expected = online_dates(week, effective_dates(week, lock=True), service=doc, lock=True)
    missing = expected - {getdate(r.meal_date) for r in rows if r.docstatus == 1}
    if missing:
        day = min(missing)
        draft = next((r.name for r in rows if getdate(r.meal_date) == day), None)
        return c.linked(c.DAY, draft).name if draft else get_kitchen_day(week.name, day)["name"]


def signoff_tasks(queue, site):
    if not frappe.db.exists("Workflow", {"name": "本周供餐", "document_type": SERVICE, "is_active": 1}):
        return
    rows = home_tasks.visible(SERVICE, {"company": site.company, "canteen": site.name, "docstatus": 0},
                              ["name", "owner", "week_start", "workflow_state", "stock_route", "review_requested_by", "archive_requested_by", "return_reason", "amended_from", "menu_ready"])
    if {roles.BUYER, roles.ADMIN} & queue.roles and frappe.has_permission(SERVICE, "amend") and frappe.has_permission(SERVICE, "create"):
        cancelled = home_tasks.visible(SERVICE, {"company": site.company, "canteen": site.name,
                "docstatus": 2, "workflow_state": "已撤销归档"}, ["name", "week_start"])
        if cancelled:
            successors = frappe.get_all(SERVICE, filters={"company": site.company, "canteen": site.name,
                "week_start": ("in", [r.week_start for r in cancelled])}, fields=["week_start", "docstatus", "amended_from"])
            active = {r.week_start for r in successors if r.docstatus < 2}
            replaced = {r.amended_from for r in successors if r.amended_from}
            for old in cancelled:
                if old.week_start not in active and old.name not in replaced and frappe.has_permission(SERVICE, "amend", doc=old.name):
                    queue.add(("amend", old.name), "修订已撤销的周总单", home_tasks.form(SERVICE, old.name, "打开原单修订"),
                              date=old.week_start, detail=f"{old.week_start} 起 · 从原单建立修订稿，保留归档记录。", priority=17)
    if set(roles.ADMIN_ROLES) & queue.roles:
        for archived in home_tasks.visible(SERVICE, {"company": site.company, "canteen": site.name,
                "docstatus": 1, "workflow_state": "已归档", "archive_recheck": 1}, ["name", "week_start"]):
            queue.add((SERVICE, archived.name), "复查归档后业务变更",
                      home_tasks.form(SERVICE, archived.name, "核对归档依据", view="archive"), date=archived.week_start,
                      detail="对照本周清单核实变更，必要时撤销归档并修订。", priority=16)
    workflow = frappe.get_cached_doc("Workflow", "本周供餐")
    state_owners = {row.state: row.allow_edit for row in workflow.states}
    for row in rows:
        if not frappe.has_permission(SERVICE, "read", doc=row.name):
            continue
        if not row.amended_from and row.workflow_state in ("周食谱编排中", "待食谱审核") and frappe.db.exists(c.TASK,
                {"canteen":site.name, "week_start":row.week_start, "task_kind":"编排周食谱","docstatus":["<",2]}):
            continue  # The assigned source task already targets the actionable menu.
        if row.workflow_state == "待全部办结" and (frappe.has_permission(ops.PUBLIC, "create") or frappe.has_permission(ops.PUBLIC, "write")):
            from tongjianyun.canteen_ops.family_menu import pending_publication
            monday = getdate(row.week_start)
            menu, _ = WeekMenus(site.company, [monday]).match(site.name, monday) if site.service_mode != "园外供餐" else (None, [])
            publication = pending_publication(site, monday, menu.name if menu else None)
            if publication:
                queue.add(("week-publication", row.name), "办理本周食谱公示", publication,
                          date=monday, detail=f"{monday} 起 · 核对后发布给家长", priority=18)
        review = row.workflow_state in ("待周核验", "待归档复核")
        responsible = state_owners.get(row.workflow_state)
        mine = (responsible in queue.roles or (roles.ADMIN in queue.roles and responsible in roles.SCHOOL_ROLES)
                ) and frappe.has_permission(SERVICE, "write", doc=row.name)
        if review:
            requester = row.archive_requested_by if row.workflow_state == "待归档复核" else row.review_requested_by
            mine = mine and queue.user not in (row.owner, requester)
            if row.workflow_state == "待归档复核":
                mine = mine and frappe.has_permission(SERVICE, "submit", doc=row.name)
        if mine or queue.user in (row.owner, row.review_requested_by, row.archive_requested_by):
            title = "复核本周供餐" if review else "办理本周供餐"
            action = "办理周核验" if mine and review else "查看周总记录"
            detail = f"{row.week_start} · {row.workflow_state}"
            target = {}
            if row.workflow_state in ("待库存核对", "采购与备料中"):
                title = "核对本周备料" if row.workflow_state == "待库存核对" else "跟进本周备料"
                if row.stock_route:
                    detail += f" · {row.stock_route}"
                if frappe.has_permission(c.WEEK, "read"):
                    action = "查看备料依据"
                    target["view"] = "stock"
            if row.amended_from and row.menu_ready and site.service_mode != "园外供餐" and row.workflow_state in ("准备中", "周食谱编排中"):
                title, action = "复核修订周的供餐记录", "打开修订稿"
                detail += " · 本周食谱已审核，可从「操作」核对原有供餐记录"
            if row.workflow_state == "供餐已核验":
                title, action = "接手本周归档准备", "打开周单"
                detail += " · 从「操作」选择「办理剩余业务」"
            elif row.workflow_state in ("待全部办结", "待归档复核"):
                if row.workflow_state == "待全部办结":
                    title = "补办退回的归档事项" if row.return_reason else "核对本周剩余业务"
                else:
                    title = "复核本周归档" if mine else "等待园方负责人归档"
                action = "查看办结清单"
                target["view"] = "archive"
            start = getdate(row.week_start)
            current = monday_of(queue.today)
            if start != current:
                title = title.replace("本周", f"{start.month}月{start.day}日起的")
                detail = detail.replace("本周食谱", "该周食谱")
            queue.add((SERVICE, row.name), title, home_tasks.form(SERVICE, row.name, action, **target),
                      group="history" if start < current else "kitchen",
                      detail=detail, date=row.week_start, waiting_for=f"等{responsible}" if responsible else "",
                      priority=16 if review else 36, waiting=not mine)


def validate_archive_cancel(doc, method=None):
    before = doc.get_doc_before_save()
    c.permission(frappe.db.exists("Workflow", {"name": "本周供餐", "document_type": SERVICE, "is_active": 1})
                 and before and before.workflow_state == "已归档" and doc.workflow_state == "已撤销归档"
                 and set(roles.ADMIN_ROLES) & c.roles() and frappe.session.user != doc.owner,
                 "请由独立园方负责人使用原生撤销归档动作。")
    site = site_for_user(doc.canteen)
    c.require(site.company == doc.company, "请核对归档总单所属园所。")
    c.lock_company(doc.company)


def _menu_scope(week):
    """Resolve older menus by the same canteen ownership rules used by the weekly form."""
    monday = getdate(week.week_start)
    if week.get("custom_tjy_canteen"):
        return week.custom_tjy_canteen, monday
    index = WeekMenus(week.company, [monday])
    owners = [site.name for site in index.sites if (match := index.match(site.name, monday)[0]) and match.name == week.name]
    c.require(len(owners) == 1, "请先在本周膳食任务中确认食谱归属，再提交。")
    return owners[0], monday


def _request_weeks(requests):
    names = set(by(c.WEEK, "material_request", requests))
    names.update(by("Meal Plan Adjustment", "material_request", requests, "meal_week"))
    adjustments = by(REQUEST, "name", requests, "custom_meal_adjustment")
    names.update(by("Meal Plan Adjustment", "name", adjustments, "meal_week"))
    plans = children("Material Request Item", REQUEST, "parent", requests, "production_plan")
    names.update(by("Production Plan", "name", plans, "custom_meal_week"))
    return names


def _order_weeks(orders):
    return set(by(ORDER, "name", orders, "custom_meal_week")) | _request_weeks(
        children("Purchase Order Item", ORDER, "parent", orders, "material_request"))


def bind_order_week(doc, method=None):
    """Bind a purchase order inherited from meal request lines before pricing and validation."""
    requests = {r.material_request for r in (doc.get("items") or []) if r.get("material_request")}
    if not requests:
        return
    origins = _request_weeks(requests)
    if not origins:
        return
    c.require(len(origins) == 1 and (not doc.get("custom_meal_week") or doc.custom_meal_week in origins),
              "订单与采购申请的供餐周须一致，不同供餐周请分单。")
    doc.custom_meal_week = origins.pop()


def _operational_weeks(doc):
    dt = doc.doctype
    if dt == c.WEEK:
        return {_menu_scope(doc)}
    if dt == c.STATEMENT:
        receipts = [r.purchase_receipt for r in doc.items]
        week_names = set()
        for receipt in set(receipts):
            batch = by(c.RECEIVING, "purchase_receipt", [receipt], "delivery")
            origin = _order_weeks(by(c.DELIVERY, "name", batch, "purchase_order"))
            c.require(origin, "对账收货明细缺少来源供餐周，请先核对扫码验收及采购订单。")
            week_names.update(origin)
    elif dt == REQUEST:
        week_names = _request_weeks([doc.name])
        week_names.update(by("Production Plan", "name", [r.production_plan for r in doc.items], "custom_meal_week"))
        week_names.update(by("Meal Plan Adjustment", "name", [doc.get("custom_meal_adjustment")], "meal_week"))
    elif dt == ORDER:
        week_names = _request_weeks([r.material_request for r in doc.get("items") or []])
        explicit = doc.get("custom_meal_week")
        c.require(not explicit or not week_names or week_names == {explicit}, "订单的供餐周与采购申请来源不一致。")
        if week_names:
            c.require(len(week_names) == 1, "不同供餐周的采购申请须分别生成膳食订单。")
            doc.custom_meal_week = next(iter(week_names))
        elif explicit:
            week_names.add(explicit)
    elif dt == STOCK:
        week_names = set(by(c.DAY, "name", [doc.get("custom_meal_kitchen_day")], "meal_week"))
        explicit = doc.get("custom_meal_week")
        c.require(not explicit or not week_names or week_names == {explicit}, "库存单的供餐周与厨房执行单不一致。")
        if explicit:
            week_names.add(explicit)
    elif dt in (c.RECEIVING, c.DELIVERY):
        order = doc.purchase_order if dt == c.DELIVERY else frappe.db.get_value(c.DELIVERY, doc.delivery, "purchase_order")
        week_names = _order_weeks([order])
    elif dt == c.DAY:
        week_names = [doc.meal_week]
    else:
        date = doc.get("week_start") or doc.get("service_date") or doc.get("meal_date")
        return {(doc.canteen, monday_of(date))} if doc.get("canteen") and date else set()
    scopes = set()
    for name in set(week_names) - {None, ""}:
        week = frappe.get_doc(c.WEEK, name)
        c.require(week.company == doc.company, "来源供餐周与本单园所不一致。")
        route = _menu_scope(week)
        c.require(not doc.get("canteen") or doc.canteen == route[0], "来源供餐周与本单食堂不一致。")
        scopes.add(route)
    return scopes


def _source_submit_states(doctype):
    late = {"待周核验", "供餐已核验", "待全部办结", "待归档复核"}
    stock = {"待库存核对", "采购与备料中", "供餐执行中"}
    if doctype == c.WEEK:
        allowed = {"待食谱审核"}
    elif doctype == ops.PUBLIC:
        allowed = {"待食谱审核", "待供餐方食谱公示"} | stock | {"成品交接中"}
    elif doctype in (REQUEST, ORDER, c.DELIVERY, c.RECEIVING, STOCK, c.STATEMENT):
        allowed = stock
    elif doctype in (c.TASK, ops.SAFETY):
        allowed = stock | {"待食谱审核", "待供餐方食谱公示", "成品交接中"}
    else:
        allowed = {"供餐执行中", "成品交接中"}
    return allowed | late


def _week_for_stage(company, canteen, monday, *, lock=False):
    return frappe.db.get_value(
        SERVICE, active(company=company, canteen=canteen, week_start=monday),
        ["name", "workflow_state", "service_mode", "week_start", "company", "canteen", "amended_from"],
        as_dict=True, for_update=lock,
    )


_STOCK_STAGES = {"待库存核对", "采购与备料中"}
_IN_HOUSE = {"自主经营", "委托承包"}


def _historical_day_notice(service, date, *, lock=False):
    from tongjianyun.canteen_ops.week_execution_scope import execution_start

    start = execution_start(service, lock=lock)
    if getdate(date) < start:
        return f"{date} 属于历史供餐日，本周从 {start} 开始线上执行。请在周总单核对当天的供餐记录。"


def check_new_kitchen_date(week, date):
    if not frappe.db.exists("Workflow", {"name": "本周供餐", "document_type": SERVICE, "is_active": 1}):
        return
    canteen, monday = _menu_scope(week)
    service = _week_for_stage(week.company, canteen, monday, lock=True)
    if service and service.service_mode in _IN_HOUSE:
        notice = _historical_day_notice(service, date, lock=True)
        if notice:
            frappe.throw(notice)


def _indoor_daily_issue(doc, parent, *, lock=False):
    """Check the service day itself. Its own controller verifies actuals, lots, dates and actors."""
    from tongjianyun.meal_adjustments import _effective_meals_from_doc

    date = getdate(doc.get("service_date") or doc.meal_date)
    historical = _historical_day_notice(parent, date, lock=lock)
    if historical:
        return historical
    if parent.workflow_state not in _STOCK_STAGES:
        return None
    monday = getdate(parent.week_start)
    menu, _ = WeekMenus(parent.company, [monday], lock=lock).match(parent.canteen, monday)
    if not menu or menu.docstatus != 1 or (doc.get("meal_week") and doc.meal_week != menu.name):
        return "请先核对本食堂已审核的周食谱。"
    week = frappe.get_doc(c.WEEK, menu.name, for_update=lock)
    slot = doc.get("meal_type")
    if not any(getdate(row.meal_date) == date and not row.service_suspended and (not slot or row.meal_type == slot)
               for row in _effective_meals_from_doc(week, lock=lock)):
        return f"请核对 {date} 对应餐次是否在生效周食谱中供餐。"
    return None


def _kitchen_stage_guidance(day, monday, parent, *, lock=False):
    state = parent.workflow_state if parent else "未建立"
    active = state in _source_submit_states(c.DAY)
    if parent and parent.service_mode in _IN_HOUSE and (active or state in _STOCK_STAGES):
        instruction = _indoor_daily_issue(day, parent, lock=lock)
        if not instruction:
            return None
    elif active:
        return None
    elif state == "已归档":
        instruction = "请园方负责人核对归档记录，确需更正时从周总单办理修订。"
    elif state == "未建立":
        instruction = "请本园采购经办员从「每周膳食任务」办理本周供餐，建立周总单。"
    elif state in ("周食谱编排中", "待食谱审核"):
        instruction = "请本周指定的编排人和审核人从「每周膳食任务」办理周食谱，再由采购经办员核对库存。"
    else:
        instruction = "请本园采购经办员打开周总单，按当前阶段办理。"
    service = parent.name if parent and frappe.has_permission(SERVICE, "read", doc=parent.name) else None
    return {
        "message": f"{monday} 周总单 · {state}。{instruction}", "service": service,
        "state": state, "week_start": str(monday), "instruction": instruction,
        "evidence": "", "service_name": service, "can_handle": False,
        "menu_name": day.meal_week if frappe.has_permission(c.WEEK, "read", doc=day.meal_week) else None,
    }


def kitchen_close_workflow(day):
    """Summarise the same gate as submission without locking or advancing workflow records."""
    if day.docstatus or not frappe.db.exists("Workflow", {"name": "本周供餐", "document_type": SERVICE, "is_active": 1}):
        return None
    week = frappe.get_doc(c.WEEK, day.meal_week)
    try:
        canteen, monday = _menu_scope(week)
    except frappe.ValidationError:
        frappe.clear_last_message()
        canteen, monday = None, getdate(week.week_start)
    if not canteen or week.company != day.company:
        instruction = "请本园采购经办员在每周膳食任务中确认本食堂的周食谱。"
        return {
            "message": instruction, "service": None, "state": "待确认食谱归属", "week_start": str(monday),
            "service_name": None, "can_handle": False, "evidence": "", "menu_name": None,
            "instruction": instruction,
        }
    return _kitchen_stage_guidance(day, monday, _week_for_stage(day.company, canteen, monday))


def guard_source_submit(doc, method=None):
    """When enabled, require the owning week and an open processing stage on normal entry points."""
    if not frappe.db.exists("Workflow", {"name": "本周供餐", "document_type": SERVICE, "is_active": 1}):
        return
    routes = _operational_weeks(doc)
    if not routes:
        markers = ("custom_meal_action", "custom_meal_kitchen_day", "custom_meal_week", "custom_meal_adjustment",
                   "custom_meal_superseded_by", "custom_meal_replaces", "custom_meal_quote_snapshot")
        c.require(doc.doctype in (REQUEST, ORDER, STOCK) and not any(doc.get(k) for k in markers),
                  "本张膳食单据缺少所属供餐周，请核对来源单据后提交。")
        return
    c.lock_company(doc.company)
    for canteen, monday in sorted(routes):
        row = _week_for_stage(doc.company, canteen, monday, lock=True)
        if doc.doctype == c.DAY:
            blocker = _kitchen_stage_guidance(doc, monday, row, lock=True)
            if blocker:
                frappe.throw(escape_html(blocker["message"]))
            continue
        parent = row.workflow_state if row else None
        c.require(parent, f"请先建立 {monday} 的本周供餐总单。")
        if (doc.doctype in (c.SAMPLE, c.COMPANION, ops.FEEDBACK, ops.HANDOVER)
                and row.service_mode in _IN_HOUSE and parent in (_STOCK_STAGES | _source_submit_states(doc.doctype))):
            issue = _indoor_daily_issue(doc, row, lock=True)
            if issue:
                frappe.throw(escape_html(issue))
            continue
        c.require(parent in _source_submit_states(doc.doctype),
                  f"{monday} 周总单当前为「{parent}」，请先办理对应流程阶段。已归档业务请先办理修订。")


def flag_archived_evidence(doc, method=None):
    """Flag a signed week for a fresh comparison without changing its approval or its signature."""
    if not frappe.db.exists("Workflow", {"name": "本周供餐", "document_type": SERVICE, "is_active": 1}):
        return
    company = doc.get("company")
    if not company or not frappe.db.exists(SERVICE, {"company": company, "docstatus": 1, "workflow_state": "已归档"}):
        return
    dt = doc.doctype
    if dt in (ops.DIET, c.CREDENTIAL, c.POLICY, c.TRAINING, "Tongjianyun Canteen Staffing Rule"):
        old = doc.get_doc_before_save()
        for version in (doc, old):
            if not version:
                continue
            canteen = version.get("canteen") or frappe.db.get_value(c.CANTEEN, {
                "company": version.company, "canteen_name": version.get("canteen_name")}, "name")
            start = version.get("from_date") or version.get("start_date") or version.get("training_date")
            end = version.get("to_date") or version.get("end_date") or version.get("training_date")
            if canteen and start and end:
                archive = {"company": version.company, "canteen": canteen, "workflow_state": "已归档",
                           "docstatus": 1, "week_start": ("between", [monday_of(start), getdate(end)])}
                for name in frappe.get_all(SERVICE, filters=archive, pluck="name"):
                    frappe.db.set_value(SERVICE, name, "archive_recheck", 1, update_modified=False)
        return
    if dt == "Payment Entry":
        invoices = {r.reference_name for r in doc.references if r.reference_doctype == INVOICE}
    elif dt == "Journal Entry":
        invoices = {r.reference_name for r in doc.accounts if r.reference_type == INVOICE and r.reference_name}
        invoices.discard(None)
    elif dt == INVOICE:
        invoices = {doc.name, doc.get("return_against")} - {None, ""}
    else:
        invoices = set()
    weeks = set()
    for inv in invoices:
        if frappe.db.exists(INVOICE, inv):
            invoice = frappe.get_doc(INVOICE, inv)
            weeks.update(_candidate_weeks(invoice))
            for row in invoice.items:
                src = row.get("custom_tjy_meal_handover")
                if src:
                    date = frappe.db.get_value(ops.DELIVERY, src, "service_date")
                    if date:
                        weeks.add(monday_of(date))
    if dt in LABELS:
        weeks.update(_candidate_weeks(doc))
    if dt == ops.OPINION and doc.publication:
        weeks.add(getdate(frappe.db.get_value(ops.PUBLIC, doc.publication, "week_start")))
    for monday in weeks:
        scope = {"company": company, "week_start": monday, "workflow_state": "已归档", "docstatus": 1}
        if doc.get("canteen"):
            scope["canteen"] = doc.canteen
        for row in frappe.get_all(SERVICE, filters=scope, fields=["name", "canteen"]):
            linked = weekly_links(frappe.get_doc(c.CANTEEN, row.canteen), monday)
            # Cancelled records drop out of the active graph. Direct canteen scope, or the
            # originating order/menu/invoice, identifies their week.
            origins = {doc.name, doc.get("custom_meal_week"), doc.get("meal_week"), doc.get("purchase_order"),
                       doc.get("return_against"), doc.get("custom_meal_kitchen_day")} - {None, ""}
            belongs = bool(doc.get("canteen") or any(origins.intersection(names) for names in linked.values())
                           or invoices.intersection(linked[INVOICE]))
            if not belongs and invoices:
                handovers = {r.get("custom_tjy_meal_handover") for inv in invoices if frappe.db.exists(INVOICE, inv)
                             for r in frappe.get_doc(INVOICE, inv).items}
                belongs = bool(handovers.intersection(linked[ops.DELIVERY]))
            if belongs:
                frappe.db.set_value(SERVICE, row.name, "archive_recheck", 1, update_modified=False)
