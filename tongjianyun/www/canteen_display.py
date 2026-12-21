import frappe
from tongjianyun.tongjianyun_cockpit.registry import public_rows

no_cache = 1


def get_context(context):
    context.no_cache = 1
    context.show_sidebar = False
    context.site = frappe.form_dict.get("site", "")
    context.postings = public_rows(context.site)
    context.title = "食品经营安全监督公示"
