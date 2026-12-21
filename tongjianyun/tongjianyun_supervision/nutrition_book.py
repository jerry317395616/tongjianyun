"""On-demand projections. Source ledgers are never mutated by a report."""

from collections import defaultdict
import json
from datetime import date, timedelta
from decimal import Decimal, ROUND_HALF_UP

import frappe
from frappe.utils import getdate

from tongjianyun import meal_adjustments, meal_ledger, weekly_menu_checks
from tongjianyun.canteen_ops import common as c
from tongjianyun.tongjianyun_supervision import (
    balance_basis,
    balance_book,
    food_library,
    fund_book,
    regional_board as board,
    regional_funds,
    regional_meal_balance,
    stock_fund_sources,
)

ZERO = Decimal(0)
TITLES = {"week": "周营养餐入出库表", "month": "月结算公示表"}
WEEK_FIELDS = {
    "opening": "期初",
    "purchase": "采购入库",
    "back": "领料退库",
    "other_in": "其他入库",
    "used": "领用与耗用",
    "returned": "采购退货",
    "loss": "损耗",
    "other_out": "其他出库",
    "transfer": "调拨净额",
    "adjustment": "盘点及估值调整",
    "closing": "期末",
}
MONTH_FIELDS = {
    "days": "供餐天数",
    "people": "就餐学生人数",
    "servings": "实际供餐人次",
    "opening": "期初结余",
    "income": "本月收入",
    "grant": "其中财政补助",
    "fee": "其中学生伙食费",
    "other": "其中其他收入",
    "expense": "本月支出",
    "purchase": "采购入库净额",
    "used": "食材领用耗用净额",
    "balance": "本期结余",
    "closing": "期末结余",
    "per_person": "生均支出",
    "per_meal": "每人次食材耗用",
    "per_grant": "生均财政补助",
}
NOTE = "食材采购和领用为库存账核对项，不重复计入支出。人数按本期已复核去重人数，人次按已核验餐次累计。"
HARD = {
    "数量不平",
    "金额不平",
    "负库存",
    "零成本",
    "估值异常",
    "零数量有余额",
    "食材档案待核对",
}


def period(kind, value, now):
    c.require(kind in TITLES and isinstance(value, str), "请选择报表和周期。")
    start = (
        now - timedelta(days=now.weekday()) if kind == "week" else now.replace(day=1)
    )
    try:
        d = date.fromisoformat(value) if value else start - timedelta(days=1)
    except ValueError:
        c.require(False, "请选择有效日期。")
    c.require(2000 <= d.year <= now.year + 1, "日期超出范围。")
    if kind == "week":
        first = d - timedelta(days=d.weekday())
        end = first + timedelta(days=6)
    else:
        first = d.replace(day=1)
        end = regional_funds.shift(first, 1) - timedelta(days=1)
    c.require(first <= now, "不能查看尚未开始的报表。")
    delay = frappe.conf.get(
        "tjy_nutrition_" + kind + "_due_days", 3 if kind == "week" else 5
    )
    c.require(str(delay).isdigit() and 1 <= int(delay) <= 90, "请核对报送期限配置。")
    return frappe._dict(
        start=first,
        end=end,
        until=min(end, now),
        kind=kind,
        due=end + timedelta(days=int(delay)),
        closed=end < now,
    )


def val(x, places=2):
    if x is None:
        return None
    return format(
        Decimal(str(x)).quantize(Decimal(1).scaleb(-places), rounding=ROUND_HALF_UP),
        "f",
    )


def flows(row):
    # Values in history are signed. Outflows are displayed as positive deductions.
    pairs = {k: [ZERO, ZERO] for k in WEEK_FIELDS}
    pairs["opening"] = [row["opening_qty"], row["opening"]]
    pairs["closing"] = [row["qty"], row["closing"]]
    for e in row["history"]:
        key = {
            "采购入库": "purchase",
            "采购退货": "returned",
            "领用": "used",
            "耗用": "used",
            "损耗": "loss",
            "领料退库": "back",
        }.get(e["label"])
        key = key or {"inbound": "other_in", "outbound": "other_out"}.get(
            e["kind"], e["kind"]
        )
        factor = -1 if e["kind"] == "outbound" else 1
        pairs[key][0] += factor * e["qty"]
        pairs[key][1] += factor * e["delta"]
    return pairs


def stock(s, q):
    rows, notes, seen = stock_fund_sources.load(s, q.start, q.until)
    flags = set()
    if not seen:
        notes = notes or ["无库存依据"]
    totals = dict.fromkeys(WEEK_FIELDS, ZERO)
    items = []
    settings = food_library._settings(s["id"]) if rows and q.kind == "week" else {}
    for r in rows:
        p = flows(r)
        for k, (_, amount) in p.items():
            totals[k] += amount
        issues = set(r["flags"]) - {"效期待核对", "长期未动", "临期", "过期"}
        flags.update(issues)
        if q.kind == "month":
            continue
        own = settings.get((s["id"], r["code"]))
        base = settings.get(("", r["code"]))
        spec = ""
        for setting in (own, base):
            if setting:
                spec = json.loads(setting.details or "{}").get("spec") or ""
                if spec:
                    break
        items.append(
            dict(
                spec=spec,
                site=r["canteen"],
                store=r["warehouse"],
                food=r["food"],
                code=r["code"],
                unit=r["unit"],
                values={k: [val(a, 6), val(b)] for k, (a, b) in p.items()},
                flags=sorted(issues),
                history=[
                    [
                        e["date"],
                        e["number"],
                        e["label"],
                        val(e["qty"], 6),
                        val(e["delta"]),
                        val(e["after"], 6),
                        val(e["balance"]),
                    ]
                    for e in r["history"]
                ],
            )
        )
    if not rows and not notes:
        notes.append("无可核对食材明细")
    notes.extend(sorted(HARD & flags))
    return items, totals, notes, sorted(flags - HARD), bool(rows)


def service(s, q):
    # Count verified meal slots, never treat registration or a scheduled meal as attendance.
    co = s["id"]
    scope = dict(company=co, docstatus=1)
    sites = {
        r.name: (r, {})
        for r in board._rows(
            c.CANTEEN,
            dict(company=co, disabled=0),
            "name company service_mode raw_warehouse kitchen_warehouse",
        )
        if r.name in s["sites"]
    }
    span = ("between", [q.start, q.until])
    expected = set()
    actual = {}
    notes = set()

    def count(slot, n):
        if slot in actual or n is None or n < 0:
            notes.add("供餐餐次重复或人数异常")
        else:
            actual[slot] = int(n)

    days = defaultdict(list)
    for r in board._rows(
        c.DAY,
        dict(scope, meal_date=span),
        "company name meal_week meal_date source_warehouse kitchen_warehouse execution_snapshot",
    ):
        days[r.meal_week].append(r)
    for row in board._rows(
        c.WEEK,
        dict(
            scope,
            week_start=(
                "between",
                [q.start - timedelta(days=q.start.weekday()), q.until],
            ),
        ),
        "company name custom_tjy_canteen raw_material_warehouse kitchen_warehouse",
    ):
        site = board._menu_site(row, sites)
        if not site:
            notes.add("周食谱无法匹配食堂")
            continue
        info = sites[site][0]
        week = frappe.get_doc(c.WEEK, row.name)
        try:
            meals = meal_adjustments._effective_meals_from_doc(week)
            plan = weekly_menu_checks._expected(
                week, {(str(m.meal_date), m.meal_type): m for m in meals}
            )
            frozen = meal_ledger._week_proof(week, effective_meals=meals)
        except (frappe.ValidationError, ValueError, KeyError, TypeError):
            notes.add("供餐日历或日结依据待核对")
            continue
        for day, slots in plan.items():
            if q.start <= getdate(day) <= q.until:
                expected.update((site, str(day), m) for m in slots)
        if info.service_mode == "园外供餐":
            continue
        for d in days[row.name]:
            proof = meal_ledger._day_proof(d, frozen)
            if (
                not proof
                or week.kitchen_reconciled
                and not frozen
                or d.source_warehouse != info.raw_warehouse
                or d.kitchen_warehouse != info.kitchen_warehouse
            ):
                notes.add("日结仓库或执行快照待核对")
                continue
            for m in proof["actual_meals"]:
                count((site, str(d.meal_date), m["meal_type"]), m["actual_headcount"])
    for r in board._rows(
        board.OUTSIDE,
        dict(scope, service_date=span),
        "canteen result served_at service_date meal_type portions",
    ):
        if (
            r.canteen in sites
            and sites[r.canteen][0].service_mode == "园外供餐"
            and r.result == "接收"
            and r.served_at
        ):
            count((r.canteen, str(r.service_date), r.meal_type), r.portions)
    if expected - actual.keys():
        notes.add(f"{len(expected - actual.keys())} 个应供餐次缺少有效实供记录")
    elif not sum(actual.values()):
        notes.add("未见核验通过的实际供餐人数")
    return (
        len({day for (_, day, _), n in actual.items() if n > 0}) or None,
        sum(actual.values()) or None,
        sorted(notes),
    )


def monthly(s, q, now, totals, has_stock, notes, flags):
    # Use the same reviewed headcount, opening balance and P&L basis as the finance board.
    rule = balance_basis.rules([s["id"]])[s["id"]]
    period = frappe._dict(start=q.start, end=q.until, site="")
    finance, entries, classes = regional_meal_balance._load(
        dict(s, basis=False), period, now, rule
    )
    notes.extend(finance["issues_text"])
    flags.extend(finance["flags"])
    days, servings, missing = service(s, q)
    notes.extend(missing)
    structure = sorted(
        balance_book.structure(entries, classes), key=lambda r: (r["kind"], r["title"])
    )
    groups = {r["title"]: r["amount"] for r in structure if r["kind"] == "income"}
    if set(groups) - {fund_book.GRANT, fund_book.MEAL, fund_book.OTHER}:
        notes.append("存在职工餐费、混合或未分类收入，须分账后再报送")
    if any(r["title"] in ("待分类", "多类合并") for r in structure):
        notes.append("存在未明确分类的收支，请先核对会计科目")
    if not finance["reported"] and not finance["issues_text"]:
        notes.append("本月总账依据不完整")
    values = {
        k: finance[k]
        for k in ("opening", "income", "expense", "balance", "closing", "per_expense")
    }
    values["per_person"] = values.pop("per_expense")
    values.update(
        grant=groups.get(fund_book.GRANT),
        fee=groups.get(fund_book.MEAL),
        other=groups.get(fund_book.OTHER),
    )
    values["purchase"] = totals["purchase"] - totals["returned"] if has_stock else None
    used = values["used"] = totals["used"] - totals["back"] if has_stock else None
    values["per_meal"] = used / servings if used is not None and servings else None
    people = finance["people"]
    if people and servings and people > servings:
        notes.append("已复核的就餐学生人数超过实际供餐人次")
    values["per_grant"] = (
        values["grant"] / people if values["grant"] is not None and people else None
    )
    if (
        used is not None
        and finance["expense"] is not None
        and (used < 0 or used > finance["expense"])
    ):
        flags.append("领用耗用净额为负或高于本期支出，需核对库存与总账")
    if values["grant"] and used is not None and values["grant"] > used:
        flags.append("财政补助高于本月食材耗用，需核对用途及结转")
    if (
        finance["income"] is not None
        and finance["expense"] is not None
        and abs(sum(groups.values(), ZERO) - finance["income"]) >= Decimal("0.01")
    ):
        notes.append("收入分类与总账不符")
    return {
        **{k: val(v) for k, v in values.items()},
        "days": days,
        "servings": servings,
        "people": people,
    }, [
        ["收入" if r["kind"] == "income" else "支出", r["title"], val(r["amount"])]
        for r in structure
    ]


def build(s, q, now):
    items, totals, notes, flags, has_stock = stock(s, q)
    if not q.closed:
        notes.append("统计周期未结束，当前为截至今日的预览")
    if q.kind == "week":
        values = {k: val(v) if items else None for k, v in totals.items()}
        groups = []
    else:
        values, groups = monthly(s, q, now, totals, has_stock, notes, flags)
        items = []
    return dict(
        kind=q.kind,
        school=s["title"],
        currency=s["currency"],
        canteens=sorted(s["sites"].values()),
        start=str(q.start),
        end=str(q.end),
        until=str(q.until),
        values=values,
        items=items,
        groups=groups,
        issues=sorted(set(notes)),
        flags=sorted(set(flags)),
    )
