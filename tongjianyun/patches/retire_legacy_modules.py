"""Clear retired module registrations after the live models have moved."""

import frappe

TARGET_MODULE = "Tongjianyun"
RETIRED_MODULES = (
    "Kindergarten Administration and HR",
    "I ONE AI",
    "I ONE Mobile",
)
RETIRED_WORKSPACES = {"I-ONE AI": "I ONE AI", "I-ONE Mobile": "I ONE Mobile"}


def execute():
    retired = frappe.get_all(
        "Module Def", {"name": ["in", RETIRED_MODULES], "app_name": "tongjianyun", "custom": 0}, pluck="name"
    )
    if not retired:
        return
    old_module = {"module": ["in", retired]}
    remaining = frappe.get_all("DocType", old_module, ["name", "module", "custom", "issingle"])
    for doctype in remaining:
        if doctype.custom:
            continue
        if doctype.module != "I ONE AI" or not doctype.name.startswith("I-ONE ") or _has_data(doctype):
            frappe.throw(f"请先迁移「{doctype.name}」的单据定义和数据，再移除模块「{doctype.module}」。")

    for doctype in remaining:
        if doctype.custom:
            frappe.db.set_value("DocType", doctype.name, "module", TARGET_MODULE, update_modified=False)
        else:
            # Only empty, retired standard DocTypes can reach this branch.
            frappe.delete_doc("DocType", doctype.name, ignore_permissions=True, force=True)

    for name, module in RETIRED_WORKSPACES.items():
        if module in retired and frappe.db.get_value("Workspace", name, "module") == module:
            frappe.delete_doc("Workspace", name, ignore_permissions=True)

    for doctype in ("Report", "Workspace", "Dashboard Chart", "Number Card"):
        frappe.db.set_value(doctype, old_module, "module", TARGET_MODULE, update_modified=False)

    for module in retired:
        frappe.delete_doc("Module Def", module, ignore_permissions=True)


def _has_data(doctype):
    if doctype.issingle:
        return bool(frappe.db.get_singles_dict(doctype.name))
    return frappe.db.table_exists(doctype.name) and bool(frappe.db.count(doctype.name))
