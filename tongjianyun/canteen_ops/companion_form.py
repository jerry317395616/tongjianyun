"""Permission-scoped context for the meal companion form."""

import frappe
from frappe.utils import cint, getdate

from tongjianyun.canteen_ops import common as c
from tongjianyun.canteen_ops.meal_operations import DELIVERY as HANDOVER
from tongjianyun.canteen_ops.safety import finding_key
from tongjianyun.meal_adjustments import get_effective_meals


@frappe.whitelist()
@frappe.validate_and_sanitize_search_inputs
def search_sources(doctype, txt, searchfield, start, page_len, filters=None):
    c.permission(frappe.has_permission(c.COMPANION, "read"))
    c.require(doctype in (c.DAY, HANDOVER), "请选择陪餐的供餐来源。")
    scope = frappe._dict(frappe.parse_json(filters) or {})
    conditions = {"company": scope.company} if scope.company else {}
    if doctype == HANDOVER:
        date = "service_date"
        fields = ["name", date, "meal_type", "supplier"]
        conditions.update(docstatus=1, result="接收")
        if scope.canteen:
            conditions["canteen"] = scope.canteen
    else:
        date = "meal_date"
        fields = ["name", date, "company"]
        conditions["docstatus"] = ["<", 2]
        if scope.canteen:
            site = c.linked(c.CANTEEN, scope.canteen)
            if scope.company and site.company != scope.company:
                return []
            conditions["company"] = site.company
            if site.kitchen_warehouse:
                conditions["kitchen_warehouse"] = site.kitchen_warehouse
    matches = [[field, "like", "%" + txt + "%"] for field in fields] if txt else None
    rows = frappe.get_list(doctype, filters=conditions, or_filters=matches, fields=fields,
                           limit_start=max(0, cint(start)), limit_page_length=min(50, max(1, cint(page_len))),
                           order_by=f"{date} desc, name asc", as_list=True)
    return [[str(value or "") for value in row] for row in rows]


@frappe.whitelist(methods=["GET"])
def source_context(meal_day=None, external_handover=None, canteen=None):
    c.permission(frappe.has_permission(c.COMPANION, "read"))
    c.require(bool(meal_day) != bool(external_handover), "请选择一份厨房执行单或到园交接单。")
    if external_handover:
        source = c.submitted(c.linked(HANDOVER, external_handover))
        c.require(source.result == "接收", "请选择已确认接收的到园交接单。")
        site = c.company_doc(source, c.CANTEEN, source.canteen)
        return {"company": source.company, "canteen": site.name, "date": source.service_date,
                "meals": [source.meal_type]}

    day = c.linked(c.DAY, meal_day)
    c.require(day.docstatus != 2, "请选择有效的厨房执行单。")
    week = c.submitted(c.company_doc(day, c.WEEK, day.meal_week))
    site = c.canteen_for_week(week, week.get("custom_tjy_canteen") or canteen)
    planned = {r.meal_type for r in get_effective_meals(week)
               if getdate(r.meal_date) == getdate(day.meal_date) and r.production_plan}
    meals = [r.meal_type for r in day.meals
             if r.meal_type in planned and r.actual_confirmed and cint(r.actual_headcount) > 0]
    return {"company": day.company, "canteen": site.name, "date": day.meal_date, "meals": meals}


@frappe.whitelist(methods=["GET"])
def follow_up(name):
    doc = c.linked(c.COMPANION, name)
    if doc.docstatus != 1 or doc.evaluation not in ("需改进", "发现食品安全问题"):
        return {}
    if not frappe.has_permission(c.FINDING, "read"):
        return {}
    rows = frappe.get_list(c.FINDING, filters={"company": doc.company, "canteen": doc.canteen,
                           "source_type": c.COMPANION, "source": doc.name},
                           fields=["name", "progress"], order_by="creation desc")
    if rows or not frappe.has_permission(c.FINDING, "create"):
        return {"records": rows}
    from tongjianyun.canteen_ops.reports import Context
    scope = Context({"company": doc.company, "canteen": doc.canteen})
    if scope.sites and scope.can_audit("食品安全"):
        return {"key": finding_key("陪餐反馈待整改", doc.name)}
    return {}
