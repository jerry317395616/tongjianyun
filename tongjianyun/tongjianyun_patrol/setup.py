"""Install just the independent patrol module. No grants, credentials or consent in fixtures."""

import frappe
from tongjianyun.setup.module_dock import sync_site_dock

APP = "tongjianyun"
MODULE = "Tongjianyun Patrol"
SHELL = "AI 智能巡检中心"
PAGE = "ai-patrol"
JOB = "tongjianyun.tongjianyun_patrol.jobs.tick"
TABLES = ("Policy", "Channel", "Task", "Usage", "Alert")


def _owned(dt, name):
    owner = frappe.db.get_value(dt, name, "module")
    if owner and owner != MODULE:
        frappe.throw(f"{name} 已由其他模块使用。")


def upgrade():
    """Targeted upgrade for an existing child site without re-running school seeders."""
    from frappe.core.doctype.scheduled_job_type.scheduled_job_type import insert_single_event

    if not frappe.db.exists("Module Def", MODULE):
        frappe.get_doc(dict(doctype="Module Def", module_name=MODULE, app_name=APP)).insert(
            ignore_permissions=True
        )
    if frappe.db.get_value("Module Def", MODULE, "app_name") != APP:
        frappe.throw("巡检模块归属异常。")
    frappe.setup_module_map()
    for suffix in TABLES:
        _owned("DocType", "Tjy Patrol " + suffix)
        frappe.reload_doc("tongjianyun_patrol", "doctype", "tjy_patrol_" + suffix.lower(), force=True)
    _owned("Page", PAGE)
    _owned("Sidebar", SHELL)
    frappe.reload_doc("tongjianyun_patrol", "page", "ai_patrol", force=True)
    frappe.reload_doc("tongjianyun_patrol", "sidebar", "ai_智能巡检中心", force=True)
    insert_single_event("Cron", JOB, "* * * * *")
    install()


def install():
    _owned("Page", PAGE)
    _owned("Sidebar", SHELL)
    if not frappe.db.exists("Page", PAGE):
        frappe.reload_doc("tongjianyun_patrol", "page", "ai_patrol", force=True)
    if not frappe.db.exists("Sidebar", SHELL):
        frappe.reload_doc("tongjianyun_patrol", "sidebar", "ai_智能巡检中心", force=True)
    for dt, fields in [
        ("Task", ["company", "day", "kind"]),
        ("Task", ["state", "deadline"]),
        ("Usage", ["company", "day", "state"]),
        ("Alert", ["camera", "rule_id", "recent"]),
    ]:
        frappe.db.add_index("Tjy Patrol " + dt, fields)
    sync_site_dock(SHELL)
