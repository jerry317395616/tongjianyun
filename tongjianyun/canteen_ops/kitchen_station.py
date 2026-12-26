"""Read-only projection for the kitchen station. Mutations stay on the native services."""
from collections import defaultdict
from decimal import Decimal, ROUND_HALF_UP

import frappe
from frappe.utils import getdate

from tongjianyun import business_roles as roles, meal_kitchen as kitchen
from tongjianyun.meal_adjustments import get_effective_meals
from tongjianyun.student_presence import kitchen_forecast
from tongjianyun.canteen_ops import common as c, home_tasks, meal_operations as ops, service_flow
from tongjianyun.canteen_ops.food_sample_board import recipe_cards
from tongjianyun.canteen_ops.safety import sample_scope_dishes
from tongjianyun.canteen_ops.task_menus import WeekMenus


def _specials(scope, selected, meals):
    """Only show class, alternative and handover state. Identification happens in the original form."""
    if not frappe.has_permission(ops.HANDOVER, "read"):
        return None
    create = frappe.has_permission(ops.HANDOVER, "create")
    records = home_tasks.visible(ops.HANDOVER, dict(scope, service_date=selected, docstatus=["<", 2]),
                                 ("name", "student_group", "arrangement", "meal_type", "docstatus"))
    by_slot = {(r.meal_type, r.arrangement): r for r in records}
    plans = {}
    if frappe.has_permission(ops.DIET, "read"):
        filters = dict(scope, from_date=["<=", selected], to_date=[">=", selected], docstatus=1)
        for plan in home_tasks.visible(ops.DIET, filters, ("name", "student_group", "alternative")):
            plans[plan.name] = (plan.student_group, plan.alternative)
    elif create and roles.KITCHEN in c.roles():
        # Kitchen clerks can look up approved substitutes through the scoped handover picker.
        # They do not have general access to health or diet records.
        start = 0
        while True:
            groups = ops.scope_links("Student Batch Name", "", "name", start, 50, {"company": scope["company"]})
            for group, in groups:
                for plan in ops.diet_list(**scope, student_group=group, service_date=selected):
                    plans[plan.name] = (group, plan.alternative)
            if len(groups) < 50:
                break
            start += len(groups)
    for meal in meals:
        items = []
        active = not meal["suspended"] and meal["actual"] != 0 and (meal["planned"] or meal["actual"])
        for name, (group, alternative) in (plans.items() if active else ()):
            record = by_slot.pop((meal["slot"], name), None)
            items.append(dict(group=group, alternative=alternative, name=record.name if record else None,
                              submitted=bool(record and record.docstatus == 1)))
        meal["specials"] = items
    # Keep existing handovers visible when the current user cannot look up the original arrangement.
    for (slot, _), record in by_slot.items():
        for meal in meals:
            if slot == meal["slot"]:
                meal["specials"].append(dict(group=record.student_group, alternative=None,
                                              name=record.name, submitted=record.docstatus == 1))
    return dict(create=create and selected <= getdate())


def _samples(scope, selected, day, week, meals):
    if not frappe.has_permission(c.SAMPLE, "read"):
        return None
    policy = c.active_policy(scope["canteen"], selected, required=False)
    filters = dict(scope, meal_day=day.name, meal_date=selected, docstatus=["<", 2])
    samples = defaultdict(dict)
    for row in home_tasks.visible(c.SAMPLE, filters, ("name", "meal_type", "dish", "docstatus", "disposed_at")):
        samples[row.meal_type][row.dish] = row
    printable = frappe.has_permission(c.SAMPLE, "print")
    dishes = set()
    for meal in meals:
        slot = meal["slot"]
        needed = sample_scope_dishes(day, week, slot) if meal["actual"] else set()
        dishes.update(needed)
        meal["samples"] = []
        for dish in sorted(needed | set(samples[slot])):
            row = samples[slot].get(dish)
            submitted = bool(row and row.docstatus == 1)
            meal["samples"].append(dict(dish=dish, name=row.name if row else None, submitted=submitted,
                                        disposed=bool(row and row.disposed_at),
                                        printable=bool(submitted and printable and frappe.has_permission(
                                            c.SAMPLE, "print", doc=row.name))))
    cards = recipe_cards(dishes)
    for meal in meals:
        for sample in meal["samples"]:
            card = cards.get(sample["dish"])
            sample["title"] = (card and card.item_name) or sample["dish"]
    return dict(create=selected <= getdate() and frappe.has_permission(c.SAMPLE, "create"),
                required=bool(policy.sample_required) if policy else None)


def suggest_issue(meals, ledger):
    """Suggest day totals only for uniform, full-school meals with completed roll call."""
    active = [m for m in meals if not m["suspended"]]
    if not active or not ledger or not ledger["can_draft"] or ledger["drafts"]:
        return
    counts = active[0].get("forecast")
    if not counts or not counts["leave"] or not 0 < counts["present"] == counts["expected"] < counts["enrolled"]:
        return
    if any(m.get("forecast") != counts or m["planned"] != counts["enrolled"]
           or m.get("actual") not in (None, counts["present"]) for m in active):
        return
    for row in ledger["rows"]:
        if not row["can_issue"] or row["stock_uom"] not in ("Kg", "kg", "千克", "公斤"):
            continue
        planned = Decimal(row["planned_qty"])
        adjusted = (planned * counts["present"] / counts["enrolled"]).quantize(Decimal("0.001"), rounding=ROUND_HALF_UP)
        residual = min(adjusted - Decimal(row["opening_qty"]) - Decimal(row["issued_qty"]),
                       Decimal(row["suggested_issue_qty"]))
        if residual > 0:
            row["attendance_qty"] = str(residual)


def _ledger(day, writable):
    if not frappe.has_permission("Stock Entry", "read"):
        return None
    ledger = kitchen.get_kitchen_ledger(day.name, include_gaps=True)
    entries = [row for row in ledger["stock_entries"]
               if frappe.has_permission("Stock Entry", "read", doc=row["name"])]
    return dict(rows=ledger["rows"], entries=entries, blockers=ledger["blockers"],
                drafts=ledger["has_drafts"], counted=ledger["carry_confirmation_current"],
                carry=ledger["carry_required"], ready=ledger["can_close"],
                stock_hold=ledger.get("stock_hold"),
                can_draft=writable and not ledger.get("stock_hold") and frappe.has_permission("Stock Entry", "create"))


@frappe.whitelist()
def board(canteen, date=None):
    c.permission(frappe.session.user != "Guest" and not c.restricted_supplier()
                 and bool(c.roles() & {*roles.ADMIN_ROLES, roles.KITCHEN, roles.HEALTH, roles.STOCK,
                                       "Stock User", "Stock Manager", "System Manager"})
                 and all(frappe.has_permission(dt, "read") for dt in (c.DAY, c.WEEK)))
    site = service_flow.site_for_user(canteen)
    c.require(site.service_mode != "园外供餐", "园外供餐请在工作台办理成品交接。")
    today = getdate()
    selected = getdate(date or today)
    c.require(selected and abs((selected - today).days) < 3660, "请选择有效的供餐日期。")
    scope = dict(company=site.company, canteen=site.name)
    result = dict(**scope, site=site.canteen_name or site.name, date=str(selected), today=str(today),
                  meals=[], day=None, week=None, writable=False, can_start=False, closed=False, notice="")
    monday = service_flow.monday_of(selected)
    match, _ = WeekMenus(site.company, [monday]).match(site.name, monday)
    if not match or not frappe.has_permission(c.WEEK, "read", doc=match.name):
        return dict(result, notice="本周没有可确定归属且可查看的食谱，请核对食堂与周食谱。")
    week = c.linked(c.WEEK, match.name)
    c.permission(week.company == site.company and getdate(week.week_start) == monday)
    result["week"] = week.name
    if week.docstatus != 1:
        return dict(result, notice="周食谱尚未审核，暂不能办理厨房供餐。")
    planned = [p for p in get_effective_meals(week) if getdate(p.meal_date) == selected]
    plans = {p.meal_type: p for p in planned}
    if not plans:
        return dict(result, notice="所选日期没有安排供餐，可切换日期或查看周食谱。")
    if len(plans) != len(planned) or set(plans) != set(kitchen.SLOTS):
        return dict(result, notice="当日餐次重复或不完整，请先核对周食谱。")
    tokens = home_tasks.visible(c.DAY, dict(company=site.company, meal_date=selected, meal_week=week.name,
                                            docstatus=["<", 2]))
    c.require(len(tokens) <= 1, "当天有多份执行单，请先核对原单。")
    day = c.linked(c.DAY, tokens[0].name) if tokens else None
    actuals = {}
    if day:
        c.permission(day.company == site.company and day.meal_week == week.name
                     and getdate(day.meal_date) == selected and day.docstatus < 2)
        actuals = {m.meal_type: m for m in day.meals}
        result.update(day=day.name, modified=str(day.modified), closed=day.docstatus == 1)
    for slot in kitchen.SLOTS:
        plan, row = plans[slot], actuals.get(slot)
        result["meals"].append(dict(slot=slot, planned=plan.planned_headcount, menu=plan.menu,
                                    suspended=bool(plan.service_suspended), stop_reason=plan.suspension_reason,
                                    actual=row.actual_headcount if row and row.actual_confirmed else None,
                                    reason=row.reason if row and row.actual_confirmed else ""))
    if selected >= today and not result["closed"]:
        kitchen_forecast(site.company, selected, result["meals"])
    result["diet"] = _specials(scope, selected, result["meals"])
    operator = kitchen._has_stock_role(site.company)
    if not day:
        if all(p.service_suspended for p in plans.values()):
            result["notice"] = "当日已全部停供，无需新建执行单。"
        elif selected > today:
            result["notice"] = "预览供餐计划，供餐当日再登记实际人数。"
        elif not week.kitchen_warehouse:
            result["notice"] = "请先在周食谱中核对厨房仓库。"
        elif operator and not week.kitchen_reconciled and frappe.has_permission(c.DAY, "create"):
            result["can_start"] = True
            result["stock_hold"] = kitchen.planned_stock_hold(site.company, week.kitchen_warehouse, selected)
        else:
            result["notice"] = "未见可操作的厨房执行单，请联系厨房经办员核对。"
        return result

    result["writable"] = bool(operator and selected <= today and not day.docstatus
                              and not week.kitchen_reconciled and day.has_permission("write"))
    if (len(day.meals) != len(plans) or set(actuals) != set(plans)
            or any(actuals[k].planned_headcount != plans[k].planned_headcount for k in plans)):
        result.update(writable=False, notice="餐次计划与执行单不一致，请从原单核对食谱变更。")
    result["samples"] = _samples(scope, selected, day, week, result["meals"])
    try:
        result["ledger"] = _ledger(day, result["writable"])
        suggest_issue(result["meals"], result["ledger"])
    except (frappe.PermissionError, frappe.ValidationError):
        result.update(ledger=None, notice=result["notice"] + "暂不能核实库存流水，请从执行单核对权限与库存依据。")
    hold = result["ledger"].get("stock_hold") if result["ledger"] else (
        kitchen.execution_hold(day) if result["writable"] and day.get("kitchen_warehouse") else None
    )
    if hold:
        result.update(writable=False, stock_hold=hold)
    return result
