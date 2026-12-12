"""Local menu evidence. Only fixed labels and aggregate numbers enter board.facts."""
from collections import defaultdict
from datetime import timedelta


def _read(board, period, prior=False):
    import frappe
    from tongjianyun import meal_planning, weekly_menu_checks
    from tongjianyun.canteen_ops import common as c
    from tongjianyun.meal_adjustments import get_effective_meals

    matches = period.weeks()
    label = "前一周" if prior else "所选周"
    board.facts["前一周可见周食谱" if prior else "可见周食谱"] = len(matches)
    if len(matches) != 1:
        board.lines.append(f"{label}（{period.start}）未找到唯一可读食谱，无法比较两周重菜。")
        return None
    week = c.linked(c.WEEK, matches[0].name)
    status = "已审核" if week.docstatus else "草稿"
    board.link(c.WEEK, week, f"{label}食谱 · {period.start} · {status}")
    meals = get_effective_meals(week) if week.docstatus else week.meals
    indexed = {(str(row.meal_date), row.meal_type): row for row in meals}
    expected = weekly_menu_checks._expected(week, indexed)
    planned = [(day, slot, indexed.get((day, slot))) for day, slots in expected.items() for slot in slots]
    dishes, names = defaultdict(list), {}
    count = 0
    for day, slot, meal in planned:
        if not meal or not meal.menu:
            continue
        if not meal.production_plan or not frappe.has_permission("Production Plan", "read", doc=meal.production_plan):
            board.lines.append(f"{label}有餐次计划不可读，未统计该周菜品。")
            return None
        plan = meal_planning._bound_plan(week, meal)
        if plan.docstatus == 2 or not plan.po_items:
            board.lines.append(f"{label}有餐次计划失效或缺菜品明细，请先核对。")
            return None
        count += 1
        # A changed recipe or portion can still refer to the same dish.
        for item in plan.po_items:
            key = item.item_code
            names[key] = item.custom_dish_name or "未命名菜品"
            when = f"{day} {slot}"
            if when not in dishes[key]:
                dishes[key].append(when)
    if prior:
        board.facts["前一周已编排餐次"] = count
    else:
        board.facts.update({"已编排餐次": count, "待编排餐次": len(planned) - count,
                            "停供餐次": sum(bool(r.service_suspended) for (day, _), r in indexed.items() if day in expected)})
    return week, dishes, names


def _compare(board, current, prior):
    dishes = current[1] if current else {}
    past = prior[1] if prior else {}
    if dishes:
        board.facts["周内重复菜品种数"] = sum(len(slots) > 1 for slots in dishes.values())
    if past and dishes:
        board.facts["与前一周重复菜品种数"] = len(dishes.keys() & past.keys())
    if not past and prior:
        board.lines.append("前一周没有适用的已编排餐次，无法判断跨周重复。")
    if not dishes and past:
        names = prior[2]
        for key in sorted(past, key=lambda k: -len(past[k]))[:8]:
            board.lines.append(f"试排时优先轮换 · {names[key]} · 前一周 {len(past[key])} 餐，最近 {max(past[key])}")
        return
    repeats = [k for k in dishes if k in past or len(dishes[k]) > 1]
    repeats.sort(key=lambda k: (k not in past, -len(dishes[k]), -len(past.get(k, ()))))
    for key in repeats[:8]:
        reason = f"前一周 {len(past[key])} 餐，最近 {max(past[key])}" if key in past else "周内重复"
        board.lines.append(f"{current[2][key]} · {reason} · 所选周 {len(dishes[key])} 餐，"
                           f"建议复核 {dishes[key][-1]} 的同类替换选项")
    if len(repeats) > 8:
        board.lines.append(f"另有 {len(repeats) - 8} 种重复菜品，请打开周食谱核对。")


def _nutrition(board, report):
    compliance = report["compliance"]
    totals = compliance["week"]
    board.facts.update({"预计食材品种": report["ingredient_count"], "周营养指标": totals["expected"],
                        "已核对指标": totals["checked"]})
    if report.get("historical_standard_missing"):
        board.lines.append("原审核记录缺少营养标准快照，无法还原达标情况。")
        return
    if totals["rate"] is not None:
        board.facts["周营养达标率（%）"] = round(totals["rate"], 1)
    # Preschool checks use weighted weekly averages. Custom rules compare days or meals.
    averages = compliance.get("averages")
    rows = averages if averages is not None else compliance["comparisons"]
    if not rows:
        board.lines.append("没有适用的营养指标，请核对供餐日和食堂营养标准。")
        return
    estimated = {(entry["date"], entry.get("meal", "每日"), metric["key"])
                 for entry in (*report["days"], *report["meals"])
                 for metric in entry["metrics"] if metric.get("estimated")}
    flagged, estimates = [], []
    for row in rows:
        status = row["status"]
        scope = "周日均" if averages is not None else f'{row["date"]} {row["scope"]}'
        text = f'{scope} · {row["label"]} · {status}'
        bound = "max" if status == "高于上限" else "min"
        if status != "达标" and row.get(bound) is not None and row.get("value") is not None:
            text += f'（{row["value"]:.4g} / 参考 {row[bound]:.4g} {row["unit"]}）'
        if row.get("estimated") or (row.get("date"), row.get("scope"), row["key"]) in estimated:
            text += " · 含估算"
            estimates.append(text)
        if status != "达标":
            flagged.append(text)
    board.facts.update({"偏离参考指标": len(flagged) - (totals["expected"] - totals["checked"]),
                        "待补或待编排指标": totals["expected"] - totals["checked"], "含估算指标": len(estimates)})
    board.lines.extend(flagged[:6])
    board.lines.extend([text for text in estimates if text not in flagged][:2])
    if len(flagged) > 6:
        board.lines.append(f"另有 {len(flagged) - 6} 项待关注，请在「营养提醒」逐项查看。")
    if totals["checked"] < totals["expected"]:
        board.lines.append("先补齐缺餐，再核对适用名册、食材营养档案和配方带量。资料不全的指标不判达标。")
    if estimates:
        board.lines.append("请保健员核实估算项的食材来源与带量，再确认营养结果。")
    if board.facts["偏离参考指标"]:
        board.lines.append("对照上下限复核相关餐次的配方带量，换菜后重新做营养校验。")


def populate(board, previous):
    import frappe
    from tongjianyun import meal_planning, preschool_nutrition, weekly_menu_checks
    from tongjianyun.canteen_ops import common as c

    board.period = f"{board.start} 至 {board.start + timedelta(days=6)}"
    if board.site.service_mode == "园外供餐":
        board.note = "园外供餐请核对供餐方提供的食谱和营养资料。"
        return
    current = _read(board, board)
    prior = _read(board, previous, prior=True)
    _compare(board, current, prior)
    if not current:
        board.listing(c.WEEK, "打开周食谱编排", {"company": board.site.company, "custom_tjy_canteen": board.site.name})
        board.note = "请先核对所选周的食谱及查看权限。新建草稿后可用「智能试排」预览整周，或逐餐「按规则推荐」，逐餐核对重菜和过敏原。"
        return
    week, dishes, _ = current
    if week.docstatus or week.get("review_pending"):
        board.note = "仅核对已送审或已审核的食谱。需要调整时请按原流程办理，复核过敏原和特殊膳食。"
    else:
        if frappe.has_permission(c.WEEK, "write", doc=week.name):
            board.sources.insert(0, dict(kind="form", doctype=c.WEEK, name=week.name,
                                         view="optimize", label="预览智能试排方案"))
        board.note = "草稿可用「智能试排」补齐空餐，已有餐次请逐餐换菜。由保健员复核营养和过敏原后再送审。"
    if not dishes:
        board.lines.append("所选周暂无适用的已编排菜品，请核对供餐日，编排后再做营养校验。")
        return
    if week.docstatus and not meal_planning._json(week.population_snapshot).get(preschool_nutrition.SNAPSHOT):
        board.lines.append("原审核记录缺少营养标准快照，无法还原达标情况。")
        return
    report = weekly_menu_checks.diagnostics(week.name)
    if week.docstatus and not report.get("frozen"):
        board.lines.append("原审核记录缺少配方营养快照，暂不展示历史营养结论。")
        return
    _nutrition(board, report)
