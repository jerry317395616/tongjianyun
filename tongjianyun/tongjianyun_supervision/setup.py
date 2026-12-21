"""Make the shipped supervision sidebar available on the Tongjianyun app rail."""
import frappe
from frappe.desk.doctype.dock.dock import get_dock, resolve_app_dock, save_site_dock

APP = "tongjianyun"
MODULE = "Tongjianyun Supervision"
SHELL = "区域监管中心"
PAGE = "regional-supervision"
DIRECTORY = "school-directory"


def install():
    # Standard Module Def, Page and Sidebar ship with the app. Older installations
    # may still point the page at Tongjianyun after a metadata-only upgrade.
    owner = frappe.db.get_value("Module Def", MODULE, "app_name")
    if owner != APP:
        frappe.throw("请先同步童健云的区域监管模块。")
    for page in ("regional-home", PAGE, DIRECTORY, "school-role-menus", "regional-staff", "regional-workforce", "regional-students",
                 "regional-companions", "meal-companion-booking", "regional-dishes", "regional-meal-cost", "school-meal-reference", "regional-foods", "school-foods", "regional-pricing", "regional-orders", "regional-funds", "regional-expenses", "regional-stock-funds", "regional-meal-balance", "regional-settlements", "regional-video", "regional-alarms", "regional-inventory", "regional-bureau", "regional-nutrition-reports", "school-nutrition-reports", "regional-complaints", "school-complaints", "regional-warnings", "school-warnings", "regional-ledgers", "school-ledgers", "regional-receipts", "regional-tickets", "regional-vendors", "school-supply-rates", "school-admissions"):
        page_module = frappe.db.get_value("Page", page, "module")
        if page_module is None or (page == PAGE and page_module == "Tongjianyun"):
            frappe.reload_doc(frappe.scrub(MODULE), "page", frappe.scrub(page), force=True)
        if frappe.db.get_value("Page", page, "module") != MODULE:
            frappe.throw("区域监管页面归属冲突，请核对页面模块。")
    if not frappe.db.exists("Sidebar", SHELL):
        frappe.reload_doc(frappe.scrub(MODULE), "sidebar", SHELL, force=True)
    if not frappe.db.exists("Sidebar", {"name": SHELL, "module": MODULE}):
        frappe.throw("区域监管中心与已有导航重名，请核对模块归属。")

    # A previously saved site dock does not automatically pick up new modules.
    # Append only our own entry. Never modify individual users' dock preferences.
    entries = resolve_app_dock(APP, upto="site", gated=False)
    if any(row["link_type"] == "Sidebar" and row["link_to"] == SHELL for row in entries):
        return
    dock = get_dock(APP)
    rows = [row.as_dict() for row in dock.items] if dock else entries
    rows.append(dict(link_type="Sidebar", link_to=SHELL, title=SHELL, icon="chart-bar", added=1))
    save_site_dock(APP, rows)
