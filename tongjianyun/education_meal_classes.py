"""Keep meal roster setup independent of the school's course setup."""

import frappe
from frappe.utils import cint

from tongjianyun.business_admin import can_manage
from tongjianyun.canteen_ops import common


DOCTYPE = "Student Batch Name"
MEAL_ONLY = "custom_tjy_meal_only_class"
DEFAULT_LINTONG_CLASSES = ("小一班", "中一班", "大一班")


def install_fields():
    if not frappe.db.exists("DocType", DOCTYPE):
        return
    from frappe.custom.doctype.custom_field.custom_field import create_custom_fields

    create_custom_fields({DOCTYPE: [{
        "fieldname": MEAL_ONLY, "label": "仅用于供餐", "fieldtype": "Check",
        "insert_after": "course", "read_only": 1, "no_copy": 1, "default": "0",
        "depends_on": f"eval:doc.{MEAL_ONLY}", "module": "Tongjianyun",
    }]})


class MealRosterClass:
    def validate(self):
        if cint(self.get(MEAL_ONLY)):
            previous = self.get_doc_before_save()
            common.permission(self.flags.tjy_creating_meal_class or (previous and cint(previous.get(MEAL_ONLY))),
                              "请从供餐工作台建立供餐班级。")
            if self.course:
                self.set(MEAL_ONLY, 0)
        return super().validate()

    def _get_missing_mandatory_fields(self):
        missing = super()._get_missing_mandatory_fields()
        if cint(self.get(MEAL_ONLY)):
            return [field for field in missing if field[0] != "course"]
        return missing


@frappe.whitelist(methods=["POST"])
def create_meal_class(company, batch_name, start_date, end_date, course=None):
    common.permission(bool(company) and can_manage(company) and frappe.has_permission(DOCTYPE, "create"))
    common.linked("Company", company)
    if course:
        common.linked("Course", course)

    doc = _new_meal_class(company, batch_name, start_date, end_date, course).insert()
    return {"name": doc.name}


def ensure_install_class(company, batch_name, start_date, end_date):
    """Provision a school roster class while the installer holds the company lock."""
    existing = frappe.db.get_value(DOCTYPE, {"company": company, "batch_name": batch_name}, "name")
    if existing:
        return existing
    if frappe.db.exists(DOCTYPE, batch_name):
        frappe.throw(f"同名班级「{batch_name}」已存在，请核对园所归属。")
    return _new_meal_class(company, batch_name, start_date, end_date).insert(ignore_permissions=True).name


def _new_meal_class(company, batch_name, start_date, end_date, course=None):
    doc = frappe.new_doc(DOCTYPE)
    doc.update({"company": company, "batch_name": (batch_name or "").strip(),
                "start_date": start_date, "end_date": end_date, "course": course,
                MEAL_ONLY: int(not course)})
    doc.flags.tjy_creating_meal_class = True
    return doc


def validate_applicant_batch(doc, method=None):
    if (doc.student_batch and not doc.course and frappe.get_meta(DOCTYPE).has_field(MEAL_ONLY)
            and frappe.db.get_value(DOCTYPE, doc.student_batch, MEAL_ONLY)):
        frappe.throw("该班级目前用于供餐。请先为班级关联课程，再办理课程报名。")
