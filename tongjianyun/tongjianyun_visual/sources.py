"""Scoped, read-only inputs from HR, Education and kitchen documents."""

from collections import Counter, defaultdict
from datetime import datetime, timedelta

import frappe
from frappe.utils import getdate, get_time

from tongjianyun import student_presence as presence
from tongjianyun.canteen_ops import common as c, meal_operations as ops
from . import rules as r


def days(first, last):
    return [first + timedelta(days=i) for i in range((last - first).days + 1)]


def span(row, day):
    return (not row.start_date or getdate(row.start_date) <= day) and (
        not row.end_date or getdate(row.end_date) >= day
    )


def employed(person, day):
    return bool(
        person
        and (not person.date_of_joining or getdate(person.date_of_joining) <= day)
        and (not person.relieving_date or getdate(person.relieving_date) >= day)
    )


def staff_inputs(ctx, cfg, people, first, last):
    """An explicit assignment takes priority over defaults. Multiple shifts need human review."""
    if not people:
        return {}
    filters = dict(company=ctx.co, employee=["in", list(people)], docstatus=1)
    shifts = defaultdict(list)
    refs = {p.default_shift for p in people.values() if p.default_shift}
    for row in frappe.get_all(
        "Shift Assignment",
        filters=dict(**filters, start_date=["<=", last], status="Active"),
        fields="name employee start_date end_date shift_type modified".split(),
        order_by="name",
    ):
        if not row.end_date or getdate(row.end_date) >= first:
            shifts[row.employee].append(row)
            refs.add(row.shift_type)
    types = (
        {
            t.name: t
            for t in frappe.get_all(
                "Shift Type",
                filters=dict(name=["in", list(refs)]),
                fields="name start_time end_time holiday_list".split(),
            )
        }
        if refs
        else {}
    )
    leave = defaultdict(list)
    for row in frappe.get_all(
        "Leave Application",
        filters=dict(**filters, status="Approved", from_date=["<=", last], to_date=[">=", first]),
        fields="name employee from_date to_date half_day half_day_date modified".split(),
        order_by="name",
    ):
        leave[row.employee].append(row)
    default = frappe.db.get_value("Company", ctx.co, "default_holiday_list")
    calendars = {p.holiday_list or default for p in people.values()} | {
        t.holiday_list for t in types.values()
    }
    calendars.discard(None)
    calendars.discard("")
    holidays = (
        {
            (h.parent, getdate(h.holiday_date))
            for h in frappe.get_all(
                "Holiday",
                filters=dict(
                    parenttype="Holiday List",
                    parent=["in", list(calendars)],
                    holiday_date=["between", [first, last]],
                ),
                fields=["parent", "holiday_date"],
            )
        }
        if calendars
        else set()
    )
    out = {}
    for day in days(first, last):
        for emp, p in people.items():
            if not employed(p, day):
                continue
            matches = [s for s in shifts[emp] if span(s, day)]
            ref = matches[0].shift_type if matches else p.default_shift
            st = types.get(ref)
            holiday = ((st and st.holiday_list) or p.holiday_list or default, day) in holidays
            window = None
            conflict = len(matches) > 1 or bool(ref and not st)
            label = "未排班"
            if holiday and not matches:
                label = "休息日"
            elif st:
                window = r.shift_window(
                    day, get_time(st.start_time).strftime("%H:%M"), get_time(st.end_time).strftime("%H:%M")
                )
                conflict = conflict or not window
                label = ref
            elif not ref and cfg["fallback"] and day.isoweekday() in cfg["weekdays"]:
                window = r.shift_window(day, cfg["start"], cfg["end"])
                label = "核验默认班"
            off = [x for x in leave[emp] if getdate(x.from_date) <= day <= getdate(x.to_date)]
            partial = any(
                x.half_day and (not x.half_day_date or getdate(x.half_day_date) == day) for x in off
            )
            out[emp, day] = frappe._dict(
                window=window,
                label=label,
                conflict=bool(conflict),
                leave=bool(off),
                partial=partial,
                fingerprint=[(x.name, x.modified) for x in matches + off],
            )
    return out


def forecasts(groups, first, last):
    """Only totals leave this boundary. No pupil identifiers, facial data or attendance writes."""
    if not groups:
        return {}
    people = presence.rows(
        "Student",
        {presence.FIELD: ["in", list(groups)], "enabled": 1, "alumni": 0},
        f"name {presence.FIELD} enabled alumni docstatus joining_date date_of_leaving",
    )
    mapping = {s.name: s.get(presence.FIELD) for s in people if s.get(presence.FIELD) in groups}
    absent = defaultdict(set)
    for row in presence.leaves(mapping, first, last):
        if presence.deducts(row):
            for d in days(max(first, getdate(row.from_date)), min(last, getdate(row.to_date))):
                absent[d].add(row.student)
    out = Counter()
    for day in days(first, last):
        for student in people:
            if (
                student.name in mapping
                and student.name not in absent[day]
                and presence.population._active(student, day)
            ):
                out[day, mapping[student.name]] += 1
    return out


def feedback(ctx, groups, first, last):
    reports = defaultdict(list)
    if groups:
        for row in frappe.get_all(
            ops.FEEDBACK,
            filters=dict(
                **ctx.filters,
                docstatus=1,
                student_group=["in", list(groups)],
                service_date=["between", [first, last]],
            ),
            fields="name student_group service_date meal_type attendance modified meal_week".split(),
            order_by="name",
        ):
            if row.meal_type in r.SLOTS:
                reports[getdate(row.service_date), row.student_group, row.meal_type].append(row)
    return reports


def kitchen(ctx, first, last):
    """A kitchen total is a comparator only when the complete canteen may be inspected."""
    if ctx.allowed or not ctx.meals or not ctx.get("kitchen"):
        return {}
    existing = frappe.get_all(
        c.DAY,
        filters=dict(company=ctx.co, meal_date=["between", [first, last]], docstatus=["<", 2]),
        fields=["name", "meal_week", "meal_date"],
    )
    if not existing:
        return {}
    weeks = set(
        frappe.get_all(
            c.WEEK,
            filters=dict(
                company=ctx.co,
                custom_tjy_canteen=ctx.id,
                name=["in", list({d.meal_week for d in existing})],
                docstatus=["<", 2],
            ),
            pluck="name",
        )
    )
    dates = {d.name: getdate(d.meal_date) for d in existing if d.meal_week in weeks}
    if not dates:
        return {}
    result = {}
    for row in frappe.get_all(
        frappe.get_meta(c.DAY).get_field("meals").options,
        filters=dict(parent=["in", list(dates)], parenttype=c.DAY, parentfield="meals"),
        fields="parent meal_type planned_headcount actual_confirmed actual_headcount".split(),
    ):
        key = (dates[row.parent], row.meal_type)
        result[key] = (
            dict(plan=row.planned_headcount, actual=row.actual_headcount if row.actual_confirmed else None)
            if key not in result
            else {}
        )
    return result


def window(day, t):
    start = datetime.combine(day, get_time(t["start"]))
    return start, start + timedelta(minutes=t["duration"])
