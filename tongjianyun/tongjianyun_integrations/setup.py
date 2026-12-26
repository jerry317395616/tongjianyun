"""Install the Desk module without modifying personal docks or account bindings."""

import frappe
from frappe.desk.doctype.dock.dock import get_dock, resolve_app_dock, save_site_dock

APP = "tongjianyun"
MODULE = "Tongjianyun Integrations"
SHELL = "第三方集成中心"
PAGE = "integration-center"


def _check_owner():
    if frappe.db.get_value("Module Def", MODULE, "app_name") != APP:
        frappe.throw("第三方集成中心模块归属异常，请检查模块名称。")
    for dt, name in (("Page", PAGE), ("Sidebar", SHELL)):
        if frappe.db.exists(dt, name) and frappe.db.get_value(dt, name, "module") != MODULE:
            frappe.throw(f"{name} 已由其他模块使用。")


def upgrade():
    """Install the directory tables, sidebar and dispatcher without changing existing jobs."""
    from frappe.core.doctype.scheduled_job_type.scheduled_job_type import insert_single_event

    if not frappe.db.exists("Module Def", MODULE):
        frappe.get_doc(dict(doctype="Module Def", module_name=MODULE, app_name=APP)).insert(
            ignore_permissions=True
        )
    _check_owner()
    frappe.setup_module_map()
    for key in ("tjy_dingtalk_link", "tjy_dingtalk_run"):
        name = "Tjy DingTalk " + key.rsplit("_", 1)[1].title()
        owner = frappe.db.get_value("DocType", name, "module")
        if owner and owner != MODULE:
            frappe.throw("钉钉集成表已由其他模块使用。")
        frappe.reload_doc("tongjianyun_integrations", "doctype", key, force=True)
    insert_single_event("Cron", "tongjianyun.tongjianyun_integrations.directory.dispatch_due", "*/10 * * * *")
    refresh_navigation()
    install()


def refresh_navigation():
    """Refresh only this module's standard page and sidebar, preserving personal docks."""
    _check_owner()
    frappe.reload_doc("tongjianyun_integrations", "page", "integration_center", force=True)
    frappe.reload_doc("tongjianyun_integrations", "sidebar", SHELL, force=True)


def install():
    _check_owner()
    if not frappe.db.exists("Page", PAGE):
        frappe.reload_doc("tongjianyun_integrations", "page", "integration_center", force=True)
    if not frappe.db.exists("Sidebar", SHELL):
        frappe.reload_doc("tongjianyun_integrations", "sidebar", SHELL, force=True)
    entries = resolve_app_dock(APP, upto="site", gated=False)
    if any(row["link_type"] == "Sidebar" and row["link_to"] == SHELL for row in entries):
        return
    dock = get_dock(APP)
    rows = [row.as_dict() for row in dock.items] if dock else list(entries)
    rows.append(dict(link_type="Sidebar", link_to=SHELL, title=SHELL, icon="plug", added=1))
    save_site_dock(APP, rows)
