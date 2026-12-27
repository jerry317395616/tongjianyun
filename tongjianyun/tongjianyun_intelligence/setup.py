"""Install just the independent intelligence module. No grants, credentials or consent in fixtures."""

import frappe
from tongjianyun.setup.module_dock import sync_site_dock

APP = "tongjianyun"
MODULE = "Tongjianyun Intelligence"
SHELL = "AI 智能管理中心"
PAGE = "ai-center"
JOB = "tongjianyun.tongjianyun_intelligence.jobs.tick"
TABLES = ("Record",)


def _owned(dt, name):
    owner = frappe.db.get_value(dt, name, "module")
    if owner and owner != MODULE:
        frappe.throw(f"{name} 已由其他模块使用。")


def upgrade():
    """Targeted upgrade for an existing child site without re-running school seeders."""
    from frappe.core.doctype.scheduled_job_type.scheduled_job_type import (
        insert_single_event,
    )

    if not frappe.db.exists("Module Def", MODULE):
        frappe.get_doc(
            dict(doctype="Module Def", module_name=MODULE, app_name=APP)
        ).insert(ignore_permissions=True)
    if frappe.db.get_value("Module Def", MODULE, "app_name") != APP:
        frappe.throw("智能管理模块归属异常。")
    frappe.setup_module_map()
    for suffix in TABLES:
        _owned("DocType", "Tjy Intelligence " + suffix)
        frappe.reload_doc(
            "tongjianyun_intelligence",
            "doctype",
            "tjy_intelligence_" + suffix.lower(),
            force=True,
        )
    _owned("Page", PAGE)
    _owned("Sidebar", SHELL)
    frappe.reload_doc("tongjianyun_intelligence", "page", "ai_center", force=True)
    frappe.reload_doc(
        "tongjianyun_intelligence", "sidebar", "ai_智能管理中心", force=True
    )
    insert_single_event("Cron", JOB, "*/10 * * * *")
    install()


def install():
    _owned("Page", PAGE)
    _owned("Sidebar", SHELL)
    if not frappe.db.exists("Page", PAGE):
        frappe.reload_doc("tongjianyun_intelligence", "page", "ai_center", force=True)
    if not frappe.db.exists("Sidebar", SHELL):
        frappe.reload_doc(
            "tongjianyun_intelligence", "sidebar", "ai_智能管理中心", force=True
        )
    frappe.db.add_index(
        "Tjy Intelligence Record", ["company", "canteen", "kind", "day"]
    )
    sync_site_dock(SHELL)
