"""Read the canteen information displayed on a school credential."""

import frappe

from tongjianyun.business_roles import ADMIN_ROLES, HEALTH, SAFETY

from tongjianyun.canteen_ops import common
from tongjianyun.canteen_ops.common import CANTEEN, CREDENTIAL, permission


@frappe.whitelist(methods=["GET"])
def get_canteen_context(company, canteen=None):
    permission(frappe.has_permission(CREDENTIAL, "read"))
    if not frappe.has_permission(CANTEEN, "read"):
        return {}

    filters = {"company": company}
    filters.update({"name": canteen} if canteen else {"disabled": 0})
    sites = frappe.get_list(CANTEEN, filters=filters, fields=["name", "manager"], limit_page_length=2)
    if len(sites) != 1:
        return {}

    site = sites[0]
    manager = frappe.db.get_value("User", site.manager, "full_name") if site.manager else None
    return {"canteen": site.name, "manager": manager or site.manager}


def _school_credential_staff():
    roles = common.roles()
    return bool(roles & {*ADMIN_ROLES, HEALTH, SAFETY}) and "System Manager" not in roles


def validate_employee(doc):
    if not _school_credential_staff():
        return common.company_doc(doc, "Employee", doc.employee)
    # A credential editor may link a scoped employee without opening the HR record.
    permitted = common.allowed_values("Employee")
    common.require(doc.employee, "请选择从业人员。")
    permission(not permitted or doc.employee in permitted)
    employee = frappe.db.get_value("Employee", doc.employee, "company")
    common.require(employee and employee == doc.company, "从业人员须属于同一园所。")


@frappe.whitelist()
@frappe.validate_and_sanitize_search_inputs
def employee_query(doctype, txt, searchfield, start, page_len, filters):
    filters = frappe.parse_json(filters) or {}
    company, canteen = filters.get("company"), filters.get("canteen")
    if not company or not canteen:
        return []
    permission(doctype == "Employee" and _school_credential_staff() and company in common.allowed_values("Company"))
    site = common.linked(CANTEEN, canteen)
    permission(site.company == company)
    if credential := filters.get("credential"):
        doc = common.linked(CREDENTIAL, credential)
        permission(doc.company == company and doc.canteen == canteen)
    else:
        permission(frappe.has_permission(CREDENTIAL, "create"))

    scoped = {"company": company}
    permitted = common.allowed_values("Employee")
    if permitted:
        scoped["name"] = ("in", sorted(permitted))
    if txt and (not permitted or txt in permitted):
        employee = frappe.db.get_value("Employee", {"company": company, "name": txt}, ["name", "employee_name"])
        if employee:
            return [employee] if start == 0 else []
    return frappe.get_all(
        "Employee", filters=scoped, or_filters={key: ["like", f"%{txt}%"] for key in ("name", "employee_name")},
        fields=["name", "employee_name"], as_list=True,
        order_by="employee_name, name", limit_start=start, limit_page_length=min(max(page_len, 1), 50),
    )
