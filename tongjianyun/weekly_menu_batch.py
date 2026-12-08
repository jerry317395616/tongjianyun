"""Preview and apply calendar changes through the existing weekly plan."""

from datetime import timedelta

import frappe
from frappe.utils import cint, getdate

from tongjianyun import meal_planning as planning
from tongjianyun import weekly_menu_editor as editor
from tongjianyun.canteen_ops.service_calendar import scheduled_dates
from tongjianyun.meal_adjustments import get_effective_meals
from tongjianyun.standard_recipes import MARKER, PUBLISHED, STATE

OPERATIONS = {"previous", "copy_meal", "copy_day", "clear_meal", "clear_day", "clear_week", "recommend"}


def _previous(week):
    filters = {"company": week.company, "week_start": getdate(week.week_start) - timedelta(days=7),
               "docstatus": ["<", 2], "custom_tjy_canteen": week.get("custom_tjy_canteen") or ["is", "not set"]}
    matches = frappe.get_list("Meal Planning Week", filters=filters, fields=["name", "docstatus"], page_length=0)
    approved = [row for row in matches if row.docstatus == 1]
    candidates = approved or matches
    if len(candidates) > 1:
        frappe.throw("上周有多份食谱，请先确认需要保留的上周食谱。")
    if candidates:
        return editor._visible("Meal Planning Week", candidates[0].name)


def _meal_rows(week):
    if not week:
        return {}
    rows = get_effective_meals(week) if week.docstatus == 1 else week.meals
    return {(str(row.meal_date), row.meal_type): row for row in rows}


def _options(week, operation, day=None, slot=None, dates=None, overwrite=0, age="3～6岁", target_slot=None):
    if operation not in OPERATIONS:
        frappe.throw("请选择有效的批量操作。")
    days = list(map(str, planning._dates(week)))
    rows = _meal_rows(week)
    requested = frappe.parse_json(dates) if dates else []
    if not isinstance(requested, list) or any(not isinstance(d, str) or d not in days for d in requested):
        frappe.throw("目标日期必须在本周内。")
    if operation in {"copy_meal", "copy_day", "clear_meal", "clear_day"}:
        editor._check_meal_slot(week, day, slot)
    if operation == "copy_meal":
        target_slot = target_slot or slot
        editor._check_meal_slot(week, day, target_slot)
    if operation.startswith("copy") and not requested:
        frappe.throw("请至少选择一个目标日期。")
    source = _previous(week) if operation == "previous" else week
    source_rows = _meal_rows(source)
    recommended, recommendation_version = {}, None
    if operation == "recommend":
        from tongjianyun import menu_recommendations as rules

        rules._access(week.company, age)
        rule = rules._document(week.company, age)
        config = rules._chosen_config(rule, None)
        trial = rules._trial(week.company, age, config, week, None)
        recommended = {(cell["day"], cell["slot"]): cell for cell in trial["cells"]}
        recommendation_version = f"{age} · V{rule.version_no}"

    serving = scheduled_dates(week)
    start = planning.draft_start(week, serving)
    clearing = operation.startswith("clear")
    plan_cache = {}
    for row in rows.values():
        if row.production_plan:
            target = planning._bound_plan(week, row)
            target.check_permission("read")
            plan_cache[row.production_plan] = target
    changes = []
    for date in days:
        if operation.startswith("copy") and (date not in requested or (operation == "copy_day" and date == day)):
            continue
        if operation in {"clear_meal", "clear_day"} and date != day:
            continue
        for meal in planning.SLOTS:
            if (operation == "clear_meal" and meal != slot) or (operation == "copy_meal" and meal != target_slot):
                continue
            row = rows.get((date, meal))
            target = plan_cache.get(row.production_plan) if row else None
            previous = list(target.po_items) if target else []
            record = dict(date=date, slot=meal, before=[dish.custom_dish_name or dish.item_code for dish in previous],
                          after=[], boms=[], reason=None)
            changes.append(record)
            if getdate(date) < start or getdate(date) not in serving or (row and row.service_suspended):
                record["reason"] = "历史餐次或停供"
            elif target and target.docstatus:
                record["reason"] = "餐次已提交"
            elif clearing:
                if not previous:
                    record["reason"] = "空餐"
            elif previous and (operation == "recommend" or not cint(overwrite)):
                record["reason"] = "已有菜品，保留原编排"
            elif row and cint(row.base_student_count) <= cint(row.excluded_count):
                record["reason"] = "待核对本餐供餐人数"
            elif operation == "recommend":
                cell = recommended.get((date, meal), {})
                if cell.get("status") != "可填入" or not cell.get("dishes"):
                    record["reason"] = "规则未选用或缺少候选菜品"
                else:
                    record["boms"] = [part["selected"]["bom"] for part in cell["dishes"]]
                    record["after"] = [part["selected"]["label"] for part in cell["dishes"]]
            else:
                source_day = str(getdate(date) - timedelta(days=7)) if operation == "previous" else day
                source_slot = slot if operation == "copy_meal" else meal
                original = source_rows.get((source_day, source_slot))
                if source == week and (source_day, source_slot) == (date, meal):
                    record["reason"] = "来源餐次"
                elif not original or original.service_suspended or not original.production_plan or not original.menu:
                    record["reason"] = "来源无已编排菜品"
                else:
                    origin = planning._bound_plan(source, original)
                    origin.check_permission("read")
                    menu, skipped = editor._copy_menu(origin.name, week.company)
                    standard = {line.bom_no for line in menu.po_items}
                    published = set(frappe.get_all("BOM", filters={"name": ["in", sorted(standard)], MARKER: 1,
                        STATE: PUBLISHED}, pluck="name")) if standard else set()
                    if skipped or published != standard or not 1 <= len(menu.po_items) <= 20:
                        record["reason"] = "来源包含未发布、停用或不适用的配方"
                    elif len({line.item_code for line in menu.po_items}) != len(menu.po_items):
                        record["reason"] = "来源有重复菜品"
                    else:
                        record["boms"] = [line.bom_no for line in menu.po_items]
                        record["after"] = [line.custom_dish_name or line.item_code for line in menu.po_items]
    from tongjianyun.weekly_menu_checks import exclude_restricted

    recipes = {bom for change in changes for bom in change["boms"]}
    if recipes:
        excluded = exclude_restricted(week, recipes, days)
        for change in changes:
            if excluded.get(change["date"], set()).intersection(change["boms"]):
                change["reason"] = "配方命中目标日期禁止共餐的过敏原"
    applicable = [change for change in changes if not change["reason"]]
    stamp = planning._digest([week.name, str(week.modified), operation, recommendation_version, changes])
    return dict(changes=changes, count=len(applicable), stamp=stamp,
                source=source.name if source and source != week else None, recommendation=recommendation_version)


@frappe.whitelist(methods=["GET"])
def preview(week_name: str, operation: str, day=None, slot=None, dates=None, overwrite=0, age="3～6岁", target_slot=None):
    return _options(editor._editable_week(week_name), operation, day, slot, dates, overwrite, age, target_slot)


@frappe.whitelist(methods=["POST"])
def apply(week_name: str, operation: str, stamp: str, day=None, slot=None, dates=None, overwrite=0, age="3～6岁", target_slot=None):
    with editor._meal_lock(week_name):
        week = editor._editable_week(week_name, lock=True)
        batch = _options(week, operation, day, slot, dates, overwrite, age, target_slot)
        if batch["stamp"] != stamp or not batch["count"]:
            frappe.throw("餐次、配方或规则已更新，请重新预览。")
        if not week.meals:
            editor._initialize_week(week, scheduled_dates(week))
        with planning._managed():
            for change in batch["changes"]:
                if change["reason"]:
                    continue
                date, slot = change["date"], change["slot"]
                row = editor._meal(week, date, slot)
                plan = planning._bound_plan(week, row)
                plan.check_permission("read")
                count = cint(row.base_student_count) - cint(row.excluded_count)
                if row.service_suspended or plan.docstatus or count <= 0:
                    frappe.throw(f"{date} {slot}的供餐状态已更新，请重新预览。")
                rows = editor._dish_rows(week, plan, change["boms"])
                editor._write_menu(week, row, plan, rows, getdate(date), slot, count)
                row.custom_tjy_recommendation = batch["recommendation"]
            editor._invalidate_procurement(week)
            week.save()
        return {"count": batch["count"]}
