"""Shared Education day-level evidence. Callers must scope batches and students first."""

from collections import defaultdict

import frappe
from frappe.utils import cint, getdate

from tongjianyun import meal_population as population

LEAVE = "Student Leave Application"
ATTENDANCE = "Student Attendance"
BATCH = "Student Batch Name"
FIELD = population.STUDENT_BATCH_FIELD
LABELS = {"Present": "出勤", "Absent": "缺勤", "Leave": "请假", "On Leave": "请假"}


def rows(dt, filters, fields):
    return frappe.get_all(dt, filters=filters, fields=fields.split(), limit_page_length=0, order_by="name asc")


def covers(batch, day):
    return (
        not batch.disabled
        and (not batch.start_date or getdate(batch.start_date) <= day)
        and (not batch.end_date or getdate(batch.end_date) >= day)
    )


def roster(companies, day, selected=None):
    if not companies:
        return {}, {}
    batches = {
        b.name: b
        for b in rows(
            BATCH,
            {"company": ["in", list(companies)], "disabled": 0},
            "name batch_name company disabled start_date end_date",
        )
        if covers(b, day) and (not selected or b.name == selected)
    }
    if not batches:
        return {}, {}
    students = rows(
        "Student",
        {FIELD: ["in", list(batches)], "enabled": 1, "alumni": 0},
        f"name student_name {FIELD} enabled alumni docstatus joining_date date_of_leaving",
    )
    return batches, {s.name: s for s in students if s.get(FIELD) in batches and population._active(s, day)}


def _records(dt, roster_map, first, last):
    """Accept only same-batch evidence. Course records need an unambiguous schedule link."""
    if not roster_map:
        return []
    filters = {"student": ["in", list(roster_map)], "docstatus": 1}
    fields = "name student student_batch subject_schedule docstatus"
    if dt == LEAVE:
        filters.update(from_date=["<=", last], to_date=[">=", first])
        fields += " from_date to_date attendance_based_on mark_as_present"
    else:
        filters.update(date=["between", [first, last]])
        fields += " date status"
    records = rows(dt, filters, fields)
    ids = {r.subject_schedule for r in records if r.subject_schedule}
    schedules = (
        {
            r.name: r
            for r in rows(
                "Subject Schedule",
                {"name": ["in", list(ids)], "docstatus": 1},
                "name student_batch schedule_date",
            )
        }
        if ids
        else {}
    )
    valid = []
    for r in records:
        batch = roster_map.get(r.student)
        if r.docstatus != 1 or not batch or (r.student_batch and r.student_batch != batch):
            continue
        start, end = (r.from_date, r.to_date) if dt == LEAVE else (r.date, r.date)
        if (
            not start
            or not end
            or getdate(end) < first
            or getdate(start) > last
            or getdate(end) < getdate(start)
        ):
            continue
        if dt == LEAVE and r.attendance_based_on not in ("Student Batch", "Subject Schedule"):
            continue
        r.course = bool(r.subject_schedule or (dt == LEAVE and r.attendance_based_on == "Subject Schedule"))
        if r.course:
            schedule = schedules.get(r.subject_schedule)
            if (
                not schedule
                or schedule.student_batch != batch
                or not schedule.schedule_date
                or not max(first, getdate(start)) <= getdate(schedule.schedule_date) <= min(last, getdate(end))
            ):
                continue
            r.course_date = getdate(schedule.schedule_date)
        elif r.student_batch != batch:
            continue
        valid.append(r)
    return valid


def leaves(roster_map, first, last):
    return _records(LEAVE, roster_map, first, last)


def attendance(roster_map, first, last):
    return _records(ATTENDANCE, roster_map, first, last)


def deducts(row):
    return (
        row.docstatus == 1
        and row.attendance_based_on == "Student Batch"
        and not (row.course or cint(row.mark_as_present))
    )


def day_status(records):
    seen = {r.status for r in records if not r.course}
    if not seen:
        return "仅课次" if records else "未点名"
    if len(seen) != 1:
        return "待核对"
    return LABELS.get(next(iter(seen)), "待核对")


def by_student(records):
    out = defaultdict(list)
    for row in records:
        out[row.student].append(row)
    return out


def excluded(roster_map, day):
    if not roster_map or not frappe.db.exists("DocType", LEAVE):
        return set()
    return {r.student for r in leaves(roster_map, day, day) if deducts(r)}


def kitchen_population(company, day):
    """Aggregate the active roster and approved full-day absences without exposing students."""
    if not all(frappe.db.exists("DocType", dt) for dt in (BATCH, "Student", LEAVE)):
        return
    batches, students = roster([company], day)
    if not batches or not students:
        return
    absent = excluded({k: v[FIELD] for k, v in students.items()}, day)
    expected = len(students) - len(absent)
    evidence = by_student(attendance({k: v[FIELD] for k, v in students.items()}, day, day)) if students else {}
    present = sum(day_status(records) == "出勤" for records in evidence.values())
    return dict(enrolled=len(students), leave=len(absent), expected=expected, present=present)


def kitchen_forecast(company, day, meals):
    """Use the current roster to compare with an approved plan. Never edit plan or attendance."""
    population_counts = kitchen_population(company, day)
    if not population_counts:
        return
    for meal in meals:
        if meal["suspended"] and meal.get("stop_reason") != population.LEAVE_STOP_REASON:
            continue
        meal["forecast"] = dict(
            **population_counts,
            difference=population_counts["expected"] - cint(meal["planned"]),
        )
