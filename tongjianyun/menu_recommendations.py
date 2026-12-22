"""Permission-scoped menu rules and recommendations for the native weekly meal calendar."""
from collections import defaultdict
from datetime import timedelta

import frappe
from frappe.core.doctype.user_permission.user_permission import get_user_permissions
from frappe.utils import cint, flt, getdate, today

from tongjianyun import meal_planning as planning
from tongjianyun import menu_recommendation_engine as engine
from tongjianyun import weekly_menu_editor as editor
from tongjianyun.business_admin import allowed_companies, is_business_admin
from tongjianyun.business_roles import ADMIN_ROLES, HEALTH
from tongjianyun.canteen_ops.common import permission, require
from tongjianyun.canteen_ops.service_calendar import scheduled_dates
from tongjianyun.dish_library import _visible
from tongjianyun.meal_portions import SOURCE
from tongjianyun.standard_recipes import AGE, CATEGORY, DISH, MARKER, METHOD, NET_QTY, PUBLISHED, STATE

RULE = "Tongjianyun Menu Recommendation Rule"
MANAGE = {"System Manager", *ADMIN_ROLES, HEALTH}
ORIGIN = "custom_tjy_recommendation"


@frappe.whitelist(methods=["GET"])
def company_choices():
    permission(_manage())
    if is_business_admin():
        assigned = allowed_companies()
        if not assigned:
            return []
    else:
        assigned = {row.doc for row in get_user_permissions().get("Company", [])
                    if not row.applicable_for or row.applicable_for == RULE}
    if frappe.has_permission("Company", "read"):
        filters = {"name": ["in", sorted(assigned)]} if assigned else {}
        return frappe.get_list("Company", filters=filters, pluck="name", order_by="name", limit_page_length=0)
    return sorted(assigned)


def _access(company, age):
    permission(company in company_choices(), "该园所不在当前账号的配餐范围。请切换到已分配的园所。")
    require(age in engine.AGES, "请选择有效的儿童年龄组。")
    if frappe.has_permission("Company", "read"):
        _visible("Company", company)


def _manage():
    return not MANAGE.isdisjoint(frappe.get_roles())


def _document(company, age, lock=False):
    name = "RULE-" + planning._digest([company, age])[:32]
    if lock:
        frappe.db.get_value("Company", company, "name", for_update=True)
    if frappe.db.get_value(RULE, name, "name", for_update=lock):
        return frappe.get_doc(RULE, name, for_update=lock)
    return frappe.new_doc(RULE).update(dict(name=name, company=company, age_group=age, version_no=0))


def _payload(doc):
    active = frappe.parse_json(doc.active_config) if doc.active_config else None
    draft = frappe.parse_json(doc.draft_config) if _manage() and doc.draft_config else None
    return dict(active=active, config=draft or active or engine.default_rule(), version=cint(doc.version_no),
                stamp="" if doc.is_new() else str(doc.modified), manage=_manage(), categories={s: list(parts) for s, parts in engine.STRUCTURE.items()})


def _config(value):
    try:
        return engine.validate_rule(frappe.parse_json(value))
    except (TypeError, ValueError) as err:
        frappe.throw(str(err))


@frappe.whitelist(methods=["GET"])
def settings(company, age):
    _access(company, age)
    return _payload(_document(company, age))


def _save_rule(doc, config, stamp, activate):
    permission(_manage())
    require(stamp == ("" if doc.is_new() else str(doc.modified)), "规则已被其他人修改，请刷新后再试。")
    doc.draft_config = frappe.as_json(config)
    if activate and config != (frappe.parse_json(doc.active_config) if doc.active_config else None):
        doc.active_config = doc.draft_config
        doc.version_no = cint(doc.version_no) + 1
    if doc.is_new():
        doc.insert(ignore_permissions=True, set_name=doc.name)
    else:
        doc.save(ignore_permissions=True)


@frappe.whitelist(methods=["POST"])
def save_rule(company, age, config, stamp="", activate=0):
    _access(company, age)
    permission(_manage())
    doc = _document(company, age, lock=True)
    _save_rule(doc, _config(config), stamp, cint(activate))
    return _payload(doc)


def _pool(company, age):
    fields = ["name", "item", AGE, CATEGORY, METHOD]
    recipes = frappe.get_list("BOM", filters={"company": company, MARKER: 1, STATE: PUBLISHED,
        "docstatus": 1, "quantity": 1, "is_active": 1, SOURCE: ["is", "not set"]},
        fields=fields, order_by="is_default desc, modified desc, name asc", limit_page_length=0)
    recipes = [r for r in recipes if engine.canonical_age(r.get(AGE)) == engine.canonical_age(age)]
    if not recipes:
        return []
    items = {r.name: r for r in frappe.get_list("Item", filters={"name": ["in", [r.item for r in recipes]],
        DISH: 1, "disabled": 0, "is_purchase_item": 0, "has_variants": 0},
        fields=["name", "item_name", "image", *planning.SLOT_FIELDS.values()], limit_page_length=0)}
    lines = frappe.get_all("BOM Item", filters={"parenttype": "BOM", "parentfield": "items",
        "parent": ["in", [r.name for r in recipes]]}, fields=["parent", "item_code", "bom_no", "stock_qty", "conversion_factor", NET_QTY], order_by="idx")
    from tongjianyun.tongjianyun_supervision.food_scope import blocked

    denied = blocked(company)
    codes = sorted({r.item_code for r in lines} - denied)
    materials = {r.name: r for r in frappe.get_all("Item", filters={"name": ["in", codes], "disabled": 0},
        fields=["name", "item_name", "item_group"])} if codes else {}
    parents = dict(frappe.get_all("Item Group", fields=["name", "parent_item_group"], as_list=True))
    by_bom = defaultdict(list)
    for line in lines:
        by_bom[line.parent].append(line)
    choices = {}
    for recipe in recipes:
        item = items.get(recipe.item)
        if not item or item.name in choices:
            continue
        rows = by_bom[recipe.name]
        # Nested BOMs need a complete ingredient review before participating in this catalog.
        if any(r.bom_no or r.item_code not in materials for r in rows):
            continue
        ingredients = []
        for row in sorted(rows, key=lambda r: flt(r.get(NET_QTY)) * flt(r.conversion_factor) or flt(r.stock_qty), reverse=True):
            food = materials[row.item_code]
            group, ancestry = food.item_group, set()
            while group and group not in ancestry:
                ancestry.add(group)
                group = parents.get(group)
            ingredients.append((food.item_name, ancestry))
        desc = engine.describe_recipe(item.item_name, recipe.get(METHOD), recipe.get(CATEGORY), ingredients)
        if desc:
            slots = [s for s, f in planning.SLOT_FIELDS.items() if item.get(f)] or list(planning.SLOTS)
            choices[item.name] = dict(item=item.name, bom=recipe.name, label=item.item_name, image=item.image, category=recipe.get(CATEGORY),
                                      slots=slots, parts=desc[0], protein=desc[1])
    return list(choices.values())


def _chosen_config(doc, config):
    if config:
        candidate = _config(config)
        if _manage() or (doc.active_config and candidate == frappe.parse_json(doc.active_config)):
            return candidate
        permission(False, "请由园务负责人先启用这组规则。")
    require(doc.active_config, "本年龄组还没有启用配餐规则。")
    return frappe.parse_json(doc.active_config)


def _calendar(company, week):
    if not week:
        start = getdate(today())
        start -= timedelta(days=start.weekday())
        days = [str(start + timedelta(days=d)) for d in range(5)]
        return days, set(days), {}, [], True
    require(week.company == company, "周食谱须属于所选园所。")
    days = list(map(str, planning._dates(week)))
    current = {f"{r.meal_date}|{r.meal_type}": dict(menu=r.menu, stopped=r.service_suspended, source=r.get(ORIGIN))
               for r in week.meals}
    cautions = set()
    canteen = week.get("custom_tjy_canteen")
    if not canteen:
        from tongjianyun.canteen_ops.task_menus import WeekMenus
        monday = getdate(week.week_start)
        index = WeekMenus(week.company, [monday])
        owners = [s.name for s in index.sites if (m := index.match(s.name, monday)[0]) and m.name == week.name]
        canteen = owners[0] if len(owners) == 1 else None
    if canteen:
        from tongjianyun.canteen_ops.outside_meals import external
        require(not external(canteen), "园外供餐请登记供餐方提供的食谱。")
        records = frappe.get_all("Tongjianyun Meal Diet Arrangement", filters={"company": company,
            "canteen": canteen, "docstatus": 1, "from_date": ["<=", days[-1]], "to_date": [">=", days[0]]},
            fields=["from_date", "to_date"])
        cautions = {d for d in days if any(str(r.from_date) <= d <= str(r.to_date) for r in records)}
    return days, set(map(str, scheduled_dates(week))), current, sorted(cautions), bool(canteen)


def _trial(company, age, config, week, overrides, supplement=None, optimization=None):
    days, serving, current, cautions, known_site = _calendar(company, week)
    historical = set()
    if week:
        start = str(planning.draft_start(week, {getdate(day) for day in serving}))
        historical = {day for day in serving if day < start}
    if supplement and current.get(supplement, {}).get("menu"):
        day, slot = supplement.split("|")
        plan = planning._bound_plan(week, editor._meal(week, day, slot))
        plan.check_permission("read")
        current[supplement]["items"] = [line.item_code for line in plan.po_items]
    catalog_access = all(frappe.has_permission(dt, "read") for dt in ("BOM", "Item"))
    pool = _pool(company, age) if catalog_access else []
    eligible, priority = _ranking(week, pool, days, supplement) if week and pool else (None, None)
    choices = frappe.parse_json(overrides) if overrides else {}
    require(isinstance(choices, dict) and len(choices) <= 300 and all(isinstance(v, str) for v in choices.values()), "换菜格式有误。")
    alternatives = []
    try:
        if optimization is not None and week and pool and not supplement:
            from tongjianyun import menu_optimization, recipe_nutrition

            prefs = menu_optimization.preferences(frappe.parse_json(optimization))
            evidence = menu_optimization.load(week, serving - historical, pool, prefs)
            for mode, title in menu_optimization.MODES:
                evidence.mode = mode
                cells = engine.arrange(config, days, serving - historical, current, pool, choices,
                                       eligible=eligible, priority=priority, optimize=evidence)
                alternatives.append(dict(mode=mode, title=title, cells=cells))
            used = {part["selected"]["bom"] for option in alternatives for cell in option["cells"]
                    if cell["status"] == "可填入" for part in cell["dishes"]}
            used.update(d["bom"] for meal in (evidence.existing or {}).values() for d in meal)
            recipes = recipe_nutrition.recipe_values(used & evidence.visible)
            for option in alternatives:
                option["summary"] = evidence.summary(option["cells"], recipes)
            cells = alternatives[0]["cells"]
        else:
            cells = engine.arrange(config, days, serving - historical, current, pool, choices, supplement=supplement,
                                   eligible=eligible, priority=priority)
    except ValueError as err:
        frappe.throw(str(err))
    if supplement and priority:
        day, slot = supplement.split("|")
        cell = next((entry for entry in cells if entry["key"] == supplement), None)
        if cell and cell["status"] == "可填入" and not cell["dishes"]:
            existing = set(current.get(supplement, {}).get("items", []))
            choices = [dish for dish in pool if slot in dish["slots"] and dish["item"] not in existing
                       and eligible(day, dish) and priority(day, slot, dish, []) < 0]
            choices.sort(key=lambda dish: (priority(day, slot, dish, []), dish["label"]))
            cell["nutrition_candidates"] = [
                {key: dish[key] for key in ("bom", "item", "label", "image", "category")}
                | {"reason": "有助于补足已配置的营养指标"} for dish in choices[:8]]
    for option in alternatives or [{"cells": cells}]:
        for cell in option["cells"]:
            if cell["day"] in historical:
                cell.update(status="历史待核实", menu=current.get(cell["key"], {}).get("menu"))
    if alternatives:
        alternatives[0].pop("cells")  # Primary cells remain at the original response key.
    catalog_message = ""
    if not catalog_access:
        catalog_message = "当前账号缺少菜品或配方的读取权限，请联系园所管理员。"
    elif not pool:
        pending = frappe.get_list("BOM", filters={"company": company, MARKER: 1, "docstatus": 0,
            SOURCE: ["is", "not set"]}, fields=[AGE, STATE], limit_page_length=0)
        matching = [row for row in pending if engine.canonical_age(row.get(AGE)) == engine.canonical_age(age)]
        waiting = sum(row.get(STATE) == "待审核" for row in matching)
        catalog_message = (f"本园 {age} 可推荐的已发布配方为 0。可见未发布 {len(matching)} 份，其中待审核 {waiting} 份。"
                           "请在「标准菜品库 → 按年龄组办理」由配方维护人送审、审核人发布。已有发布记录请核对年龄、食材及份量。")
    return dict(days=days, cells=cells, alternatives=alternatives, special_days=cautions, historical_days=sorted(historical),
                candidates=len(pool), catalog_access=bool(catalog_access), catalog_message=catalog_message,
                modified=str(week.modified) if week else "", known_site=known_site,
                can_fill=bool(week and week.has_permission("write") and not week.get("review_pending")
                              and set(frappe.get_roles()).intersection({"System Manager", HEALTH, *ADMIN_ROLES})))


def _ranking(week, pool, days, supplement):
    from tongjianyun import weekly_menu_checks as checks
    from tongjianyun.recipe_nutrition import recipe_values
    from tongjianyun.nutrition_math import summarize

    canteen = checks._canteen(week)
    excluded = checks.exclude_restricted(week, {dish["bom"] for dish in pool}, days)

    def eligible(day, dish):
        return dish["bom"] not in excluded.get(day, ())

    standard = checks._standard(canteen)
    rules = standard["rows"]
    if supplement and standard.get("template"):
        from tongjianyun import preschool_nutrition

        day = supplement.split("|")[0]
        roster = preschool_nutrition.roster_by_day(week.company, [day])[day]
        rules = [{"scope": checks.DAILY, "key": key, "min": value}
                 for key, value in preschool_nutrition.targets(roster, standard["mode"]).items()]
    if not rules:
        return eligible, None
    targets = defaultdict(list)
    for row in rules:
        targets[row["scope"]].append(row)
    by_recipe = {}
    for name, lines in recipe_values(dish["bom"] for dish in pool).items():
        by_recipe[name] = {key: float(metric["value"]) for key, metric in summarize(lines).items()
                           if lines and metric["covered"] == len(lines)}
    baseline = {}
    if supplement:
        day, slot = supplement.split("|")
        rows = [row for row in week.meals if str(row.meal_date) == day and not row.service_suspended]
        details = planning._details(week, meals=rows)
        totals = checks.recipe_nutrition.for_week({"details": details, "dates": [day], "source": {}})
        for scope, metrics in [(checks.DAILY, totals["days"][0]["metrics"]),
                               *((entry["meal"], entry["metrics"]) for entry in totals["meals"])]:
            baseline[scope] = {r["key"]: r["value"] for r in metrics if r["total"] and r["covered"] == r["total"]}

    def priority(day, slot, dish, chosen):
        if supplement and supplement != f"{day}|{slot}":
            return 0
        amounts = by_recipe.get(dish["bom"], {})
        # Only use measured nutrients. Once a meal already contains dishes, use its
        # calculated meal portions as the basis for how much remains to add.
        result = 0
        scopes = [slot]
        if supplement and baseline.get(checks.DAILY):
            scopes.append(checks.DAILY)
        for scope in scopes:
            for target in targets[scope]:
                key = target["key"]
                if key not in amounts:
                    continue
                measured = baseline.get(scope, {}).get(key)
                if measured is None and supplement and any(row.menu for row in rows if scope == checks.DAILY or row.meal_type == slot):
                    continue
                current = measured or 0
                if not supplement:
                    current += sum(by_recipe.get(item.get("bom"), {}).get(key, 0) for item in chosen)
                gap = max(0, target.get("min", 0) - current)
                maximum = target.get("max")
                if gap:
                    result -= min(amounts[key], gap) / max(target["min"], 1)
                if maximum is not None and current + amounts[key] > maximum:
                    result += (current + amounts[key] - max(current, maximum)) / max(maximum, 1)
        return result

    return eligible, priority


@frappe.whitelist(methods=["POST"])
def preview(company, age, config=None, week_name=None, overrides=None, optimization=None):
    _access(company, age)
    doc = _document(company, age)
    week = _visible("Meal Planning Week", week_name) if week_name else None
    if week:
        require(week.docstatus == 0, "请选择草稿周食谱进行试排。")
    return _trial(company, age, _chosen_config(doc, config), week, overrides, optimization=optimization)


@frappe.whitelist(methods=["GET"])
def meal_options(week_name: str, meal_date: str, meal_type: str, age: str):
    week = editor._editable_week(week_name)
    _access(week.company, age)
    day = editor._check_meal_slot(week, meal_date, meal_type)
    rule = _document(week.company, age)
    if not rule.active_config:
        return {"active": False}
    key = f"{day}|{meal_type}"
    trial = _trial(week.company, age, _chosen_config(rule, None), week, None, supplement=key)
    cell = next(c for c in trial["cells"] if c["key"] == key)
    options = [option for part in cell["dishes"] for option in [part["selected"], *part["choices"]] if option]
    editor._with_card_nutrition([*options, *cell.get("nutrition_candidates", [])])
    return {"active": True, "cell": cell, "catalog_message": trial["catalog_message"]}


@frappe.whitelist(methods=["POST"])
def apply(company, age, week_name, modified, version, selected, overrides=None, activate_config=None, stamp=""):
    _access(company, age)
    require(week_name, "请先选择要填入的周食谱。")
    with editor._meal_lock(week_name):
        week = editor._editable_week(week_name, lock=True)
        require(week.company == company and not week.get("review_pending"), "请选择本园尚未送审的周食谱草稿。")
        from tongjianyun.canteen_ops.menu_handoff import assignments
        pair = assignments(week)
        permission(not pair or frappe.session.user == pair[0], "请由本周指定的食谱编排人填入推荐。")
        require(str(week.modified) == modified, "周食谱已更新，请重新试排。")
        doc = _document(company, age, lock=True)
        require(cint(version) == cint(doc.version_no), "规则版本已变动，请重新试排。")
        if activate_config:
            _save_rule(doc, _config(activate_config), stamp, True)
        config = _chosen_config(doc, None)
        trial = _trial(company, age, config, week, overrides)
        requested = frappe.parse_json(selected)
        require(isinstance(requested, dict) and 0 < len(requested) <= 25, "请选择可填入的餐次。")
        ready = {c["key"]: [v["selected"]["bom"] for v in c["dishes"]] for c in trial["cells"] if c["status"] == "可填入"}
        require(all(key in ready and boms == ready[key] for key, boms in requested.items()),
                "候选配方或餐次内容已变动，请重新试排。")
        if not week.meals:
            editor._initialize_week(week, scheduled_dates(week))
        source = f"{age} · V{doc.version_no}"
        with planning._managed():
            for key, boms in requested.items():
                day, slot = key.split("|")
                row = editor._meal(week, day, slot)
                plan = planning._bound_plan(week, row)
                plan.check_permission("read")
                require(not plan.docstatus and not plan.po_items and not row.menu and not row.service_suspended,
                        "餐次已有编排或停供，请重新试排。")
                count = cint(row.base_student_count) - cint(row.excluded_count)
                require(count > 0, "请先核对该餐的在园人数。")
                rows = editor._dish_rows(week, plan, boms)
                editor._write_menu(week, row, plan, rows, getdate(day), slot, count)
                row.set(ORIGIN, source)
            editor._invalidate_procurement(week)
            week.save()
        return dict(count=len(requested), week=week.name, version=doc.version_no)
