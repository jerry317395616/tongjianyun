"""Calendar editing for the existing I-ONE Core meal planning week."""

from collections import defaultdict
from datetime import timedelta

import frappe
from frappe.database.query import Engine
from frappe.model.delete_doc import (
    check_if_doc_is_dynamically_linked,
    check_if_doc_is_linked,
    get_linked_docs,
    raise_link_exists_exception,
)
from frappe.permissions import get_role_permissions
from frappe.query_builder.functions import Coalesce
from frappe.utils import cint, getdate, now_datetime
from tongjianyun import meal_planning as planning
from tongjianyun.canteen_ops.service_calendar import scheduled_dates
from tongjianyun.meal_adjustments import get_effective_meals
from tongjianyun.menu_recommendation_engine import AGES

from tongjianyun.dish_library import _preview_ingredients, _visible
from tongjianyun.meal_portions import SOURCE, parse_portions, preview, resolve
from tongjianyun.standard_recipes import ALLERGENS, CATEGORIES, DISH, DISH_CATEGORY, MARKER, PENDING, PUBLISHED, STATE

PAGE_SIZE = 15
UNCLASSIFIED = "未分类"
CALENDAR_STOP_REASON = "学期供餐日历停供"


class MealMenuDraftPlan:
    """A managed draft meal may be empty until it is planned or marked as stopped."""

    @frappe.whitelist()
    def validate_sales_orders(self, sales_order: str | None = None):
        # The week editor generates independent meal plans with no sales orders to validate.
        if (planning._MANAGED.get() and self.get("custom_is_meal_plan") and self.get("custom_meal_week")
                and not sales_order and not self.get("get_items_from") and not self.get("sales_orders")
                and not any(row.get("sales_order") for row in self.get("po_items") or [])):
            return
        return super().validate_sales_orders(sales_order)

    def _get_missing_mandatory_fields(self):
        missing = super()._get_missing_mandatory_fields()
        if (self.docstatus == 0 and self.get("custom_is_meal_plan") and self.get("custom_meal_week")
                and planning._MANAGED.get()):
            return [entry for entry in missing if entry[0] != "po_items"]
        return missing


@frappe.whitelist(methods=["GET"])
def creation_options(company: str, week_start: str | None = None):
    """Return visible choices for the new week's school and period."""
    frappe.has_permission("Meal Planning Week", "create", throw=True)
    if frappe.has_permission("Company", "read"):
        frappe.get_doc("Company", company).check_permission("read")

    def choices(doctype, **kwargs):
        if not frappe.has_permission(doctype, "read"):
            return None  # Leave standard Link selection available to select-only roles.
        return frappe.get_list(doctype, limit_page_length=0, order_by="name", **kwargs)

    canteens = choices("Tongjianyun Canteen", filters={"company": company, "disabled": 0},
                       fields=["name", "raw_warehouse"])
    warehouses = choices("Warehouse", filters={"company": company, "is_group": 0, "disabled": 0}, pluck="name")

    def periods(doctype, start, end, fields):
        if not week_start:
            return []
        day = getdate(week_start)
        return choices(doctype, filters={start: ["<=", day], end: [">=", day], "docstatus": ["<", 2]},
                       or_filters=[["company", "=", company], ["company", "is", "not set"]], fields=fields)

    return dict(canteens=canteens, warehouses=warehouses,
                years=periods("Academic Year", "year_start_date", "year_end_date", ["name"]),
                terms=periods("Academic Term", "term_start_date", "term_end_date", ["name", "academic_year"]))


def _editable_week(name, *, lock=False):
    week = _visible("Meal Planning Week", name, lock=lock)
    planning._planner(week)
    if week.docstatus or week.material_request:
        frappe.throw("请在采购前的周计划草稿中调整餐次。")
    if week.review_pending:
        frappe.throw("周食谱已送审，请先完成审核或退回编排。")
    return week


def _meal(week, meal_date, meal_type):
    row = next((row for row in week.meals if str(row.meal_date) == meal_date and row.meal_type == meal_type), None)
    if not row:
        frappe.throw("未找到对应餐次，请刷新周计划。")
    return row


def _check_meal_slot(week, meal_date, meal_type):
    day = getdate(meal_date)
    if not meal_date or day not in planning._dates(week) or meal_type not in planning.SLOTS:
        frappe.throw("请选择本周的有效餐次。")
    return day


def _usable_recipe(bom, company):
    return bom.docstatus == 1 and bom.is_active and bom.quantity == 1 and bom.company == company


def _meal_lock(name):
    return frappe.cache.lock(f"meal-week:{name}", timeout=180, blocking_timeout=2)


def delete_draft_meal_plans(week, method=None):
    """Remove only the generated drafts owned by a week being deleted."""
    if week.docstatus != 0:
        return

    # Frappe already holds the week row lock. Never wait for an editor that
    # holds the meal lock and is about to acquire that row lock.
    lock = _meal_lock(week.name)
    if not lock.acquire(blocking=False):
        frappe.throw("周食谱正在编排或修改，请稍后重试删除。")

    def release_lock():
        if lock.owned():
            lock.release()

    frappe.db.after_commit.add(release_lock)
    frappe.db.after_rollback.add(release_lock)

    plan_type = "Production Plan"
    if week.material_request:
        frappe.throw("周食谱已关联采购申请，请先处理采购流程。")
    names = set(frappe.get_all(plan_type, filters={"custom_meal_week": week.name}, pluck="name"))
    meals = {row.production_plan: row for row in week.meals}
    if names != meals.keys() or len(meals) != len(week.meals):
        frappe.throw("周食谱的餐次和生产计划关联不完整，请先核对对应记录。")
    if not names:
        return

    plans = []
    for name in sorted(names):
        plan = frappe.get_doc(plan_type, name, for_update=True)
        meal = meals[name]
        if (not plan.get("custom_is_meal_plan") or plan.get("custom_meal_week") != week.name
                or plan.get("custom_meal_batch") != week.name or plan.company != week.company
                or str(plan.custom_meal_date) != str(meal.meal_date) or plan.custom_meal_type != meal.meal_type):
            frappe.throw(f"餐次生产计划 {name} 的归属不一致，请先核对对应记录。")
        if plan.docstatus != 0 or plan.get("custom_meal_adjustment") or plan.get("material_requests"):
            frappe.throw(f"餐次生产计划 {name} 已进入后续流程，请先处理关联业务。")
        plans.append(plan)

    for link in get_linked_docs(week):
        doctype, name = link["reference_doctype"], link["reference_docname"]
        if doctype != plan_type or name not in names:
            raise_link_exists_exception(week, doctype, name)
    check_if_doc_is_dynamically_linked(week)

    # Break just the backward links from this week's meal rows. Keep the
    # in-memory document intact for Frappe's deleted-document archive.
    frappe.db.set_value(week.meta.get_field("meals").options,
                        {"parent": week.name, "parenttype": week.doctype, "parentfield": "meals"},
                        "production_plan", None, update_modified=False)
    for plan in plans:
        check_if_doc_is_linked(plan)
        check_if_doc_is_dynamically_linked(plan)
    for plan in plans:
        frappe.delete_doc(plan_type, plan.name, ignore_permissions=True, ignore_missing=False)


def _calendar_dishes(week, meals):
    plans = {row.production_plan: (str(row.meal_date), row.meal_type) for row in meals
             if row.production_plan and row.menu and not row.get("service_suspended")}
    if not plans or not frappe.has_permission("Production Plan", "read"):
        return {}
    visible = {plan.name for plan in frappe.get_list("Production Plan", filters={
        "name": ["in", list(plans)], "company": week.company, "custom_meal_week": week.name,
        "custom_is_meal_plan": 1, "docstatus": ["<", 2],
    }, fields=["name", "custom_meal_date", "custom_meal_type"], limit_page_length=0)
        if plans[plan.name] == (str(plan.custom_meal_date), plan.custom_meal_type)}
    if not visible:
        return {}
    lines = frappe.get_all("Production Plan Item", filters={
        "parent": ["in", sorted(visible)], "parenttype": "Production Plan", "parentfield": "po_items",
    }, fields=["parent", "item_code", "bom_no", "custom_dish_name"], order_by="idx", limit_page_length=0)
    items = {item.name: item for item in frappe.get_list("Item",
        filters={"name": ["in", sorted({line.item_code for line in lines if line.item_code})]},
        or_filters=_catalog_read_scope("Item"), fields=["name", "image", DISH_CATEGORY], limit_page_length=0,
    )} if lines and frappe.has_permission("Item", "read") else {}
    recipes = {bom.name: bom for bom in frappe.get_list("BOM",
        filters={"name": ["in", sorted({line.bom_no for line in lines if line.bom_no})], "company": week.company},
        or_filters=_catalog_read_scope("BOM"), fields=["name", ALLERGENS, SOURCE], limit_page_length=0,
    )} if lines and frappe.has_permission("BOM", "read") else {}
    source_names = {bom.get(SOURCE) for bom in recipes.values() if bom.get(SOURCE)} - recipes.keys()
    readable_recipes = set(recipes)
    if source_names:
        readable_recipes.update(frappe.get_list("BOM",
            filters={"name": ["in", sorted(source_names)], "company": week.company},
            or_filters=_catalog_read_scope("BOM"), pluck="name", limit_page_length=0,
        ))
    dishes = defaultdict(list)
    for line in lines:
        item = items.get(line.item_code) or {}
        recipe = recipes.get(line.bom_no) or {}
        standard = recipe.get(SOURCE) or recipe.get("name")
        dishes[line.parent].append(dict(name=line.custom_dish_name or line.item_code, item=line.item_code, bom=line.bom_no,
            image=item.get("image"), category=item.get(DISH_CATEGORY), allergens=recipe.get(ALLERGENS),
            standard_recipe=standard if standard in readable_recipes else None))
    return dishes


@frappe.whitelist(methods=["GET"])
def calendar(week_name: str):
    week = _visible("Meal Planning Week", week_name)
    days = planning._dates(week)
    rows = get_effective_meals(week) if week.docstatus == 1 else week.meals
    dishes_by_plan = _calendar_dishes(week, rows)
    meals = [dict(
        dishes=dishes_by_plan.get(row.production_plan, []),
        date=str(row.meal_date), slot=row.meal_type, menu=row.menu, headcount=row.planned_headcount,
        stopped=bool(row.get("service_suspended")), reason=row.get("suspension_reason"),
        recommendation=row.get("custom_tjy_recommendation"),
    ) for row in rows]
    if week.docstatus == 0 and not week.meals:
        serving = scheduled_dates(week)
        meals = [
            dict(date=str(day), slot=slot, menu="", headcount=0, stopped=True, reason=CALENDAR_STOP_REASON)
            for day in days if day not in serving for slot in planning.SLOTS
        ]
    return {
        "days": [str(day) for day in days], "slots": list(planning.SLOTS), "categories": list(CATEGORIES),
        "recommendation_ages": list(AGES),
        "catalog_categories": [*CATEGORIES, UNCLASSIFIED],
        "initialized": bool(week.meals), "modified": str(week.modified), "online_start": str(planning.draft_start(week)),
        "meals": meals,
        "canteen_title": frappe.db.get_value("Tongjianyun Canteen", week.custom_tjy_canteen, "canteen_name")
        if week.get("custom_tjy_canteen") else None,
    }


def _copy_sources(week):
    start = getdate(week.week_start) - timedelta(days=7)
    week.template_week_start = start
    previous = frappe.get_list("Meal Planning Week", filters={"company": week.company, "week_start": start,
                                                               "docstatus": 1}, pluck="name", page_length=1)
    week.source_week = previous[0] if previous else None
    sources = {(getdate(day) - start, slot): name for day, slot, name in planning._source_plans(week)}
    expected = {(timedelta(days=index), slot) for index in range(5) for slot in planning.SLOTS}
    if set(sources) != expected:
        frappe.throw("上周的餐次日期或餐次类型不完整。")
    return sources


def _copy_menu(name, company):
    if not name:
        return frappe._dict(name=None, po_items=[]), 0
    source = _visible("Production Plan", name)
    if source.company != company:
        frappe.throw("来源餐次必须属于本园所。")
    rows = []
    for row in source.po_items:
        bom = _visible("BOM", row.bom_no)
        if bom.get(SOURCE):
            bom = _visible("BOM", bom.get(SOURCE))
            row = frappe._dict(row.as_dict())
            row.bom_no = bom.name
        item = _visible("Item", row.item_code)
        if _usable_recipe(bom, company) and not item.disabled and not item.is_purchase_item and bom.item == item.name:
            rows.append(row)
    return frappe._dict(name=source.name, po_items=rows), len(source.po_items) - len(rows)


@frappe.whitelist(methods=["POST"])
def initialize(week_name: str, copy_previous: int = 0):
    _editable_week(week_name)
    with _meal_lock(week_name):
        week = _editable_week(week_name, lock=True)
        if week.meals:
            return {"name": week.name, "skipped_recipes": 0}
        skipped = _initialize_week(week, scheduled_dates(week), copy_previous)
        return {"name": week.name, "skipped_recipes": skipped}


def _initialize_week(week, serving, copy_previous=False):
    """Create the linked drafts in the caller's locked transaction."""
    snapshot = planning._initial_population_snapshot(week, serving)
    week.population_snapshot = frappe.as_json(snapshot)
    population = snapshot["dates"]
    start = planning.online_start(week)
    if any(not cint(population[str(day)]["total"]) and not planning._all_on_leave(population[str(day)])
           for day in serving if day >= start):
        frappe.throw("有供餐日的有效在园人数为 0，请先核对学期和教育名册。")
    sources = _copy_sources(week) if copy_previous else {}
    skipped = 0
    with planning._managed():
        for index, day in enumerate(planning._dates(week)):
            count = cint(population[str(day)]["total"])
            leave_stop = planning._all_on_leave(population[str(day)])
            stopped = day not in serving or leave_stop
            for slot_index, slot in enumerate(planning.SLOTS, 1):
                previous = None if stopped or not count else sources.get((timedelta(days=index), slot))
                source, omitted = _copy_menu(previous, week.company)
                plan = frappe.get_doc(planning._plan_values(week, source, day, slot, count))
                suffix = planning._digest([week.name, str(day), slot])[:8].upper()
                plan.insert(ignore_permissions=True, set_name=f"MEAL-{day:%Y%m%d}-{slot_index:02}-{suffix}")
                snapshot["recipe_hashes"][plan.name] = planning._recipe_signature(plan)
                week.append("meals", dict(
                    meal_date=day, meal_type=slot, source_plan=source.name, production_plan=plan.name,
                    base_student_count=count, planned_headcount=0 if stopped else count, menu=plan.custom_meal_menu,
                    service_suspended=int(stopped), suspension_reason=planning.LEAVE_STOP_REASON if leave_stop else (CALENDAR_STOP_REASON if stopped else None),
                ))
                skipped += omitted
        week.population_snapshot = frappe.as_json(snapshot)
        week.population_as_of = now_datetime()
        week.population_basis = planning.POPULATION_BASIS
        week.stock_reviewed = 0
        week.save()
    planning.share_linked_plans(week)
    return skipped


@frappe.whitelist(methods=["GET"])
def get_meal(week_name: str, meal_date: str, meal_type: str):
    week = _editable_week(week_name)
    if not week.meals:
        day = _check_meal_slot(week, meal_date, meal_type)
        stopped = day not in scheduled_dates(week)
        return {
            "modified": str(week.modified), "base_headcount": 0 if stopped else None,
            "stopped": stopped, "reason": CALENDAR_STOP_REASON if stopped else None, "dishes": [],
        }
    row = _meal(week, meal_date, meal_type)
    plan = planning._bound_plan(week, row)
    plan.check_permission("read")
    codes = {line.item_code for line in plan.po_items}
    categories = {}
    if codes and frappe.has_permission("Item", "read"):
        categories = {item.name: item.get(DISH_CATEGORY) for item in frappe.get_list(
            "Item", filters={"name": ["in", sorted(codes)]}, or_filters=_catalog_read_scope("Item"),
            fields=["name", DISH_CATEGORY], limit_page_length=0,
        )}
    return {
        "modified": str(week.modified), "base_headcount": row.base_student_count,
        "on_leave": planning._json(week.get("population_snapshot")).get("dates",{}).get(str(getdate(row.meal_date)),{}).get("on_leave",0),
        "excluded_count": row.excluded_count, "adjustment_reason": row.adjustment_reason,
        "stopped": bool(row.service_suspended), "reason": row.suspension_reason,
        "dishes": [dict(
            bom=line.bom_no, item=line.item_code, name=line.custom_dish_name or line.item_code,
            category=categories.get(line.item_code), can_view_portions=_can_view_portions(line.bom_no),
        ) for line in plan.po_items],
    }


def _can_view_portions(bom_name):
    if not bom_name or not frappe.has_permission("BOM", "read", doc=bom_name):
        return False
    source = frappe.db.get_value("BOM", bom_name, SOURCE)
    return not source or bool(frappe.has_permission("BOM", "read", doc=source))


def _catalog_read_scope(doctype):
    # A native link selector can list names with select only. The menu shows full catalog details.
    rights = get_role_permissions(doctype)
    owner_only = "read" in (rights.get("if_owner") or {})
    if rights.get("read") and not owner_only:
        return None
    scope = {"name": ["in", frappe.share.get_shared(doctype, rights=["read"]) or [""]]}
    if owner_only:
        scope["owner"] = frappe.session.user
    return scope


@frappe.whitelist(methods=["GET"])
def dishes(week_name: str, meal_type: str, search: str = "", category: str = "", start: int = 0,
           all_slots: int = 0, selectable: int = 0):
    week = _editable_week(week_name)
    if meal_type not in planning.SLOTS or (category and category not in (*CATEGORIES, UNCLASSIFIED)):
        frappe.throw("请选择有效的餐次和菜品分类。")
    if not all(frappe.has_permission(dt, "read") for dt in ("Item", "BOM")):
        return {
            "rows": [], "has_more": False, "page_size": PAGE_SIZE,
            "message": "选菜需要查看标准菜品和配方。请联系园所管理员共享本园可用的菜品及已发布配方。"
                       "如本餐停供，可直接在「供餐调整」中登记。",
        }
    item = frappe.qb.DocType("Item")
    filters = {DISH: 1, "disabled": 0, "is_purchase_item": 0, "has_variants": 0}
    if category in CATEGORIES:
        filters[DISH_CATEGORY] = category
    query = Engine().get_query(
        item, fields=["name", "item_name", "image", DISH_CATEGORY, *planning.SLOT_FIELDS.values()], filters=filters,
        ignore_permissions=False, or_filters=_catalog_read_scope("Item"), order_by="item_name asc, name asc",
    )
    if category == UNCLASSIFIED:
        query = query.where(Coalesce(getattr(item, DISH_CATEGORY), "") == "")
    if not all_slots:
        slot_field = planning.SLOT_FIELDS[meal_type]
        no_slots = Coalesce(getattr(item, slot_field), 0) == 0
        for field in planning.SLOT_FIELDS.values():
            no_slots &= Coalesce(getattr(item, field), 0) == 0
        query = query.where((getattr(item, slot_field) == 1) | no_slots)
    if term := search.strip()[:140]:
        term = "%" + term.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"
        query = query.where(item.name.like(term) | item.item_name.like(term))
    standard = {MARKER: 1, "company": week.company, SOURCE: ["is", "not set"]}
    active_filters = {"docstatus": 1, "is_active": 1, "quantity": 1, STATE: PUBLISHED}
    ready = bool(cint(selectable))
    from tongjianyun.tongjianyun_supervision.food_scope import blocked, restricted_recipes

    excluded = {}
    if blocked(week.company):
        excluded = restricted_recipes(week.company, frappe.get_all("BOM", filters={**standard, **active_filters}, pluck="name"))
    if ready:
        recipes = Engine().get_query("BOM", fields=["item"], filters={**standard, **active_filters},
                                     ignore_permissions=False, or_filters=_catalog_read_scope("BOM"))
        if excluded:
            recipes = recipes.where(frappe.qb.DocType("BOM").name.notin(list(excluded)))
        query = query.where(item.name.isin(recipes))
    rows = query.offset(max(0, start)).limit(PAGE_SIZE + 1).run(as_dict=True)
    choices = rows[:PAGE_SIZE]
    by_item = {}
    if choices:
        for bom in frappe.get_list(
            "BOM", filters={**standard, "item": ["in", [row.name for row in choices]],
                            **(active_filters if ready else {"docstatus": ["<", 2]})},
            or_filters=_catalog_read_scope("BOM"), fields=["name", "item", "docstatus", "is_active", "quantity", STATE, ALLERGENS],
            order_by="is_default desc, creation desc, name desc", limit_page_length=0,
        ):
            by_item.setdefault(bom.item, []).append(bom)
    result = []
    for row in choices:
        recipes = by_item.get(row.name, [])
        active = next((bom for bom in recipes if bom.name not in excluded and bom.docstatus == 1 and bom.is_active and bom.quantity == 1
                       and bom.get(STATE) == PUBLISHED), None)
        status = "可选" if active else ("含本校未启用食材" if any(b.name in excluded for b in recipes) else _unavailable_status(recipes))
        result.append(dict(
            item=row.name, name=row.item_name, image=row.get("image"), category=row.get(DISH_CATEGORY),
            meal_slots=[slot for slot, field in planning.SLOT_FIELDS.items() if cint(row.get(field)) == 1],
            bom=active.name if active else None, status=status, allergens=active.get(ALLERGENS) if active else None,
        ))
    if ready:
        _with_card_nutrition(result)
    return {"rows": result, "has_more": len(rows) > PAGE_SIZE, "page_size": PAGE_SIZE}


def _with_card_nutrition(options):
    from tongjianyun.recipe_nutrition import recipe_values
    from tongjianyun.nutrition_math import summarize

    names = {row["bom"] for row in options if row and row.get("bom")}
    totals = {}
    for name, lines in recipe_values(names).items():
        metrics = summarize(lines)
        totals[name] = {
            key: float(metric["value"]) if lines and metric["covered"] == len(lines) else None
            for key in metrics if (metric := metrics[key])
        }
    for row in options:
        if row and row.get("bom") in totals:
            row["nutrition"] = totals[row["bom"]]


def _unavailable_status(recipes):
    if any(row.docstatus == 0 and row.get(STATE) == PENDING for row in recipes):
        return "配方待审核"
    if any(row.docstatus == 0 for row in recipes):
        return "配方待发布"
    return "暂无可用配方" if recipes else "待配置配方"


@frappe.whitelist(methods=["GET"])
def ingredients(week_name: str, bom_name: str):
    week = _visible("Meal Planning Week", week_name)
    bom = _visible("BOM", bom_name)
    if bom.company != week.company or bom.docstatus != 1 or bom.quantity != 1:
        frappe.throw("请选择本园所已发布的单份配方。")
    return _preview_ingredients(bom)


@frappe.whitelist(methods=["POST"])
def save_meal(week_name: str, meal_date: str, meal_type: str, modified: str, boms: str,
              excluded_count: int = 0, adjustment_reason: str = "", stopped: int = 0, reason: str = "",
              portions: str = ""):
    _editable_week(week_name)
    try:
        names = frappe.parse_json(boms)
    except ValueError:
        frappe.throw("菜品配方格式有误，请刷新后重试。")
    if (not isinstance(names, list) or len(names) > 20 or not all(isinstance(name, str) and name for name in names)
            or len(set(names)) != len(names)):
        frappe.throw("每餐最多选择 20 个不重复的菜品配方。")
    changes = parse_portions(portions)
    if changes.keys() - set(names):
        frappe.throw("只能调整本餐已选菜品的带量。")
    with _meal_lock(week_name):
        week = _editable_week(week_name, lock=True)
        if str(week.modified) != modified:
            frappe.throw("本周计划已由其他操作更新，请刷新后继续。")
        day, row, plan = _draft_meal(week, meal_date, meal_type, allow_stopped_day=stopped)
        count = cint(row.base_student_count) - excluded_count
        if (excluded_count < 0 or (count <= 0 and (not stopped or excluded_count))
                or (excluded_count and not adjustment_reason.strip())):
            frappe.throw("停餐调整人数须小于在园人数，并填写调整原因。")
        if stopped and not reason.strip():
            frappe.throw("请填写整餐停供原因。")
        rows = _dish_rows(week, plan, names)
        for dish in rows:
            if dish.bom_no in changes:
                dish.bom_no = resolve(week, meal_date, meal_type, dish.bom_no, changes[dish.bom_no])
        with planning._managed():
            _write_menu(week, row, plan, rows, day, meal_type, count, stopped)
            row.update(dict(excluded_count=excluded_count, adjustment_reason=adjustment_reason.strip(),
                            service_suspended=cint(bool(stopped)), suspension_reason=reason.strip() if stopped else None,
                            custom_tjy_recommendation=None))
            _invalidate_procurement(week)
            week.save()
        return {"name": week.name, "modified": str(week.modified)}


def _draft_meal(week, meal_date, meal_type, *, allow_stopped_day=False):
    day = _check_meal_slot(week, meal_date, meal_type)
    serving = scheduled_dates(week)
    if day < planning.draft_start(week, serving):
        frappe.throw("该餐在本周线上执行起始日之前，请在本周供餐总单核对历史情况。")
    if day not in serving and not allow_stopped_day:
        frappe.throw("该日已按学期供餐日历停供。")
    if not week.meals:
        _initialize_week(week, serving)
    row = _meal(week, str(day), meal_type)
    plan = planning._bound_plan(week, row)
    plan.check_permission("read")
    if plan.docstatus:
        frappe.throw("只能调整尚未提交的餐次。")
    return day, row, plan


@frappe.whitelist(methods=["GET", "POST"])
def dish_portions(week_name: str, meal_date: str, meal_type: str, modified: str, bom_name: str, portions: str | None = None):
    week = _editable_week(week_name)
    if str(week.modified) != modified:
        frappe.throw("周食谱已被其他操作更新，请刷新后重试。")
    day = _check_meal_slot(week, meal_date, meal_type)
    meal = _meal(week, str(day), meal_type)
    plan = planning._bound_plan(week, meal)
    plan.check_permission("read")
    if meal.service_suspended or not any(row.bom_no == bom_name for row in plan.po_items):
        frappe.throw("这道菜已不在本餐，请刷新周食谱。")
    requested = _dish_portion_changes(bom_name, portions) if portions is not None else None
    result = preview(week, day, meal_type, bom_name, requested)
    if requested is None:
        result["week_name"] = week.name
    if requested is not None:
        return result
    rows = result["rows"] + result.get("standard_rows", [])
    codes = sorted({row["item"] for row in rows if row["item"]})
    images = {item.name: item.image for item in frappe.get_list("Item", filters={"name": ["in", codes]},
        or_filters=_catalog_read_scope("Item"), fields=["name", "image"], limit_page_length=0,
    )} if codes and frappe.has_permission("Item", "read") else {}
    for row in rows:
        row["image"] = images.get(row["item"])
    return {**result, "headcount": cint(meal.planned_headcount)}


def _dish_portion_changes(bom_name, portions):
    changes = parse_portions(portions, allow_composition=True)
    if changes.keys() != {bom_name}:
        frappe.throw("只能修改当前菜品的食材用量。")
    return changes[bom_name]


@frappe.whitelist(methods=["POST"])
def edit_dish(week_name: str, meal_date: str, meal_type: str, modified: str, bom_name: str, action: str,
              portions: str = ""):
    if action not in ("add", "remove", "portions") or not bom_name:
        frappe.throw("请选择有效的菜品操作。")
    with _meal_lock(week_name):
        week = _editable_week(week_name, lock=True)
        if str(week.modified) != modified:
            frappe.throw("周食谱已被其他操作更新，请刷新后重试。")
        day, meal, plan = _draft_meal(week, meal_date, meal_type)
        if meal.service_suspended:
            frappe.throw("本餐已停供，请先在「编辑本餐」恢复供餐。")
        count = cint(meal.base_student_count) - cint(meal.excluded_count)
        if count <= 0:
            frappe.throw("请先核对本餐的计划供餐人数。")
        rows = list(plan.po_items)
        if action == "add":
            candidate = _dish_rows(week, plan, [bom_name])[0]
            if any(row.item_code == candidate.item_code or row.bom_no == bom_name for row in rows):
                return {"changed": False}
            from tongjianyun.weekly_menu_checks import exclude_restricted

            if bom_name in exclude_restricted(week, {bom_name}, [str(day)]).get(str(day), ()):
                frappe.throw(f"{day} {meal_type}：该菜品含本园配置的禁止共餐过敏原。")
            if len(rows) >= 20:
                frappe.throw("每餐最多选择 20 道菜品。")
            rows.append(candidate)
        elif action == "portions":
            dish = next((row for row in rows if row.bom_no == bom_name), None)
            if not dish:
                frappe.throw("这道菜已不在本餐，请刷新周食谱。")
            requested = _dish_portion_changes(bom_name, portions)
            adjusted = resolve(week, day, meal_type, bom_name, requested)
            if adjusted == bom_name:
                return {"changed": False}
            from tongjianyun.weekly_menu_checks import exclude_restricted

            if adjusted in exclude_restricted(week, {adjusted}, [str(day)]).get(str(day), ()):
                frappe.throw(f"{day} {meal_type}：调整后的菜品含本园配置的禁止共餐过敏原。")
            dish.bom_no = adjusted
        else:
            remaining = [row for row in rows if row.bom_no != bom_name]
            if len(remaining) == len(rows):
                return {"changed": False}
            rows = remaining
        with planning._managed():
            _write_menu(week, meal, plan, rows, day, meal_type, count)
            meal.custom_tjy_recommendation = None
            _invalidate_procurement(week)
            week.save()
        return {"changed": True}


@frappe.whitelist(methods=["POST"])
def copy_meal(week_name: str, source_date: str, source_slot: str, target_date: str,
              target_slot: str, modified: str):
    with _meal_lock(week_name):
        week = _editable_week(week_name, lock=True)
        if week.review_pending or str(week.modified) != modified:
            frappe.throw("周食谱已更新或已送审，请刷新后再操作。")
        source_day = _check_meal_slot(week, source_date, source_slot)
        target_day = _check_meal_slot(week, target_date, target_slot)
        serving = scheduled_dates(week)
        start = planning.draft_start(week, serving)
        if (source_day, source_slot) == (target_day, target_slot) or any(
            day not in serving or day < start for day in (source_day, target_day)
        ):
            frappe.throw("请选择本周线上供餐的两个不同餐次。")

        source = _meal(week, str(source_day), source_slot)
        target = _meal(week, str(target_day), target_slot)
        source_plan = planning._bound_plan(week, source)
        target_plan = planning._bound_plan(week, target)
        target_plan.check_permission("read")
        if source.service_suspended or not source.menu or source_plan.docstatus:
            frappe.throw("请从正常供餐且已编排的草稿餐次复制。")
        if target.service_suspended or target.menu or target_plan.docstatus or target_plan.po_items:
            frappe.throw("请复制到尚未编排的供餐餐次。")
        count = cint(target.base_student_count) - cint(target.excluded_count)
        if count <= 0:
            frappe.throw("请先核对目标餐次的在园人数。")

        # A meal-specific BOM belongs to its original date and slot.
        menu, skipped = _copy_menu(source_plan.name, week.company)
        names = [line.bom_no for line in menu.po_items]
        if skipped or not 1 <= len(names) <= 20 or len(names) != len(set(names)):
            frappe.throw("请核对来源餐次，需有 1 至 20 个不重复且可用的标准配方。")
        rows = _dish_rows(week, target_plan, names)
        with planning._managed():
            _write_menu(week, target, target_plan, rows, target_day, target_slot, count)
            _invalidate_procurement(week)
            week.save()
        return {"count": len(rows), "name": week.name}


def _write_menu(week, row, plan, rows, day, slot, count, stopped=False):
    values = planning._plan_values(week, frappe._dict(name=plan.custom_meal_source, po_items=rows), day, slot, count)
    plan.set("po_items", values["po_items"])
    plan.set("mr_items", [])
    plan.custom_meal_title = values["custom_meal_title"]
    plan.custom_meal_menu = values["custom_meal_menu"]
    plan.custom_meal_headcount = 0 if stopped else count
    plan.save(ignore_permissions=True)
    row.update(dict(menu=plan.custom_meal_menu, planned_headcount=plan.custom_meal_headcount))
    snapshot = planning._json(week.population_snapshot)
    snapshot["recipe_hashes"][plan.name] = planning._recipe_signature(plan)
    week.population_snapshot = frappe.as_json(snapshot)


def _invalidate_procurement(week):
    week.stock_reviewed = 0
    week.procurement_snapshot = None
    week.requirement_weight_basis = "待确认"
    week.requirement_weight_snapshot = None
    week.revision = cint(week.revision) + 1


def _dish_rows(week, plan, names):
    existing = {row.bom_no: row for row in plan.po_items}
    rows = []
    for name in names:
        bom = _visible("BOM", name)
        item = _visible("Item", bom.item)
        if (not _usable_recipe(bom, week.company) or item.disabled or item.is_purchase_item or item.has_variants
                or (name not in existing and (bom.get(SOURCE) or not (
                    item.get(DISH) and bom.get(MARKER) and bom.get(STATE) == PUBLISHED)))):
            frappe.throw("请选择本园所启用的单份标准菜品配方。")
        if name in existing:
            rows.append(existing[name])
        else:
            rows.append(frappe._dict(item_code=item.name, bom_no=name, stock_uom=item.stock_uom,
                                     warehouse=None, description=item.item_name))
    return rows


def validate_menu_for_submission(doc, method=None):
    if doc._action == "submit":
        from tongjianyun.weekly_menu_checks import check_required_meals

        check_required_meals(doc)
