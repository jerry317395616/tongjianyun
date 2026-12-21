from urllib.parse import urlencode
import frappe
from tongjianyun.tongjianyun_family.access import family_sites

no_cache = 1
sitemap = 0


def get_context(context):
    if frappe.session.user == "Guest":
        frappe.local.flags.redirect_location = "/login?" + urlencode(
            {"redirect-to": "/family_center"}
        )
        raise frappe.Redirect(302)
    family_sites()
    context.no_cache = 1
    context.show_sidebar = False
    context.title = "家长监督中心"
