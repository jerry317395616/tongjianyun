"""The working days and task deadlines shared by term preview, submission and progress."""

from datetime import timedelta
import json

import frappe
from frappe.utils import getdate

from tongjianyun.canteen_ops.common import TERM, dates, linked, permission

KINDS = ("食谱审核", "准备采购", "逐餐供餐与日结", "周核销")
DAY = timedelta(days=1)


OUTSIDE = ("供餐方菜单公示", "到园成品交接")


def build_weeks(start, end, holidays, *, separate=False, external=False):
    start, end = getdate(start), getdate(end)
    groups = {}
    for offset in range((end - start).days + 1):
        day = start + offset * DAY
        if day.weekday() < 5 and day not in holidays:
            monday = day - day.weekday() * DAY
            groups.setdefault(monday, []).append(day)
    weeks = {}
    for monday, days in groups.items():
        prep = days[0] - DAY
        while prep > start and (prep.weekday() >= 5 or prep in holidays):
            prep -= DAY
        prep = max(prep, start)
        if prep.weekday() >= 5 or prep in holidays:
            prep = days[0]
        due = dict(zip(KINDS, (prep, prep, days[-1], days[-1]), strict=True))
        if separate:
            due = dict(zip(OUTSIDE, (prep, days[-1]), strict=True)) if external else {"编排周食谱": prep, **due}
        weeks[monday] = {"days": days, "due": due}
    return weeks


def holidays_for(company, chosen, start, end):
    calendar = chosen or frappe.db.get_value("Company", company, "default_holiday_list")
    if not calendar:
        return []
    if chosen:
        linked("Holiday List", chosen)
    return frappe.get_all("Holiday", filters={"parenttype": "Holiday List", "parent": calendar,
                          "holiday_date": ["between", [start, end]]}, pluck="holiday_date")


def term_weeks(term):
    if term.get("service_holidays_snapshot"):
        holidays = json.loads(term.service_holidays_snapshot)
    else:
        holidays = holidays_for(term.company, term.get("service_holiday_list"), term.from_date, term.to_date)
    from tongjianyun.canteen_ops.outside_meals import external
    return build_weeks(term.from_date, term.to_date, {getdate(day) for day in holidays},
                       separate=term.get("separate_week_tasks"), external=external(term.canteen))


def off_service_day(site, day):
    """A missing menu is not a closure. Only classify the already scoped site and date."""
    terms = frappe.get_all(
        TERM, filters={"company": site.company, "canteen": site.name, "docstatus": 1,
                       "from_date": ["<=", day], "to_date": [">=", day]},
        fields=["service_holidays_snapshot", "service_holiday_list"], limit=2,
    )
    if len(terms) != 1:
        return False
    term = terms[0]
    if term.service_holidays_snapshot:
        holidays = json.loads(term.service_holidays_snapshot)
    else:
        # Older projects may not have a frozen snapshot. Do not expose a restricted list.
        calendar = term.service_holiday_list
        if calendar and not frappe.has_permission("Holiday List", "read", doc=calendar):
            return False
        holidays = holidays_for(site.company, calendar, day, day)
    return not build_weeks(day, day, {getdate(d) for d in holidays})


def validate_week_owners(term):
    from tongjianyun.canteen_ops.common import WEEK, require
    from tongjianyun.canteen_ops.outside_meals import external
    if not external(term.canteen):
        require(term.menu_reviewer and term.menu_reviewer != term.responsible_user, "园内供餐请选择一位与项目负责人不同的食谱审核人。")
        from tongjianyun.canteen_ops.menu_workflow import enabled
        if enabled():
            for user, role in ((term.responsible_user, "保健与食品安全员"), (term.menu_reviewer, "园务负责人")):
                require({role, "童健云管理员"}.intersection(frappe.get_roles(user)), f"本周供餐已启用，请为 {user} 配置「{role}」岗位。")
        for user, action in ((term.responsible_user, "write"), (term.menu_reviewer, "submit")):
            require(frappe.db.get_value("User", user, "enabled") and frappe.has_permission(WEEK, action, user=user),
                    "编排人需要周食谱编辑权限，审核人需要周食谱提交权限，两个账号均须启用。")


def freeze_calendar(term, method=None):
    from tongjianyun.canteen_ops.term_assignments import validate_project

    validate_project(term)
    term.separate_week_tasks = 1
    holidays = holidays_for(term.company, term.service_holiday_list, term.from_date, term.to_date)
    term.service_holidays_snapshot = json.dumps(sorted(map(str, holidays)))
    if not term_weeks(term):
        frappe.throw("所选学期没有供餐日，请核对学期日期和停餐日历。")


@frappe.whitelist(methods=["GET"])
def preview(company, from_date, to_date, holiday_list=None, canteen=None):
    permission(frappe.has_permission(TERM, "read") or frappe.has_permission(TERM, "create"))
    linked("Company", company)
    dates(from_date, to_date)
    holidays = holidays_for(company, holiday_list, from_date, to_date)
    from tongjianyun.canteen_ops.common import CANTEEN, require
    site = linked(CANTEEN, canteen) if canteen else None
    require(not site or site.company == company, "请核对园所和食堂。")
    weeks = build_weeks(from_date, to_date, {getdate(day) for day in holidays}, separate=True,
                        external=bool(site and site.service_mode == "园外供餐"))
    return {"canteen_title": site.canteen_name if site else None,
            "weeks": [{"monday": monday, "first": data["days"][0], "last": data["days"][-1], "days": data["days"],
                       "steps": [{"kind": k, "due": due} for k, due in data["due"].items()]}
                      for monday, data in weeks.items()]}
