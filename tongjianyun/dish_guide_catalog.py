"""Install Shenzhen guide dishes and per-company draft recipes from the bundled snapshot."""
import json
from importlib.resources import files

import frappe

from tongjianyun.dish_library import DEFAULT_DISH_GROUP
from tongjianyun.food_reference_import import REFERENCE_FIELD
from tongjianyun.ingredient_library import MARKER as INGREDIENT
from tongjianyun.meal_planning import SLOT_FIELDS
from tongjianyun.standard_recipes import AGE, CATEGORY, DISH, DISH_CATEGORY, DISH_DEFAULT_AGE, MARKER, NET_QTY

GUIDE_FIELD = "custom_tjy_dish_guide_id"


def load_catalog():
    return json.loads(files("tongjianyun").joinpath("data", "shenzhen_dishes.json").read_text(encoding="utf-8"))


def dish_description(dish):
    return "<hr>".join(variant["description"] for variant in dish["variants"])


def _dish_item(dish):
    code = dish["code"]
    fields = ["name", "disabled", "is_purchase_item", "stock_uom", DISH, GUIDE_FIELD]
    item = frappe.db.get_value("Item", {GUIDE_FIELD: code}, fields, as_dict=True)
    if not item:
        item = frappe.db.get_value("Item", code, fields + ["description"], as_dict=True)
        if item:
            if (not item.get(DISH) or item.get(GUIDE_FIELD)
                    or f"导入编号 {code}</p>" not in (item.description or "")):
                return None
            frappe.db.set_value("Item", item.name, GUIDE_FIELD, code, update_modified=False)
    if item:
        if item.get(DISH) and not item.disabled and not item.is_purchase_item and item.stock_uom == "份":
            return item.name
        return None
    if frappe.db.exists("Item", {"item_name": dish["name"], "is_purchase_item": 0, "disabled": 0}):
        return None
    return frappe.get_doc({
        "doctype": "Item", "item_code": code, "item_name": dish["name"], DISH: 1, GUIDE_FIELD: code,
        DISH_CATEGORY: dish["category"], DISH_DEFAULT_AGE: dish["default_age"],
        "stock_uom": "份", "item_group": DEFAULT_DISH_GROUP,
        "is_stock_item": 1, "is_purchase_item": 0, "is_sales_item": 0,
        "description": dish_description(dish),
        **{field: int(slot in dish["meals"]) for slot, field in SLOT_FIELDS.items()},
    }).insert(set_name=code).name


def _materials(unit):
    rows = frappe.get_all("Item", filters={INGREDIENT: 1, "disabled": 0, "include_item_in_manufacturing": 1,
        "is_fixed_asset": 0, DISH: 0}, fields=["name", "stock_uom", REFERENCE_FIELD], limit_page_length=0)
    if not rows or not frappe.db.exists("UOM", {"name": unit, "enabled": 1, "must_be_whole_number": 0}):
        return {}
    factors = {r.parent: r.conversion_factor for r in frappe.get_all("UOM Conversion Detail",
        filters={"parenttype": "Item", "parentfield": "uoms", "uom": unit,
                 "parent": ["in", [row.name for row in rows]]}, fields=["parent", "conversion_factor"],
        limit_page_length=0)}
    result = {}
    for row in rows:
        reference = row.get(REFERENCE_FIELD) or ""
        if reference.startswith("nlc:"):
            food_id = reference.removeprefix("nlc:")
        elif not reference and row.name.startswith("TJY-REF-NLC-"):
            food_id = row.name.removeprefix("TJY-REF-NLC-")
        else:
            continue
        factor = 1 if row.stock_uom == unit else factors.get(row.name)
        if factor and factor > 0:
            result[food_id] = (row.name, row.stock_uom, factor)
    return result


def _seed_recipes(company, dishes, unit):
    existing = set(frappe.get_all("BOM", filters={"company": company, GUIDE_FIELD: ["is", "set"]},
                                  pluck=GUIDE_FIELD, limit_page_length=0))
    materials = _materials(unit)
    currency = frappe.get_cached_value("Company", company, "default_currency")
    for dish, item in dishes:
        for variant in dish["variants"]:
            lines = variant.get("ingredients")
            source = variant["source"]
            if not lines or source in existing:
                continue
            if source != dish["code"] and frappe.db.exists("Item", source):
                frappe.logger("tongjianyun", allow_site=True).warning("指南配方 %s 的旧菜品档案尚待合并", source)
                continue
            # Recognise the original child imports, including drafts re-linked by an Item merge.
            legacy = frappe.db.get_value("BOM", {"name": f"BOM-{source}-001", "company": company,
                "item": item, MARKER: 1}, ["name", GUIDE_FIELD, "description"], as_dict=True)
            if legacy and not legacy.get(GUIDE_FIELD) and f"导入编号 {source}</p>" in (legacy.description or ""):
                frappe.db.set_value("BOM", legacy.name, GUIDE_FIELD, source, update_modified=False)
                continue
            if any(line["food_id"] not in materials for line in lines):
                frappe.logger("tongjianyun", allow_site=True).warning("指南配方 %s 缺少可用标准食材或克换算", source)
                continue
            bom = frappe.new_doc("BOM", item=item, company=company, quantity=1, uom="份",
                                 currency=currency, conversion_rate=1, is_active=1, is_default=0)
            bom.update({MARKER: 1, GUIDE_FIELD: source, AGE: variant["age"], CATEGORY: dish["category"]})
            for line in lines:
                food, stock_unit, factor = materials[line["food_id"]]
                bom.append("items", {"item_code": food, "uom": unit, "qty": line["gross"],
                    NET_QTY: line["net"], "stock_uom": stock_unit, "conversion_factor": factor})
            bom.insert(ignore_permissions=True)


def install_catalog():
    # One lock covers installs, wizard completion, and simultaneous Company inserts.
    if not frappe.db.get_value("Item Group", DEFAULT_DISH_GROUP, "name", for_update=True):
        return
    pack = load_catalog()
    dishes = []
    for dish in pack["dishes"]:
        item = _dish_item(dish)
        if item:
            dishes.append((dish, item))
        else:
            frappe.logger("tongjianyun", allow_site=True).warning("指南菜品 %s 与本站物料冲突或已停用", dish["code"])
    companies = frappe.get_all("Company", filters={"is_group": 0}, pluck="name", limit_page_length=0)
    for name in companies:
        _seed_recipes(name, dishes, pack["ingredient_uom"])


def on_company_created(doc, method=None):
    if (doc.flags.in_insert and not doc.is_group and not frappe.flags.in_setup_wizard
            and frappe.db.has_column("Item", GUIDE_FIELD) and frappe.db.has_column("BOM", GUIDE_FIELD)):
        # Company creation only provisions recipes for dishes already installed on this site.
        if not frappe.db.get_value("Item Group", DEFAULT_DISH_GROUP, "name", for_update=True):
            return
        installed = dict(frappe.get_all("Item", filters={DISH: 1, "disabled": 0, "is_purchase_item": 0,
            "stock_uom": "份", GUIDE_FIELD: ["is", "set"]}, fields=[GUIDE_FIELD, "name"], as_list=True,
            limit_page_length=0))
        if installed:
            pack = load_catalog()
            dishes = [(d, installed[d["code"]]) for d in pack["dishes"] if d["code"] in installed]
            _seed_recipes(doc.name, dishes, pack["ingredient_uom"])
