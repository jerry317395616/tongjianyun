"""Install the NLC food composition snapshot and its illustrations without network access."""

import gzip
import json
from collections import defaultdict
from hashlib import sha256
from importlib.resources import files

import frappe

from tongjianyun.food_composition_supplement import complete_catalog
from tongjianyun.food_group_catalog import (
    CATALOG_ROOT, LEAF_PARENTS, SUPPLEMENTAL_GROUP, UNCLASSIFIED_LEAF, catalog_leaf_name,
)
from tongjianyun.food_nutrition import PROFILE, nutrient_values
from tongjianyun.food_reference_import import REFERENCE_FIELD, _stock_uom
from tongjianyun.ingredient_library import ALIASES, MARKER
from tongjianyun.nutrition_math import NUTRIENTS, number


def load_catalog():
    resource = files("tongjianyun").joinpath("data", "nlc_food_catalog.json.gz")
    with resource.open("rb") as stream, gzip.GzipFile(fileobj=stream) as catalog:
        return complete_catalog(json.load(catalog), NUTRIENTS)


def _validate_pack(pack):
    foods = pack["foods"]
    ids = {row["id"] for row in foods}
    if pack["basis"] != "100g_edible" or len(ids) != len(foods) or not foods:
        frappe.throw("内置食材数据包的来源编号或营养计量基准有误。")
    images = files("tongjianyun").joinpath("public", "images", "food_reference", "nlc")
    for food in foods:
        source_id = food["id"]
        if not (source_id.isascii() and source_id.isdigit()
                and food["source_url"] == f"https://nlc.chinanutri.cn/fq/foodinfo/{source_id}.html"
                and food["image"] == f"/assets/tongjianyun/images/food_reference/nlc/{source_id}.jpg"
                and food["source_nutrients"] and food["nutrients"]
                and not (food["nutrients"].keys() - NUTRIENTS.keys())):
            frappe.throw(f"内置食材记录有误，请核对来源编号 {source_id}。")
        if sha256(images.joinpath(f"{source_id}.jpg").read_bytes()).hexdigest() != food["image_sha256"]:
            frappe.throw(f"内置食材图片校验失败，请检查安装包中的 {source_id}.jpg。")


def _ensure_group(name, parent, is_group):
    existing = frappe.db.get_value("Item Group", name, ["parent_item_group", "is_group"])
    if existing:
        if tuple(existing) != (parent, is_group):
            frappe.throw(f"物料组「{name}」与内置分类冲突，请核对上级和分组类型。")
        return
    frappe.get_doc({"doctype": "Item Group", "item_group_name": name,
                    "parent_item_group": parent, "is_group": is_group}).insert()


def _supplemental_leaf():
    _ensure_group(SUPPLEMENTAL_GROUP, CATALOG_ROOT, 1)
    # Early imports used this leaf under the supplemental group. A site's ordinary
    # dry goods group elsewhere in the tree retains its own meaning.
    if frappe.db.exists("Item Group", {"name": "干货", "parent_item_group": SUPPLEMENTAL_GROUP, "is_group": 0}):
        return "干货"
    _ensure_group(UNCLASSIFIED_LEAF, SUPPLEMENTAL_GROUP, 0)
    return UNCLASSIFIED_LEAF


def _group_for(food, supplemental):
    if food["category"] == "其它" and not food["subcategory"]:
        return supplemental
    leaf = catalog_leaf_name(food["category"], food["subcategory"])
    if LEAF_PARENTS.get(leaf) != food["category"]:
        frappe.throw(f"内置食材「{food['name']}」的分类与官网目录不匹配。")
    return leaf


def _units():
    unit = _stock_uom()
    if not frappe.db.exists("UOM", "Gram"):
        frappe.get_doc({"doctype": "UOM", "uom_name": "Gram", "enabled": 1, "must_be_whole_number": 0}).insert()
    grams_enabled = frappe.db.exists("UOM", {"name": "Gram", "enabled": 1, "must_be_whole_number": 0})
    return unit if grams_enabled else None


def _insert_item(food, code, reference, group, unit):
    aliases = "\n".join(value for value in (food.get("aliases"), food.get("english_name")) if value)
    return frappe.get_doc({
        "doctype": "Item", "item_code": code, "item_name": food["name"], "item_group": group,
        "image": food["image"], MARKER: 1, ALIASES: aliases, REFERENCE_FIELD: reference,
        "stock_uom": unit, "is_stock_item": 1, "is_purchase_item": 1, "is_sales_item": 0,
        "include_item_in_manufacturing": 1, "uoms": [{"uom": "Gram", "conversion_factor": 0.001}],
    }).insert()


def _source_json(food):
    return json.dumps(food["source_nutrients"], ensure_ascii=False, allow_nan=False)


def _matches_legacy_profile(profile, food):
    borrowed = {row["field"] for row in food["source_nutrients"] if row.get("fdc_id")}
    expected = {key: number(str(value)) for key, value in food["nutrients"].items() if key not in borrowed}
    if nutrient_values(profile) != expected:
        return False
    if not profile.source_nutrients:
        return True
    try:
        return json.loads(profile.source_nutrients) == [row for row in food["source_nutrients"] if not row.get("fdc_id")]
    except (TypeError, ValueError):
        return False


def _insert_profile(food, item, version):
    source = (f"中国疾病预防控制中心营养与健康所 · {food['name']} · {version}\n"
              f"每 100 克可食部 · 官网编号 {food['id']}\n{food['source_url']}\n{food['estimate_reference']}")
    profile = frappe.get_doc({
        "doctype": PROFILE, "item_code": item, "reference_version": version,
        "source_reference": source, "source_nutrients": _source_json(food), **food["nutrients"],
    }).insert()
    profile.submit()


def _is_source_profile(row, food):
    return row.docstatus == 1 and food["source_url"] in (row.source_reference or "").splitlines()


def _existing_records():
    item_rows = frappe.get_all("Item",
        or_filters=[["item_code", "like", "TJY-REF-NLC-%"], [REFERENCE_FIELD, "like", "nlc:%"]],
        fields=["name", "item_code", "item_group", "image", "disabled", MARKER, REFERENCE_FIELD],
        limit_page_length=0)
    by_code = {row.item_code: row for row in item_rows}
    by_ref = {row.get(REFERENCE_FIELD): row for row in item_rows if row.get(REFERENCE_FIELD)}
    profiles = defaultdict(list)
    if item_rows:
        for row in frappe.get_all(PROFILE, filters={"item_code": ["in", [item.name for item in item_rows]],
                                  "docstatus": ["<", 2]},
                                  fields=["name", "item_code", "docstatus", "source_reference", "reference_version"],
                                  order_by="approved_at desc, name desc", limit_page_length=0):
            profiles[row.item_code].append(row)
    return by_code, by_ref, profiles


def _sync_profile(food, item, rows, version, result):
    for row in rows:
        if not _is_source_profile(row, food):
            continue
        if row.reference_version == version:
            return
        if not row.reference_version:
            # Older imports linked the source by its official URL and kept the raw
            # values in an attachment. Only annotate an exact numeric match.
            profile = frappe.get_doc(PROFILE, row.name)
            if _matches_legacy_profile(profile, food):
                row.reference_version = version.split("+", 1)[0]
                frappe.db.set_value(PROFILE, row.name, "reference_version", row.reference_version, update_modified=False)
                result["linked_profiles"] += 1
    if any(not _is_source_profile(row, food) or not row.reference_version for row in rows):
        result["review"].append({"item": item, "reason": "已有园方营养档案、草稿或与内置来源数值不同"})
        return
    _insert_profile(food, item, version)
    result["created_profiles"] += 1


def import_catalog():
    pack = load_catalog()
    _validate_pack(pack)
    if not frappe.db.get_value("Item Group", CATALOG_ROOT, "name", for_update=True):
        frappe.throw("请先创建标准食材分类。")
    supplemental = _supplemental_leaf()
    unit = _units()
    by_code, by_ref, profiles = _existing_records()
    result = {"created_items": 0, "created_profiles": 0, "linked_profiles": 0, "review": []}
    for food in pack["foods"]:
        code = f"TJY-REF-NLC-{food['id']}"
        ref = f"nlc:{food['id']}"
        group = _group_for(food, supplemental)
        item = by_ref.get(ref) or by_code.get(code)
        if item:
            rows = profiles[item.name]
            legacy = not item.get(REFERENCE_FIELD) and any(_is_source_profile(row, food) for row in rows)
            if (not item.get(MARKER) or item.disabled or item.item_group != group
                    or (item.get(REFERENCE_FIELD) != ref and not legacy)):
                result["review"].append({"reference": ref, "item": item.name, "reason": "已有物料的来源、状态或分类冲突"})
                continue
            if legacy:
                frappe.db.set_value("Item", item.name, REFERENCE_FIELD, ref, update_modified=False)
            if not item.image:
                frappe.db.set_value("Item", {"name": item.name, "image": ["is", "not set"]},
                                    "image", food["image"], update_modified=False)
        else:
            if not unit:
                result["review"].append({"reference": ref, "reason": "请启用可使用小数的公斤和克单位"})
                continue
            item = _insert_item(food, code, ref, group, unit)
            result["created_items"] += 1
            rows = []
        _sync_profile(food, item.name, rows, pack["version"], result)
    return result
