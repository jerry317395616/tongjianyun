"""The dish catalog projects native Item and BOM records into the same workflow."""

from unicodedata import normalize
from uuid import uuid4

import frappe
from erpnext import get_default_company
from frappe.database.query import Engine
from frappe.model.document import copy_doc
from frappe.utils import cint

from tongjianyun.standard_recipes import (
    AGE, CATEGORY, CATEGORIES, DISH, DISH_CATEGORY, DRAFT, MARKER, NET_QTY, PENDING, PUBLISHED, REPLACES, STATE,
)

PAGE_SIZE = 20
BOM_FIELDS = ("name", "item", "company", "docstatus", "is_active", "is_default", CATEGORY, STATE, REPLACES)
DEFAULT_DISH_GROUP = "食谱样例菜品"


def _require(doctype, action="read"):
    frappe.has_permission(doctype, action, throw=True)


def _visible(doctype, name, *, lock=False):
    if not frappe.get_list(doctype, filters={"name": name}, pluck="name", page_length=1):
        frappe.throw("当前账号无法访问此记录。", frappe.PermissionError)
    doc = frappe.get_doc(doctype, name, for_update=lock)
    doc.check_permission("read")
    return doc


def _same_name(first, second):
    return normalize("NFKC", first).casefold() == normalize("NFKC", second).casefold()


def _valid_production_item(item):
    return not (item.disabled or item.is_purchase_item)


def _available_unit():
    return "份" if frappe.db.exists("UOM", {"name": "份", "enabled": 1}) else ""


def _available_dish_group():
    if not (frappe.has_permission("Item Group", "select") or frappe.has_permission("Item Group", "read")):
        return ""
    groups = frappe.get_list(
        "Item Group", filters={"name": DEFAULT_DISH_GROUP, "is_group": 0},
        pluck="name", limit_page_length=1,
    )
    return groups[0] if groups else ""


def _new_item_code():
    return f"DISH-{uuid4().hex[:12].upper()}"


def _same_name_items(label, *, lock=False):
    if lock:
        # Hold the native metadata row until the insert transaction completes.
        frappe.db.get_value("DocType", "Item", "name", for_update=True)
    candidates = Engine().get_query(
        "Item", fields=["name", "item_name", "item_group", "stock_uom"],
        filters={"item_name": label, "disabled": 0, "is_purchase_item": 0},
        ignore_permissions=False, for_update=lock, limit=20,
    ).run(as_dict=True)
    return [row for row in candidates if _same_name(row.item_name, label)]


@frappe.whitelist(methods=["GET"])
def dish_options(label: str = ""):
    _require("Item")
    _require("Item", "create")
    label = label.strip()[:140]
    if label:
        return {"matches": _same_name_items(label)}
    return {
        "item_code": _new_item_code(),
        "default_unit": _available_unit(),
        "default_item_group": _available_dish_group(),
    }


def validate_new_dish(doc, method=None):
    if not doc.get(DISH):
        return
    doc.item_name = (doc.item_name or "").strip()
    if not doc.item_name or len(doc.item_name) > 140 or doc.get(DISH_CATEGORY) not in CATEGORIES:
        frappe.throw("请填写有效的菜名和菜品分类。")
    if _same_name_items(doc.item_name, lock=True):
        frappe.throw("已有同名自制菜品，请核对后使用现有菜品。")
    if not doc.stock_uom or not frappe.db.exists("UOM", {"name": doc.stock_uom, "enabled": 1}):
        frappe.throw("请选择启用的默认单位。")
    doc.item_code = doc.item_code or _new_item_code()
    doc.is_purchase_item = 0


def enroll_dish(item, category=None):
    current = frappe.db.get_value("Item", item, [DISH, DISH_CATEGORY], as_dict=True, for_update=True)
    if not current:
        return
    changes = {}
    if not current.get(DISH):
        changes[DISH] = 1
    if not current.get(DISH_CATEGORY) and category in CATEGORIES:
        changes[DISH_CATEGORY] = category
    if changes:
        frappe.db.set_value("Item", item, changes, update_modified=False)


def enroll_from_recipe(doc, method=None):
    if doc.get(MARKER):
        enroll_dish(doc.item, doc.get(CATEGORY))


def _recipes(items, *, company=None, lock=False):
    filters = {MARKER: 1, "item": ["in", items]}
    if company:
        filters["company"] = company
    if not lock:
        return frappe.get_list(
            "BOM", filters=filters, fields=list(BOM_FIELDS),
            order_by="creation desc, name desc", limit_page_length=0,
        )
    return Engine().get_query(
        "BOM", filters=filters, fields=list(BOM_FIELDS), ignore_permissions=False,
        order_by="creation desc, name desc", for_update=True,
    ).run(as_dict=True)


def _recipe_versions(recipes, company):
    scoped = [row for row in recipes if company and row.get("company") == company]
    active = [row for row in scoped if row.docstatus == 1 and row.is_active]
    current = max(active, key=lambda row: bool(row.get("is_default")), default=None)
    drafts = [row for row in scoped if row.docstatus == 0]
    draft = max(drafts, key=lambda row: row.get(STATE) == PENDING, default=None)
    return current, draft


def _can_select_company(company):
    return bool((frappe.has_permission("Company", "select") or frappe.has_permission("Company", "read"))
                and frappe.get_list("Company", filters={"name": company}, pluck="name", page_length=1))


def _supports_inline_ingredients(bom):
    return not (bom.get("set_qty_based_on_percentage") or bom.get("track_semi_finished_goods"))


def _preview_ingredients(bom):
    bom.apply_fieldlevel_read_permissions()
    rows = bom.get("items")
    if rows is None:
        return None
    return [dict(
        name=row.get("item_name") or row.get("item_code"),
        gross=row.get("qty"), net=row.get(NET_QTY) or None, uom=row.get("uom"),
    ) for row in rows]


def _summary(dish, recipes):
    current = next((row for row in recipes if row.docstatus == 1 and row.is_active), None)
    draft = next((row for row in recipes if row.docstatus == 0), None)
    recipe = current or draft or next(iter(recipes), None)
    state = PUBLISHED if current else (
        (draft.get(STATE) or DRAFT) if draft else ("无在用配方" if recipes else "待配置配方")
    )
    return {
        "name": dish.name, "label": dish.item_name, "unit": dish.stock_uom,
        "category": dish.get(DISH_CATEGORY) or (recipe.get(CATEGORY) if recipe else None),
        "recipes": len(recipes), "state": state, "current": current.name if current else None,
        "draft_state": (draft.get(STATE) or DRAFT) if current and draft else None,
        "can_make_recipe": _valid_production_item(dish),
    }


def _check_dish(name):
    _require("BOM")
    dish = _visible("Item", name)
    recipes = _recipes([name])
    if not (dish.get(DISH) or recipes):
        frappe.throw("请选择库中的菜品。")
    return dish, recipes


@frappe.whitelist(methods=["GET"])
def dishes(search: str = "", start: int = 0):
    _require("Item")
    _require("BOM")
    item = frappe.qb.DocType("Item")
    known = Engine().get_query("BOM", fields=["item"], filters={MARKER: 1}, ignore_permissions=False)
    query = Engine().get_query(
        item, fields=["name", "item_name", "stock_uom", "disabled", "is_purchase_item", DISH_CATEGORY],
        ignore_permissions=False,
        order_by="item_name asc, name asc",
    ).where((getattr(item, DISH) == 1) | item.name.isin(known))
    search = str(search or "").strip()[:140]
    if search:
        pattern = "%" + search.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"
        query = query.where(item.item_name.like(pattern) | item.name.like(pattern))
    found = query.limit(PAGE_SIZE + 1).offset(max(0, cint(start))).run(as_dict=True)
    page = found[:PAGE_SIZE]
    grouped = {row.name: [] for row in page}
    if grouped:
        for recipe in _recipes(list(grouped)):
            grouped[recipe.item].append(recipe)
    return {
        "rows": [_summary(row, grouped[row.name]) for row in page],
        "has_more": len(found) > PAGE_SIZE, "page_size": PAGE_SIZE,
        "can_create_dish": bool(frappe.has_permission("Item", "create")),
        "can_create_recipe": bool(frappe.has_permission("BOM", "create")),
        "categories": list(CATEGORIES), "default_unit": _available_unit(),
    }


@frappe.whitelist(methods=["GET"])
def detail(dish: str):
    item, recipes = _check_dish(dish)
    can_create = _valid_production_item(item) and frappe.has_permission("BOM", "create")
    return {
        "dish": _summary(item, recipes),
        "recipes": [dict(
            name=row.name, company=row.company, from_recipe=row.get(REPLACES),
            state=PUBLISHED if row.docstatus == 1 else ("已作废" if row.docstatus == 2 else row.get(STATE) or DRAFT),
            active=bool(row.is_active), can_copy=row.docstatus == 1 and bool(row.is_active),
        ) for row in recipes],
        "can_create_recipe": bool(can_create),
    }


@frappe.whitelist(methods=["GET"])
def recipe_preview(dish: str, company: str | None = None):
    item, recipes = _check_dish(dish)
    companies = {row.company for row in recipes if row.get("company")}
    preferred = get_default_company()
    if preferred and preferred not in companies and _can_select_company(preferred):
        companies.add(preferred)
    if company and company not in companies:
        frappe.throw("当前账号无法访问该机构的配方。", frappe.PermissionError)
    if not company and preferred in companies:
        company = preferred
    if not company and len(companies) == 1:
        company = next(iter(companies))

    current, draft = _recipe_versions(recipes, company)
    preview = None
    if current:
        bom = _visible("BOM", current.name)
        preview = {
            "name": bom.name,
            "inline_edit": _supports_inline_ingredients(bom),
            "ingredients": _preview_ingredients(bom),
            "age": bom.get(AGE),
        }
    draft_info = None
    if draft:
        bom = _visible("BOM", draft.name)
        state = draft.get(STATE) or DRAFT
        draft_info = {"name": bom.name, "state": state,
                      "can_edit": state == DRAFT and _valid_production_item(item) and bom.has_permission("write"),
                      "inline_edit": _supports_inline_ingredients(bom), "ingredients": _preview_ingredients(bom),
                      "age": bom.get(AGE)}
    can_create = _valid_production_item(item) and frappe.has_permission("BOM", "create")
    return {
        "company": company, "companies": sorted(companies), "current": preview,
        "draft": draft_info, "can_create_recipe": bool(can_create),
    }


@frappe.whitelist(methods=["POST"])
def save_dish(label: str, category: str, unit: str | None = None,
              item_group: str | None = None, existing: str | None = None):
    _require("Item")
    _require("BOM")
    label = str(label or "").strip()
    if not label or len(label) > 140 or category not in CATEGORIES:
        frappe.throw("请填写有效的菜名和菜品分类。")
    if existing:
        item = _visible("Item", existing, lock=True)
        if not _valid_production_item(item) or not _same_name(item.item_name, label):
            frappe.throw("选择的物料与当前菜名或自制菜品条件不一致。")
        if not item.get(DISH):
            item.set(DISH, 1)
            item.set(DISH_CATEGORY, category)
            item.save()
        return {"dish": item.name}

    _require("Item", "create")
    matches = _same_name_items(label, lock=True)
    if matches:
        return {"matches": matches}
    if not unit or not item_group:
        frappe.throw("请为新菜品选择默认单位和物料组。")
    if not frappe.db.exists("UOM", {"name": unit, "enabled": 1}):
        frappe.throw("请选择启用的默认单位。")
    item = frappe.new_doc("Item", item_code=_new_item_code(), item_name=label,
                          item_group=item_group, stock_uom=unit, is_purchase_item=0, disabled=0)
    item.set(DISH, 1)
    item.set(DISH_CATEGORY, category)
    item.insert()
    return {"dish": item.name}


@frappe.whitelist(methods=["POST"])
def copy_recipe(dish: str, source: str):
    _require("BOM", "create")
    item, _ = _check_dish(dish)
    if not _valid_production_item(item):
        frappe.throw("请先启用菜品并确认其为自制物料。")
    previous = _visible("BOM", source)
    if previous.item != item.name or previous.docstatus != 1 or not previous.is_active or not previous.get(MARKER):
        frappe.throw("请选择该菜品已发布且启用的配方作为新版来源。")
    frappe.db.get_value("Item", item.name, "name", for_update=True)
    waiting = Engine().get_query(
        "BOM", fields=["name"], filters={MARKER: 1, "item": item.name, REPLACES: previous.name, "docstatus": 0},
        ignore_permissions=False, for_update=True, limit=1,
    ).run(as_dict=True)
    if waiting:
        return {"recipe": waiting[0].name}
    recipe = _new_recipe_version(previous)
    recipe.insert()
    return {"recipe": recipe.name}


def _new_recipe_version(previous):
    recipe = copy_doc(previous, ignore_no_copy=False)
    recipe.docstatus = 0
    recipe.set(MARKER, 1)
    recipe.set(REPLACES, previous.name)
    return recipe
