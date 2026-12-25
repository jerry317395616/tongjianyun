"""Maintain school meal rosters through the native Student form."""

from contextlib import contextmanager
from contextvars import ContextVar

import frappe
from frappe.utils import cint, cstr

from tongjianyun.business_admin import can_manage, manages_roster
from tongjianyun.canteen_ops import common
from tongjianyun.meal_population import STUDENT_BATCH_CUSTOM_FIELD, STUDENT_BATCH_FIELD


_leave_context = ContextVar("tjy_batch_leave", default=None)
ROSTER_ONLY = "custom_tjy_meal_roster_only"


_import_company = ContextVar("tjy_import_company", default=None)


@contextmanager
def roster_import(company):
    token = _import_company.set(company)
    try:
        yield
    finally:
        _import_company.reset(token)


def install_fields():
    if not frappe.db.exists("DocType", "Student"):
        return
    from frappe.custom.doctype.custom_field.custom_field import create_custom_fields

    create_custom_fields({"Student": [{**STUDENT_BATCH_CUSTOM_FIELD, "module": "Tongjianyun"}, {
        "fieldname": ROSTER_ONLY, "label": "供餐名册档案", "fieldtype": "Check",
        "insert_after": STUDENT_BATCH_FIELD, "read_only": 1, "hidden": 1, "no_copy": 1,
        "default": "0", "module": "Tongjianyun",
    }]})


class MealRosterStudent:
    def validate(self):
        if self.meta.has_field(ROSTER_ONLY):
            previous = self.get_doc_before_save()
            roster_only = bool(previous and cint(previous.get(ROSTER_ONLY)))
            if (_import_company.get() or manages_roster()) and (roster_only or (self.is_new() and not self.student_applicant)):
                batch = self.get(STUDENT_BATCH_FIELD)
                common.require(batch, "请先选择本园的在读班级，再保存学生档案。")
                old_batch = previous and previous.get(STUDENT_BATCH_FIELD)
                if old_batch and old_batch != batch:
                    self._check_roster_school(old_batch)
                self._check_roster_school(batch)
                for link in ("user", "customer"):
                    common.permission((self.get(link) or None) == ((previous and previous.get(link)) or None),
                                      "登录账号和收费客户由相应岗位维护。")
                roster_only = True
            self.set(ROSTER_ONLY, int(roster_only))
        return super().validate()

    def _check_roster_school(self, batch):
        school = frappe.db.get_value("Student Batch Name", batch, "company")
        if _import_company.get():
            common.permission(school == _import_company.get())
            if frappe.session.user == "Administrator":
                return
        common.permission(bool(school) and can_manage(school), "请选择本账号管理园所的在读班级。")

    def validate_user(self):
        if not cint(self.get(ROSTER_ONLY)) and cstr(self.get("email_address")).strip():
            return super().validate_user()

    def set_missing_customer_details(self):
        if not cint(self.get(ROSTER_ONLY)) or (self.customer and not manages_roster() and not _import_company.get()):
            return super().set_missing_customer_details()

    def _get_missing_mandatory_fields(self):
        missing = super()._get_missing_mandatory_fields()
        if not self.student_applicant or cint(self.get(ROSTER_ONLY)):
            return [field for field in missing if field[0] != "email_address"]
        return missing


# Education derives attendance from Course Enrollment. Kindergarten meal rosters
# can have an active class before any course exists.
class MealRosterLeave:
    def update_attendance(self):
        from tongjianyun.student_presence import LEAVE
        from frappe.utils import getdate

        if self.doctype != LEAVE or self.attendance_based_on != "Student Batch" or self.subject_schedule:
            return super().update_attendance()
        if not self.student_batch or not frappe.get_meta("Student").has_field(STUDENT_BATCH_FIELD):
            return super().update_attendance()
        current = frappe.db.get_value("Student", self.student, STUDENT_BATCH_FIELD)
        if not current:
            return super().update_attendance()
        common.require(current == self.student_batch, "请假班级与在读班级不一致，请先核对学生档案。")
        # Native Education rewrites attendance by student/date without a batch filter.
        common.require(not frappe.db.exists("Student Attendance", {
            "student": self.student, "date": ["between", [self.from_date, self.to_date]],
            "docstatus": ["<", 2],
        }), "该学生已有考勤记录，请先核对考勤后再提交请假。")
        if not frappe.db.exists(LEAVE, {"name":self.name, "student":self.student, "student_batch":current,
                                        "docstatus":1, "from_date":self.from_date, "to_date":self.to_date}):
            return super().update_attendance()
        token = _leave_context.set((self.name, self.student, current, getdate(self.from_date), getdate(self.to_date)))
        try:
            if self.flags.get("meal_day_leave"):
                # Single-day meal leave has no course schedule to query.
                attendance = frappe.get_doc(dict(doctype="Student Attendance", student=self.student,
                    student_batch=current, date=self.from_date, status="Leave", leave_application=self.name))
                attendance.insert(ignore_permissions=True)
                attendance.submit()
                return
            return super().update_attendance()
        finally:
            _leave_context.reset(token)


class MealRosterAttendance:
    def validate_student(self):
        from frappe.utils import getdate
        from tongjianyun.student_presence import BATCH, covers, population

        ctx = _leave_context.get()
        rollcall = (not ctx and self.student_batch and self.student and not self.subject_schedule
                    and self.status in ("Present", "Absent") and not self.leave_application
                    and self.date and getdate(self.date) <= getdate()
                    and frappe.db.get_value(BATCH, self.student_batch, "custom_tjy_meal_only_class")
                    and frappe.db.get_value("Student", self.student, ROSTER_ONLY))
        if not rollcall and (not ctx or self.subject_schedule or self.status != "Leave"
                or (self.leave_application, self.student, self.student_batch) != ctx[:3]
                or not self.date or not ctx[3] <= getdate(self.date) <= ctx[4]):
            return super().validate_student()
        # Course-based students always follow Education's native enrollment check.
        if frappe.db.exists("Course Enrollment", {"student": self.student, "docstatus": 1}):
            return super().validate_student()
        batch = frappe.db.get_value(BATCH, self.student_batch,
                                    ["company", "disabled", "start_date", "end_date"], as_dict=True)
        student = frappe.db.get_value("Student", {
            "name": self.student, STUDENT_BATCH_FIELD: self.student_batch, "enabled": 1, "alumni": 0,
        }, ["enabled", "alumni", "docstatus", "joining_date", "date_of_leaving"], as_dict=True)
        day = getdate(self.date)
        common.require(batch and batch.company and covers(batch, day) and student and population._active(student, day),
                       "考勤日期不在该班级或学生的在读期内，请核对班级和学籍。")
