"""Effective supply prices are in the company's currency per stock unit, excluding tax."""

from collections import defaultdict
from decimal import Decimal
from datetime import timedelta
import json

import frappe
from frappe.utils import getdate

from tongjianyun.nutrition_math import positive
from tongjianyun.tongjianyun_supervision import (
    regional_board as board,
    supply_access as access,
    vendor_scope as vendors,
)

FIELDS = "name company supplier item_code item_title currency stock_uom unit_rate valid_from valid_to stop_before stage"


def end(row):
    last = getdate(row.valid_to)
    return min(last, getdate(row.stop_before) - timedelta(days=1)) if row.stop_before else last


def active(row, day):
    return row.stage == "已通过" and getdate(row.valid_from) <= day <= end(row)


def label(row, day):
    if row.stage != "已通过":
        return row.stage
    if row.stop_before and getdate(row.stop_before) <= day:
        return "已替换"
    if day > end(row):
        return "已过期"
    return "待生效" if day < getdate(row.valid_from) else "生效中"


def approved(companies, first, last):
    if not companies or not frappe.db.table_exists(access.RATE):
        return []
    return [
        r
        for r in board._rows(
            access.RATE,
            dict(
                company=board._inside(companies),
                stage="已通过",
                valid_from=("<=", last),
                valid_to=(">=", first),
            ),
            FIELDS,
        )
        if r.company in companies and end(r) >= first and positive(r.unit_rate)
    ]


def candidates(company, currency, first, last, site=None):
    rows = approved([company], first, last)
    pool = defaultdict(list)
    if not rows:
        return pool
    from tongjianyun.tongjianyun_supervision.admission_rules import Gate
    ids = {r.supplier for r in rows}
    gate = Gate(company, ids)
    links = vendors.affiliations(ids)
    enabled = {
        r.name
        for r in board._rows(
            "Supplier", dict(name=board._inside(ids), disabled=0, is_internal_supplier=0), "name"
        )
        if company in links.get(r.name, set())
    }
    agreements = {
        r.supplier: r
        for r in board._rows(
            vendors.COOP,
            dict(company=company, supplier=board._inside(ids)),
            "supplier company stage starts_on ends_on sites",
        )
        if r.company == company
    }
    for r in rows:
        if r.supplier not in enabled or r.currency != currency:
            continue
        agreement = agreements.get(r.supplier)
        if agreement:
            sites = json.loads(agreement.sites or "[]")
            if agreement.stage != "合作中" or sites and site not in sites:
                continue
            if agreement.starts_on:
                r.valid_from = max(getdate(r.valid_from), getdate(agreement.starts_on))
            if agreement.ends_on:
                r.valid_to = min(getdate(r.valid_to), getdate(agreement.ends_on))
        if gate.reason(r.supplier, getdate(), site):
            continue
        r._admission = (gate, site)
        pool[r.item_code, r.stock_uom].append(r)
    return pool


def select(rows, day, supplier=None):
    """Before a supplier is chosen use a labelled estimate. Never substitute another vendor on an order."""
    valid = []
    for r in rows:
        if not active(r, day) or (supplier and r.supplier != supplier):
            continue
        scope = getattr(r, "_admission", None)
        if scope and scope[0].reason(r.supplier, day, scope[1]):
            continue
        valid.append(r)
    if not valid or len({r.supplier for r in valid}) != len(valid):
        return None
    return min(valid, key=lambda r: (positive(r.unit_rate), r.supplier))


def fill(doc, week, order=False, sources=None):
    if not doc.items or not frappe.db.table_exists(access.RATE):
        return
    currency = frappe.get_cached_value("Company", doc.company, "default_currency")
    if not currency or doc.company != week.company:
        return
    compatible = not order or not (
        not doc.supplier
        or doc.currency != currency
        or any(t.included_in_print_rate for t in doc.get("taxes") or [])
    )
    when = getdate(doc.transaction_date)
    days = [when if order else getdate(line.schedule_date or when) for line in doc.items]
    from tongjianyun.tongjianyun_supervision import pricing_rules as regional

    rules = regional.index(doc.company, min(days), max(days))
    pool = candidates(doc.company, currency, min(days), max(days), week.get("custom_tjy_canteen"))
    changed = False
    for line, day in zip(doc.items, days, strict=True):
        if order and (
            line.get("supplier_quotation") or line.get("is_free_item") or line.get("blanket_order")
        ):
            continue
        factor = positive(line.conversion_factor)
        rate = select(pool.get((line.item_code, line.stock_uom), ()), day, doc.supplier if order else None)
        rule = regional.match(rules, line.item_code, day)
        if rule and not regional.compatible(rule, line.stock_uom, currency):
            rule = None
        selected, source_id = regional.estimate(rule, rate, order)
        if not compatible or not selected or not factor:
            # ERPNext maps MR rates into the PO. An estimate is not another supplier's offer.
            source = (sources or {}).get(line.get("material_request_item")) if order else None
            if source and source.get("custom_tjy_supply_basis"):
                line.rate = line.price_list_rate = 0
                line.discount_percentage = line.discount_amount = 0
                changed = True
            continue
        value = selected * factor
        line.rate = line.price_list_rate = float(value)
        if order:
            line.discount_percentage = line.discount_amount = 0
        else:
            line.amount = float(value * Decimal(str(line.qty)))
            line.custom_tjy_supply_basis = source_id
        changed = True
    if order and changed:
        doc.calculate_taxes_and_totals()


def comparison(rows, supplier, unit, currency, day, actual, thresholds):
    r = select([v for v in rows if v.currency == currency and v.stock_uom == unit], day, supplier)
    price = positive(r.unit_rate) if r else None
    delta = 100 * (actual - price) / price if price and actual else None
    if not price:
        state = "暂无供货价"
    elif delta is None:
        state = "待核对"
    elif delta >= Decimal(str(thresholds[1])):
        state = "预警"
    elif delta >= Decimal(str(thresholds[0])):
        state = "关注"
    else:
        state = "正常"
    return dict(supply=price, supply_delta=delta, supply_status=state, supply_ref=r.name if r else None)
