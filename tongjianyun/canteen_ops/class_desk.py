"""Restricted class desk for teachers with link-only access to canteens."""
import frappe
from frappe.utils import getdate

from tongjianyun.business_admin import allowed_companies
from tongjianyun.business_roles import TEACHER
from tongjianyun.canteen_ops import common as c, home_tasks, meal_operations as ops

BATCH = "Student Batch Name"


def enabled():
    return (TEACHER in c.roles() and not frappe.has_permission(c.CANTEEN, "read")
            and frappe.has_permission(c.CANTEEN, "select") and not c.restricted_supplier())


def sites():
    c.permission(enabled())
    allowed_sites = c.allowed_values(c.CANTEEN)
    result = []
    for company in sorted(allowed_companies() & c.allowed_values("Company")):
        filters = {"company": company, "disabled": 0}
        if allowed_sites:
            filters["name"] = ("in", sorted(allowed_sites))
        # Link permission provides only name and title. No manager or warehouse data.
        for row in frappe.get_list(c.CANTEEN, filters=filters, fields=["name", "canteen_name"],
                                   order_by="name", limit_page_length=0):
            result.append(frappe._dict(company=company, name=row.name, canteen_name=row.canteen_name,
                                      class_only=True))
    return result


def site_for_user(canteen):
    site = next((s for s in sites() if s.name == canteen), None)
    c.permission(site)
    return site


def classes(site, day):
    # Same explicit assignment boundary as meal_operations.scope_links.
    assigned = c.allowed_values(BATCH)
    if not assigned or site.company not in allowed_companies():
        return []
    rows = frappe.get_all(BATCH, filters={"company": site.company, "name": ["in", sorted(assigned)], "disabled": 0},
                          fields=["name", "start_date", "end_date"], order_by="name")
    return [r.name for r in rows if (not r.start_date or getdate(r.start_date) <= day)
            and (not r.end_date or getdate(r.end_date) >= day)]


def _attendance_summary(site, selected, today):
    if selected > getdate(today) or not frappe.has_permission("Student", "read"):
        return ""
    from tongjianyun.canteen_ops import briefing, school_briefing

    board = briefing.Brief(site, "school", selected)
    groups, roster = school_briefing._roster(board)
    if not roster:
        return "未见当日在册学生，请核对归班资料"
    off_day = school_briefing.term_schedule.off_service_day(site, selected)
    school_briefing._attendance(board, groups, roster, off_day)
    unknown = board.facts.get("学生考勤缺失或待核对")
    if unknown is None:
        return f"在册 {len(roster)} 人 · 当日无供餐点名任务" if board.facts.get("无供餐免点名班级") else ""
    parts = [f"在册 {len(roster)} 人"]
    if "点名出勤" in board.facts:
        parts.append(f"出勤 {board.facts['点名出勤']} 人")
    parts.append(f"待核对 {unknown} 人" if unknown else "点名已核齐")
    return " · ".join(parts)


def dashboard(company, canteen, selected, today, dates):
    from tongjianyun.canteen_ops import briefing

    options = sites()
    choices = list(dict.fromkeys(s.company for s in options))
    if company:
        c.permission(company in choices)
    site = next((s for s in options if (not canteen or s.name == canteen) and (not company or s.company == company)), None)
    if canteen:
        c.permission(site)
    result = dict(sites=options, companies=choices, class_only=True, queue_scope="canteen", today=today,
                  date=str(selected), company=site.company if site else None, canteen=site.name if site else None,
                  rows=[], todos=[], waiting=[], completed=[], roles=["班级教师"], days=[dict(date=d) for d in dates],
                  class_actions=[], class_note="请联系管理员核对园所和食堂授权。")
    if not site:
        return result
    groups = classes(site, selected)
    if not groups:
        result["class_note"] = "当前日期没有已授权的有效班级，请联系管理员核对班级权限和有效期。"
        return result
    result["class_note"] = "当前班级 · " + "、".join(groups)
    result["topics"] = {k: v for k, v in briefing.options().items() if k in ("today", "school")}
    scope = dict(company=site.company, canteen=site.name, service_date=str(selected))
    queue = home_tasks.WorkQueue(today)
    for dt, label in ((ops.FEEDBACK, "进餐反馈"), (ops.HANDOVER, "特殊餐交接")):
        if not frappe.has_permission(dt, "read"):
            continue
        filters = {**scope, "student_group": ["in", groups], "docstatus": ("<", 2)}
        if selected <= getdate(today) and frappe.has_permission(dt, "create"):
            defaults = dict(scope)
            if len(groups) == 1:
                defaults["student_group"] = groups[0]
            result["class_actions"].append(dict(kind="opening-new", doctype=dt, label="登记" + label, defaults=defaults))
        result["class_actions"].append(dict(kind="list", doctype=dt, label="查看" + label, filters=filters))
        for r in home_tasks.visible(dt, filters, ("name", "student_group", "meal_type", "docstatus", "modified")):
            title = f"{r.student_group} · {r.meal_type} · {label}"
            if r.docstatus == 1:
                result["completed"].append(dict(title=title, at=str(r.modified), status="已提交",
                                                action=home_tasks.form(dt, r.name, "查看")))
            elif frappe.has_permission(dt, "write", doc=r.name):
                queue.add((dt, r.name), title, home_tasks.form(dt, r.name, "继续填写"),
                          detail=f"{selected} · {r.name}", date=selected, group="school")
    if frappe.has_permission("Student Attendance", "read"):
        summary = _attendance_summary(site, selected, today)
        if summary:
            result["class_note"] += " · " + summary
        result["class_actions"].insert(0, dict(kind="list", doctype="Student Attendance", label="核对班级考勤",
            filters={"date": str(selected), "student_batch": ["in", groups], "docstatus": ["<", 2]}))
    from tongjianyun.tongjianyun_intelligence.records import reminders
    reminders(queue, site)
    result.update(queue.result())
    result["completed"].sort(key=lambda row: row["at"], reverse=True)
    return result
