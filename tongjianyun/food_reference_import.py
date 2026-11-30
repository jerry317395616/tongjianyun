"""Install reviewed, redistributable food composition data bundled with the app."""

import json
from importlib.resources import files

import frappe

from tongjianyun.food_group_catalog import CATALOG_ROOT, LEAF_PARENTS, catalog_leaf_name
from tongjianyun.food_nutrition import PROFILE
from tongjianyun.ingredient_library import MARKER
from tongjianyun.nutrition_math import NUTRIENTS

REFERENCE_FIELD = "custom_tjy_food_reference"


def load_reference_pack():
    resource = files("tongjianyun").joinpath("data", "ingredient_nutrition_pilot.json")
    return json.loads(resource.read_text(encoding="utf-8"))


def install_reference_foods():
    """Install the bundled Chinese reference catalogue in the caller's transaction."""
    from tongjianyun.nlc_food_catalog import import_catalog

    frappe.only_for("System Manager")
    return import_catalog()


def install_usda_pilot():
    """Explicitly import the original five-food USDA pilot."""
    frappe.only_for("System Manager")
    return _import_pack(load_reference_pack())


def _stock_uom():
    for unit in ("Kg", "公斤", "千克"):
        name = frappe.db.get_value("UOM", {"name": unit, "enabled": 1, "must_be_whole_number": 0}, "name")
        if name:
            return name
    # ERPNext can install its standard units after the app's first install hook.
    if not frappe.db.exists("UOM", "Kg"):
        return frappe.get_doc({"doctype": "UOM", "uom_name": "Kg", "enabled": 1,
                               "must_be_whole_number": 0}).insert().name
    return None


def _import_pack(pack):
    if pack["basis"] != "100g_edible":
        frappe.throw("内置营养数据须按每 100 克可食部提供。")
    if not frappe.db.get_value("Item Group", CATALOG_ROOT, "name", for_update=True):
        frappe.throw("请先创建标准食材分类。")

    result = {"created_items": 0, "created_profiles": 0, "review": []}
    for food in pack["foods"]:
        reference = f"{pack['source_key']}:{food['id']}"
        group = catalog_leaf_name(food["category"], food["subcategory"])
        if LEAF_PARENTS.get(group) != food["category"] or not food["nutrients"] or food["nutrients"].keys() - NUTRIENTS.keys():
            frappe.throw(f"请核对内置食材「{food['name']}」的分类和营养指标。")
        item = frappe.db.get_value("Item", {REFERENCE_FIELD: reference},
                                   ["name", "item_group", MARKER, "disabled"], as_dict=True, for_update=True)
        if not item:
            code = f"TJY-REF-{pack['source_key'].upper()}-{food['id']}"
            conflict = frappe.db.exists("Item", {"item_name": food["name"]}) or frappe.db.exists("Item", code)
            if conflict:
                result["review"].append({"reference": reference, "item": conflict, "reason": "已有同名或同编码物料"})
                continue
            unit = _stock_uom()
            if not unit:
                result["review"].append({"reference": reference, "reason": "请核对可使用小数的公斤库存单位"})
                continue
            item = frappe.get_doc({
                "doctype": "Item", "item_code": code, "item_name": food["name"], "item_group": group,
                "stock_uom": unit, "is_stock_item": 1, "is_purchase_item": 1, "is_sales_item": 0,
                "include_item_in_manufacturing": 1, MARKER: 1, REFERENCE_FIELD: reference,
            }).insert()
            result["created_items"] += 1
        if item.disabled or not item.get(MARKER) or item.item_group != group:
            result["review"].append({"reference": reference, "item": item.name, "reason": "园方已修改食材分类或状态"})
            continue
        filters = {"item_code": item.name}
        if frappe.db.exists(PROFILE, {**filters, "reference_version": pack["version"], "docstatus": 1}):
            continue
        current = frappe.db.get_value(PROFILE, {**filters, "docstatus": 1}, ["name", "reference_version"],
                                      order_by="approved_at desc, name desc", as_dict=True)
        if (current and not current.reference_version) or frappe.db.exists(PROFILE, {**filters, "docstatus": 0}):
            result["review"].append({"reference": reference, "item": item.name, "reason": "已有园方营养档案或待审核草稿"})
            continue
        profile = frappe.get_doc({
            "doctype": PROFILE, "item_code": item.name, "reference_version": pack["version"],
            "source_reference": f"{pack['source']} · {pack['version']} · {reference}\n"
                                f"{food['source_name']}（每 100 克可食部）\n{food['source_url']}",
            "source_nutrients": json.dumps(food["source_nutrients"], ensure_ascii=False, indent=2, allow_nan=False),
            **food["nutrients"],
        })
        profile.insert()
        profile.submit()
        result["created_profiles"] += 1
    return result
