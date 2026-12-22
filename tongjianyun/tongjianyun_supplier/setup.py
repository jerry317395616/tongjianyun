"""The portal is a web route. Desk access uses existing school roles."""

import frappe

MODULE = "Tongjianyun Supplier"


def upgrade():
    if not frappe.db.exists("Module Def", MODULE):
        frappe.get_doc(
            dict(doctype="Module Def", module_name=MODULE, app_name="tongjianyun")
        ).insert(ignore_permissions=True)
    if frappe.db.get_value("Module Def", MODULE, "app_name") != "tongjianyun":
        frappe.throw("供应商协同中心模块归属冲突")
    frappe.setup_module_map()
    frappe.reload_doc(
        "tongjianyun_supplier", "doctype", "tongjianyun_supplier_record", force=True
    )
    frappe.reload_doc("tongjianyun_supplier", "page", "supplier_desk", force=True)
    install()


def install():
    if not frappe.db.exists("Page", {"name": "supplier-desk", "module": MODULE}):
        frappe.throw("供应商协同中心页面未安装，请检查模块归属。")
