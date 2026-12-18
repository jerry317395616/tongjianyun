"""Regional pricing in pre-tax company currency per stock unit."""

from collections import defaultdict
from datetime import timedelta
from decimal import Decimal, ROUND_HALF_UP
import json

import frappe
from frappe.utils import getdate

from tongjianyun.canteen_ops.common import require
from tongjianyun.nutrition_math import number, positive

SHEET = "Tongjianyun Regional Price Sheet"
SNAPSHOT = "Tongjianyun Regional Price Snapshot"
GUIDE, CAP, FIXED = MODES = ("指导价", "最高限价", "统一执行价")
PRECISION = Decimal("0.000001")


def end(sheet):
    last = getdate(sheet.valid_to)
    return (
        min(last, getdate(sheet.stop_before) - timedelta(days=1))
        if sheet.stop_before
        else last
    )


def sheets(first, last, stages=("已发布",), lock=False):
    if not frappe.db.table_exists(SHEET):
        return []
    table = frappe.qb.DocType(SHEET)
    query = (
        frappe.qb.from_(table)
        .select(
            table.name,
            table.mode,
            table.currency,
            table.valid_from,
            table.valid_to,
            table.stop_before,
            table.recipients,
            table.prices,
        )
        .where(
            (table.stage.isin(stages))
            & (table.valid_from <= last)
            & (table.valid_to >= first)
        )
        .orderby(table.name)
    )
    rows = (query.for_update() if lock else query).run(as_dict=True)
    return [r for r in rows if end(r) >= max(first, getdate(r.valid_from))]


def index(company, first, last, lock=False):
    result = defaultdict(list)
    for sheet in sheets(first, last, lock=lock):
        if company not in json.loads(sheet.recipients):
            continue
        for line in json.loads(sheet.prices):
            result[line["code"]].append(
                dict(
                    source=sheet.name,
                    mode=sheet.mode,
                    currency=sheet.currency,
                    unit=line["unit"],
                    rate=line["rate"],
                    start=getdate(sheet.valid_from),
                    end=end(sheet),
                )
            )
    return result


def match(indexed, code, day):
    valid = [r for r in indexed.get(code, ()) if r["start"] <= day <= r["end"]]
    require(len(valid) <= 1, "同一学校食材存在重叠定价，请联系监管人员核对。")
    return valid[0] if valid else None


def compatible(rule, unit, currency):
    return rule["unit"] == unit and rule["currency"] == currency


def estimate(rule, offer, order=False):
    # A cap is never a supplier offer. Never write it into an order.
    price = positive(offer.unit_rate) if offer else None
    if not rule:
        return price, offer.name if offer else None
    limit = positive(rule["rate"])
    if rule["mode"] == FIXED or (
        not order and (not price or (rule["mode"] == CAP and price > limit))
    ):
        return limit, rule["source"]
    return price, offer.name if offer else None


def compare(rule, actual, unit, currency):
    if not compatible(rule, unit, currency) or actual is None or actual < 0:
        return "无法核价"
    value = actual.quantize(PRECISION, rounding=ROUND_HALF_UP)
    target = Decimal(rule["rate"])
    if rule["mode"] == FIXED:
        return "执行价不符" if value != target else "符合"
    if value <= target:
        return "符合"
    return "超最高限价" if rule["mode"] == CAP else "高于指导价"


def assessment(order, lock=False):
    """One lookup per document. Recheck the current rules at submission."""
    from tongjianyun.canteen_ops.purchasing import comparable_rate

    day = getdate(order.transaction_date)
    rules = index(order.company, day, day, lock)
    if not rules:
        return []
    currency = frappe.get_cached_value("Company", order.company, "default_currency")
    result = []
    for row in order.items:
        rule = match(rules, row.item_code, day)
        if not rule:
            continue
        actual = (
            comparable_rate(row) if positive(row.get("conversion_factor")) else None
        )
        if row.get("is_free_item") and actual == 0:
            continue
        state = compare(rule, actual, row.stock_uom, currency)
        result.append(
            dict(
                idx=row.idx,
                line=row.name,
                code=row.item_code,
                title=row.item_name or row.item_code,
                unit=row.stock_uom,
                mode=rule["mode"],
                sheet=rule["source"],
                price=rule["rate"],
                actual=format(actual.normalize(), "f") if actual is not None else None,
                status=state,
                qty=format(Decimal(str(row.stock_qty)).normalize(), "f"),
                supplier=order.supplier,
                day=str(day),
                currency=currency,
            )
        )
    return result


def reasons(entries):
    blocked, exceptions, warnings = [], [], []
    for e in entries:
        if e["status"] == "符合":
            continue
        dest = (
            warnings
            if e["mode"] == GUIDE
            else exceptions
            if e["status"] == "超最高限价"
            else blocked
        )
        dest.append(
            f"{e['title']} {e['status']}（{e['mode']} {e['price']}/{e['unit']}）"
        )

    def summary(items):
        return "、".join(items[:3]) + (f"等 {len(items)} 行" if len(items) > 3 else "")

    return summary(blocked), summary(exceptions), summary(warnings)


def review_basis(entries):
    # Bind approval to the exact document lines, vendor, quantity, date and publication.
    return {e["line"]: e for e in entries if e["status"] == "超最高限价"}


def enforce(entries, review, order):
    blocked, over, _ = reasons(entries)
    require(
        not blocked,
        frappe.utils.escape_html(blocked)
        + "。请按有效定价调整，或先核对币种及库存单位。",
    )
    if over:
        require(
            review
            and review.company == order.company
            and review.purchase_order == order.name
            and review.docstatus == 1
            and review.owner != review.modified_by
            and order.owner != review.modified_by
            and (review.decision_reason or "").strip(),
            frappe.utils.escape_html(over)
            + "。请填写例外理由并由另一位采购主管完成价格复核。",
        )
        approved = {
            r["order_item"]: r["regional"]
            for r in json.loads(review.basis)["rows"]
            if r.get("regional")
        }
        require(
            approved == review_basis(entries),
            "定价或超限订单已变化，请重新办理例外复核。",
        )


def save_snapshot(order, entries, review):
    if not entries:
        return
    frappe.get_doc(
        dict(
            doctype=SNAPSHOT,
            company=order.company,
            purchase_order=order.name,
            transaction_date=order.transaction_date,
            currency=entries[0]["currency"],
            entries=json.dumps(
                [
                    dict(
                        r,
                        review=review.name
                        if review and r["status"] == "超最高限价"
                        else "",
                    )
                    for r in entries
                ],
                ensure_ascii=False,
            ),
        )
    ).insert(ignore_permissions=True)


def frozen(order):
    if not frappe.db.table_exists(SNAPSHOT):
        return []
    raw = frappe.db.get_value(
        SNAPSHOT, {"purchase_order": order.name, "company": order.company}, "entries"
    )
    if not raw:
        return []
    entries = json.loads(raw)
    by_id = {row.name: row for row in order.items}
    from tongjianyun.canteen_ops.purchasing import comparable_rate

    for item in entries:
        item.pop("review", None)
        row = by_id.get(item["line"])
        require(
            row
            and row.item_code == item["code"]
            and row.stock_uom == item["unit"]
            and order.supplier == item["supplier"]
            and str(order.transaction_date) == item["day"]
            and number(row.stock_qty) == number(item["qty"])
            and comparable_rate(row) == number(item["actual"]),
            "已提交订单的区域定价明细发生变化，请按原单修订流程办理。",
        )
    return entries


def quote_lines(quote, lines):
    if not getattr(quote, "company", None) or not getattr(
        quote, "transaction_date", None
    ):
        return
    day = getdate(quote.transaction_date)
    rules = index(quote.company, day, day)
    if not rules:
        return
    currency = frappe.get_cached_value("Company", quote.company, "default_currency")
    for row in lines:
        rule = match(rules, row["code"], day)
        if rule:
            status = compare(rule, number(row["rate"]), row["unit"], currency)
            row["regional"] = f"{rule['mode']} {rule['rate']}/{rule['unit']}"
            if status != "符合":
                row["alerts"].append(status)
