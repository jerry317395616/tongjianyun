"""Reports only project school-scoped orders and approved meal evidence."""

from collections import defaultdict
from datetime import timedelta
from decimal import Decimal

import frappe
from frappe.utils import cint, getdate

from tongjianyun import meal_adjustments, preschool_nutrition as preschool, weekly_menu_checks
from tongjianyun.canteen_ops.common import allowed_values, require
from tongjianyun.nutrition_math import positive
from tongjianyun.tongjianyun_supervision import (
    diet_scope as access,
    meal_prices as prices,
    regional_board as board,
)


def _price(row, unit, day, currency, thresholds, pool):
    valid = prices.preferred(
        [
            g
            for g in pool
            if g.stock_uom == unit
            and g.currency == currency
            and positive(g.unit_rate)
            and getdate(g.valid_from) <= day <= getdate(g.valid_to)
        ]
    )
    rates = {positive(r.unit_rate) for r in valid}
    guide = next(iter(rates)) if len(rates) == 1 else None
    factor = positive(row.conversion_factor)
    value = positive(row.base_net_rate)
    actual = value / factor if value and factor and not row.is_free_item and not row.returned_qty else None
    deviation = 100 * (actual - guide) / guide if guide and actual else None
    status = "正常"
    if not actual:
        status = "价格待核对"
    elif not guide:
        status = (
            "指导价冲突"
            if rates
            else (
                "单位或币种待核对"
                if any(getdate(g.valid_from) <= day <= getdate(g.valid_to) for g in pool)
                else "暂无指导价"
            )
        )
    elif deviation >= Decimal(str(thresholds[1])):
        status = "预警"
    elif deviation >= Decimal(str(thresholds[0])):
        status = "关注"
    return dict(
        actual=actual,
        guide=guide,
        delta=deviation,
        status=status,
        reference="、".join(sorted({g.authority for g in valid})),
        thresholds=thresholds,
    )


@frappe.whitelist(methods=["GET"])
def monitor(start=None, end=None):
    schools, admin = access.view("monitor", False)
    first, last = board._period(start, end, getdate())
    config = access.policies(schools)
    editors = (
        {co for a in access.jurisdictions(schools, admin).values() for co in a["schools"]}
        if not admin
        else set(schools)
    )
    for co, s in schools.items():
        settings = config.get(co)
        s.update(
            limits=access.limits(settings),
            editable=co in editors,
            version=str(settings.modified) if settings else "",
        )
        if admin:
            s.update(
                buyer=bool(settings and settings.buyer_view), health=bool(settings and settings.health_view)
            )
    documents = (
        board._rows(
            "Purchase Order",
            dict(
                company=board._inside(schools),
                transaction_date=("between", [first, last]),
                custom_meal_week=("is", "set"),
                docstatus=1,
            ),
            "name company transaction_date custom_meal_week supplier supplier_name",
        )
        if schools
        else []
    )
    weeks = prices._indexed(
        board.c.WEEK,
        {d.custom_meal_week for d in documents if d.custom_meal_week},
        "company",
        company=board._inside(schools),
        docstatus=1,
    )
    orders = {
        d.name: d
        for d in documents
        if d.company in schools
        and d.custom_meal_week in weeks
        and weeks[d.custom_meal_week].company == d.company
    }
    from tongjianyun.tongjianyun_supervision import directory, supply_pricing
    if admin:
        accessible = set(schools)
    else:
        role, allowed = board._scope()
        records, _ = directory._records(role, allowed)
        accessible = {r["company"] for r in records if r["company"] in schools and "rates" in r["rights"]}
    offers = defaultdict(list)
    for rate in supply_pricing.approved(accessible, first, last):
        offers[rate.company, rate.item_code].append(rate)
    guides = defaultdict(list)
    for r in prices.guides(schools, first, last):
        guides[r.company, r.item_code].append(r)
    rows = []
    if orders:
        lines = board._rows(
            "Purchase Order Item",
            dict(parenttype="Purchase Order", parentfield="items", parent=board._inside(orders)),
            "parent idx item_code item_name stock_uom stock_qty base_net_rate conversion_factor is_free_item returned_qty",
        )
        for line in lines:
            doc = orders.get(line.parent)
            if not doc:
                continue
            day = getdate(doc.transaction_date)
            s = schools[doc.company]
            result = _price(
                line, line.stock_uom, day, s["currency"], s["limits"], guides[doc.company, line.item_code]
            )
            if doc.company in accessible:
                result.update(supply_pricing.comparison(
                    offers[doc.company, line.item_code], doc.supplier, line.stock_uom,
                    s["currency"], day, result["actual"], s["limits"]
                ))
                result["guide_status"] = result["status"]
                if result["supply_status"] == "预警" or (
                    result["supply_status"] == "关注" and result["status"] != "预警"
                ):
                    result["status"] = result["supply_status"]
            rows.append(
                dict(
                    company=doc.company,
                    day=str(day),
                    order=doc.name,
                    idx=line.idx,
                    supplier=doc.supplier_name or doc.supplier,
                    week=doc.custom_meal_week,
                    title=line.item_name or line.item_code,
                    code=line.item_code,
                    unit=line.stock_uom,
                    qty=line.stock_qty,
                    currency=s["currency"],
                    **result,
                )
            )
    return dict(
        admin=admin,
        schools=list(schools.values()),
        rows=rows,
        start=str(first),
        end=str(last),
        today=str(getdate()),
    )


def _for_age(roster, age):
    if not age or not roster.get("ready"):
        return roster
    groups = [r for r in roster["groups"] if r["age"] == age]
    total = sum(g["boys"] + g["girls"] for g in groups)
    return dict(total=total, ready=bool(total), groups=groups)


def _daily(week, first, last, age):
    meals = meal_adjustments._effective_meals_from_doc(week)
    full = weekly_menu_checks._expected(week, {(str(m.meal_date), m.meal_type): m for m in meals})
    days = {day: slots for day, slots in full.items() if slots and first <= getdate(day) <= last}
    if not days:
        return []
    proof = board._nutrition(week, meals, full, evidence=True)
    if not proof:
        return [dict(day=d, status="缺少审核依据", metrics=[]) for d in days]
    totals, ref = proof
    standard = ref["standard"]
    source = standard.get("source") or "学校自定标准"
    if standard.get("template"):
        if standard["template"] != preschool.VERSION or standard.get("mode") not in preschool.MODES:
            return [dict(day=d, status="模板待核对", metrics=[]) for d in days]
        roster = {d: _for_age(ref.get("roster", {}).get(d) or dict(ready=False, total=0), age) for d in days}
        checks = preschool.evaluate(totals, days, roster, standard["mode"])
        source = standard["mode"] + " · " + source
    else:
        if age:
            return [dict(day=d, status="标准未分龄", metrics=[]) for d in days]
        checks = weekly_menu_checks._compliance(totals, standard, days)
    results = []
    for day in days:
        metrics = [
            {
                k: row.get(k)
                for k in ("key", "label", "scope", "value", "min", "max", "unit", "estimated", "status")
            }
            for row in checks["comparisons"]
            if row["date"] == day
        ]
        status = (
            "已核对"
            if metrics
            and all(r["value"] is not None and (r["min"] is not None or r["max"] is not None) for r in metrics)
            else "资料待补"
        )
        if age and not roster[day]["ready"]:
            status = "无该年龄组依据"
            metrics = []
        results.append(
            dict(
                day=day,
                status=status,
                metrics=metrics,
                source=source,
                weight=roster[day]["total"] if standard.get("template") else None,
            )
        )
    return results


def _score(rows):
    metrics = [item for row in rows for item in row["metrics"]]
    checked = [m for m in metrics if m["value"] is not None and (m["min"] is not None or m["max"] is not None)]
    passed = sum(r["status"] == "达标" for r in checked)
    low = sum(r["status"] in ("低于下限", "低于参考目标") for r in checked)
    high = sum(r["status"] == "高于上限" for r in checked)
    ready = all(r["status"] == "已核对" for r in rows) and metrics and len(checked) == len(metrics)
    return dict(
        passed=passed,
        total=len(metrics),
        checked=len(checked),
        low=low,
        high=high,
        rate=round(100 * passed / len(metrics), 1) if ready else None,
    )


def _period_score(rows):
    result = _score(rows)
    result["method"] = "逐项核对"
    if result["rate"] is None or not any(r.get("weight") for r in rows):
        return result
    if not all(r.get("weight") for r in rows):
        return dict(result, rate=None, method="标准不一致")
    result["method"] = "按分龄人数加权"
    total = sum(r["weight"] for r in rows)
    comparisons = []
    for key in preschool.KEYS:
        group = [(m, r["weight"]) for r in rows for m in r["metrics"] if m["key"] == key]
        if len(group) != len(rows):
            return dict(result, rate=None)
        value = sum(m["value"] * n for m, n in group) / total
        target = sum(m["min"] * n for m, n in group) / total
        comparisons.append(
            dict(
                **preschool.comparison(key, value, target, ""),
                estimated=any(m.get("estimated") for m, _ in group),
                scope="日均",
            )
        )
    return dict(
        method=result["method"], metrics=comparisons, **_score([dict(status="已核对", metrics=comparisons)])
    )


@frappe.whitelist(methods=["GET"])
def compliance(start=None, end=None, age="", school=0):
    local = bool(cint(school))
    schools, _ = access.view("compliance", local)
    require(str(age) in ("", "3", "4", "5", "6"), "请选择适用年龄。")
    first, last = board._period(start, end, getdate())
    sites = {}
    rows = []
    if schools:
        companies = board._inside(schools)
        permitted = allowed_values(board.c.CANTEEN) if local else set()
        for site in board._rows(
            board.c.CANTEEN,
            dict(company=companies, disabled=0),
            "name company canteen_name raw_warehouse kitchen_warehouse service_mode",
        ):
            if (
                site.company in schools
                and site.service_mode != "园外供餐"
                and (not permitted or site.name in permitted)
            ):
                sites[site.name] = (site, None)
        weeks = board._rows(
            board.c.WEEK,
            dict(
                company=companies,
                week_start=("between", [first - timedelta(days=first.weekday()), last]),
                docstatus=1,
            ),
            "name company custom_tjy_canteen raw_material_warehouse kitchen_warehouse week_start",
        )
        for row in weeks:
            site = board._menu_site(row, sites)
            if not site or row.company not in schools:
                continue
            week = frappe.get_doc(board.c.WEEK, row.name)
            if week.company != row.company or week.docstatus != 1 or board._menu_site(week, sites) != site:
                continue
            try:
                days = _daily(week, first, last, cint(age))
            except (frappe.ValidationError, KeyError, TypeError, ValueError):
                days = [dict(day=str(max(getdate(row.week_start), first)), metrics=[], status="食谱依据待核对")]
            for d in days:
                rows.append(
                    dict(
                        company=row.company,
                        site=sites[site][0].canteen_name or site,
                        week=row.name,
                        **d,
                        **_score([d]),
                    )
                )
    groups = defaultdict(list)
    for r in rows:
        groups[r["company"]].append(r)
    ranks = [dict(company=co, **_period_score(daily)) for co, daily in groups.items()]
    for r in rows:
        r.pop("weight", None)
    return dict(
        schools=list(schools.values()),
        rows=sorted(rows, key=lambda x: x["day"]),
        ranks=ranks,
        today=str(getdate()),
        start=str(first),
        end=str(last),
    )
