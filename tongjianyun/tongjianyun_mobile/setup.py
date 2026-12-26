"""Install mobile pages without changing school data, roles or existing docks."""

import frappe

from tongjianyun.setup.module_dock import sync_site_dock

MODULE = "Tongjianyun Mobile"
PAGE = "mobile-work"
SHELL = "移动工作台"
TABLES = (
    "Tongjianyun Mobile Operation",
    "Tjy Mobile Policy",
    "Tjy Mobile Profile",
    "Tjy Mobile Sync",
    "Tjy Mobile Delivery",
)


def _owned(doctype, name):
    owner = frappe.db.get_value(doctype, name, "module")
    if owner and owner != MODULE:
        frappe.throw(f"{name} 已由其他模块使用。")


def upgrade():
    if not frappe.db.exists("Module Def", MODULE):
        frappe.get_doc(
            dict(doctype="Module Def", module_name=MODULE, app_name="tongjianyun")
        ).insert(ignore_permissions=True)
    if frappe.db.get_value("Module Def", MODULE, "app_name") != "tongjianyun":
        frappe.throw("移动工作台模块归属冲突")
    frappe.setup_module_map()
    for name in TABLES:
        _owned("DocType", name)
        frappe.reload_doc(
            "tongjianyun_mobile", "doctype", frappe.scrub(name), force=True
        )
    _owned("Page", PAGE)
    _owned("Sidebar", SHELL)
    frappe.reload_doc("tongjianyun_mobile", "page", "mobile_work", force=True)
    frappe.reload_doc("tongjianyun_mobile", "sidebar", SHELL, force=True)
    install()
    from frappe.core.doctype.scheduled_job_type.scheduled_job_type import insert_events

    insert_events(
        {
            "cron": {
                "*/10 * * * *": [
                    "tongjianyun.tongjianyun_mobile.notifications.dispatch"
                ]
            }
        }
    )


def install():
    for dt, name in (("Page", PAGE), ("Sidebar", SHELL)):
        _owned(dt, name)
        if not frappe.db.exists(dt, name):
            frappe.reload_doc(
                "tongjianyun_mobile", frappe.scrub(dt), frappe.scrub(name), force=True
            )
    for dt, fields in [
        (TABLES[0], ["canteen", "work_date", "actor"]),
        ("Tjy Mobile Sync", ["canteen", "reported"]),
        ("Tjy Mobile Delivery", ["canteen", "creation"]),
    ]:
        frappe.db.add_index(dt, fields)
    sync_site_dock(SHELL)
