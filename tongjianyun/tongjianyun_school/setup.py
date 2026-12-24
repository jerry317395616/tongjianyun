"""Register the independent school without changing grants or personal docks."""

import frappe
from frappe.desk.doctype.dock.dock import get_dock, resolve_app_dock, save_site_dock

APP = "tongjianyun"
MODULE = "Tongjianyun School"
SHELL = "学校管理中心"


def upgrade():
    if not frappe.db.exists("Module Def", MODULE):
        frappe.get_doc(
            dict(doctype="Module Def", module_name=MODULE, app_name=APP)
        ).insert(ignore_permissions=True)
    if frappe.db.get_value("Module Def", MODULE, "app_name") != APP:
        frappe.throw("学校管理中心模块名称冲突")
    frappe.setup_module_map()
    frappe.reload_doc(
        "tongjianyun_school", "doctype", "tongjianyun_school_record", force=True
    )
    if frappe.db.get_value("DocType", "Tjy School Org Entry", "module") not in (None, MODULE):
        frappe.throw("组织管理记录已属于其他模块。")
    frappe.reload_doc("tongjianyun_school", "doctype", "tjy_school_org_entry", force=True)
    frappe.reload_doc("tongjianyun_school", "page", "school_center", force=True)
    frappe.reload_doc("tongjianyun_school", "sidebar", SHELL, force=True)
    install()


def install():
    if not frappe.db.exists("Sidebar", SHELL):
        frappe.reload_doc("tongjianyun_school", "sidebar", SHELL, force=True)
    if not frappe.db.exists("Sidebar", {"name": SHELL, "module": MODULE}):
        frappe.throw("请核对学校管理中心导航归属")
    entries = resolve_app_dock(APP, upto="site", gated=False)
    if any(
        row["link_type"] == "Sidebar" and row["link_to"] == SHELL for row in entries
    ):
        return
    dock = get_dock(APP)
    rows = [row.as_dict() for row in dock.items] if dock else entries
    rows.append(
        dict(link_type="Sidebar", link_to=SHELL, title=SHELL, icon="school", added=1)
    )
    save_site_dock(APP, rows)
