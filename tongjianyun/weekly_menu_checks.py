"""Check actual planned portions against canteen settings and active diet arrangements."""

import re
from collections import defaultdict

import frappe
from frappe.utils import getdate

from tongjianyun import meal_planning as planning, preschool_nutrition as preschool, recipe_nutrition
from tongjianyun.canteen_ops.service_calendar import scheduled_dates
from tongjianyun.dish_library import _visible
from tongjianyun.meal_adjustments import get_effective_meals
from tongjianyun.nutrition_math import NUTRIENTS, number
from tongjianyun.standard_recipes import ALLERGENS

CANTEEN = "Tongjianyun Canteen"
DIET = "Tongjianyun Meal Diet Arrangement"
STANDARD = "custom_tjy_week_nutrition_standard"
CRITICAL = "custom_tjy_critical_allergens"
DAILY = "每日"
KEYS = {DAILY, *planning.SLOTS}


def parse_standard(value):
    data = frappe.parse_json(value) if value else {}
    if not isinstance(data, dict):
        raise ValueError("营养标准格式无效。")
    if data.get("template"):
        if data["template"] != preschool.VERSION:
            raise ValueError("无法识别营养参考模板版本。")
        return preschool.standard(data.get("mode"))
    source = str(data.get("source") or "").strip()
    rows = data.get("rows", [])
    if not isinstance(rows, list) or len(rows) > len(KEYS) * len(NUTRIENTS) or len(source) > 250:
        raise ValueError("请核对营养标准来源和指标。")
    if not rows:
        return {"source": "", "rows": []}
    if not source:
        raise ValueError("请填写本园采用的营养标准及来源。")
    seen, normalized = set(), []
    for row in rows:
        if not isinstance(row, dict):
            raise ValueError("营养指标格式无效。")
        scope, key = row.get("scope"), row.get("key")
        if not isinstance(scope, str) or not isinstance(key, str) or scope not in KEYS or key not in NUTRIENTS or (scope, key) in seen:
            raise ValueError("每个适用范围及营养指标只能配置一次。")
        limits = {}
        for bound in ("min", "max"):
            if row.get(bound) in (None, ""):
                continue
            value = number(row[bound])
            if value is None or not 0 <= value <= 1_000_000:
                raise ValueError("营养指标需为 0 至 1000000 的数值。")
            limits[bound] = float(value)
        if not limits or limits.get("min", 0) > limits.get("max", float("inf")):
            raise ValueError("请填写营养下限或上限，下限不得超过上限。")
        seen.add((scope, key))
        normalized.append(dict(scope=scope, key=key, **limits))
    return {"source": source, "rows": normalized}


def _canteen(week):
    name = week.get("custom_tjy_canteen")
    if not name:
        from tongjianyun.canteen_ops.task_menus import WeekMenus

        monday = getdate(week.week_start)
        index = WeekMenus(week.company, [monday])
        names = [site.name for site in index.sites
                 if (menu := index.match(site.name, monday)[0]) and menu.name == week.name]
        name = names[0] if len(names) == 1 else None
    return name if name and frappe.db.get_value(CANTEEN, name, "company") == week.company else None


def _standard(canteen):
    if not canteen or not frappe.get_meta(CANTEEN).has_field(STANDARD):
        return parse_standard(None)
    return parse_standard(frappe.db.get_value(CANTEEN, canteen, STANDARD))


@frappe.whitelist(methods=["POST"])
def save_standard(week_name: str, source: str, rows, template_mode: str | None = None, expected=None):
    week = _visible("Meal Planning Week", week_name)
    canteen = _canteen(week)
    if not canteen:
        frappe.throw("请先在周食谱选择本园食堂。")
    doc = _visible(CANTEEN, canteen, lock=True)
    doc.check_permission("write")
    try:
        data = (preschool.standard(template_mode) if template_mode is not None
                else parse_standard({"source": source, "rows": frappe.parse_json(rows)}))
        current = parse_standard(doc.get(STANDARD))
        if current == data:
            return data
        if expected is not None and current != frappe.parse_json(expected):
            frappe.throw("食堂的营养标准已变更，请刷新周历后再确认。")
    except (ValueError, TypeError) as exc:
        frappe.throw(str(exc))
    doc.set(STANDARD, frappe.as_json(data))
    doc.save()
    return data


def _terms(value):
    return {part.strip().casefold() for part in re.split(r"[,，、/;；\r\n]+", value or "") if part.strip()}


def restriction_dates(company, canteen, dates):
    if not canteen or not dates:
        return {}
    critical = frappe.get_meta(DIET).has_field(CRITICAL)
    records = frappe.get_all(DIET, filters={"company": company, "canteen": canteen, "docstatus": 1,
        "from_date": ["<=", max(dates)], "to_date": [">=", min(dates)]},
        fields=["from_date", "to_date", "avoid", *([CRITICAL] if critical else [])])
    return {day: {
        "caution": set().union(*(_terms(row.avoid) for row in records if str(row.from_date) <= day <= str(row.to_date))),
        "critical": set().union(*(_terms(row.get(CRITICAL)) for row in records if str(row.from_date) <= day <= str(row.to_date))),
    } for day in dates}


def recipe_terms(names, company):
    if not names:
        return {}
    recipes = frappe.get_all("BOM", filters={"company": company, "name": ["in", sorted(names)]},
                             fields=["name", ALLERGENS])
    ingredients = defaultdict(set)
    for line in frappe.get_all("BOM Item",
        filters={"parent": ["in", [row.name for row in recipes]], "parenttype": "BOM", "parentfield": "items"},
        fields=["parent", "item_code", "item_name"]) if recipes else []:
        ingredients[line.parent].update(str(value).strip().casefold() for value in (line.item_code, line.item_name) if value)
    return {row.name: _terms(row.get(ALLERGENS)) | ingredients[row.name] for row in recipes}


def conflicts(labels, restrictions):
    high = labels & restrictions.get("critical", set())
    cautions = {term for term in restrictions.get("caution", set()) if any(term in label for label in labels)}
    return sorted(high), sorted(cautions - high)


def _compliance(totals, standard, expected):
    by_scope = defaultdict(list)
    for row in standard["rows"]:
        by_scope[row["scope"]].append(row)
    daily = {entry["date"]: entry for entry in totals["days"]}
    meals = {(entry["date"], entry["meal"]): entry for entry in totals["meals"]}
    comparisons = []
    for day, slots in expected.items():
        for scope in (DAILY, *slots):
            metrics = {metric["key"]: metric for metric in
                       (daily.get(day, {}) if scope == DAILY else meals.get((day, scope), {})).get("metrics", [])}
            for target in by_scope[scope]:
                metric = metrics.get(target["key"], {})
                value = metric.get("value")
                incomplete = (scope == DAILY and any((day, slot) not in meals for slot in slots)) or not (
                    value is not None and metric["total"] and metric["covered"] == metric["total"])
                if incomplete:
                    status = "资料待补"
                elif "min" in target and value < target["min"]:
                    status = "低于下限"
                elif "max" in target and value > target["max"]:
                    status = "高于上限"
                else:
                    status = "达标"
                label, unit = NUTRIENTS[target["key"]]
                comparisons.append(dict(date=day, label=label, unit=unit, value=None if incomplete else value,
                                        status=status, estimated=bool(metric.get("estimated")), **target))

    def rates(rows):
        checked = [row for row in rows if row["status"] != "资料待补"]
        return dict(expected=len(rows), checked=len(checked),
                    rate=round(100 * sum(row["status"] == "达标" for row in checked) / len(rows))
                    if rows and len(rows) == len(checked) else None)

    return dict(week=rates(comparisons), days={day: rates([r for r in comparisons if r["date"] == day]) for day in expected},
                comparisons=comparisons)


def exclude_restricted(week, names, dates):
    restrictions = restriction_dates(week.company, _canteen(week), dates)
    labels = recipe_terms(names, week.company) if any(row["critical"] for row in restrictions.values()) else {}
    return {day: {bom for bom, tags in labels.items() if tags & row["critical"]}
            for day, row in restrictions.items()}


def _expected(week, rows):
    if week.docstatus == 1 and getattr(week, "_action", None) != "submit":
        active = {str(day) for day in planning._dates(week) if day >= planning.online_start(week)}
        return {day: [slot for slot in planning.SLOTS if (day, slot) in rows and not rows[day, slot].service_suspended]
                for day in sorted(active)}
    serving = scheduled_dates(week)
    start = planning.draft_start(week, serving)
    return {str(day): [slot for slot in planning.SLOTS
            if not ((row := rows.get((str(day), slot))) and row.service_suspended)]
            for day in sorted(serving) if day >= start}


@frappe.whitelist(methods=["GET"])
def template_setup(week_name: str):
    week = _visible("Meal Planning Week", week_name)
    canteen = _canteen(week)
    if not canteen:
        frappe.throw("请先选择本园食堂。")
    site = _visible(CANTEEN, canteen)
    site.check_permission("write")
    indexed = {(str(row.meal_date), row.meal_type): row for row in week.meals}
    dates = [day for day, slots in _expected(week, indexed).items() if slots]
    roster = preschool.roster_by_day(week.company, dates)
    return dict(canteen=site.canteen_name, service_mode=site.service_mode,
                modes=list(preschool.MODES), roster=roster, sources=preschool.SOURCES,
                standard=parse_standard(site.get(STANDARD)), version=preschool.VERSION)


def _report(week, *, for_submission=False):
    approved = week.docstatus == 1 and not for_submission
    rows = get_effective_meals(week) if approved else week.meals
    indexed = {(str(row.meal_date), row.meal_type): row for row in rows}
    expected = _expected(week, indexed)
    if not for_submission:
        for row in rows:
            if row.production_plan and row.menu and not row.service_suspended:
                planning._bound_plan(week, row).check_permission("read")
    included = [row for row in rows if row.meal_type in expected.get(str(row.meal_date), [])]
    details = planning._details(week, meals=included, check_frozen=approved)
    dates = sorted(expected)
    canteen = _canteen(week)
    frozen = (frappe.parse_json(week.population_snapshot) or {}).get(preschool.SNAPSHOT) if approved else None
    standard = frozen["standard"] if frozen else _standard(canteen)
    checked_keys = (*preschool.KEYS, "fat", "carbohydrate") if standard.get("template") else ()
    totals = recipe_nutrition.for_week({"details": details, "dates": dates, "source": {"week_name": week.name}},
                                       check_keys=checked_keys)
    if approved and not frozen and standard.get("template"):
        totals["historical_standard_missing"] = True
        standard = parse_standard(None)
    if standard.get("template"):
        roster = frozen["roster"] if frozen else preschool.roster_by_day(week.company, expected)
        totals["roster"] = {day: roster[day] if day in roster else preschool.summarize_roster(getdate(day), [])
                           for day in expected}
        totals["compliance"] = preschool.evaluate(totals, expected, totals["roster"], standard["mode"])
    else:
        totals["compliance"] = _compliance(totals, standard, expected)
    totals["standard"] = standard
    totals["has_canteen"] = bool(canteen)
    totals["can_configure"] = bool(not approved and canteen and frappe.has_permission(CANTEEN, "write", canteen))
    restrictions = restriction_dates(week.company, canteen, dates)
    labels = recipe_terms({row["bom_no"] for row in details}, week.company)
    dishes = {(row["meal_date"], row["meal_type"], row["bom_no"]): row["dish_name"] for row in details}
    totals["allergies"] = []
    for (day, slot, bom), dish in dishes.items():
        high, caution = conflicts(labels.get(bom, set()), restrictions.get(day, {}))
        if high or caution:
            totals["allergies"].append(dict(date=day, slot=slot, dish=dish, critical=high, caution=caution))
    ingredients = {}
    for row in details:
        key = (row["ingredient_code"], row["uom"])
        entry = ingredients.setdefault(key, dict(code=key[0], uom=key[1], name=row["ingredient_name"], qty=0))
        entry["qty"] += row["total_qty"]
    totals["ingredients"] = sorted(ingredients.values(), key=lambda entry: (entry["name"] or entry["code"], entry["uom"]))
    totals["ingredient_count"] = len({code for code, _ in ingredients})
    return totals


def _standard_notice(report):
    if report.get("historical_standard_missing"):
        return "本周审核时未留存营养标准，无法还原历史达标率。"
    if report["standard"].get("template"):
        for day in report["compliance"]["days"]:
            roster = report["roster"][day]
            if not roster["ready"]:
                if not roster["total"]:
                    return f"{day} 没有有效在册学生。请核对本园班级归属和学生入退园日期后重新校验。"
                return (f"{day} 在册 {roster['total']} 人，缺有效出生日期 {roster['missing_birth']} 人，"
                        f"缺可用于分龄计算的性别 {roster['missing_sex']} 人，超出 3–6 周岁 {roster['outside']} 人。"
                        "请核对学生档案及模板适用年龄，完成后点击「营养校验」。")
        return ""
    if not report["has_canteen"]:
        return "本周食谱尚未关联食堂。请先在编排记录中确认供餐食堂。"
    if not report["standard"]["rows"]:
        reason = "本食堂的供餐营养标准尚未配置。"
    elif report["meals"] and not report["compliance"]["week"]["expected"]:
        reason = "本食堂已配置营养标准，但没有适用于本周供餐餐次的指标。"
    else:
        return ""
    if report["can_configure"]:
        return reason + "请在「营养提醒」使用内置模板，也可在「供餐周历 → 营养提醒 → 配置营养标准」填写自定义指标。"
    return reason + "请将本周食谱链接发给有食堂维护权限的园务负责人或童健云管理员，由其在「营养提醒」中配置。"


@frappe.whitelist(methods=["GET"])
def diagnostics(week_name: str):
    week = _visible("Meal Planning Week", week_name)
    report = _report(week)
    report["standard_notice"] = _standard_notice(report)
    report["nutrients"] = NUTRIENTS
    return report


def check_required_meals(week):
    rows = {(str(row.meal_date), row.meal_type): row for row in week.meals}
    plans = []
    baseline = planning._json(week.population_snapshot).get("recipe_hashes", {})
    for day, slots in _expected(week, rows).items():
        for slot in slots:
            row = rows.get((day, slot))
            plan = planning._bound_plan(week, row) if row and row.production_plan else None
            if not plan or not plan.po_items:
                frappe.throw(f"{day} {slot}尚未编排，请选菜或确认整餐停供。")
            if any(not dish.bom_no for dish in plan.po_items):
                frappe.throw(f"{day} {slot}有菜品缺少配方，请重新选菜。")
            try:
                signature = planning._recipe_signature(plan)
            except (frappe.ValidationError, frappe.DoesNotExistError):
                frappe.clear_last_message()
                frappe.throw(f"{day} {slot}缺少有效的单人份配方，请核对菜品后重试。")
            if signature != baseline.get(plan.name):
                frappe.throw(f"{day} {slot}配方已变化，请重新核对该餐菜品。")
            plans.append(plan)
    return plans


def check_submission(week, *, for_review=False, report=None):
    if report is None:
        report = _report(week, for_submission=True)
    for conflict in report["allergies"]:
        if conflict["critical"]:
            frappe.throw(frappe.utils.escape_html(
                f'{conflict["date"]} {conflict["slot"]} · {conflict["dish"]}含本园标记为禁止共餐的过敏原：'
                + "、".join(conflict["critical"]) + "。请调整菜品，并核对特殊膳食安排。"))
    snapshot = {"standard": report["standard"], "roster": report.get("roster", {})}
    if not report["meals"]:
        return snapshot
    if notice := _standard_notice(report):
        frappe.throw(notice, title="请先核对学生档案" if report["standard"].get("template") else "请先确认供餐营养标准")
    for meal in report["meals"]:
        required = [metric for metric in meal["metrics"] if metric["key"] in {"energy", "protein", "fat", "carbohydrate"}]
        if missing := [metric["label"] for metric in required if not metric["total"] or metric["covered"] != metric["total"]]:
            frappe.throw(f'{meal["date"]} {meal["meal"]}缺少{"、".join(missing)}资料，请补齐食材营养或配方带量后重试。')
    if report["standard"].get("template"):
        for row in report["compliance"]["comparisons"]:
            if row["status"] == "资料待补":
                frappe.throw(f'{row["date"]} 缺少{row["label"]}资料，请在「营养提醒」核对食材。')
    else:
        for row in report["compliance"]["comparisons"]:
            if row["status"] != "达标" and (not for_review or row["status"] == "资料待补"):
                frappe.throw(f'{row["date"]} {row["scope"]} · {row["label"]}{row["status"]}，请在「营养提醒」查看并调整。')
    return snapshot


@frappe.whitelist(methods=["GET"])
def diet_flags(week_name: str, meal_date: str, recipes):
    from tongjianyun.weekly_menu_editor import _check_meal_slot

    week = _visible("Meal Planning Week", week_name)
    day = str(_check_meal_slot(week, meal_date, planning.SLOTS[0]))
    names = frappe.parse_json(recipes)
    if not isinstance(names, list) or len(names) > 50 or any(not isinstance(name, str) for name in names):
        frappe.throw("请选择有效的配方。")
    restrictions = restriction_dates(week.company, _canteen(week), [day]).get(day, {})
    for name in names:
        bom = _visible("BOM", name)
        if bom.company != week.company:
            frappe.throw("配方须属于本园。", frappe.PermissionError)
    return {name: dict(zip(("critical", "caution"), conflicts(labels, restrictions)))
            for name, labels in recipe_terms(set(names), week.company).items()}
