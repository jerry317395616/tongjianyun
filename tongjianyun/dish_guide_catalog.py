"""Install Shenzhen guide dishes and per-company draft recipes from the bundled snapshot."""
import json
from hashlib import sha256
from importlib.resources import files

import frappe

from tongjianyun.dish_library import DEFAULT_DISH_GROUP
from tongjianyun.food_group_catalog import available_catalog_leaves
from tongjianyun.ingredient_library import MARKER as INGREDIENT, REFERENCE_FIELD
from tongjianyun.item_group_cleanup import remove_unused_root_groups
from tongjianyun.meal_planning import SLOT_FIELDS
from tongjianyun.standard_recipes import (
    AGE, CATEGORY, DISH, DISH_CATEGORY, DISH_DEFAULT_AGE, GUIDE_NOTE, GUIDE_REFERENCE_PREFIX, MARKER, NET_QTY,
)

GUIDE_FIELD = "custom_tjy_dish_guide_id"
LEGACY_REVIEW_GROUP = "指南食材待核对"
REFERENCE_UNITS = {"g": "Gram", "mL": "Millilitre"}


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


def _reference_identity(label, uom):
    digest = sha256(f"{label}|{uom}".encode()).hexdigest()[:18].upper()
    return GUIDE_REFERENCE_PREFIX + digest, f"tjy-guide:{digest}"


def _reference_ingredient(line, group):
    label = line["reference_name"]
    uom = REFERENCE_UNITS[line["unit"]]
    code, reference = _reference_identity(label, uom)
    fields = ["name", REFERENCE_FIELD, "stock_uom", "disabled"]
    existing = (frappe.db.get_value("Item", code, fields, as_dict=True)
                or frappe.db.get_value("Item", {REFERENCE_FIELD: reference}, fields, as_dict=True))
    if existing:
        if existing.get(REFERENCE_FIELD) != reference or existing.stock_uom != uom or existing.disabled:
            frappe.throw(f"指南待核对食材「{label}」的档案有冲突或已停用。")
        return existing.name, uom, 1
    if not frappe.db.exists("UOM", uom):
        frappe.get_doc(doctype="UOM", uom_name=uom, enabled=1, must_be_whole_number=0).insert()
    if not frappe.db.exists("UOM", {"name": uom, "enabled": 1, "must_be_whole_number": 0}):
        frappe.throw(f"指南食材需要启用支持小数的计量单位「{uom}」。")
    item = frappe.get_doc(doctype="Item", item_code=code, item_name=f"待核对 · {label}",
                         description="仅用于录入指南原表净带量。送审前请换成本园实际食材并确认采购毛用量。",
                         item_group=group, stock_uom=uom, is_stock_item=0, is_purchase_item=0,
                         is_sales_item=0, include_item_in_manufacturing=1, **{REFERENCE_FIELD: reference})
    return item.insert(set_name=code).name, uom, 1


def _seed_recipes(company, dishes, pack, *, reference_only=False):
    unit = pack["ingredient_uom"]
    existing = set(frappe.get_all("BOM", filters={"company": company, GUIDE_FIELD: ["is", "set"]},
                                  pluck=GUIDE_FIELD, limit_page_length=0))
    materials = _materials(unit)
    currency = frappe.get_cached_value("Company", company, "default_currency")
    created = 0
    for dish, item in dishes:
        for variant in dish["variants"]:
            verified = variant.get("ingredients")
            reference_lines = variant.get("reference_ingredients")
            if reference_only and not reference_lines:
                continue
            lines = verified or reference_lines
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
            if any(line.get("food_id") not in materials for line in lines if line.get("food_id")):
                frappe.logger("tongjianyun", allow_site=True).warning("指南配方 %s 缺少可用标准食材或克换算", source)
                continue
            bom = frappe.new_doc("BOM", item=item, company=company, quantity=1, uom="份",
                                 currency=currency, conversion_rate=1, is_active=1, is_default=0)
            bom.update({MARKER: 1, GUIDE_FIELD: source, AGE: variant.get("age") or variant["guide_age"],
                        CATEGORY: dish["category"]})
            if reference_lines:
                bom.set(GUIDE_NOTE, variant["description"] + "<p>待核对食材保留原表净带量。"
                        "请按实际采购规格替换该食材，填写采购毛用量后送审。</p>")
            for line in lines:
                if line.get("reference_name"):
                    group = pack["reference_groups"][line["reference_name"]]
                    food, stock_unit, factor = _reference_ingredient(line, group)
                    qty, line_uom = line["net"], stock_unit
                else:
                    food, stock_unit, factor = materials[line["food_id"]]
                    qty, line_uom = line["gross"], unit
                bom.append("items", {"item_code": food, "uom": line_uom, "qty": qty,
                    NET_QTY: line["net"], "stock_uom": stock_unit, "conversion_factor": factor})
            bom.insert(ignore_permissions=True)
            existing.add(source)
            created += 1
    return created


def migrate_reference_groups(pack):
    if not frappe.db.exists("Item Group", LEGACY_REVIEW_GROUP):
        return
    groups = pack["reference_groups"]
    missing = set(groups.values()) - set(available_catalog_leaves())
    if missing:
        frappe.throw("标准食材分类缺少明细：" + "、".join(sorted(missing)))
    targets = {_reference_identity(label, uom)[1]: group for label, group in groups.items()
               for uom in REFERENCE_UNITS.values()}
    for row in frappe.get_all("Item", filters={"item_group": LEGACY_REVIEW_GROUP},
                              fields=["name", REFERENCE_FIELD], order_by="name", limit_page_length=0):
        group = targets.get(row.get(REFERENCE_FIELD))
        if group:
            doc = frappe.get_doc("Item", row.name, for_update=True)
            if doc.item_group == LEGACY_REVIEW_GROUP and doc.get(REFERENCE_FIELD) == row.get(REFERENCE_FIELD):
                doc.item_group = group
                doc.save()
    result = remove_unused_root_groups([LEGACY_REVIEW_GROUP])
    if result["retained"]:
        frappe.logger("tongjianyun", allow_site=True).warning("保留历史指南食材分组：%s", result["retained"])


def install_catalog():
    # One lock covers installs, wizard completion, and simultaneous Company inserts.
    if not frappe.db.get_value("Item Group", DEFAULT_DISH_GROUP, "name", for_update=True):
        return
    pack = load_catalog()
    migrate_reference_groups(pack)
    dishes = []
    for dish in pack["dishes"]:
        item = _dish_item(dish)
        if item:
            dishes.append((dish, item))
        else:
            frappe.logger("tongjianyun", allow_site=True).warning("指南菜品 %s 与本站物料冲突或已停用", dish["code"])
    companies = frappe.get_all("Company", filters={"is_group": 0}, pluck="name", limit_page_length=0)
    for name in companies:
        _seed_recipes(name, dishes, pack)


def backfill_reference_recipes(company):
    """Create missing guide reference drafts for an existing company."""
    frappe.only_for("System Manager")
    if not frappe.db.exists("Company", {"name": company, "is_group": 0}):
        frappe.throw("请选择有效的园所。")
    if not frappe.db.get_value("Item Group", DEFAULT_DISH_GROUP, "name", for_update=True):
        frappe.throw("请先初始化标准菜品库。")
    pack = load_catalog()
    dishes = []
    for dish in pack["dishes"]:
        if not any(v.get("reference_ingredients") for v in dish["variants"]):
            continue
        item = frappe.db.get_value("Item", {GUIDE_FIELD: dish["code"], DISH: 1, "disabled": 0}, "name")
        if item:
            dishes.append((dish, item))
    created = _seed_recipes(company, dishes, pack, reference_only=True)
    return {"company": company, "dishes": len(dishes), "created": created}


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
            _seed_recipes(doc.name, dishes, pack)
