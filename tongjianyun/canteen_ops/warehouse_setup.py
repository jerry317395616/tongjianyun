"""Provision each school's stock locations using the native ERPNext warehouse tree."""

import frappe
from frappe.model.delete_doc import check_if_doc_is_dynamically_linked, get_linked_docs

from tongjianyun.canteen_ops.common import lock_company


CANTEEN_WAREHOUSES = ("原料仓", "厨房仓", "隔离仓")
ERP_DEFAULTS = (
    ("Stores", "仓库", None),
    ("Work In Progress", "进行中", None),
    ("Finished Goods", "成品", None),
    ("Goods In Transit", "在途物料", "Transit"),
)


def install(_args=None):
    if not frappe.db.has_column("Company", "default_warehouse"):
        return
    companies = frappe.get_all("Company", filters={"is_group": 0}, pluck="name", order_by="name")
    return {company: provision_company(company) for company in companies}


def on_company_created(doc, method=None):
    if doc.flags.in_insert and not doc.is_group and not frappe.flags.in_setup_wizard:
        provision_company(doc.name)
        doc.default_warehouse = frappe.db.get_value("Company", doc.name, "default_warehouse")


def _names(english, chinese):
    return {english, chinese, frappe._(english)}


def _erp_template(company, warehouses):
    """Only recognize the complete set of unedited ERPNext defaults."""
    leaves = [row for row in warehouses if not row.is_group]
    if len(leaves) != len(ERP_DEFAULTS):
        return []
    parents = {row.parent_warehouse for row in leaves}
    if len(parents) != 1:
        return []
    root_name = parents.pop()
    root = next((row for row in warehouses if row.name == root_name and row.is_group), None)
    if not root or root.disabled or root.warehouse_name not in _names("All Warehouses", "所有仓库"):
        return []

    defaults = []
    for english, chinese, warehouse_type in ERP_DEFAULTS:
        matches = [row for row in leaves if row.warehouse_name in _names(english, chinese)]
        if len(matches) != 1:
            return []
        row = matches[0]
        if (row.warehouse_type or None) != warehouse_type or row.creation != row.modified:
            return []
        if row.name != f"{row.warehouse_name} - {company.abbr}" or row.account or row.disabled:
            return []
        defaults.append(row)
    return defaults


def _unused_default(doc, company, native_store):
    # Warehouse.on_trash can unlink Item Default and delete empty bins. Preflight
    # links and bins first so that the install never changes an item's settings.
    for doctype, filters in (
        ("Bin", {"warehouse": doc.name}),
        ("Stock Ledger Entry", {"warehouse": doc.name}),
        ("DefaultValue", {"defvalue": doc.name}),
        ("User Permission", {"allow": "Warehouse", "for_value": doc.name}),
        ("File", {"attached_to_doctype": "Warehouse", "attached_to_name": doc.name}),
    ):
        if frappe.db.exists(doctype, filters):
            return False

    links = get_linked_docs(doc)
    # ERPNext assigns Stores as the company default. Allow exactly that one
    # reference so other Company fields or linked records still block cleanup.
    if links and not (
        native_store and company.default_warehouse == doc.name and len(links) == 1
        and links[0]["reference_doctype"] == "Company"
        and links[0]["reference_docname"] == company.name
    ):
        return False
    try:
        check_if_doc_is_dynamically_linked(doc)
    except frappe.LinkExistsError:
        frappe.clear_last_message()
        return False
    return True


def _insert(company, label, parent=None, *, is_group=False):
    return frappe.get_doc({
        "doctype": "Warehouse",
        "warehouse_name": label,
        "company": company,
        "parent_warehouse": parent,
        "is_group": int(is_group),
    }).insert(ignore_permissions=True).name


def _parent(warehouses, defaults):
    if defaults:
        return defaults[0].parent_warehouse
    for row in warehouses:
        if row.is_group and not row.disabled and not row.parent_warehouse:
            return row.name
    for row in warehouses:
        if row.is_group and not row.disabled:
            return row.name


def provision_company(company_name):
    lock_company(company_name)
    company = frappe.db.get_value(
        "Company", company_name, ["name", "abbr", "is_group", "default_warehouse"], as_dict=True,
    )
    if not company or company.is_group:
        return

    warehouses = frappe.get_all(
        "Warehouse",
        filters={"company": company.name},
        order_by="lft asc",
        fields=["name", "warehouse_name", "is_group", "disabled", "parent_warehouse",
                "warehouse_type", "account", "creation", "modified"],
    )
    defaults = _erp_template(company, warehouses)
    by_label = {row.warehouse_name: row for row in warehouses}
    locations = {}
    conflicts = []
    parent = _parent(warehouses, defaults)
    for label in CANTEEN_WAREHOUSES:
        existing = by_label.get(label)
        if existing:
            if existing.is_group or existing.disabled or existing.warehouse_type == "Transit":
                conflicts.append(label)
            else:
                locations[label] = existing.name
            continue
        if not parent and "所有仓库" not in by_label:
            parent = _insert(company.name, "所有仓库", is_group=True)
        locations[label] = _insert(company.name, label, parent)

    removed = []
    if not conflicts and defaults and all(
        _unused_default(frappe.get_doc("Warehouse", row.name), company, index == 0)
        for index, row in enumerate(defaults)
    ):
        if company.default_warehouse == defaults[0].name:
            frappe.db.set_value("Company", company.name, "default_warehouse", locations["原料仓"])
        for row in defaults:
            frappe.delete_doc("Warehouse", row.name, ignore_permissions=True)
            removed.append(row.name)
    if not company.default_warehouse and "原料仓" in locations:
        frappe.db.set_value("Company", company.name, "default_warehouse", locations["原料仓"])
    if conflicts:
        frappe.logger("tongjianyun", allow_site=True).warning(
            "%s 的食堂仓库与现有档案冲突：%s", company.name, "、".join(conflicts))
    return dict(warehouses=locations, removed=removed, conflicts=conflicts)
