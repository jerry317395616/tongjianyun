"""Register the independent cockpit without changing grants or personal docks."""

import frappe

from tongjianyun.setup.module_dock import sync_site_dock

APP = "tongjianyun"
MODULE = "Tongjianyun Cockpit"
SHELL = "智慧食堂驾驶舱"


def upgrade():
    if not frappe.db.exists("Module Def", MODULE):
        frappe.get_doc(
            dict(doctype="Module Def", module_name=MODULE, app_name=APP)
        ).insert(ignore_permissions=True)
    if frappe.db.get_value("Module Def", MODULE, "app_name") != APP:
        frappe.throw("驾驶舱模块名称冲突")
    frappe.setup_module_map()
    for dt in (
        "tongjianyun_cockpit_entry",
        "tongjianyun_smart_device",
        "tongjianyun_device_reading",
    ):
        frappe.reload_doc("tongjianyun_cockpit", "doctype", dt, force=True)
    frappe.reload_doc("tongjianyun_cockpit", "page", "canteen_cockpit", force=True)
    frappe.reload_doc("tongjianyun_cockpit", "sidebar", SHELL, force=True)
    install()


def install():
    if not frappe.db.exists("Sidebar", SHELL):
        frappe.reload_doc("tongjianyun_cockpit", "sidebar", SHELL, force=True)
    if not frappe.db.exists("Sidebar", {"name": SHELL, "module": MODULE}):
        frappe.throw("请核对驾驶舱导航归属")
    sync_site_dock(SHELL)
