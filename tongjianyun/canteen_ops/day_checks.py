"""Evidence shared by the kitchen ledger, daily review and final submission."""

import frappe
from tongjianyun.canteen_ops import common as c


def summarize(meals, menus, samples, unresolved, required):
    submitted = {(s.meal_type, s.dish) for s in samples if s.docstatus == 1 and s.dish}
    missing, pending, expected, covered = [], [], 0, 0
    for meal in meals:
        slot = meal.meal_type
        menu = menus.get(slot) or {}
        if not meal.actual_confirmed:
            if not menu.get("suspended"):
                pending.append(slot)
            continue
        if not meal.actual_headcount:
            continue
        dishes = {item["recipe"] for item in menu.get("dishes", []) if item.get("recipe")}
        done = sum((slot, dish) in submitted for dish in dishes)
        expected += len(dishes)
        covered += done
        if not dishes or done < len(dishes):
            missing.append(dict(slot=slot, count=len(dishes) - done, unknown=not dishes))
    blockers = []
    if missing and required:
        detail = "、".join(m["slot"] + ("缺成品清单" if m["unknown"] else f'缺 {m["count"]} 道') for m in missing)
        blockers.append("按本食堂规则核对已供餐次留样，" + detail + "。请核对已提交的留样记录。")
    if unresolved:
        blockers.append(f"本单有 {len(unresolved)} 项整改未销项，请联系食安员处理并提交复核。")
    return dict(required=required, missing=missing, pending=pending, expected=expected,
                covered=covered, open_count=len(unresolved), blockers=blockers)


def inspect_day(day, *, lock=False):
    from tongjianyun.canteen_ops.kitchen_day_board import canteen_for

    week = frappe.get_doc(c.WEEK, day.meal_week)
    site = canteen_for(week)
    policy = c.active_policy(site, day.meal_date, required=False) if site else None
    scope = {"company": day.company}
    if site:
        scope["canteen"] = site
    from tongjianyun.canteen_ops.safety import _sample_plan_dishes
    from tongjianyun.meal_adjustments import get_effective_meals
    from frappe.utils import getdate

    served = {m.meal_type for m in day.meals if m.actual_confirmed and m.actual_headcount}
    menus = {}
    for plan in get_effective_meals(week):
        if getdate(plan.meal_date) != getdate(day.meal_date):
            continue
        slot = plan.meal_type
        recipes = _sample_plan_dishes(day, week, slot, plan.production_plan) if slot in served else ()
        menus[slot] = dict(suspended=plan.service_suspended, dishes=[{"recipe": d} for d in recipes])
    # Eligibility must not vary with the reviewer's visibility of individual evidence.
    samples = frappe.qb.get_query(c.SAMPLE, filters={**scope, "meal_day": day.name,
        "meal_date": day.meal_date, "docstatus": 1}, fields=["meal_type", "dish", "docstatus"],
        for_update=lock).run(as_dict=True)
    findings = frappe.qb.get_query(c.FINDING, filters={**scope, "source_type": c.DAY,
        "source": day.name, "docstatus": ("<", 2), "progress": ("!=", "已销项")},
        fields=["name"], order_by="due_date asc, name asc", for_update=lock).run(as_dict=True)
    result = summarize(day.meals, menus, samples, findings, bool(policy and policy.sample_required))
    if not lock:
        result["can_sample"] = frappe.has_permission(c.SAMPLE, "read")
        result["can_find"] = frappe.has_permission(c.FINDING, "read")
        result["finding"] = next((r.name for r in findings if result["can_find"] and
                                  frappe.has_permission(c.FINDING, "read", doc=r.name)), None)
    return result
