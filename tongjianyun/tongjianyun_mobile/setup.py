"""The portal is a web route. Desk access uses existing school roles."""

import frappe

MODULE = "Tongjianyun Mobile"


def upgrade():
    if not frappe.db.exists("Module Def", MODULE):
        frappe.get_doc(
            dict(doctype="Module Def", module_name=MODULE, app_name="tongjianyun")
        ).insert(ignore_permissions=True)
    if frappe.db.get_value("Module Def", MODULE, "app_name") != "tongjianyun":
        frappe.throw("移动作业中心模块归属冲突")
    frappe.setup_module_map()
    frappe.reload_doc(
        "tongjianyun_mobile", "doctype", "tongjianyun_mobile_operation", force=True
    )
    frappe.reload_doc("tongjianyun_mobile", "page", "mobile_work", force=True)
    install()


def install():
    if not frappe.db.exists("Page", {"name": "mobile-work", "module": MODULE}):
        frappe.throw("移动作业中心页面未安装，请检查模块归属。")
