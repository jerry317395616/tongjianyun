"""Read the canteen information displayed on a school credential."""

import frappe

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
