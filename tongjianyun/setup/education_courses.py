"""Install the Lintong kindergarten's courses and shared observation rubrics."""

import frappe
from frappe.utils import getdate

from tongjianyun import education_course_billing as billing
from tongjianyun.education_meal_classes import DOCTYPE as CLASS


COURSES = (("小班课程", "小一班"), ("中班课程", "中一班"), (billing.EXEMPT_COURSE, "大一班"))


def install(company, academic_year, academic_terms, tuition_category):
    result = {"courses": [], "linked_classes": [], "grade_templates": [], "course_pending": {}}
    required = ("Course", "Grading Scale", "Grade Template", "Assignment Type", CLASS)
    if not all(frappe.db.exists("DocType", dt) for dt in required):
        return result
    subjective = frappe.db.get_value("Assignment Type", {"assignment_type": "Subjective"}, "name")
    if not subjective:
        result["course_pending"]["观察评价"] = "请先初始化主观评定类型。"
        return result

    scale, templates = _observations(company.name, academic_year, academic_terms, subjective)
    result["grade_templates"] = templates
    today = getdate()
    current_term = next(
        (term for term in academic_terms
         if getdate(frappe.db.get_value("Academic Term", term, "term_end_date")) >= today),
        academic_terms[-1],
    )
    tuition = billing.tuition_plan_for_term(current_term)
    exemption = _ensure_exempt_plan(company, tuition_category) if company.default_receivable_account and tuition_category else None

    for name, batch in COURSES:
        fee_term = exemption if name == billing.EXEMPT_COURSE else tuition
        if not fee_term:
            result["course_pending"][name] = "请先提交该课程适用的收费方案。"
            continue
        doc = _school_doc("Course", name, company.name, {
            "course_name": name,
            "course_abbreviation": name.removesuffix("课程"),
            "short_description": f"{name.removesuffix('课程')}幼儿日常活动与发展观察。",
            "evaluation_type": "Normal",
            "default_grading_scale": scale,
            "grade_templates": [{"grade_template": template} for template in templates],
            "fee_term": fee_term,
        })
        result["courses"].append(doc.name)
        if name == billing.EXEMPT_COURSE and doc.fee_term != exemption:
            result["course_pending"][name] = "已有大班课程使用其他收费方案，请核对免保教费配置。"
            continue
        if _link_class(company.name, batch, doc.name):
            result["linked_classes"].append(batch)
    return result


def _observations(school, academic_year, academic_terms, subjective):
    scale = _school_doc("Grading Scale", f"{school} · 幼儿观察评价", school, {
        "grading_scale_name": f"{school} · 幼儿观察评价",
        "intervals": [{
            "grade_code": "观察记录",
            "grade_description": "日常观察与发展记录",
            "minimum_percentage": 0,
            "maximum_percentage": 100,
            "include_gpa": 0,
        }],
    })
    if scale.docstatus == 0:
        scale.flags.ignore_permissions = True
        scale.submit()
    templates = []
    for term in academic_terms:
        name = f"{term} · 幼儿观察评价"
        template = _school_doc("Grade Template", name, school, {
            "template_name": name,
            "academic_year": academic_year,
            "academic_term": term,
            "weightage_type": "Assignment Type Weightage",
            "assignment_weights": [{"assignment_type": subjective, "weightage": 100}],
        })
        templates.append(template.name)
    return scale.name, templates


def _ensure_exempt_plan(company, category):
    billing.install_fee_type()
    term = _school_doc("Fee Term", billing.EXEMPT_FEE_TERM, company.name, {
        "fee_term_name": billing.EXEMPT_FEE_TERM,
        "term_type": billing.TUITION_EXEMPT,
        "active": 1,
        "posting_date": getdate(),
        "discount": 100,
        "receivable_account": company.default_receivable_account,
        "description": "大班保教费免收。伙食费按月单独核算。",
        "fee_components": [{"fees_category": category.name, "item": category.item, "value": 100}],
    })
    if term.term_type != billing.TUITION_EXEMPT or not term.active:
        frappe.throw("请核对本园已有的大班免保教费方案。")
    if term.docstatus == 0:
        term.flags.ignore_permissions = True
        term.submit()
    return term.name


def _school_doc(doctype, name, company, values):
    if frappe.db.exists(doctype, name):
        doc = frappe.get_doc(doctype, name, for_update=True)
        if doc.company != company or doc.docstatus == 2:
            frappe.throw(f"已有记录「{name}」的园所或状态与安装数据不符。")
        return doc
    return frappe.get_doc({"doctype": doctype, "company": company, **values}).insert(ignore_permissions=True)


def _link_class(school, name, course):
    batch = frappe.db.get_value(CLASS, {"company": school, "batch_name": name}, "name", for_update=True)
    if not batch:
        return False
    doc = frappe.get_doc(CLASS, batch)
    if doc.disabled or doc.course:
        return False
    doc.course = course
    doc.save(ignore_permissions=True)
    return True
