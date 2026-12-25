"""Single-day operations for active, non-course school meal rosters."""
import frappe
from frappe.utils import getdate, escape_html

from tongjianyun import student_presence as pr
from tongjianyun.business_admin import allowed_companies
from tongjianyun.business_roles import TEACHER, ACADEMIC, is_app_admin
from tongjianyun.canteen_ops import common as c
from tongjianyun.education_meal_students import ROSTER_ONLY
from tongjianyun.tongjianyun_supervision import menu_access

ONLY = "custom_tjy_meal_only_class"


def _scope(day=None, company=None):
    actor = frappe.session.user
    roles = set(frappe.get_roles(actor))
    admin = is_app_admin(actor)
    teacher = TEACHER in roles and not admin
    c.permission((admin or teacher or ACADEMIC in roles) and frappe.has_permission("Student", "read")
                 and not c.restricted_supplier())
    companies = allowed_companies() & c.allowed_values("Company")
    denied = menu_access.restrictions()[0]
    for dt in ("Student", pr.ATTENDANCE):
        companies -= set(denied.get("DocType:" + dt, ()))
    if company is not None:
        c.permission(isinstance(company, str) and company in companies)
        companies = {company}
    assigned = c.allowed_values(pr.BATCH)
    if not companies or (teacher and not assigned):
        return {}
    filters = {"company": ["in", sorted(companies)], ONLY: 1, "disabled": 0}
    if assigned:
        filters["name"] = ["in", sorted(assigned)]
    return {r.name: r.company for r in pr.rows(pr.BATCH, filters, "name company start_date end_date disabled")
            if day is None or pr.covers(r, day)}


@frappe.whitelist()
def schools():
    return sorted(set(_scope().values()))


def _groups(day, company):
    groups = _scope(day, company)
    # Single-school clients may omit the selector. Never combine schools.
    c.require(company or len(set(groups.values())) <= 1, "请先选择点名学校。")
    return groups


def _roster(batch, day, lock=False):
    filters = {pr.FIELD: batch, ROSTER_ONLY: 1, "enabled": 1, "alumni": 0}
    students = frappe.get_list("Student", filters=filters, fields=["name", "student_name", "enabled", "alumni",
                               "joining_date", "date_of_leaving", "docstatus"], limit_page_length=0, order_by="name")
    pupils = {r.name: r for r in students if pr.population._active(r, day)}
    if not pupils:
        return []
    for r in pr.rows("Course Enrollment", {"student": ["in", list(pupils)], "docstatus": 1}, "student"):
        pupils.pop(r.student, None)
    if not pupils:
        return []
    read = c.locked_rows if lock else lambda dt, filters, fields: pr.rows(dt, filters, " ".join(fields))
    where = {"student": ["in", list(pupils)], "docstatus": ["<", 2]}
    taken = {r.student: (pr.LABELS.get(r.status, "待核对") if r.docstatus else "考勤草稿") for r in
             read(pr.ATTENDANCE, dict(where, date=day), ["student", "status", "docstatus"])}
    for row in read(pr.LEAVE, dict(where, from_date=["<=", day], to_date=[">=", day]),
                    ["student", "docstatus", "mark_as_present"]):
        taken[row.student] = ("出勤" if row.mark_as_present else "请假") if row.docstatus else "请假待核对"
    return [dict(id=r.name, name=r.student_name, state=taken.get(r.name)) for r in pupils.values()]


@frappe.whitelist()
def roster(day, batch=None, company=None):
    day = getdate(day)
    groups = _groups(day, company)
    if not batch:
        return list(groups)
    c.permission(batch in groups)
    return dict(rows=_roster(batch, day), attendance=day <= getdate() and all(
        frappe.has_permission(pr.ATTENDANCE, mode) for mode in ("create", "submit")),
        leave=groups[batch] not in menu_access.restrictions()[0].get("DocType:" + pr.LEAVE, ()))


@frappe.whitelist(methods=["POST"])
def record(day, batch, entries, company=None):
    day = getdate(day)
    entries = frappe.parse_json(entries)
    c.require(isinstance(entries, dict) and entries, "请选择未点名的学生。")
    company = _groups(day, company).get(batch)
    c.permission(company)
    c.lock_company(company)
    c.permission(_groups(day, company).get(batch) == company)
    open_ids = {r["id"] for r in _roster(batch, day, True) if not r["state"]}
    c.require(set(entries) <= open_ids, "学生不在供餐名册或已有点名、请假记录，请刷新。")
    for student, data in entries.items():
        c.require(isinstance(data, dict), "请选择有效的考勤状态。")
        status = data.get("status")
        doc = dict(student=student, student_batch=batch)
        if status == "Leave":
            c.permission(company not in menu_access.restrictions()[0].get("DocType:" + pr.LEAVE, ()))
            reason = str(data.get("reason") or "").strip()
            c.require(0 < len(reason) <= 150, "请填写已核实的整日请假原因，限150字。")
            # No general Education leave permissions. Only these fixed fields and
            # the authenticated school roster above are accepted by this action.
            leave = frappe.get_doc(dict(doc, doctype=pr.LEAVE, attendance_based_on="Student Batch",
                                        from_date=day, to_date=day, reason=escape_html(reason), mark_as_present=0))
            leave.flags.meal_day_leave = True
            leave.insert(ignore_permissions=True)
            c.require(leave.total_leave_days == 1, "所选日期为非上课日，请核对校历。")
            leave.submit()
        else:
            c.require(status in ("Present", "Absent") and day <= getdate(), "只能为今天及以前登记出勤或缺勤。")
            attendance = frappe.get_doc(dict(doc, doctype=pr.ATTENDANCE, date=day, status=status))
            attendance.insert()
            attendance.submit()
    return len(entries)
