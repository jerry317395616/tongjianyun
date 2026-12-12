"""Explicit, repeatable metadata retirement and installation; never purge business data."""
from pathlib import Path

import frappe

from tongjianyun.canteen_ops.setup import report_names
from frappe.core.doctype.scheduled_job_type.scheduled_job_type import get_scheduler_events

WEEKLY_MENU = "Tongjianyun Weekly Menu"

REPORTS = (
    WEEKLY_MENU, "Weekly Recipe Nutrition Analysis", "Tongjianyun Meal Quality Indicators", "Tongjianyun Meal Ledger",
    "Tongjianyun Ingredient Analysis", "Tongjianyun Canteen Staffing Analysis", "Meal Ingredient Requirements",
) + report_names()


def retire_old_entries():
    """Target only app-owned metadata. Business records and role grants stay in place."""
    frappe.only_for("System Manager")
    for dt, name in (("Workspace", "童健云"), ("Sidebar", "Tongjianyun")):
        if not frappe.db.exists(dt, name):
            continue
        doc = frappe.get_doc(dt, name)
        if doc.get("standard") and doc.module == "Tongjianyun" and doc.get("app") in (None, "", "tongjianyun"):
            frappe.delete_doc(dt, name, ignore_permissions=True)
    _suppress_generated_sidebar()
    if frappe.db.get_value("Report", "Meal Weekly Plan", "reference_report") == WEEKLY_MENU:
        frappe.delete_doc("Report", "Meal Weekly Plan", ignore_permissions=True)
    if frappe.db.get_value("Page", "standard-dish-library", "module") == "Tongjianyun":
        frappe.delete_doc("Page", "standard-dish-library", ignore_permissions=True)
    stale = frappe.get_all("Scheduled Job Type", filters={"method": "tongjianyun.ai.expire_pending_approvals"},
                           pluck="name")
    for name in stale:
        frappe.delete_doc("Scheduled Job Type", name, ignore_permissions=True)


def _suppress_generated_sidebar():
    # Without an explicit Sidebar, Frappe would generate a second menu from raw
    # DocTypes (including archived records). Hide only its computed base rows.
    from frappe.desk.doctype.custom_sidebar.custom_sidebar import get_customization
    from frappe.desk.doctype.sidebar.sidebar import LINKED_IDENTITY_FIELDS, get_sidebar_bases, item_key

    module = "Tongjianyun"
    base = get_sidebar_bases([module]).get(module)
    if not base or (base.get("name") and not base.get("computed")):
        return
    current = get_customization(module, None)
    doc = (frappe.get_doc("Custom Sidebar", current.name, for_update=True) if current
           else frappe.new_doc("Custom Sidebar").update({"module": module, "user": ""}))
    keys = {item_key(row) for row in doc.sidebar_items}
    changed = False
    for row in base.rows:
        key = item_key(row)
        if key in keys:
            continue
        ref = {field: row.get(field) for field in LINKED_IDENTITY_FIELDS}
        ref.update(key=key, link_type=row.get("link_type") or "DocType", label=row.label, hidden=1, added=0)
        doc.append("sidebar_items", ref)
        keys.add(key)
        changed = True
    if changed:
        doc.save()


def install():
    if frappe.session.user != "Administrator" and "System Manager" not in frappe.get_roles():
        frappe.throw("需要系统管理员部署食谱报表。", frappe.PermissionError)
    if not frappe.db.exists("DocType", "Meal Planning Week"):
        frappe.throw("周食谱编排 DocType 尚未同步。")
    from frappe.modules.import_file import import_file_by_path

    from tongjianyun.setup.education_workspace import DASHBOARD_CHART_SPECS, NUMBER_CARD_SPECS

    root = Path(__file__).parent / "tongjianyun"
    # These are declared application metadata files. Use the framework importer,
    # including its standard Sidebar provenance handling, rather than raw SQL.
    report_slugs = map(frappe.scrub, REPORTS)
    files = [root / "report" / slug / f"{slug}.json" for slug in report_slugs]
    previous = frappe.flags.get("in_migrate")
    frappe.flags.in_migrate = True
    try:
        for path in files:
            import_file_by_path(str(path), force=True)
        retire_old_entries()
        if frappe.db.exists("DocType", "Desktop Icon"):
            for name in frappe.get_all("Desktop Icon", filters={"app": "tongjianyun"}, pluck="name"):
                frappe.db.set_value("Desktop Icon", name, "link", "/desk/膳食与食堂")
        active_jobs = {method for events in get_scheduler_events().values()
                       for methods in (events.values() if isinstance(events, dict) else [events]) for method in methods}
        for row in frappe.get_all("Scheduled Job Type", filters={"method": ["like", "tongjianyun.%"]}, fields=["name", "method", "stopped"]):
            if row.method not in active_jobs and not row.stopped:
                frappe.db.set_value("Scheduled Job Type", row.name, "stopped", 1)
        for row in frappe.get_all("Report", filters={"module": "Tongjianyun"}, fields=["name", "disabled"]):
            if row.name not in REPORTS and not row.disabled:
                frappe.db.set_value("Report", row.name, "disabled", 1)
        for doctype, specs in (("Dashboard Chart", DASHBOARD_CHART_SPECS), ("Number Card", NUMBER_CARD_SPECS)):
            filters = {"module": "Tongjianyun", "name": ["not in", [spec["name"] for spec in specs]]}
            for name in frappe.get_all(doctype, filters=filters, pluck="name"):
                frappe.delete_doc(doctype, name, ignore_permissions=True, force=True)
    finally:
        frappe.flags.in_migrate = previous
    frappe.clear_cache()
    return {"reports": list(REPORTS), "read_only": True, "legacy_records_preserved": True}
