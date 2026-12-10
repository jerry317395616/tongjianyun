"""Keep meal roster setup independent of the school's course setup."""

from hashlib import sha256

import frappe
from frappe.utils import cint, getdate

from tongjianyun.business_admin import can_manage
from tongjianyun.canteen_ops import common
from tongjianyun.setup.education_school_calendar import default_year_dates


DOCTYPE = "Student Batch Name"
MEAL_ONLY = "custom_tjy_meal_only_class"
DEFAULT_CLASSES = ("小一班", "中一班", "大一班")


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


def install_default_classes(_args=None):
    if not _roster_available():
        return
    companies = frappe.get_all("Company", filters={"is_group": 0}, pluck="name", order_by="name", limit_page_length=0)
    for company in companies:
        _provision_company(company)


def on_company_created(doc, method=None):
    if doc.flags.in_insert and not doc.is_group and not frappe.flags.in_setup_wizard and _roster_available():
        _provision_company(doc.name)


def _roster_available():
    return frappe.db.exists("DocType", DOCTYPE) and frappe.db.has_column(DOCTYPE, MEAL_ONLY)


def _provision_company(company):
    common.lock_company(company)
    today = getdate()
    start, end = default_year_dates(today)
    # An existing school calendar takes precedence over the installation defaults.
    filters = {"year_start_date": ["<=", today], "year_end_date": [">=", today], "docstatus": ["<", 2]}
    for owner in (company, ["is", "not set"]):
        year = frappe.db.get_value("Academic Year", {**filters, "company": owner},
                                   ["year_start_date", "year_end_date"], order_by="year_start_date desc")
        if year:
            start, end = year
            break
    for batch_name in DEFAULT_CLASSES:
        ensure_install_class(company, batch_name, start, end)


def _batch_names(company, batch_name):
    scoped = f"{batch_name} · {company}"
    if len(scoped) > 140:
        scoped = f"{scoped[:127]}-{sha256(company.encode()).hexdigest()[:12]}"
    return (batch_name, scoped)


def installed_class(company, batch_name):
    return frappe.db.get_value(DOCTYPE, {"company": company, "batch_name": ["in", _batch_names(company, batch_name)]},
                               "name", order_by="creation asc", for_update=True)


def ensure_install_class(company, batch_name, start_date, end_date):
    # Education requires globally unique batch names, including across companies.
    frappe.db.get_value("DocType", DOCTYPE, "name", for_update=True)
    if existing := installed_class(company, batch_name):
        return existing
    for name in _batch_names(company, batch_name):
        occupied = frappe.db.get_value(DOCTYPE, {"batch_name": name}, "name", for_update=True)
        if not occupied and not frappe.db.get_value(DOCTYPE, name, "name", for_update=True):
            return _new_meal_class(company, name, start_date, end_date).insert(ignore_permissions=True).name
    frappe.throw(f"请核对「{company}」的班级名称：「{batch_name}」及其园所限定名称均已被占用。")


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
