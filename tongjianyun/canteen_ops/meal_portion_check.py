"""Compare published portions and accepted deliveries by service date and meal."""
from collections import defaultdict
from datetime import date


def meal_key(row):
    return date.fromisoformat(str(row.get("service_date"))[:10]), row.get("meal_type")


def planned_counts(lines):
    plans = defaultdict(set)
    for row in lines:
        values = plans[meal_key(row)]
        if row.get("planned_portions"):
            values.add(int(row.get("planned_portions")))
    return {key: next(iter(values)) if len(values) == 1 else 0 for key, values in plans.items()}


def portion_totals(lines, handovers):
    plans = planned_counts(lines)
    reductions = defaultdict(set)
    received = defaultdict(int)
    for row in lines:
        if row.get("reduced_portions"):
            reductions[meal_key(row)].add(int(row.get("reduced_portions")))
    for row in handovers:
        received[meal_key(row)] += int(row.get("portions") or 0)
    result = {}
    for key, planned in plans.items():
        changes = reductions[key]
        reduced = next(iter(changes), 0)
        accepted = received[key]
        if planned <= 0:
            result[key] = "请核定该餐的原计划份数"
        elif len(changes) > 1 or not 0 <= reduced <= planned:
            result[key] = "请核对该餐各菜品行的减餐份数"
        elif accepted != planned - reduced:
            result[key] = f"计划 {planned} 份，核准减餐 {reduced} 份，实收 {accepted} 份"
        else:
            result[key] = ""
    return result
