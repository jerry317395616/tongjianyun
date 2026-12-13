"""Read-only business records shown on the weekly meal task form."""

from collections import defaultdict

import frappe
from frappe.utils import getdate

from tongjianyun.canteen_ops.common import CANTEEN, DAY, TASK, TERM, WEEK, linked
from tongjianyun.canteen_ops.task_menus import _menu_context
from tongjianyun.canteen_ops.term_projects import _covered_by_stock
from tongjianyun.canteen_ops.term_schedule import term_weeks


def _readable(doctype, name):
    return bool(name and frappe.has_permission(doctype, "read", doc=name))


def _service_days(task, term, menu):
    if not term:
        return {"restricted": True}
    dates = term_weeks(term).get(getdate(task.week_start), {}).get("days", [])
    if menu.get("docstatus") == 1:
        from tongjianyun.canteen_ops.service_calendar import task_dates
        dates = sorted(task_dates(frappe.get_doc(WEEK, menu["menu"]), dates))
    records = defaultdict(list)
    if dates and menu["state"] == "linked":
        for row in frappe.get_all(DAY, filters={"company": task.company, "meal_week": menu["menu"],
                "meal_date": ["in", dates], "docstatus": ["<", 2]}, fields=["name", "meal_date", "docstatus"],
                order_by="meal_date asc, name asc"):
            record = {"name": row.name, "submitted": row.docstatus == 1} if _readable(DAY, row.name) else None
            records[getdate(row.meal_date)].append(record)
    days = []
    for date in dates:
        found = records[date]
        if menu["state"] == "restricted" or None in found:
            days.append({"date": str(date), "status": "无查看权限"})
        elif len(found) > 1:
            days.append({"date": str(date), "status": "记录待核对"})
        elif found:
            days.append({"date": str(date), "status": "已日结" if found[0]["submitted"] else "待日结",
                         "record": found[0]["name"]})
        else:
            days.append({"date": str(date), "status": "待建档" if menu.get("docstatus") == 1 else "待食谱就绪"})
    return {"days": days}


def _procurement(task, week):
    if week.docstatus != 1:
        if week.review_pending:
            ready = week.stock_reviewed and week.requirement_weight_basis == "采购毛重"
            return {"status": "已核对，待发布" if ready else "待核对采购需求"}
        return {"status": "待食谱审核"}
    if week.material_request:
        from tongjianyun.canteen_ops.procurement_state import request_states

        states = request_states(task.company, [week.material_request])
        complete, status = states.get(week.material_request, (False, "采购申请待核对"))
        visible = week.material_request in states and _readable("Material Request", week.material_request)
        result = dict(status=status, complete=complete, request=week.material_request if visible else None)
        if visible and not complete:
            from tongjianyun.canteen_ops.request_progress import detail
            stage = detail(week.material_request)
            if stage and stage["group"] == "active":
                result.update(status=stage["stage"], next_step=stage["next_step"],
                              inquiry=stage["links"]["inquiry"], pending_rows=stage["pending_rows"])
        return result
    from tongjianyun.canteen_ops.service_calendar import confirmed_suspension_dates
    if _covered_by_stock(week.procurement_snapshot) or confirmed_suspension_dates(week):
        return {"status": "无需采购", "complete": True}
    return {"status": "待生成申请"}


@frappe.whitelist(methods=["GET"])
def get_context(task):
    doc = linked(TASK, task)
    term = frappe.get_doc(TERM, doc.term_project) if _readable(TERM, doc.term_project) else None
    site_name = frappe.db.get_value(CANTEEN, doc.canteen, "canteen_name") if _readable(CANTEEN, doc.canteen) else None
    from tongjianyun.canteen_ops import outside_meals
    if outside_meals.external(doc.canteen):
        pub, expected, accepted = outside_meals.evidence(doc.company, doc.canteen, monday=getdate(doc.week_start))
        return {"external": True, "separate":bool(frappe.db.get_value(TERM,doc.term_project,"separate_week_tasks")), "menu": {"state": "outside"}, "publication": pub.name if pub and pub.has_permission("read") else None,
                "published":bool(pub), "can_publish":frappe.has_permission(outside_meals.PUBLIC,"create"),
                "total":len(expected), "accepted":len(expected & accepted), "canteen_title":site_name,
                "term_title":term.project_title if term else None}
    menu = _menu_context(doc)
    result = {"menu": menu, "canteen_title": site_name, "term_title": term.project_title if term else None}
    result["separate"] = bool(frappe.db.get_value(TERM, doc.term_project, "separate_week_tasks"))
    if menu["state"] == "linked" and result["separate"] and not menu["docstatus"]:
        from tongjianyun.canteen_ops.menu_handoff import context
        result["handoff"] = context(frappe.get_doc(WEEK, menu["menu"]))
    if doc.task_kind == "逐餐供餐与日结":
        result["service"] = _service_days(doc, term, menu)
    elif menu["state"] == "linked" and doc.task_kind in ("准备采购", "周核销"):
        week = frappe.get_doc(WEEK, menu["menu"])
        if doc.task_kind == "准备采购":
            result["procurement"] = _procurement(doc, week)
        else:
            result["reconciled_at"] = week.kitchen_reconciled_at if week.kitchen_reconciled else None
    return result
