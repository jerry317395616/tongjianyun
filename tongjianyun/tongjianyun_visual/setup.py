"""Install just the independent visual module. No grants, credentials or consent in fixtures."""

import frappe
from tongjianyun.setup.module_dock import sync_site_dock

APP = "tongjianyun"
MODULE = "Tongjianyun Visual"
SHELL = "AI 视觉核验中心"
PAGE = "ai-visual"
JOB = "tongjianyun.tongjianyun_visual.jobs.tick"
TABLES = ("Policy", "Channel", "Event", "Decision", "Terminal", "Media")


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
        frappe.throw("核验模块归属异常。")
    frappe.setup_module_map()
    for suffix in TABLES:
        _owned("DocType", "Tjy Visual " + suffix)
        frappe.reload_doc("tongjianyun_visual", "doctype", "tjy_visual_" + suffix.lower(), force=True)
    _owned("Page", PAGE)
    _owned("Sidebar", SHELL)
    frappe.reload_doc("tongjianyun_visual", "page", "ai_visual", force=True)
    frappe.reload_doc("tongjianyun_visual", "sidebar", "ai_视觉核验中心", force=True)
    insert_single_event("Cron", JOB, "*/10 * * * *")
    install()


def install():
    _owned("Page", PAGE)
    _owned("Sidebar", SHELL)
    if not frappe.db.exists("Page", PAGE):
        frappe.reload_doc("tongjianyun_visual", "page", "ai_visual", force=True)
    if not frappe.db.exists("Sidebar", SHELL):
        frappe.reload_doc("tongjianyun_visual", "sidebar", "ai_视觉核验中心", force=True)
    for dt, fields in [
        ("Event", ["company", "canteen", "day", "scene"]),
        ("Event", ["company", "canteen", "billed_on"]),
        ("Event", ["camera", "captured"]),
        ("Decision", ["company", "canteen", "day", "scene"]),
        ("Decision", ["subject", "creation"]),
        ("Media", ["company", "canteen", "captured"]),
        ("Media", ["event_id", "kind"]),
        ("Media", ["expires"]),
    ]:
        frappe.db.add_index("Tjy Visual " + dt, fields)
    sync_site_dock(SHELL)
