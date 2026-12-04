"""Resolve the Lintong courses' tuition rules through native Education enrollment."""

import frappe
from frappe.utils import flt, get_first_day

from tongjianyun.setup.education_school_calendar import SCHOOL


TUITION_EXEMPT = "Tuition Exempt"
EXEMPT_COURSE = "大班课程"
EXEMPT_FEE_TERM = f"{SCHOOL} · 大班免保教费"
TUITION_PLANS = f"{SCHOOL} · % · % · 小中班保教费"


def install_fee_type():
    if not frappe.db.exists("DocType", "Fee Term"):
        return
    options = frappe.get_meta("Fee Term").get_field("term_type").options.splitlines()
    if TUITION_EXEMPT not in options:
        from frappe.custom.doctype.property_setter.property_setter import make_property_setter

        make_property_setter("Fee Term", "term_type", "options", "\n".join([*options, TUITION_EXEMPT]), "Text")


def validate_exempt_fee_term(doc, method=None):
    if doc.term_type == TUITION_EXEMPT or doc.fee_term_name == EXEMPT_FEE_TERM:
        if (doc.company, doc.fee_term_name, doc.term_type) != (SCHOOL, EXEMPT_FEE_TERM, TUITION_EXEMPT):
            frappe.throw("请使用本园的大班免保教费方案。")


def validate_course_exemption(doc, method=None):
    if doc.fee_term == EXEMPT_FEE_TERM and (doc.company, doc.course_name) != (SCHOOL, EXEMPT_COURSE):
        frappe.throw("大班免保教费方案仅适用于本园的大班课程。")


def _exempt_course(course):
    return course == EXEMPT_COURSE and frappe.db.exists("Course", {
        "name": course, "company": SCHOOL, "fee_term": EXEMPT_FEE_TERM,
    })


def _period_tuition(name):
    return bool(name and name.startswith(f"{SCHOOL} · ")
                and name.endswith(" · 小中班保教费") and name.count(" · ") == 3)


def tuition_plan_for_term(academic_term):
    period = frappe.db.get_value(
        "Academic Term", academic_term, ["company", "term_start_date", "term_end_date"], as_dict=True,
    ) if academic_term else None
    if not period or period.company not in (None, "", SCHOOL) or not (period.term_start_date and period.term_end_date):
        return
    plans = frappe.get_all("Fee Term", filters={
        "name": ["like", TUITION_PLANS], "company": SCHOOL, "active": 1, "docstatus": 1,
        "fees_start_date": ["between", [get_first_day(period.term_start_date), period.term_end_date]],
    }, pluck="name", limit_page_length=2)
    if len(plans) == 1:
        return plans[0]


def set_admission_fee_term(doc, method=None):
    if not doc.course:
        return
    if _exempt_course(doc.course):
        if not frappe.db.exists("Fee Term", {
            "name": EXEMPT_FEE_TERM, "company": SCHOOL, "term_type": TUITION_EXEMPT, "docstatus": 1, "active": 1,
        }):
            frappe.throw("请先启用并提交本园的大班免保教费方案。")
        doc.fee_term = EXEMPT_FEE_TERM
        if doc.doctype == "Student Applicant":
            doc.course_fee_amount = 0
        return
    if doc.fee_term == EXEMPT_FEE_TERM:
        frappe.throw("大班免保教费方案仅适用于本园的大班课程。")

    course = frappe.db.get_value("Course", doc.course, ["company", "course_name", "fee_term"], as_dict=True)
    if not (
        course and course.company == SCHOOL and course.course_name in ("小班课程", "中班课程")
        and _period_tuition(course.fee_term) and (not doc.fee_term or _period_tuition(doc.fee_term))
        and doc.admission_register
    ):
        return
    term = frappe.db.get_value("Admission Register", doc.admission_register, "academic_term")
    if term:
        fee_term = tuition_plan_for_term(term)
        if not fee_term:
            frappe.throw("请先核对该招生学期已提交并启用的小中班保教费方案。")
        doc.fee_term = fee_term


class TuitionExemptAdmission:
    def validate(self):
        if self.company != SCHOOL:
            return super().validate()
        rows = (self.courses or []) if self.admission_based_on == "Program" else [self]
        exempt = [row for row in rows if _exempt_course(row.course)]
        if not exempt:
            return super().validate()
        if any(flt(row.course_fee_amount) for row in exempt):
            frappe.throw("大班课程的保教费应为 0 元。")
        for row in exempt:
            # Education inlines its positive-fee checks. Store zero after running all its other validations.
            row.course_fee_amount = 1
        try:
            return super().validate()
        finally:
            for row in exempt:
                row.course_fee_amount = 0
