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
    context.title = "供应商协同中心"
    context.model = {
        "supplier": selected, "suppliers": suppliers,
        "urls": {key: portal._address(selected, tab=key) for key in ("work", "sent", "delivery")},
    }
    from tongjianyun.canteen_ops import common as c
    from tongjianyun.tongjianyun_supplier import access
    if c.restricted_supplier() and selected in c.allowed_values("Supplier") and c.allowed_values("Company"):
        access_context = access.portal(selected)
        context.model["rights"] = sorted(access_context.rights)
        if rfq or tab in ("work", "sent", "supply"):
            access.enforce(selected, "quote")
        elif tab == "admission":
            access.enforce(selected, "profile")
        else:
            context.model["hub"] = tab or "home"

    from tongjianyun.tongjianyun_supervision.supply_access import portal as price_scope
    if price_scope(selected):
        context.model["urls"]["supply"] = portal._address(selected, tab="supply")
        context.model["supply"] = tab=="supply" and not rfq
    from tongjianyun.tongjianyun_supervision.admissions import local_schools
    if local_schools(selected):
        context.model["urls"]["admission"] = portal._address(selected, tab="admission")
        context.model["admission"] = tab == "admission" and not rfq
    if rfq:
        context.model["detail"] = portal.quote_details(rfq, selected)
    elif not any(context.model.get(key) for key in ("supply", "admission", "hub")):
        if context.model.get("rights"):
            access.enforce(selected, "quote")
        context.model["dashboard"] = portal.dashboard(selected, tab)
    context.model_json = frappe.as_json(context.model)
