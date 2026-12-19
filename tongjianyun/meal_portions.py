"""Build meal-scoped portions and ingredient lists without changing the standard recipe."""

from contextvars import ContextVar
from decimal import Decimal, InvalidOperation

import frappe
from frappe.utils import flt, getdate
from tongjianyun import meal_planning as planning

from tongjianyun.dish_library import _supports_inline_ingredients, _visible
from tongjianyun.recipe_nutrition import SNAPSHOT
from tongjianyun.standard_recipes import MARKER, NET_QTY, REPLACES, STATE

SOURCE = "custom_tjy_meal_recipe_source"
SCOPE = "custom_tjy_meal_recipe_scope"
PENDING = "custom_tjy_meal_portions"
INGREDIENT_KEYS = "custom_tjy_portion_ingredient_keys"
_ADDED = "item:"
_BUILDING = ContextVar("tjy_meal_recipe_building", default=False)


class MealExecutionBOM:
    def manage_default_bom(self):
        if not self.get(SOURCE):
            return super().manage_default_bom()


def meal_scope(week, date, slot):
    return planning._digest([week, str(getdate(date)), slot])


def _check_recipe(bom, company):
    if bom.docstatus != 1 or not bom.is_active or bom.quantity != 1 or bom.company != company:
        frappe.throw("请选择本园所已发布且启用的单份配方。")


def _recipes(name, company, scope):
    current = _visible("BOM", name)
    _check_recipe(current, company)
    source = current.get(SOURCE)
    if not source:
        return current, current
    if current.get(SCOPE) != scope:
        frappe.throw("这份带量配方属于其他餐次。")
    standard = _visible("BOM", source)
    if (standard.get(SOURCE) or standard.item != current.item or standard.company != company
            or standard.docstatus != 1 or standard.quantity != 1):
        frappe.throw("本餐带量缺少有效的标准配方来源。")
    _ingredient_rows(current, standard)
    return current, standard


def _ingredient_rows(current, standard):
    bases = {row.name: row for row in standard.items}
    saved = current.get(INGREDIENT_KEYS) if current is not standard else None
    keys = frappe.parse_json(saved) if saved else list(bases)
    if (not isinstance(keys, list) or len(keys) != len(current.items)
            or not all(isinstance(key, str) for key in keys) or len(set(keys)) != len(keys)):
        frappe.throw("本餐带量的食材明细无效。")
    rows = []
    for key, row in zip(keys, current.items, strict=True):
        base = bases.get(key)
        if not (base and (base.item_code, base.uom) == (row.item_code, row.uom)
                or not base and saved and key == _ADDED + row.item_code):
            frappe.throw("本餐带量与来源配方的食材明细不一致。")
        rows.append((key, base, row))
    return rows


def _can_compose(standard):
    return (_supports_inline_ingredients(standard) and not standard.get("with_operations")
            and not any(row.get("bom_no") for row in standard.items))


@frappe.whitelist(methods=["GET"])
def details(week_name: str, meal_date: str, meal_type: str, bom_name: str):
    week = _visible("Meal Planning Week", week_name)
    if meal_type not in planning.SLOTS or getdate(meal_date) not in planning._dates(week):
        frappe.throw("请选择本周的有效餐次。")
    current, standard = _recipes(bom_name, week.company, meal_scope(week_name, meal_date, meal_type))
    return _portion_details(current, standard)


def _portion_details(current, standard):
    adjustable = bool(standard.is_active and _supports_inline_ingredients(standard))
    current.apply_fieldlevel_read_permissions()
    if standard is not current:
        standard.apply_fieldlevel_read_permissions()
    if not current.get("items") or not standard.get("items"):
        return {"adjustable": False, "rows": []}
    return {
        "adjustable": adjustable, "composable": adjustable and _can_compose(standard),
        "composed": bool(current.get(INGREDIENT_KEYS)),
        "rows": [_portion_row(key, base, row) for key, base, row in _ingredient_rows(current, standard)],
        "standard_rows": [_portion_row(row.name, row, row) for row in standard.items],
    }


def _portion_row(key, base, row):
    return dict(row=key, item=row.item_code, name=row.get("item_name") or row.item_code, uom=row.uom,
                standard_gross=base.qty if base else None, standard_net=(base.get(NET_QTY) or None) if base else None,
                gross=row.qty, net=row.get(NET_QTY) or None,
                gross_precision=row.precision("qty"), net_precision=row.precision(NET_QTY))


def _ingredient_filters():
    from tongjianyun.ingredient_library import MARKER as INGREDIENT

    return {INGREDIENT: 1, "disabled": 0, "is_fixed_asset": 0, "has_variants": 0,
            "include_item_in_manufacturing": 1}


@frappe.whitelist(methods=["GET"])
def ingredient_options(search: str = "", start: int = 0, week_name: str = ""):
    from frappe.database.query import Engine
    from tongjianyun.food_reference_import import REFERENCE_FIELD
    from tongjianyun.ingredient_library import ALIASES
    from tongjianyun.weekly_menu_editor import _catalog_read_scope

    if not frappe.has_permission("Item", "read"):
        return {"rows": [], "has_more": False, "page_size": 20}

    query = Engine().get_query("Item", filters=_ingredient_filters(), or_filters=_catalog_read_scope("Item"),
                               fields=["name", "item_name", "image", "stock_uom"], ignore_permissions=False,
                               order_by="item_name asc, name asc")
    item = frappe.qb.DocType("Item")
    if week_name:
        from tongjianyun.tongjianyun_supervision.food_scope import blocked

        denied = blocked(_visible("Meal Planning Week", week_name).company)
        if denied:
            query = query.where(item.name.notin(sorted(denied)))
    reference = getattr(item, REFERENCE_FIELD)
    query = query.where(reference.isnull() | ~reference.like("tjy-guide:%"))
    if term := search.strip()[:100]:
        term = "%" + term.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"
        query = query.where(item.name.like(term) | item.item_name.like(term) | getattr(item, ALIASES).like(term))
    options = query.offset(max(0, start)).limit(21).run(as_dict=True)
    row = frappe.new_doc("BOM Item")
    precision = dict(gross_precision=row.precision("qty"), net_precision=row.precision(NET_QTY))
    return {
        "rows": [dict(row=_ADDED + item.name, item=item.name, name=item.item_name, image=item.image,
                      uom=item.stock_uom, **precision) for item in options[:20]],
        "has_more": len(options) > 20, "page_size": 20,
    }


def preview(week, date, slot, name, requested=None):
    from tongjianyun import recipe_nutrition

    current, standard = _recipes(name, week.company, meal_scope(week.name, date, slot))
    data = _portion_details(current, standard)
    if not data["rows"]:
        return {**data, "metrics": []}

    if requested is None:
        lines = recipe_nutrition.recipe_values([current.name]).get(current.name, [])
        return {**data, "standard_recipe": standard.name, "metrics": recipe_nutrition._metrics(lines)}

    _check_recipe(standard, week.company)
    planned = _planned_rows(current, standard, requested)
    _, changes = _recipe_changes(standard, planned)
    if not changes:
        lines = recipe_nutrition.recipe_values([standard.name]).get(standard.name, [])
    else:
        rows = [frappe._dict(item_code=row.item_code, item_name=row.get("item_name"), qty=gross, uom=row.uom,
                             serving=1, **{NET_QTY: net}) for _, row, gross, net in planned]
        lines = recipe_nutrition._calculate({standard.name: rows}).get(standard.name, [])
    return {"metrics": recipe_nutrition._metrics(lines)}


def parse_portions(value, *, allow_composition=False):
    if not value:
        return {}
    try:
        portions = frappe.parse_json(value)
    except (TypeError, ValueError):
        frappe.throw("本餐带量格式有误，请重新打开餐次。")
    if not isinstance(portions, dict) or any(
        not isinstance(name, str)
        or not (isinstance(rows, list) or allow_composition and isinstance(rows, dict) and set(rows) == {"ingredients"}
                and isinstance(rows["ingredients"], list))
        for name, rows in portions.items()
    ):
        frappe.throw("本餐带量格式有误，请重新打开餐次。")
    return portions


def _amount(value, row, field, label):
    try:
        amount = Decimal(str(value))
        if amount.is_finite() and abs(amount) < 10 ** 12 and amount == Decimal(str(flt(amount, row.precision(field)))):
            return float(amount)
    except (InvalidOperation, ValueError):
        pass
    frappe.throw(f"第 {row.idx} 行的{label}须为有效数字，且小数位数符合字段精度。")


def _changes(standard, requested):
    if requested and not _supports_inline_ingredients(standard):
        frappe.throw("按比例或工序计算的配方请通过标准配方修订。")
    return _row_changes({row.name: row for row in standard.items}, requested)


def _row_changes(existing, requested):
    changes = {}
    seen = set()
    for entry in requested:
        key = entry.get("row") if isinstance(entry, dict) else None
        if not isinstance(key, str) or key not in existing or key in seen:
            frappe.throw("食材行已变更或重复，请重新打开带量明细。")
        seen.add(key)
        row = existing[key]
        gross, net = _weights(row, entry)
        if gross != row.qty or net != (row.get(NET_QTY) or None):
            changes[key] = (gross, net)
    return changes


def _weights(row, entry):
    gross = _amount(entry.get("gross"), row, "qty", "采购毛用量")
    raw_net = entry.get("net")
    net = None if raw_net in (None, "") else _amount(raw_net, row, NET_QTY, "可食净量")
    if gross <= 0 or (net is not None and not 0 <= net <= gross):
        frappe.throw(f"第 {row.idx} 行采购毛用量须大于 0，可食净量须在 0 与毛用量之间。")
    return gross, net or None


def _planned_rows(current, standard, requested):
    if isinstance(requested, list):
        if not current.get(INGREDIENT_KEYS):
            changes = _changes(standard, requested)
            return [(row.name, row, *changes.get(row.name, (row.qty, row.get(NET_QTY) or None)))
                    for row in standard.items]
        existing = {key: row for key, _, row in _ingredient_rows(current, standard)}
        changes = _row_changes(existing, requested)
        return [(key, row, *changes.get(key, (row.qty, row.get(NET_QTY) or None))) for key, row in existing.items()]

    entries = requested["ingredients"]
    if not entries or any(not isinstance(entry, dict) or not isinstance(entry.get("row"), str) for entry in entries):
        frappe.throw("请为菜品保留至少一种有效食材。")
    keys = [entry["row"] for entry in entries]
    if len(set(keys)) != len(keys):
        frappe.throw("食材行重复，请核对后重试。")

    existing = {row.name: row for row in standard.items}
    if keys != list(existing) and not _can_compose(standard):
        frappe.throw("含工序、子配方或按比例计算的菜品，请通过标准配方调整食材。")
    if keys == list(existing) and not _supports_inline_ingredients(standard):
        frappe.throw("按比例或工序计算的配方请通过标准配方修订。")
    added = [key for key in keys if key not in existing]
    if added:
        _add_ingredient_rows(existing, keys, added)
    return [(key, existing[key], *_weights(existing[key], entry)) for key, entry in zip(keys, entries, strict=True)]


def _add_ingredient_rows(existing, keys, added):
    from tongjianyun.food_reference_import import REFERENCE_FIELD

    if any(not key.startswith(_ADDED) or len(key) <= len(_ADDED) for key in added):
        frappe.throw("只能选择原配方或标准食材库中的食材。")
    codes = {key.removeprefix(_ADDED) for key in added}
    if codes & {existing[key].item_code for key in keys if key in existing}:
        frappe.throw("同一食材已在本菜品中。")
    for key in added:
        item = _visible("Item", key.removeprefix(_ADDED))
        if (not item.stock_uom or (item.get(REFERENCE_FIELD) or "").startswith("tjy-guide:")
                or any(int(item.get(field) or 0) != value for field, value in _ingredient_filters().items())):
            frappe.throw("请选择启用且已核对的标准食材。")
        row = frappe.new_doc("BOM Item")
        row.update(dict(idx=keys.index(key) + 1, item_code=item.name, item_name=item.item_name, uom=item.stock_uom,
                        stock_uom=item.stock_uom, conversion_factor=1, include_item_in_manufacturing=1))
        existing[key] = row


def _recipe_changes(standard, planned):
    composed = [key for key, *_ in planned] != [row.name for row in standard.items]
    if composed:
        return True, [(key, gross, net) for key, _, gross, net in planned]
    return False, sorted((key, (gross, net)) for key, row, gross, net in planned
                         if (gross, net) != (row.qty, row.get(NET_QTY) or None))


def resolve(week, date, slot, name, requested):
    scope = meal_scope(week.name, date, slot)
    current, standard = _recipes(name, week.company, scope)
    _check_recipe(standard, week.company)
    planned = _planned_rows(current, standard, requested)
    from tongjianyun.tongjianyun_supervision.food_scope import require_available

    require_available([week.company], [row.item_code for _, row, _, _ in planned])
    composed, changes = _recipe_changes(standard, planned)
    if not changes:
        return standard.name
    digest = planning._digest([scope, standard.name, changes])
    name = f"BOM-MEAL-V{digest[:32].upper()}"
    if frappe.db.exists("BOM", name):
        recipe = frappe.get_doc("BOM", name)
        _check_recipe(recipe, week.company)
        if recipe.get(SCOPE) != scope or recipe.get(SOURCE) != standard.name or recipe.item != standard.item:
            frappe.throw("本餐执行配方归属不一致。")
        return name

    recipe = frappe.copy_doc(standard)
    recipe.update({SOURCE: standard.name, SCOPE: scope, MARKER: 0, STATE: None, REPLACES: None, SNAPSHOT: None,
                   "amended_from": None, "bom_creator": None, "bom_creator_item": None, "is_default": 0, "is_active": 1})
    copied = {base.name: line for base, line in zip(standard.items, recipe.items, strict=True)}
    if composed:
        recipe.set(INGREDIENT_KEYS, frappe.as_json([key for key, *_ in planned]))
    recipe.set("items", [])
    for idx, (key, row, gross, net) in enumerate(planned, 1):
        line = recipe.append("items", copied.get(key) or row)
        line.update({"idx": idx, "qty": gross, "stock_qty": gross * flt(line.conversion_factor), NET_QTY: net})
    token = _BUILDING.set(True)
    try:
        recipe.insert(ignore_permissions=True, set_name=name)
        recipe.flags.ignore_permissions = True
        recipe.submit()
    finally:
        _BUILDING.reset(token)
    return recipe.name


def protect_recipe(doc, method=None):
    previous = doc.get_doc_before_save()
    current_scoped = doc.get(SOURCE) or doc.get(SCOPE)
    previous_scoped = previous and (previous.get(SOURCE) or previous.get(SCOPE))
    if not (current_scoped or previous_scoped) or _BUILDING.get():
        return
    if method == "before_update_after_submit" and previous and all(
        doc.get(field) == previous.get(field) for field in (SOURCE, SCOPE, INGREDIENT_KEYS, MARKER, "is_active", "is_default")
    ):
        return
    frappe.throw("请在对应餐次的周食谱或单餐变更中调整带量。")


def _scoped_recipes(names):
    if not names or not frappe.get_meta("BOM").has_field(SOURCE):
        return {}
    return {row.name: row for row in frappe.get_all(
        "BOM", filters={"name": ["in", names], SOURCE: ["is", "set"]}, fields=["name", SOURCE, SCOPE],
    )}


def validate_plan_scope(doc, method=None):
    recipes = _scoped_recipes({row.bom_no for row in doc.po_items or [] if row.bom_no})
    if not recipes:
        return
    scope = meal_scope(doc.custom_meal_week, doc.custom_meal_date, doc.custom_meal_type) if doc.get("custom_meal_week") else None
    for row in doc.po_items:
        recipe = recipes.get(row.bom_no)
        if not recipe or recipe.get(SCOPE) == scope:
            continue
        if doc.is_new() and doc.get("custom_meal_source") and planning._MANAGED.get() and scope:
            source = _visible("BOM", recipe.get(SOURCE))
            _check_recipe(source, doc.company)
            row.bom_no = source.name
        else:
            frappe.throw("本餐执行配方只能用于所属餐次。")


def validate_adjustment(doc, method=None):
    if doc.docstatus == 2:
        return
    boms = {row.bom_no for row in doc.dishes if row.bom_no}
    scope = meal_scope(doc.meal_week, doc.meal_date, doc.meal_type)
    if any(row.get(SCOPE) != scope for row in _scoped_recipes(boms).values()):
        frappe.throw("本餐执行配方只能用于所属餐次。")
    pending = {name: rows for name, rows in parse_portions(doc.get(PENDING)).items() if name in boms}
    if pending and not doc.service_suspended:
        company = frappe.db.get_value("Meal Planning Week", doc.meal_week, "company")
        for name, rows in pending.items():
            current, standard = _recipes(name, company, scope)
            _check_recipe(standard, company)
            _planned_rows(current, standard, rows)
    doc.set(PENDING, frappe.as_json(pending) if pending else None)


def submit_adjustment(doc, method=None):
    pending = parse_portions(doc.get(PENDING))
    if not pending or doc.service_suspended:
        return
    week = _visible("Meal Planning Week", doc.meal_week)
    for row in doc.dishes:
        if row.bom_no in pending:
            row.bom_no = resolve(week, doc.meal_date, doc.meal_type, row.bom_no, pending[row.bom_no])
