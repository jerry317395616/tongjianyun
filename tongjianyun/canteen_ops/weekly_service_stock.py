"""Read the usable stock for a weekly workflow; this check never posts an entry."""
from collections import defaultdict

import frappe
from frappe.utils import getdate

from tongjianyun import meal_kitchen
from tongjianyun.canteen_ops import common as c, inventory
from tongjianyun.meal_stock_claims import build_claim_context, physical_pools


def readiness(week, site, dates, days, *, shortages=None, lock=True):
    """Use the same date-ordered allocation for workflow validation and the on-demand detail."""
    def rows(doctype, filters, fields):
        if lock:
            return c.locked_rows(doctype, filters, fields)
        return frappe.get_all(doctype, filters=filters, fields=fields)

    closed = {getdate(row.meal_date) for row in days if row.docstatus == 1}
    pending = sorted(dates - closed)
    if not pending:
        return ("全周已备齐", "应供日均已日结。") if dates else ("", "本周没有有效供餐日，请核对食谱。")

    warehouse = week.raw_material_warehouse
    needs = {day: meal_kitchen._effective_day(week, day, lock=lock, check_plan_read=False)[1] for day in pending}
    codes = sorted({item["item_code"] for items in needs.values() for item in items})
    if not codes:
        return "全周已备齐", "本周剩余供餐日无需领用库存食材。"
    claims = build_claim_context(week, codes, [warehouse], for_update=lock)
    bins = rows("Bin", {"warehouse": warehouse, "item_code": ("in", codes)}, ["*"])
    own, free, _ = physical_pools(claims, {(row.item_code, warehouse): row for row in bins})
    available = {code: own.get((code, warehouse), c.ZERO) + free.get((code, warehouse), c.ZERO) for code in codes}

    moves = inventory.live_movements(site.company, canteen=site.name, item_codes=codes, until=getdate(), lock=lock)
    balances, lots = inventory.lot_balances(moves)
    arrivals = {(row.lot_key, row.receiving): getdate(row.posting_date) for row in moves
                if row.source_type == "Purchase Receipt" and row.to_warehouse == warehouse}
    day_dates = {row.name: getdate(row.meal_date) for row in days if row.docstatus == 0}
    entries = rows("Stock Entry", {"company": site.company, "custom_meal_week": week.name,
        "custom_meal_kitchen_day": ("in", list(day_dates)), "docstatus": 1},
        ["name", "custom_meal_action", "custom_meal_kitchen_day"]) if day_dates else []
    entries = {row.name: row for row in entries}
    prepared = defaultdict(lambda: c.ZERO)
    for row in moves:
        entry = entries.get(row.source) if row.source_type == "Stock Entry" else None
        if not entry:
            continue
        day = day_dates[entry.custom_meal_kitchen_day]
        if getdate(row.expires_on) < day or getdate(row.manufactured_on) > day:
            continue
        if entry.custom_meal_action == "领用" and row.to_warehouse == site.kitchen_warehouse:
            prepared[day, row.item_code] += c.decimal(row.quantity)
        elif entry.custom_meal_action in ("损耗", "退料") and row.from_warehouse == site.kitchen_warehouse:
            prepared[day, row.item_code] -= c.decimal(row.quantity)

    first_shortage = None
    for day, items in needs.items():
        eligible = {key for key, arrival in arrivals.items() if arrival <= day}
        for row in items:
            code = row["item_code"]
            needed = max(c.ZERO, c.decimal(row["planned_qty"]) - max(c.ZERO, prepared[day, code]))
            budget = min(needed, available[code])
            _, unallocated = inventory.allocate(balances, lots, warehouse, code, budget, day, allowed=eligible)
            used = budget - unallocated
            available[code] -= used
            if needed - used > inventory.EPSILON:
                missing = float(needed - used)
                if first_shortage is None:
                    label = frappe.db.get_value("Item", code, "item_name") or code
                    status = "待补料" if day == min(dates) else "首日已备齐"
                    first_shortage = (status, f"{day} 的{label}仍缺合格库存 {missing:g} {frappe._(row['stock_uom'])}。")
                    if shortages is None:
                        return first_shortage
                shortages.append(dict(date=day, item_code=code, shortage=missing, uom=row["stock_uom"],
                                      planned=row["planned_qty"], issued=float(max(c.ZERO, prepared[day, code])),
                                      allocated=float(used)))
    if first_shortage:
        return first_shortage
    return "全周已备齐", "本周剩余需求已由合格库存或当日已领备料覆盖。"
