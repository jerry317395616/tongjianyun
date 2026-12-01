"""Edit a standard dish's ingredient rows through its native BOM draft."""

from math import isfinite

import frappe

from tongjianyun.dish_library import (
    _can_select_company,
    _new_recipe_version,
    _recipe_versions,
    _recipes,
    _require,
    _supports_inline_ingredients,
    _valid_production_item,
    _visible,
)
from tongjianyun.ingredient_library import (
    ALIASES, MARKER as INGREDIENT, configured_conversion, conversion_rows, ingredient_groups,
)
from tongjianyun.menu_recommendation_engine import AGES
from tongjianyun.standard_recipes import AGE, CATEGORY, DISH, DISH_CATEGORY, DISH_DEFAULT_AGE, DRAFT, MARKER, NET_QTY, STATE


@frappe.whitelist()
@frappe.validate_and_sanitize_search_inputs
def ingredient_query(
    doctype: str, txt: str, searchfield: str, start: int, page_len: int, filters: dict | None = None
):
    """Search the food ingredient groups using the native BOM lookup."""
    from erpnext.manufacturing.doctype.bom.bom import item_query

    if doctype != "Item":
        return []
    ingredient_filters = {**(filters or {}), "item_group": ["in", ingredient_groups(include_sample=True)], DISH: 0}
    if not txt:
        matches = item_query(doctype, txt, searchfield, start, page_len, ingredient_filters)
        return [(code, item_name or code) for code, item_name, *_ in matches]
    limit = start + page_len
    normal = item_query(doctype, txt, searchfield, 0, limit, dict(ingredient_filters))
    pattern = "%" + txt.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"
    aliases = item_query(doctype, "", searchfield, 0, limit, {
        **ingredient_filters, INGREDIENT: 1, ALIASES: ["like", pattern],
    })
    matches = {code: item_name or code for code, item_name, *_ in (*normal, *aliases)}
    return list(matches.items())[start:limit]


def _context(dish, company, *, lock=False):
    _require("BOM")
    if not company:
        frappe.throw("请选择配方所属机构。")
    item = _visible("Item", dish, lock=lock)
    if not item.get(DISH) or not _valid_production_item(item):
        frappe.throw("请选择启用的自制标准菜品。")
    recipes = _recipes([dish], company=company, lock=lock)
    if not recipes and not _can_select_company(company):
        frappe.throw("当前账号无法访问该机构的配方。", frappe.PermissionError)
    current, draft = _recipe_versions(recipes, company)
    return item, draft or current, bool(draft)


def _editable_bom(selection, editing_draft, *, lock=False):
    if not editing_draft:
        _require("BOM", "create")
    bom = _visible("BOM", selection.name, lock=lock) if selection else None
    if editing_draft:
        bom.check_permission("write")
        if bom.docstatus != 0 or (bom.get(STATE) or DRAFT) != DRAFT:
            frappe.throw("请在配方表单撤回审核后，再编辑食材。")
    if bom and not _supports_inline_ingredients(bom):
        frappe.throw("按比例或工序计算用量的配方，请在原生配方表单中编辑。")
    if frappe.session.user != "Administrator":
        item_meta = frappe.get_meta("BOM Item")
        fields = [frappe.get_meta("BOM").get_field("items")]
        fields.extend(item_meta.get_field(key) for key in ("item_code", "qty", NET_QTY, "uom", "conversion_factor"))
        permissions_doc = bom or frappe.new_doc("BOM")
        readable = permissions_doc.get_permlevel_access("read")
        writable = permissions_doc.get_permlevel_access("write")
        if any(df.permlevel and (df.permlevel not in readable or df.permlevel not in writable) for df in fields):
            frappe.throw("当前账号无权编辑食材明细。", frappe.PermissionError)
    return bom


def _can_edit_age(bom):
    level = frappe.get_meta("BOM").get_field(AGE).permlevel
    if not level or frappe.session.user == "Administrator":
        return True
    doc = bom or frappe.new_doc("BOM")
    return level in doc.get_permlevel_access("read") and level in doc.get_permlevel_access("write")


@frappe.whitelist(methods=["GET"])
def load_editor(dish: str, company: str):
    item, selection, editing_draft = _context(dish, company)
    bom = _editable_bom(selection, editing_draft)
    age_fields = {"age_options": AGES, "age_editable": _can_edit_age(bom)}
    if not bom:
        item.apply_fieldlevel_read_permissions()
        return {"recipe": None, "modified": None, "mode": "new", "ingredients": [],
                "age": item.get(DISH_DEFAULT_AGE), **age_fields}
    bom.apply_fieldlevel_read_permissions()
    return {
        "recipe": bom.name, "modified": str(bom.modified), "mode": "draft" if editing_draft else "revision",
        "age": bom.get(AGE), **age_fields,
        "ingredients": [dict(
            row=row.name, item_code=row.item_code, name=row.get("item_name") or row.item_code,
            gross=row.qty, net=row.get(NET_QTY) or None, uom=row.uom,
        ) for row in bom.get("items") or []],
    }


@frappe.whitelist(methods=["POST"])
def save_ingredients(dish: str, company: str, ingredients: str, recipe: str | None = None,
                     modified: str | None = None, age: str | None = None):
    rows = _parse_ingredients(ingredients)
    item, selection, editing_draft = _context(dish, company, lock=True)
    if (selection.name if selection else None) != (recipe or None):
        frappe.throw("配方已变更，请重新加载配方后再编辑。")
    source = _editable_bom(selection, editing_draft, lock=True)
    if source and str(source.modified) != modified:
        frappe.throw("配方已变更，请重新加载配方后再编辑。")

    bom = source if editing_draft else _first_or_revised_bom(item, company, source)
    if age is not None:
        if not _can_edit_age(bom):
            frappe.throw("当前账号无权修改适用年龄。", frappe.PermissionError)
        if not age:
            bom.flags.tjy_skip_default_age = True
        if age != (bom.get(AGE) or ""):
            if age and age not in AGES:
                frappe.throw("请选择有效的适用年龄。")
            bom.set(AGE, age or None)
    existing = {row.name: child for row, child in zip(source.items, bom.items, strict=True)} if source else {}
    bom.set("items", [])
    allowed_groups = set(ingredient_groups(include_sample=True))
    for index, values in enumerate(rows, start=1):
        _apply_ingredient(bom, existing, values, index, allowed_groups)
    if editing_draft:
        bom.save()
    else:
        bom.insert()
    return {"recipe": bom.name}


def _first_or_revised_bom(item, company, source):
    # The Item lock also serializes the native copy-for-revision endpoint.
    if frappe.db.get_value("BOM", {MARKER: 1, "item": item.name, "company": company, "docstatus": 0},
                           "name", for_update=True):
        frappe.throw("该机构已有配方草稿，请刷新后打开已有草稿。")
    if source:
        bom = _new_recipe_version(source)
        bom.is_active = 1
        bom.is_default = source.is_default
        return bom
    if not item.get(DISH_CATEGORY):
        frappe.throw("请先填写并保存菜品分类。")
    bom = frappe.new_doc("BOM", item=item.name, company=company, quantity=1, uom=item.stock_uom, is_active=1, is_default=0)
    bom.set(MARKER, 1)
    bom.set(CATEGORY, item.get(DISH_CATEGORY))
    return bom


def _parse_ingredients(payload):
    try:
        rows = frappe.parse_json(payload)
    except ValueError:
        frappe.throw("食材明细格式有误，请重新加载配方后再编辑。")
    if not isinstance(rows, list) or not rows or not all(isinstance(row, dict) for row in rows):
        frappe.throw("请至少添加一条有效的食材明细。")
    return rows


def _quantity(value, index, label):
    try:
        number = float(str(value))
        if isfinite(number):
            return number
    except (ValueError, OverflowError):
        pass
    frappe.throw(f"第 {index} 行的{label}须为有效数字。")


def _apply_ingredient(bom, existing, values, index, allowed_groups):
    row_id = values.get("row")
    if row_id and (not isinstance(row_id, str) or row_id not in existing):
        frappe.throw(f"第 {index} 行食材已变更，请重新加载配方。")
    row = existing.pop(row_id) if row_id else None
    code = values.get("item_code")
    unit = values.get("uom")
    if not isinstance(code, str) or not code or code == bom.item:
        frappe.throw(f"请为第 {index} 行选择有效的食材。")
    if row and row.item_code != code:
        frappe.throw(f"第 {index} 行需要更换食材时，请删除原行并添加新行。")
    if not isinstance(unit, str) or not unit:
        frappe.throw(f"请选择第 {index} 行的食材单位。")
    gross = _quantity(values.get("gross"), index, "采购毛用量")
    net_value = values.get("net")
    net = _quantity(net_value, index, "可食净量") if net_value not in (None, "") else None
    if gross <= 0 or (net is not None and not 0 <= net <= gross):
        frappe.throw(f"第 {index} 行采购毛用量须大于 0，可食净量须在 0 与毛用量之间。")

    factor = float(row.conversion_factor or 0) if row and row.uom == unit else 0
    stock_uom = row.stock_uom if row else None
    if factor <= 0 or not stock_uom:
        factor, stock_uom = _checked_conversion(code, unit, index, is_new=row is None, allowed_groups=allowed_groups)
    stock_qty = gross * factor
    if not isfinite(stock_qty):
        frappe.throw(f"第 {index} 行换算后的食材用量超出允许范围。")
    line = bom.append("items", row) if row else bom.append("items", {"item_code": code})
    if row and row.uom != unit:
        line.rate = float(line.rate or 0) / float(line.conversion_factor or 1) * factor
    line.update(dict(uom=unit, stock_uom=stock_uom, qty=gross, conversion_factor=factor, stock_qty=stock_qty))
    line.set(NET_QTY, net)


def _checked_conversion(code, unit, index, *, is_new, allowed_groups):
    item = _visible("Item", code)
    # Keep previously saved components available when editing or revising a recipe.
    if is_new and (item.get(DISH) or item.item_group not in allowed_groups):
        frappe.throw(f"第 {index} 行须选择食材物料，请核对该物料的物料组。")
    if item.disabled or item.is_fixed_asset or not item.include_item_in_manufacturing:
        frappe.throw(f"第 {index} 行物料无法用于配方。")
    if not frappe.db.exists("UOM", {"name": unit, "enabled": 1}):
        frappe.throw(f"第 {index} 行食材单位未启用。")
    factor = configured_conversion(item, unit, conversion_rows([item]))
    if factor <= 0 or not isfinite(factor):
        frappe.throw(f"第 {index} 行食材需要配置该单位的换算系数。")
    return factor, item.stock_uom
