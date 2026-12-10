"""Retire unused setup fixtures without changing historical document links."""

import frappe
from frappe.model.delete_doc import check_if_doc_is_dynamically_linked, check_if_doc_is_linked
from frappe.utils.nestedset import get_root_of

ERP_PRESETS = ("Products", "Raw Material", "Services", "Sub Assemblies", "Consumable")
LEGACY_GROUPS = ("粮油及主食", "蔬菜", "水果", "肉禽水产", "蛋奶及豆制品", "干货", "调味品")


def remove_unused_presets(_args=None):
    """Run after application installation and after ERPNext seeds its setup wizard fixtures."""
    return cleanup_unused_groups()


def cleanup_unused_groups(*, include_legacy=False):
    frappe.only_for("System Manager")
    language = frappe.db.get_single_value("System Settings", "language")
    names = set(ERP_PRESETS)
    names.update(frappe._(label) for label in ERP_PRESETS)
    if language:
        names.update(frappe._(label, lang=language) for label in ERP_PRESETS)
    if include_legacy:
        names.update(LEGACY_GROUPS)
    return remove_unused_root_groups(names)


def remove_unused_root_groups(names):
    frappe.only_for("System Manager")
    result = {"removed": [], "retained": {}}
    root = get_root_of("Item Group")
    if not root:
        return result
    frappe.db.get_value("Item Group", root, "name", for_update=True)
    candidates = frappe.get_all("Item Group", filters={
        "name": ["in", sorted(names)], "is_group": 0, "parent_item_group": root,
    }, pluck="name", order_by="name")

    for name in candidates:
        doc = frappe.get_doc("Item Group", name, for_update=True)
        if doc.parent_item_group != root or doc.is_group:
            continue
        if doc.image or doc.taxes or doc.item_group_defaults or _used_as_default(name):
            result["retained"][name] = "已有配置或默认值"
            continue
        frappe.db.savepoint("remove_item_group")
        try:
            check_if_doc_is_linked(doc)
            check_if_doc_is_dynamically_linked(doc)
            doc.delete()
        except frappe.LinkExistsError:
            frappe.db.rollback(save_point="remove_item_group")
            frappe.clear_last_message()
            result["retained"][name] = "已有业务引用"
        else:
            result["removed"].append(name)
    return result


def _used_as_default(name):
    # Metadata defaults and per-user defaults are stored as strings, outside Link validation.
    return (
        frappe.db.exists("DefaultValue", {"defvalue": name})
        or frappe.db.exists("Property Setter", {"property": "default", "value": name})
        or any(frappe.db.exists(dt, {"fieldtype": "Link", "options": "Item Group", "default": name})
               for dt in ("DocField", "Custom Field"))
    )
