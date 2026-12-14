import frappe
from frappe import _
from frappe.www.login import get_context as get_frappe_login_context

from tongjianyun.hooks import app_logo_url, app_title

no_cache = True


def get_context(context):
    get_frappe_login_context(context)
    chinese = (frappe.local.lang or "").lower().startswith("zh")
    context.title = "登录童健云" if chinese else _("Login to {0}").format(app_title)
    context.app_name = app_title
    context.logo = app_logo_url
    if chinese:
        from tongjianyun.account_login import methods
        enabled = methods()
        identifiers = [name for name, active in (("用户名", enabled["username"]), ("手机号", enabled["mobile"]),
                                                ("邮箱", True)) if active]
        context.login_name_placeholder = "请输入" + " / ".join(identifiers)
        context.login_label = "登录账号"
    else:
        context.login_name_placeholder = context.login_label
    context.password_placeholder = "请输入密码" if chinese else _("Enter your password")
    context.show_password_label = "显示密码" if chinese else _("Show Password")
    context.hide_password_label = "隐藏密码" if chinese else _("Hide Password")
    return context
