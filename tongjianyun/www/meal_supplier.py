import frappe
from urllib.parse import urlencode

from tongjianyun import meal_supplier_portal as portal

no_cache = 1
sitemap = 0


def get_context(context):
    supplier = frappe.form_dict.get("supplier")
    rfq = frappe.form_dict.get("rfq")
    tab = frappe.form_dict.get("tab")
    if frappe.session.user == "Guest":
        location = portal._address(supplier, rfq=rfq, tab=tab)
        frappe.local.flags.redirect_location = "/login?" + urlencode({"redirect-to": location})
        raise frappe.Redirect(302)

    suppliers, selected = portal._supplier_scope(supplier)
    context.no_cache = 1
    context.title = "供应商门户"
    context.model = {
        "supplier": selected, "suppliers": suppliers,
        "urls": {key: portal._address(selected, tab=key) for key in ("work", "sent", "delivery")},
    }
    if rfq:
        context.model["detail"] = portal.quote_details(rfq, selected)
    else:
        context.model["dashboard"] = portal.dashboard(selected, tab)
    context.model_json = frappe.as_json(context.model)
