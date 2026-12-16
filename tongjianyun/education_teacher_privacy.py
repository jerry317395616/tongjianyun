"""Teacher row restrictions shared by Desk, ORM permission checks and Harness reads.

Identity links are read internally for the authenticated framework user.
No endpoint accepts a caller-selected actor, and these hooks never grant roles.
"""
import frappe

from tongjianyun.business_admin import allowed_companies, manages_roster
from tongjianyun.business_roles import TEACHER
from tongjianyun.canteen_ops.common import allowed_values

MANAGERS = {"System Manager", "Education Manager"}
TEACHERS = {"Instructor", "Faculty", TEACHER}
SUPPORTED = {"Student Group", "Student", "Student Attendance", "Student Leave Application"}


def is_scoped_teacher(user):
    if user == "Administrator":
        return False
    roles = set(frappe.get_roles(user))
    return bool(roles & TEACHERS) and not bool(roles & MANAGERS)


def assignment(user):
    """Resolve active identity links without recursing into permission-filtered queries."""
    if not all(frappe.db.exists("DocType", dt) for dt in ("Instructor", "Student Group", "Student Group Instructor")):
        return [], []
    employees = frappe.get_all("Employee", filters={"user_id": user, "status": "Active"}, pluck="name")
    if not employees:
        return [], []
    instructors = frappe.get_all("Instructor", filters={"employee": ["in", employees], "status": "Active"}, pluck="name")
    if not instructors:
        return [], []
    parents = frappe.get_all("Student Group Instructor", filters={"instructor": ["in", instructors], "parenttype": "Student Group", "parentfield": "instructors"}, pluck="parent")
    if not parents:
        return [], []
    groups = frappe.get_all("Student Group", filters={"name": ["in", sorted(set(parents))], "disabled": 0}, pluck="name")
    if not groups:
        return [], []
    students = frappe.get_all("Student Group Student", filters={"parent": ["in", groups], "parenttype": "Student Group", "parentfield": "students", "active": 1}, pluck="student")
    return groups, sorted(set(students))


def _meal_batches(user):
    batches = allowed_values("Student Batch Name", user)
    companies = allowed_companies(user)
    if not batches or not companies:
        return []
    return frappe.get_all("Student Batch Name", {
        "name": ["in", sorted(batches)], "company": ["in", sorted(companies)], "disabled": 0,
    }, pluck="name")


def _meal_teacher_condition(user, doctype):
    from tongjianyun.meal_population import STUDENT_BATCH_FIELD

    batches = _meal_batches(user)
    if not batches:
        return None
    student = frappe.qb.DocType("Student")
    if doctype == "Student":
        return student[STUDENT_BATCH_FIELD].isin(batches)
    attendance = frappe.qb.DocType(doctype)
    return attendance.student_batch.isin(batches) & attendance.student.isin(
        frappe.qb.from_(student).select(student.name).where(student[STUDENT_BATCH_FIELD] == attendance.student_batch)
    )


def _uses_batches(user, doctype):
    if doctype not in ("Student", "Student Attendance", "Student Leave Application"):
        return False
    if doctype != "Student" and not frappe.get_meta(doctype).has_field("student_batch"):
        return False
    return TEACHER in frappe.get_roles(user) or (
        doctype == "Student Leave Application" and not frappe.get_meta(doctype).has_field("student_group")
    )


def query_condition(user=None, doctype=None):
    """Return a Query Builder criterion; Frappe combines it with existing permissions."""
    user = user or frappe.session.user
    if doctype == "Student" and manages_roster(user):
        return _director_students(user)
    if doctype not in SUPPORTED or not is_scoped_teacher(user):
        return ""
    if _uses_batches(user, doctype):
        condition = _meal_teacher_condition(user, doctype)
        return condition if condition is not None else "1=0"
    groups, students = assignment(user)
    values = groups if doctype == "Student Group" else students
    if not values:
        return "1=0"
    table = frappe.qb.DocType(doctype)
    if doctype in {"Student", "Student Group"}:
        return table.name.isin(values)
    # A pupil can have history in another class; both identifiers must match.
    if not frappe.get_meta(doctype).has_field("student_group"):
        return "1=0"
    return table.student.isin(students) & table.student_group.isin(groups)


def document_permission(doc, ptype=None, user=None, **kwargs):
    """Only narrow the framework's result, including direct document reads."""
    user = user or frappe.session.user
    if doc.doctype == "Student" and manages_roster(user):
        from tongjianyun.meal_population import STUDENT_BATCH_FIELD

        batch = doc.get(STUDENT_BATCH_FIELD)
        school = frappe.db.get_value("Student Batch Name", batch, "company") if batch else None
        if school not in allowed_companies(user):
            return False
        return doc.is_new() or bool(frappe.qb.get_query("Student", filters={"name": doc.name},
                                                         fields=["name"]).where(_director_students(user)).run())
    if doc.doctype not in SUPPORTED or not is_scoped_teacher(user):
        return True
    if _uses_batches(user, doc.doctype):
        from tongjianyun.meal_population import STUDENT_BATCH_FIELD

        batches = _meal_batches(user)
        if doc.doctype == "Student":
            return doc.get(STUDENT_BATCH_FIELD) in batches
        if doc.get("student_batch") not in batches or not doc.get("student"):
            return False
        if frappe.db.get_value("Student", doc.student, STUDENT_BATCH_FIELD) != doc.student_batch:
            return False
        if doc.is_new():
            return True
        stored = frappe.db.get_value(doc.doctype, doc.name, ["student", "student_batch"], as_dict=True)
        return bool(stored and stored.student == doc.student and stored.student_batch == doc.student_batch)
    groups, students = assignment(user)
    if doc.doctype == "Student Group":
        return doc.name in groups
    if doc.doctype == "Student":
        return doc.name in students
    return doc.get("student") in students and doc.get("student_group") in groups


def _director_students(user):
    from tongjianyun.meal_population import STUDENT_BATCH_FIELD

    companies = allowed_companies(user)
    batch = frappe.qb.DocType("Student Batch Name")
    student = frappe.qb.DocType("Student")
    allowed = batch.company.isin(sorted(companies)) if companies else batch.name.isnull()
    return student[STUDENT_BATCH_FIELD].isin(frappe.qb.from_(batch).select(batch.name).where(allowed))
