"""Read and install the school calendar supplied for the Lintong kindergarten."""

from datetime import date

import frappe
from frappe.utils import add_months, get_first_day, get_last_day, getdate


CONFIG_KEY = "tongjianyun_lintong_education"


def read_calendar(settings):
    if not isinstance(settings, dict) or not isinstance(settings.get("terms", []), list):
        frappe.throw("请核对本园校历配置。")
    year = _period(settings.get("year"), "学年")
    if not isinstance(settings.get("calendar_source"), str) or not settings["calendar_source"].strip():
        frappe.throw("请填写本园校历来源。")
    terms = sorted((_period(row, "学期") for row in settings.get("terms", [])), key=lambda row: row.start)
    names = set()
    previous_end = None
    for term in terms:
        if term.name in names or (previous_end and term.start <= previous_end):
            frappe.throw("本园学期名称和日期范围须唯一。")
        if term.start < year.start or term.end > year.end:
            frappe.throw(f"{term.name}的日期须在学年范围内。")
        names.add(term.name)
        previous_end = term.end
    return year, terms


def _period(values, label):
    if not isinstance(values, dict) or not isinstance(values.get("name"), str) or not values["name"].strip():
        frappe.throw(f"请填写本园{label}名称和起止日期。")
    start = _date(values.get("start_date"), f"{label}开始日期")
    end = _date(values.get("end_date"), f"{label}结束日期")
    if start > end:
        frappe.throw(f"{label}结束日期须在开始日期之后。")
    return frappe._dict(name=values["name"].strip(), start=start, end=end, settings=values)


def _date(value, label):
    try:
        return date.fromisoformat(value)
    except (TypeError, ValueError):
        frappe.throw(f"请填写有效的{label}。")


def ensure_periods(school, year, terms):
    academic_year = _ensure_period(
        "Academic Year", school, year, "year_start_date", "year_end_date",
        {"academic_year_name": f"{school} · {year.name}"},
    )
    academic_terms = [
        _ensure_period(
            "Academic Term", school, term, "term_start_date", "term_end_date",
            {"academic_year": academic_year, "term_name": term.name},
        )
        for term in terms
    ]
    return academic_year, academic_terms


def _ensure_period(doctype, school, period, start_field, end_field, details):
    rows = frappe.get_all(
        doctype,
        filters={start_field: ["<=", period.end], end_field: [">=", period.start], "docstatus": ["<", 2]},
        or_filters=[["company", "=", school], ["company", "is", "not set"]],
        fields=["name", start_field, end_field, *(["academic_year"] if "academic_year" in details else [])],
    )
    if rows:
        if len(rows) == 1:
            existing = rows[0]
            same_dates = getdate(existing[start_field]) == period.start and getdate(existing[end_field]) == period.end
            if same_dates and existing.get("academic_year") == details.get("academic_year"):
                return existing.name
        frappe.throw(f"{period.name}与本园已有学年或学期的日期重叠，请核对校历。")
    return frappe.get_doc({
        "doctype": doctype,
        "company": school,
        start_field: period.start,
        end_field: period.end,
        **details,
    }).insert(ignore_permissions=True).name


def tuition_schedule(period):
    values = period.settings.get("tuition")
    if not isinstance(values, dict):
        frappe.throw(f"请提供{period.name}的保教费首期日期和应收月数。")
    first_date = _date(values.get("first_date"), "保教费首期日期")
    months = values.get("months")
    if type(months) is not int or not 1 <= months <= 12:
        frappe.throw(f"请填写{period.name}的有效保教费应收月数。")
    if get_last_day(first_date) < period.start or get_first_day(add_months(first_date, months - 1)) > period.end:
        frappe.throw(f"{period.name}的保教费收费月份须落在该学期内。")
    return first_date, months


def meal_schedules(period):
    values = period.settings.get("meals")
    if not isinstance(values, dict) or not values:
        frappe.throw(f"请提供{period.name}有供餐月份的到期日期和计划供餐天数。")
    result = []
    for month, schedule in sorted(values.items()):
        first = _date(f"{month}-01", "伙食费月份")
        last = get_last_day(first)
        serving_days = schedule.get("serving_days") if isinstance(schedule, dict) else None
        school_days = (min(last, period.end) - max(first, period.start)).days + 1
        if type(serving_days) is not int or not 1 <= serving_days <= school_days:
            frappe.throw(f"请核对{month}的计划供餐天数和学期范围。")
        result.append((month, _date(schedule.get("due_date"), f"{month}伙食费到期日期"), serving_days))
    return result
