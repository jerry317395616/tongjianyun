"""Apply the weekly native transitions in the transaction that changes the source menu."""
from datetime import timedelta

import frappe
from frappe.utils import getdate

from tongjianyun.canteen_ops import common as c
from tongjianyun.canteen_ops.service_flow import SERVICE, _menu_scope, prepare_week, site_for_user
from tongjianyun.canteen_ops.task_menus import WeekMenus


PLANNING = "周食谱编排中"
REVIEW = "待食谱审核"


def enabled():
    if not frappe.db.exists("Workflow", {"name": "本周供餐", "is_active": 1, "document_type": SERVICE}):
        return False
    return any(r.state == PLANNING for r in frappe.get_cached_doc("Workflow", "本周供餐").states)


def _parent(company, canteen, monday):
    return frappe.db.get_value(SERVICE, {"company": company, "canteen": canteen, "week_start": monday,
                                        "docstatus": ["<", 2]}, "name", for_update=True)


def _apply(parent, action):
    from frappe.model.workflow import apply_workflow
    return apply_workflow({"doctype": SERVICE, "name": parent}, action)


def _start(term, monday):
    parent = _parent(term.company, term.canteen, monday)
    if not parent:
        parent = prepare_week(term.canteen, monday, term.name)
    doc = c.linked(SERVICE, parent, lock=True)
    c.require(doc.term_project == term.name, "请核对本周供餐总单的学期。")
    if doc.workflow_state == "准备中":
        action = "开始园内供餐" if {"采购经办员", "童健云管理员"} & c.roles() else "开始编排周食谱"
        _apply(parent, action)
    return parent


@frappe.whitelist(methods=["POST"])
def open_menu(task=None, service=None):
    """Both Desk entries reuse the same menu under the company/week lock."""
    c.require(bool(task) != bool(service), "请从本周任务或周总单打开。")
    source = c.linked(c.TASK if task else SERVICE, task or service)
    term = c.submitted(c.linked(c.TERM, source.term_project))
    site = site_for_user(source.canteen)
    monday = getdate(source.week_start)
    c.require(site.company == term.company == source.company and site.name == term.canteen
              and site.service_mode != "园外供餐", "请从本园所的园内供餐任务办理。")
    scope = WeekMenus(term.company, [monday], lock=True)
    menu, options = scope.match(site.name, monday)
    planner = frappe.db.get_value(c.TASK, {"term_project":term.name, "week_start":monday,
        "task_kind":"编排周食谱", "docstatus":["<",2]}, "assigned_to")
    if menu:
        c.linked(c.WEEK, menu.name)
        if term.separate_week_tasks and menu.docstatus == 0 and planner == frappe.session.user and enabled():
            _start(term, monday)
        return menu.name
    c.require(not options and not scope.weeks[monday], "本周已有待核对归属的食谱，请从每周任务确认。")
    c.permission(term.separate_week_tasks and planner == frappe.session.user and frappe.has_permission(c.WEEK,"create"),
                 "请由本周编排人创建周食谱。")
    if enabled():
        parent = _start(term, monday)
        c.require(frappe.db.get_value(SERVICE, parent, "workflow_state") == PLANNING, "请先核对本周总单的编排阶段。")
    return frappe.get_doc({"doctype": c.WEEK, "company": site.company, "custom_tjy_canteen": site.name,
                           "week_start": monday, "raw_material_warehouse": site.raw_warehouse,
                           "kitchen_warehouse": site.kitchen_warehouse}).insert().name



def _start_context(menu):
    from tongjianyun.canteen_ops.week_execution_scope import service_for_menu
    if not enabled():
        return None, None
    service = service_for_menu(menu)
    if service:
        if not frappe.has_permission(SERVICE, "read", doc=service.name):
            return None, None
        return service.name, None
    if not {"采购经办员", "童健云管理员"} & c.roles() or not frappe.has_permission(SERVICE, "create"):
        return None, None
    try:
        canteen, monday = _menu_scope(menu)
    except frappe.ValidationError:
        frappe.clear_last_message()
        return None, None
    terms = frappe.get_list(c.TERM, filters={"company": menu.company, "canteen": canteen, "docstatus": 1,
                            "from_date": ("<=", monday + timedelta(days=6)), "to_date": (">=", monday)},
                            pluck="name", limit=2)
    return None, (canteen, terms[0]) if len(terms) == 1 else None


@frappe.whitelist(methods=["GET"])
def menu_start_options(week_name):
    from tongjianyun.canteen_ops.week_execution_scope import get_scope
    menu = c.linked(c.WEEK, week_name)
    monday = getdate(menu.week_start)
    today = getdate()
    if menu.docstatus or not monday < today <= monday + timedelta(days=6):
        return None
    service, term = _start_context(menu)
    if service:
        if frappe.db.get_value(SERVICE, service, "service_mode") == "园外供餐":
            return None
        scope = get_scope(service)
        if scope["confirmed"] or not scope["can_edit"]:
            return None
        return {k: scope[k] for k in ("week_start", "suggested_start", "latest_start")}
    if term:
        if site_for_user(term[0]).service_mode == "园外供餐":
            return None
        latest = min(today, monday + timedelta(days=4))
        return dict(week_start=str(monday), suggested_start=str(latest), latest_start=str(latest))


@frappe.whitelist(methods=["POST"])
def confirm_menu_start(week_name, start_date):
    from tongjianyun.canteen_ops.week_execution_scope import confirm_start
    menu = c.linked(c.WEEK, week_name, "write")
    c.require(menu.docstatus == 0, "请从周总单确认已审核食谱的执行起始日。")
    c.lock_company(menu.company)
    service, term = _start_context(menu)
    c.permission(service or term, "请有周总单办理权限的经办员确认起始日。")
    if not service:
        service = prepare_week(term[0], menu.week_start, term[1])
    return confirm_start(service, start_date)

def sync(week, action):
    if not enabled():
        return
    canteen, monday = _menu_scope(week)
    menu, _ = WeekMenus(week.company, [monday], lock=True).match(canteen, monday)
    c.require(menu and menu.name == week.name, "请先在每周膳食任务中核对食谱归属。")
    parent = _parent(week.company, canteen, monday)
    if action == "送交食谱审核" and (not parent or frappe.db.get_value(SERVICE,parent,"workflow_state") == "准备中"):
        term = frappe.db.get_value(c.TASK, {"company":week.company, "canteen":canteen,"week_start":monday,
                                  "task_kind":"编排周食谱","docstatus":["<",2]}, "term_project")
        parent = _start(c.linked(c.TERM, term), monday)
    c.require(parent, "请先建立本周供餐总单。")
    _apply(parent, action)


def after_save(week, method=None):
    before = week.get_doc_before_save()
    if not before:
        return
    if week.docstatus == 1 and before.docstatus == 0:
        sync(week, "食谱审核通过")
    elif before.review_pending and not week.review_pending and week.docstatus == 0:
        sync(week, "撤回送审修改")
