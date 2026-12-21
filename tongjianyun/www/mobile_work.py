from urllib.parse import urlencode
import frappe
from tongjianyun.tongjianyun_mobile.access import schools, scoped_user
from tongjianyun.canteen_ops.common import permission

no_cache = 1
sitemap = 0


def get_context(context):
    if frappe.session.user == "Guest":
        frappe.local.flags.redirect_location = "/login?" + urlencode(
            {"redirect-to": "/mobile_work"}
        )
        raise frappe.Redirect(302)
    permission(bool(schools()), "请使用本校已获授权的工作人员账号")
    context.title = "移动作业中心"
    context.no_cache = 1
    context.show_sidebar = False
    context.mobile_user = scoped_user()
