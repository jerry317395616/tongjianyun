"""Defaults and school-scoped responsible officers for the canteen form."""

import frappe

from tongjianyun.business_admin import can_manage
from tongjianyun.business_roles import DIRECTOR
from tongjianyun.canteen_ops import common
from tongjianyun.canteen_ops.warehouse_setup import CANTEEN_WAREHOUSES


def _officers(company, user=None, search=None):
    school_users = set(frappe.get_all("User Permission", filters={
        "allow": "Company", "for_value": company, "apply_to_all_doctypes": 1,
    }, pluck="user"))
    directors = set(frappe.get_all("Has Role", filters={
        "parenttype": "User", "role": DIRECTOR,
    }, pluck="parent"))
    names = school_users & directors - {"Administrator", "Guest"}
    if user:
        names.intersection_update({user})
    if not names:
        return []
    return frappe.get_all(
        "User",
        filters={"name": ["in", sorted(names)], "enabled": 1, "user_type": "System User"},
        or_filters={key: ["like", f"%{search}%"] for key in ("name", "full_name")} if search else None,
        fields=["name", "full_name"], order_by="full_name asc, name asc",
    )


def validate_manager(doc):
    if doc.manager:
        previous = doc.get_doc_before_save()
        if doc.disabled and previous and doc.manager == previous.manager and doc.company == previous.company:
            return
        common.require(_officers(doc.company, user=doc.manager), "食堂责任人须为本园已启用的园务负责人。")
    elif not doc.disabled:
        officers = _officers(doc.company)
        common.require(officers, "请先为本园配置启用的园务负责人账号。")
        common.require(len(officers) == 1, "请选择本园的一位园务负责人。")
        doc.manager = officers[0].name


def _check_editor(company, canteen):
    common.permission("System Manager" in common.roles() or can_manage(company))
    common.linked("Company", company)
    if canteen:
        common.linked(common.CANTEEN, canteen, "write")
    else:
        common.permission(frappe.has_permission(common.CANTEEN, "create"))


@frappe.whitelist(methods=["GET"])
def get_defaults(company, canteen=None, service_mode=None):
    _check_editor(company, canteen)
    officers = _officers(company)
    result = {
        "manager": officers[0] if len(officers) == 1 else None,
        "manager_count": len(officers),
        "warehouses": {},
    }
    if canteen or service_mode not in ("自主经营", "委托承包"):
        return result

    warehouses = frappe.get_list("Warehouse", filters={
        "company": company, "is_group": 0, "disabled": 0,
        "warehouse_name": ["in", CANTEEN_WAREHOUSES],
    }, fields=["name", "warehouse_name"], limit_page_length=0)
    for field, title in zip(("raw_warehouse", "kitchen_warehouse", "quarantine_warehouse"), CANTEEN_WAREHOUSES, strict=True):
        matches = [row.name for row in warehouses if row.warehouse_name == title]
        if len(matches) != 1:
            continue
        if field == "kitchen_warehouse" and frappe.db.exists(common.CANTEEN, {
            "company": company, "disabled": 0, "kitchen_warehouse": matches[0],
        }):
            continue
        result["warehouses"][field] = matches[0]
    return result


@frappe.whitelist()
@frappe.validate_and_sanitize_search_inputs
def manager_query(doctype, txt, searchfield, start, page_len, filters):
    filters = frappe.parse_json(filters) or {}
    company = filters.get("company")
    if not company:
        return []
    common.permission(doctype == "User")
    _check_editor(company, filters.get("canteen"))
    officers = _officers(company, search=txt)
    return [(user.name, user.full_name) for user in officers[start:start + min(page_len, 50)]]
