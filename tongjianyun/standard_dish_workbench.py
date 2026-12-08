"""Permission-scoped list and bulk operations for the native standard dish view."""

import json
from collections import defaultdict
from uuid import uuid4

import frappe
from erpnext import get_default_company
from frappe.database.query import Engine
from frappe.model import get_permitted_fields
from frappe.permissions import get_role_permissions
from frappe.query_builder import Order
from frappe.query_builder.functions import Coalesce, Count, Max, Sum
from frappe.utils import cint, flt
from frappe.utils.csvutils import to_csv
from pypika.terms import Case, Criterion

from tongjianyun.dish_library import _require, _visible, _valid_production_item
from tongjianyun.food_reference_import import REFERENCE_FIELD
from tongjianyun.meal_planning import SLOT_FIELDS
from tongjianyun.recipe_nutrition import recipe_values, summarize
from tongjianyun.standard_recipes import (
    AGE, CATEGORY, DISH, DISH_CATEGORY, DISH_DEFAULT_AGE, DRAFT, MARKER, NET_QTY, PENDING, PUBLISHED, STATE,
)

SIZES = (20, 50, 100)
STATES = ("all", "ready", "pending", "published", "missing", "draft")
CANTEEN = "Tongjianyun Canteen"
CHUNK = 20


def _options(doctype, field):
    definition = frappe.get_meta(doctype).get_field(field)
    return [value for value in (definition.options or "").splitlines() if value] if definition else []


def _scope(company=None, canteen=None):
    _require("Item")
    companies = frappe.get_list("Company", filters={"is_group": 0}, pluck="name", order_by="name", limit_page_length=0)
    selected = company
    if not selected:
        preferred = get_default_company()
        selected = preferred if preferred in companies else companies[0] if len(companies) == 1 else None
    if selected and selected not in companies:
        frappe.throw("无法查看所选园所。", frappe.PermissionError)
    canteens = frappe.get_list(CANTEEN, filters={"company": selected, "disabled": 0},
        fields=["name", "canteen_name"], order_by="canteen_name, name", limit_page_length=0
    ) if selected and frappe.has_permission(CANTEEN, "read") else []
    if canteen and canteen not in {row.name for row in canteens}:
        frappe.throw("无法查看所选食堂，或该食堂已停用。", frappe.PermissionError)
    return selected, companies, canteens


def _request(filters):
    args = frappe.parse_json(filters) if filters else {}
    if not isinstance(args, dict):
        frappe.throw("请核对筛选条件。")
    fields = ("company", "canteen", "search", "category", "age", "enabled", "state", "recipe", "sort", "meal")
    if any(args.get(key) is not None and not isinstance(args[key], str) for key in fields):
        frappe.throw("请核对筛选条件。")
    args = frappe._dict({key: args.get(key) or "" for key in fields})
    args.search = args.search.strip()[:120]
    enums = {"enabled": ("", "enabled", "disabled"), "state": ("", *STATES),
             "recipe": ("", "yes", "no"), "sort": ("", "modified", "creation", "name", "state"),
             "meal": ("", *SLOT_FIELDS)}
    if any(args[key] not in values for key, values in enums.items()):
        frappe.throw("请核对筛选与排序设置。")
    return args


def _write_predicate(recipes):
    if frappe.session.user == "Administrator":
        return recipes.name.isnotnull()
    rights = get_role_permissions("BOM", user=frappe.session.user)
    if rights.get("write") and not rights.get("if_owner", {}).get("write", 0):
        return recipes.name.isnotnull()
    shares = frappe.qb.DocType("DocShare")
    shared = frappe.qb.from_(shares).select(shares.share_name).where((shares.share_doctype == "BOM")
        & (shares.write == 1) & ((shares.user == frappe.session.user) | (shares.everyone == 1)))
    clause = recipes.name.isin(shared)
    if rights.get("write") or rights.get("if_owner", {}).get("write"):
        clause |= recipes.owner == frappe.session.user
    return clause


def _ingredient_checks(recipes):
    material = frappe.qb.DocType("BOM Item")
    ingredient = frappe.qb.DocType("Item").as_("material_item")
    valid_parent = (material.parenttype == "BOM") & (material.parentfield == "items")
    valid_line = (material.qty > 0) & (Coalesce(material.uom, "") != "") & (ingredient.name.isnotnull()) & (
        Coalesce(getattr(ingredient, REFERENCE_FIELD), "").not_like("tjy-guide:%"))
    bad = frappe.qb.from_(material).left_join(ingredient).on(ingredient.name == material.item_code).select(
        material.parent).where(valid_parent & ~valid_line)
    present = frappe.qb.from_(material).select(material.parent).where(valid_parent)
    return recipes.name.isin(present), recipes.name.notin(bad)


def _ready_recipes(recipes):
    present, valid = _ingredient_checks(recipes)
    return ((recipes.docstatus == 0) & (Coalesce(getattr(recipes, STATE), DRAFT).isin(("", DRAFT)))
            & (Coalesce(getattr(recipes, CATEGORY), "") != "") & (recipes.quantity == 1)
            & present & valid & _write_predicate(recipes))


def _can_read_ingredient_fields(*fields):
    if frappe.session.user == "Administrator":
        return True
    table = frappe.get_meta("BOM").get_field("items")
    permitted = get_permitted_fields("BOM Item", parenttype="BOM", permission_type="read")
    return not table.permlevel and set(fields).issubset(permitted)


def _ingredient_matches(company, term):
    recipes = _recipe_query(company).as_("search_recipes")
    line = frappe.qb.DocType("BOM Item")
    return (frappe.qb.from_(recipes).join(line).on(line.parent == recipes.name).select(recipes.item)
            .where((recipes.docstatus < 2) & ((recipes.docstatus == 0) | (recipes.is_active == 1))
                   & (line.parenttype == "BOM") & (line.parentfield == "items")
                   & (line.item_name.like(term) | line.item_code.like(term))))


def _recipe_query(company, names=None):
    filters = {MARKER: 1, "company": company}
    if names is not None:
        filters["item"] = ["in", names]
    return Engine().get_query("BOM", filters=filters, ignore_permissions=False, fields=[
        "name", "item", "owner", "docstatus", "is_active", "modified", "creation", "is_default",
        "quantity", STATE, CATEGORY, AGE,
    ])


def _rollup(company):
    boms = _recipe_query(company).as_("visible_recipes")
    return frappe.qb.from_(boms).groupby(boms.item).select(
        boms.item, Count(boms.name).as_("versions"),
        Max(Case().when(_ready_recipes(boms), 1).else_(0)).as_("ready"),
        Max(Case().when((boms.docstatus == 0) & (getattr(boms, STATE) == PENDING), 1).else_(0)).as_("pending"),
        Max(Case().when((boms.docstatus == 1) & (boms.is_active == 1) & (getattr(boms, STATE) == PUBLISHED), 1).else_(0)).as_("published"),
        Max(Case().when((boms.docstatus == 0) & (Coalesce(getattr(boms, STATE), DRAFT).isin(("", DRAFT))), 1)
            .else_(0)).as_("draft"),
    ).as_("recipe_summary")


def _items(args, company, *, recipes):
    item = frappe.qb.DocType("Item")
    query = Engine().get_query(item, fields=["name", "item_name", DISH_CATEGORY, DISH_DEFAULT_AGE, "stock_uom",
        "disabled", "is_purchase_item", "image", "modified", "modified_by", "creation", "_liked_by", *SLOT_FIELDS.values()],
        filters={DISH: 1}, ignore_permissions=False, order_by=None)
    if args.search:
        term = "%" + args.search.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"
        matches = Criterion.any(getattr(item, f).like(term) for f in ("name", "item_name", DISH_CATEGORY, DISH_DEFAULT_AGE))
        if recipes and _can_read_ingredient_fields("item_code", "item_name"):
            matches |= item.name.isin(_ingredient_matches(company, term))
        query = query.where(matches)
    if args.category:
        query = query.where(Coalesce(getattr(item, DISH_CATEGORY), "") == ("" if args.category == "none" else args.category))
    if args.age:
        query = query.where(Coalesce(getattr(item, DISH_DEFAULT_AGE), "") == ("" if args.age == "none" else args.age))
    if args.enabled:
        query = query.where(item.disabled == int(args.enabled == "disabled"))
    if args.meal:
        unrestricted = Criterion.all(Coalesce(getattr(item, field), 0) == 0 for field in SLOT_FIELDS.values())
        query = query.where((getattr(item, SLOT_FIELDS[args.meal]) == 1) | unrestricted)
    dish = query.as_("visible_dishes")
    base = frappe.qb.from_(dish)
    false = dish.name.isnull()
    states = {key: false for key in STATES if key != "all"}
    status = Case().when(false, 1).else_(0)
    if recipes:
        rollup = _rollup(company)
        base = base.left_join(rollup).on(rollup.item == dish.name)
        states = dict(ready=(rollup.ready == 1) & (dish.disabled == 0) & (dish.is_purchase_item == 0),
                      pending=rollup.pending == 1, published=rollup.published == 1,
                      missing=rollup.item.isnull(), draft=rollup.draft == 1)
        status = Case().when(states["pending"], 0).when(states["ready"], 1).when(rollup.draft == 1, 2).when(
            states["published"], 3).when(states["missing"], 4).else_(5)
        if args.recipe:
            base = base.where(rollup.item.isnotnull() if args.recipe == "yes" else rollup.item.isnull())
    elif args.recipe:
        base = base.where(false)
    return base, dish, states, status


def _versions(company, names):
    candidates = defaultdict(list)
    if not names or not company or not frappe.has_permission("BOM", "read"):
        return candidates
    boms = _recipe_query(company, names).as_("visible_versions")
    present, valid = _ingredient_checks(boms)
    rows = frappe.qb.from_(boms).select(boms.star, Case().when(present, 1).else_(0).as_("has_ingredients"),
        Case().when(valid, 1).else_(0).as_("valid_ingredients"),
        Case().when(_write_predicate(boms), 1).else_(0).as_("can_write"),
        ).orderby(boms.creation, order=Order.desc).orderby(boms.name).run(as_dict=True)
    for row in rows:
        if row.docstatus == 0:
            state = row.get(STATE) or DRAFT
        elif row.docstatus == 1 and row.is_active and row.get(STATE) == PUBLISHED:
            state = PUBLISHED
        else:
            state = "无在用配方"
        reason = ""
        if state == DRAFT:
            if not row.can_write:
                reason = "当前账号无送审权限"
            elif not row.get(CATEGORY):
                reason = "请先填写配方分类"
            elif row.quantity != 1:
                reason = "标准配方的基准份数必须为 1 份"
            elif not row.has_ingredients:
                reason = "请先添加配方食材"
            elif not row.valid_ingredients:
                reason = "请核对食材是否为待核对原料，以及食材的带量和单位"
        candidates[row.item].append(dict(name=row.name, state=state, age=row.get(AGE), modified=str(row.modified),
            ready=state == DRAFT and not reason, reason=reason, default=bool(row.is_default)))
    return candidates


def _quick_version(versions):
    for state, default_only in ((PUBLISHED, True), (PUBLISHED, False), (PENDING, False), (DRAFT, False)):
        if version := next((row for row in versions if row["state"] == state
                            and (row["default"] or not default_only)), None):
            return version


def _recipe_summaries(versions):
    names = [version["name"] for records in versions.values() if (version := _quick_version(records))]
    if not names or not _can_read_ingredient_fields("item_code"):
        return {}
    line = frappe.qb.DocType("BOM Item")
    counts = dict(frappe.qb.from_(line).select(line.parent, Count(line.item_code).distinct()).where(
        line.parent.isin(names) & (line.parenttype == "BOM") & (line.parentfield == "items")
    ).groupby(line.parent).run())
    details = {name: {"ingredient_count": counts.get(name, 0), "nutrition": {}} for name in names}
    if _can_read_ingredient_fields("qty", "uom", NET_QTY):
        for name, lines in recipe_values(names).items():
            metrics = summarize(lines)
            details[name]["nutrition"] = {
                key: float(metric["value"]) for key in ("energy", "protein") if
                (metric := metrics[key])["value"] is not None and metric["covered"] == len(lines) and lines
            }
    return details


@frappe.whitelist(methods=["GET"])
def quick_recipe(dish: str, recipe: str, company: str):
    company, _, _ = _scope(company)
    item = _visible("Item", dish)
    bom = _visible("BOM", recipe)
    state = (bom.get(STATE) or DRAFT) if bom.docstatus == 0 else bom.get(STATE)
    if (not company or not item.get(DISH) or not bom.get(MARKER) or bom.item != dish or bom.company != company
            or not ((bom.docstatus == 0 and state in (DRAFT, PENDING))
                    or (bom.docstatus == 1 and bom.is_active and state == PUBLISHED))):
        frappe.throw("请重新选择当前园所的标准菜品配方。", frappe.PermissionError)
    bom.apply_fieldlevel_read_permissions()
    lines = bom.get("items") or []
    images = {}
    if codes := sorted({row.get("item_code") for row in lines if row.get("item_code")}):
        if frappe.has_permission("Item", "read"):
            images = dict(frappe.get_list("Item", filters={"name": ["in", codes]}, fields=["name", "image"],
                                         as_list=True, limit_page_length=0))
    serving = flt(bom.get("quantity"))
    return dict(name=bom.name, state=state, age=bom.get(AGE), ingredients=[
        dict(name=row.get("item_name") or row.get("item_code"), uom=row.get("uom"),
             amount=flt(row.qty) / serving if serving > 0 and row.get("qty") is not None else None,
             image=images.get(row.get("item_code")))
        for row in lines if row.get("item_name") or row.get("item_code")
    ])


def _review_allowed(company):
    if not company:
        return False
    from tongjianyun.business_admin import is_business_admin
    from tongjianyun.recipe_publication import _access
    from tongjianyun.standard_recipes import APPROVERS

    if frappe.session.user != "Administrator" and not is_business_admin() and APPROVERS.isdisjoint(frappe.get_roles()):
        return False
    try:
        companies, _ = _access()
        return company in companies
    except frappe.PermissionError:
        frappe.clear_last_message()
        return False


def _matched(args, company):
    recipes = bool(company and frappe.has_permission("BOM", "read"))
    base, dish, states, status = _items(args, company, recipes=recipes)
    current = base.where(states[args.state]) if args.state and args.state != "all" else base
    return current, base, dish, states, status, recipes


@frappe.whitelist(methods=["GET"])
def page(filters=None, start: int = 0, page_size: int = 20):
    args = _request(filters)
    company, companies, canteens = _scope(args.company, args.canteen)
    size = cint(page_size)
    if size not in SIZES:
        size = SIZES[0]
    current, base, dish, states, status, recipes = _matched(args, company)
    counts = base.select(Count(dish.name).as_("all"), *[
        Coalesce(Sum(Case().when(clause, 1).else_(0)), 0).as_(key)
        for key, clause in states.items()]).run(as_dict=True)[0]
    total = int(counts[args.state or "all"])
    start = max(0, min(cint(start), (max(1, total) - 1) // size * size))
    order = {"creation": (dish.creation, Order.desc), "name": (dish.item_name, Order.asc),
             "state": (status, Order.asc)}.get(args.sort, (dish.modified, Order.desc))
    rows = current.select(dish.star).orderby(order[0], order=order[1]).orderby(dish.name
        ).offset(start).limit(size).run(as_dict=True)
    names = [row.name for row in rows]
    versions = _versions(company, names) if recipes else {}
    summaries = _recipe_summaries(versions)
    catalog = _base_catalog(company)
    comment = frappe.qb.DocType("Comment")
    comments = dict(frappe.qb.from_(comment).select(comment.reference_name, Count(comment.name)).where(
        (comment.reference_doctype == "Item") & (comment.comment_type == "Comment") &
        comment.reference_name.isin(names)).groupby(comment.reference_name).run()) if names else {}
    can_edit = frappe.has_permission("Item", "write")
    can_delete = frappe.has_permission("Item", "delete")
    can_recipe = frappe.has_permission("BOM", "create")
    for row in rows:
        row.versions = versions.get(row.name, [])
        quick = _quick_version(row.versions)
        row.quick_recipe = {**quick, **summaries[quick["name"]]} if quick and quick["name"] in summaries else None
        row.meals = [meal for meal, field in SLOT_FIELDS.items() if row.pop(field, 0)]
        editor = row.pop("modified_by", None)
        row.modified_by_name = (frappe.get_cached_value("User", editor, "full_name") or "") if editor else ""
        row.actions = dict(edit=can_edit, delete=can_delete and not row.versions,
                           recipe=bool(can_recipe and _valid_production_item(row)))
        row.comments = comments.get(row.name, 0)
        try:
            row.liked = frappe.session.user in (json.loads(row.get("_liked_by") or "[]") or [])
        except (TypeError, ValueError):
            row.liked = False
        row.pop("_liked_by", None)
        row.category = row.pop(DISH_CATEGORY)
        row.age = row.pop(DISH_DEFAULT_AGE)
    return dict(rows=rows, counts=counts, total=total, start=start, page_size=size, company=company, companies=companies,
        canteens=canteens, canteen=args.canteen, categories=_options("Item", DISH_CATEGORY), ages=_options("Item", DISH_DEFAULT_AGE),
        meals=list(SLOT_FIELDS), catalog=catalog, recipes_visible=recipes,
        can_export=frappe.has_permission("Item", "export"),
        can_review=_review_allowed(company), can_create=frappe.has_permission("Item", "create"),
        can_edit=can_edit, can_delete=can_delete)


def _base_catalog(company):
    base, dish, _, _ = _items(_request(None), company, recipes=False)
    totals = base.select(Count(dish.name).as_("total"),
                         Coalesce(Sum(Case().when(dish.disabled == 0, 1).else_(0)), 0).as_("enabled"),
                         Count(getattr(dish, DISH_CATEGORY)).distinct().as_("categories")).run(as_dict=True)[0]
    totals.pending = None
    if company and frappe.has_permission("BOM", "read"):
        recipes = _recipe_query(company).as_("pending_versions")
        totals.pending = frappe.qb.from_(recipes).select(Count(recipes.name)).where(
            (recipes.docstatus == 0) & (getattr(recipes, STATE) == PENDING)
        ).run(pluck=True)[0]
    return totals


@frappe.whitelist(methods=["GET"])
def export_csv(filters=None):
    _require("Item", "export")
    args = _request(filters)
    company, _, _ = _scope(args.company, args.canteen)
    query, _, dish, _, _, _ = _matched(args, company)
    fields = [dish.name, dish.item_name, getattr(dish, DISH_CATEGORY), getattr(dish, DISH_DEFAULT_AGE),
              dish.stock_uom, dish.disabled, *(getattr(dish, field) for field in SLOT_FIELDS.values())]
    rows = query.select(*fields).orderby(dish.item_name).orderby(dish.name).run()
    records = [("菜品编码", "菜品名称", "菜品分类", "适用年龄", "单位", "启用状态", "适用餐次")]
    records.extend([*row[:5], "停用" if row[5] else "启用",
                    "、".join(meal for meal, on in zip(SLOT_FIELDS, row[6:], strict=True) if on) or "不限餐次"]
                   for row in rows)
    frappe.response.update(type="download", filename="标准菜品库.csv",
                           filecontent=("\ufeff" + to_csv(records)).encode("utf-8"), display_content_as="attachment")


def _key(token):
    return f"tjy-dish-selection:{frappe.session.user}:{token}"


@frappe.whitelist(methods=["POST"])
def select_all(filters=None):
    args = _request(filters)
    company, _, _ = _scope(args.company, args.canteen)
    current, _, dish, _, _, _ = _matched(args, company)
    names = current.select(dish.name).orderby(dish.name).run(pluck=True)
    if not names:
        return {"count": 0, "token": None}
    token = uuid4().hex
    frappe.cache.set_value(_key(token), dict(company=company, canteen=args.canteen, names=names), expires_in_sec=1800)
    return dict(token=token, count=len(names))


def _selected(company, canteen, names, token, offset, excluded=None):
    selected, _, _ = _scope(company, canteen)
    if token:
        if not isinstance(token, str) or len(token) != 32:
            frappe.throw("请选择有效的批量范围。")
        entry = frappe.cache.get_value(_key(token))
        if not entry or (entry["company"], entry["canteen"]) != (selected, canteen or ""):
            frappe.throw("批量选择已失效，请重新选择筛选结果。")
        skip = frappe.parse_json(excluded) if excluded else []
        if not isinstance(skip, list) or any(not isinstance(name, str) for name in skip):
            frappe.throw("请核对取消选择的菜品。")
        excluded_names = set(skip)
        source = [name for name in entry["names"] if name not in excluded_names]
    else:
        source = frappe.parse_json(names) if names else []
        if not isinstance(source, list) or any(not isinstance(name, str) or not name for name in source):
            frappe.throw("请选择有效的菜品。")
        source = sorted(set(source))
    offset = max(0, cint(offset))
    return selected, source[offset:offset + CHUNK], len(source), offset


@frappe.whitelist(methods=["POST"])
def action_preview(company=None, canteen=None, names=None, token=None, offset: int = 0, excluded=None):
    company, selected, total, offset = _selected(company, canteen, names, token, offset, excluded)
    if not company:
        frappe.throw("请选择配方所属园所。")
    _require("BOM")
    rows = frappe.get_list("Item", filters={DISH: 1, "name": ["in", selected]},
        fields=["name", "item_name", "disabled", "is_purchase_item"], limit_page_length=0) if selected else []
    versions = _versions(company, [row.name for row in rows])
    items = []
    for row in rows:
        choices = versions[row.name]
        if not _valid_production_item(row):
            for version in choices:
                version.update(ready=False, reason="菜品已停用或非自制")
        items.append(dict(name=row.name, label=row.item_name, versions=choices))
    return dict(rows=items, total=total, next=offset + len(selected))


def _item_action(name, action):
    item = _visible("Item", name, lock=True)
    if not item.get(DISH):
        frappe.throw("该记录不是标准菜品。")
    if action == "delete":
        item.check_permission("delete")
        if frappe.db.exists("Production Plan Item", {"item_code": name}):
            frappe.throw("已被周食谱或生产计划引用，请保留菜品档案。")
        if frappe.db.exists("BOM", {"item": name, "docstatus": 1}):
            frappe.throw("存在已发布配方，请保留菜品及配方版本。")
        if frappe.db.exists("BOM", {"item": name}):
            frappe.throw("存在关联配方，请先处理关联配方。")
        frappe.delete_doc("Item", name)
    else:
        item.check_permission("write")
        disabled = int(action == "disable")
        if cint(item.disabled) == disabled:
            return "skipped", "已处于目标状态"
        item.disabled = disabled
        item.save()
    return "done", ""


@frappe.whitelist(methods=["POST"])
def apply_items(action: str, company=None, canteen=None, names=None, token=None, offset: int = 0, excluded=None):
    if action not in {"delete", "enable", "disable"}:
        frappe.throw("请选择有效的菜品操作。")
    _, selected, total, offset = _selected(company, canteen, names, token, offset, excluded)
    labels = dict(frappe.get_list("Item", filters={"name": ["in", selected], DISH: 1},
        fields=["name", "item_name"], as_list=True, limit_page_length=0)) if selected else {}
    results = []
    for name in sorted(selected):
        frappe.db.savepoint("standard_dish_action")
        messages = len(frappe.local.message_log or [])
        try:
            status, reason = _item_action(name, action)
        except (frappe.PermissionError, frappe.DoesNotExistError):
            frappe.db.rollback(save_point="standard_dish_action")
            status, reason = "failed", "记录不存在或无权操作"
        except frappe.ValidationError as exc:
            frappe.db.rollback(save_point="standard_dish_action")
            status, reason = "failed", str(exc)
        finally:
            if frappe.local.message_log:
                del frappe.local.message_log[messages:]
        results.append(dict(name=name, label=labels.get(name), status=status, reason=reason))
    return dict(results=results, total=total, next=offset + len(selected))
