"""Value inventory from native balances. Never price historical stock at today's purchase rate."""

from collections import defaultdict
from datetime import timedelta
from decimal import Decimal

from tongjianyun.tongjianyun_supervision.fund_book import (
    ZERO,
    bucket,
    day,
    make_key,
    money,
)

CENT = Decimal("0.01")
EPS = Decimal("0.000001")
FLOWS = ("inbound", "outbound", "transfer", "adjustment", "loss", "used", "variance")
BALANCES = ("opening", "closing")
AGE = 30


def movement(entry, stock, internal):
    """Transfer legs are kept for drill-down, but excluded from school purchases and issues."""
    qty = money(entry.actual_qty)
    value = money(entry.stock_value_difference)
    kind = entry.voucher_type
    if kind == "Stock Reconciliation":
        return "adjustment", "盘亏" if qty < 0 else "盘盈" if qty > 0 else "盘点调整"
    if not qty:
        return "adjustment", "估值调整"
    if internal:
        return "transfer", "调入" if qty > 0 else "调出"
    if kind in ("Purchase Receipt", "Purchase Invoice"):
        return ("inbound", "采购入库") if qty > 0 else ("outbound", "采购退货")
    if stock and stock.custom_meal_action == "损耗" and qty < 0:
        return "outbound", "损耗"
    if (
        stock
        and qty < 0
        and (stock.custom_meal_action == "耗用" or stock.purpose == "Material Issue")
    ):
        return "outbound", "耗用" if stock.custom_meal_action == "耗用" else "领用"
    if stock and stock.custom_meal_action == "退料" and qty > 0:
        return "inbound", "领料退库"
    if (qty > 0 and value < 0) or (qty < 0 and value > 0):
        return "adjustment", "估值异常"
    return ("inbound", "其他入库") if qty > 0 else ("outbound", "其他出库")


def paired(entries, stocks):
    signs = defaultdict(set)
    for e in entries:
        if e.voucher_type != "Stock Entry" or not e.actual_qty:
            continue
        doc = stocks.get(e.voucher_no)
        if doc and doc.purpose in (
            "Material Transfer",
            "Material Transfer for Manufacture",
        ):
            signs[e.voucher_no, e.item_code].add(money(e.actual_qty) > 0)
    return {key for key, values in signs.items() if len(values) == 2}


def turnover(r, days):
    mean = (
        (r["opening"] + r["closing"]) / 2
        if r["opening"] is not None and r["closing"] is not None
        else None
    )
    valid = (
        mean is not None
        and mean > 0
        and min(r["opening"], r["closing"]) >= 0
        and r["used"] >= 0
        and abs(r["variance"]) < CENT
    )
    r["turnover"] = r["used"] / mean if valid else None
    r["days"] = days / r["turnover"] if r["turnover"] else None


def age_lots(r, lots, end, days):
    qty = r["qty"]
    r["lots"] = []
    r["expiring"] = r["expired"] = None
    if qty < 0:
        return
    if not lots and not qty:
        r["expiring"] = r["expired"] = ZERO
        return
    traced = sum((lot["qty"] for lot in lots), ZERO)
    complete = (
        qty > 0
        and abs(qty - traced) <= EPS
        and all(lot["qty"] > 0 and lot["expiry"] for lot in lots)
    )
    if not complete:
        r["flags"].append(
            "批次账存不符" if lots and abs(qty - traced) > EPS else "效期待核对"
        )
    elif r["closing"] > 0:
        r["expiring"] = r["expired"] = ZERO
    for lot in lots:
        expiry = day(lot["expiry"]) if lot["expiry"] else None
        state = "缺少效期"
        if expiry:
            state = (
                "过期"
                if expiry < end
                else "临期"
                if expiry <= end + timedelta(days=days)
                else "正常"
            )
        amount = None
        if r["expiring"] is not None:
            amount = lot["qty"] * r["closing"] / qty
            if state in ("过期", "临期"):
                r["expired" if state == "过期" else "expiring"] += amount
        if state in ("过期", "临期") and lot["qty"] > 0 and state not in r["flags"]:
            r["flags"].append(state)
        r["lots"].append(dict(**lot, state=state, estimate=amount))


def project(
    company, store, item, opening, entries, stocks, pairs, lots, start, end, warning
):
    warehouse = store["warehouse"]
    code = item.name
    initial = money(opening.stock_value) if opening else ZERO
    qty = money(opening.qty_after_transaction) if opening else ZERO
    last = day(opening.last_move or opening.posting_date) if opening else None
    row = dict(
        key=make_key(company, "stock", code, warehouse),
        company=company,
        **store,
        code=code,
        food=item.item_name or code,
        category=item.item_group or "未分类",
        unit=item.stock_uom,
        opening=initial,
        opening_qty=qty,
        flags=[],
        history=[],
        **dict.fromkeys(FLOWS, ZERO),
    )
    balance = initial
    idle_since = last
    latest = opening

    def flag(label):
        if label not in row["flags"]:
            row["flags"].append(label)

    for e in entries:
        delta = money(e.stock_value_difference)
        actual = money(e.actual_qty)
        kind, label = movement(
            e,
            stocks.get(e.voucher_no) if e.voucher_type == "Stock Entry" else None,
            e.voucher_type == "Stock Entry" and (e.voucher_no, code) in pairs,
        )
        if e.voucher_type == "Stock Reconciliation":
            actual = money(e.qty_after_transaction) - qty
            label = "盘亏" if actual < 0 else "盘盈" if actual > 0 else "盘点调整"
        gap = money(e.stock_value) - balance - delta
        if abs(gap) >= CENT:
            flag("金额不平")
        if (
            abs(qty + actual - money(e.qty_after_transaction)) > EPS
            and e.voucher_type != "Stock Reconciliation"
        ):
            flag("数量不平")
        row[kind] += -delta if kind == "outbound" else delta
        row["variance"] += gap
        if label == "损耗":
            row["loss"] -= delta
        if label in ("领用", "耗用"):
            row["used"] -= delta
        if label == "盘亏":
            flag("盘亏")
        if actual * delta < 0 or label == "估值异常":
            flag("估值异常")
        if actual:
            idle_since = day(e.posting_date)
        qty = money(e.qty_after_transaction)
        balance = money(e.stock_value)
        latest = e
        row["history"].append(
            dict(
                date=str(e.posting_date),
                time=str(e.posting_time or "")[:8],
                number=e.voucher_no,
                label=label,
                kind=kind,
                qty=actual,
                delta=delta,
                balance=balance,
                after=qty,
                variance=gap,
            )
        )
    rate = money(latest.valuation_rate)
    idle = (end - idle_since).days if qty > 0 and idle_since else None
    row.update(
        closing=balance, qty=qty, rate=rate, last=str(idle_since or ""), idle=idle
    )
    if qty < 0:
        flag("负库存")
    if qty > 0 and (not rate or not balance):
        flag("零成本")
    if qty == 0 and balance:
        flag("零数量有余额")
    if (
        balance < 0
        or rate < 0
        or (qty > 0 and abs(qty * rate - balance) > max(CENT, abs(qty) * EPS))
    ):
        flag("估值异常")
    if idle is not None and idle >= AGE:
        flag("长期未动")
    if abs(row["variance"]) >= CENT:
        flag("金额不平")
    age_lots(row, lots, end, warning)
    turnover(row, (end - start).days + 1)
    if "金额不平" in row["flags"] or "负库存" in row["flags"]:
        row.update(turnover=None, days=None)
    return row


def total(rows, days, *, seen=False):
    fields = (*BALANCES, *FLOWS, "expiring", "expired")
    result = {
        k: sum((r[k] for r in rows), ZERO)
        if (rows or seen) and all(r[k] is not None for r in rows)
        else None
        for k in fields
    }
    result.update(
        foods=len({r["code"] for r in rows}),
        records=len(rows),
        issues=sum(bool(r["flags"]) for r in rows),
        idle=sum("长期未动" in r["flags"] for r in rows),
        unpriced=sum(r["expiring"] is None for r in rows),
    )
    turnover(result, days)
    if any("金额不平" in r["flags"] or "负库存" in r["flags"] for r in rows):
        result.update(turnover=None, days=None)
    return result


def series(rows, start, end, grain, *, seen=False):
    groups = defaultdict(lambda: dict.fromkeys(FLOWS, ZERO))
    for r in rows:
        for e in r["history"]:
            slot = groups[bucket(day(e["date"]), grain)]
            slot[e["kind"]] += -e["delta"] if e["kind"] == "outbound" else e["delta"]
            slot["variance"] += e["variance"]
            if e["label"] == "损耗":
                slot["loss"] -= e["delta"]
            if e["label"] in ("领用", "耗用"):
                slot["used"] -= e["delta"]
    balance = sum((r["opening"] for r in rows), ZERO)
    output = []
    if not rows and not seen:
        return output
    for key in dict.fromkeys(
        bucket(start + timedelta(days=i), grain) for i in range((end - start).days + 1)
    ):
        slot = groups[key]
        opening = balance
        balance += (
            slot["inbound"]
            - slot["outbound"]
            + slot["transfer"]
            + slot["adjustment"]
            + slot["variance"]
        )
        output.append(dict(period=key, opening=opening, closing=balance, **slot))
    return output
