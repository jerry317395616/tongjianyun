"""Detect education records that prevent an authorized school from planning meals."""

from collections import defaultdict
from datetime import timedelta

import frappe
from frappe.utils import getdate

from tongjianyun import meal_planning, meal_population as population
from tongjianyun.canteen_ops import common, home_tasks
from tongjianyun.canteen_ops.service_calendar import scheduled_dates
from tongjianyun.canteen_ops.term_schedule import term_weeks


YEAR, TERM, CLASS, STUDENT = "Academic Year", "Academic Term", "Student Batch Name", "Student"


def _targets(site, today):
    """Include current and future serving dates for the workbench queue."""
    monday = today - timedelta(days=today.weekday())
    upcoming = monday + timedelta(days=11)
    with_menu = set()
    for row in home_tasks.scoped_weeks(site):
        start = getdate(row.week_start)
        if start < monday or not frappe.has_permission(common.WEEK, "read", doc=row.name):
            continue
        with_menu.add(start)
        if row.docstatus == 0:
            week = frappe.get_doc(common.WEEK, row.name)
            active = max(today, meal_planning.online_start(week))
            for day in sorted(scheduled_dates(week)):
                if day >= active:
                    yield day, week.academic_year, week.academic_term, week.name

    projects = home_tasks.visible(common.TERM, {
        "company": site.company, "canteen": site.name, "docstatus": 1,
        "from_date": ("<=", upcoming), "to_date": (">=", today),
    })
    for project in projects:
        for week, schedule in term_weeks(frappe.get_doc(common.TERM, project.name)).items():
            if week not in with_menu:
                for day in schedule["days"]:
                    if today <= day <= upcoming:
                        yield day, None, None, None


def _problem(check, fallback="roster_links"):
    # Avoid leaking a probe's validation popup into the successful workbench response.
    before = len(frappe.local.message_log or [])
    try:
        check()
    except population.PopulationProblem as problem:
        return problem
    except frappe.ValidationError:
        return population.PopulationProblem(fallback, "教育资料存在日期或归属问题，请由学籍经办核对。")
    finally:
        if frappe.local.message_log:
            del frappe.local.message_log[before:]


def _action(doctype, label, defaults=None, name=None):
    if defaults is not None and frappe.has_permission(doctype, "create"):
        return dict(kind="opening-new", doctype=doctype, defaults=defaults, label=label)
    if name and frappe.has_permission(doctype, "read", doc=name):
        return home_tasks.form(doctype, name, label)
    if frappe.has_permission(doctype, "read"):
        return dict(kind="list", doctype=doctype, label=label if defaults is None and not name else "查看资料")
    return dict(kind="reason", label="查看办理说明", reason="请联系本园学籍经办或有教育资料权限的管理员处理。")


def _work_item(company, code, year, week):
    if code == "missing_year":
        return "补建供餐学年", "先设置覆盖供餐日的学年，再在该学年下设置学期。", _action(YEAR, "新建学年", {"company": company})
    if code == "missing_term":
        return "补建供餐学期", "在对应学年下设置能够覆盖实际供餐日的学期。", _action(
            TERM, "新建学期", {"company": company, "academic_year": year},
        )
    if code in ("selected_year", "selected_term"):
        return "核对周食谱的学年学期", "周食谱当前选项未覆盖供餐日，请核对所属园所和起止日期。", _action(
            common.WEEK, "打开周食谱", name=week,
        )
    if code in ("overlap_year", "overlap_term"):
        is_year = code == "overlap_year"
        label = "学年" if is_year else "学期"
        return f"核对{label}的重叠日期", "同一供餐日匹配了多条记录，请核对日期和园所归属。", _action(
            YEAR if is_year else TERM, f"查看{label}",
        )
    if code == "invalid_period":
        return "核对教育学年学期", "请由学籍经办核对教育资料的起止日期和园所归属。", _action(YEAR, "查看学年")
    if code == "empty_classes":
        return "建立本园班级", "本园还没有启用班级，请建立班级并设置适用日期。", _action(CLASS, "新建班级", {"company": company})
    if code == "class_dates":
        return "核对供餐班级", "请核对班级启用状态、起止日期及学生归班。", _action(CLASS, "查看班级")
    if code == "empty_roster":
        return "维护有效在册学生", "所列供餐日没有有效在册学生，请核对在读班级及实际入退园日期。", _action(STUDENT, "查看学生名册")
    return "核对学生归班资料", "请由学籍经办核对未归班、班级园所归属或入退园日期。", _action(STUDENT, "查看学生名册")


def _describe_dates(days):
    dates = sorted(days)
    shown = "、".join(str(day) for day in dates[:2])
    return shown if len(dates) <= 2 else f"{shown} 等 {len(dates)} 个供餐日"


def work_for_school(company, sites, today):
    if not all(frappe.db.exists("DocType", dt, cache=True) for dt in (YEAR, TERM)):
        return []
    targets = defaultdict(set)
    for site in sites:
        for day, year, term, week in _targets(site, getdate(today)):
            targets[day, year, term, week].add(site.name)
    if not targets:
        return []

    periods = population.education_periods()
    roster_available = all(frappe.db.exists("DocType", dt, cache=True) for dt in (CLASS, STUDENT))
    roster_problem = None
    if roster_available:
        batches = population._batches()
        students = []

        def load_students():
            students.extend(population._students())

        roster_problem = _problem(load_students)
        has_classes = any(row.get("company") == company and not population._flag(row.get("disabled")) for row in batches)

    problems = defaultdict(set)
    school_sites = set()
    for (day, year, term, week), affected_sites in sorted(targets.items(), key=lambda item: item[0][0]):
        school_sites.update(affected_sites)
        issue = _problem(lambda: population._period(company, day, year, term, periods=periods), "invalid_period")
        if issue:
            subject = week if issue.code.startswith("selected_") else None
            problems[issue.code, issue.academic_year, subject].add(day)

    # Roster readiness can be checked independently while a school is awaiting its academic calendar.
    if roster_available:
        for day in sorted({key[0] for key in targets}):
            if not has_classes:
                problems["empty_classes", None, None].add(day)
            issue = roster_problem or _problem(lambda: population._roster(company, day, students, batches))
            if issue:
                problems[issue.code, None, None].add(day)

    order = {"missing_year": 1, "overlap_year": 1, "selected_year": 1,
             "missing_term": 2, "overlap_term": 2, "selected_term": 2, "empty_classes": 3, "class_dates": 3}
    queue = home_tasks.WorkQueue(today)
    for (code, year, week), days in problems.items():
        title, detail, action = _work_item(company, code, year, week)
        dates = _describe_dates(days)
        queue.add((code, year, week), title, action, date=min(days), priority=order.get(code, 4),
                  detail=f"{dates} · {detail}",
                  context=dict(title="供餐资料待补", rows=[["园所", company], ["受影响供餐日", dates]]))
    canteen = next(site.name for site in sites if site.name in school_sites)
    rows = queue.result()["todos"]
    for row in rows:
        row.update(canteen=canteen)
        row["action"].update(company=company, canteen=canteen)
    return rows
