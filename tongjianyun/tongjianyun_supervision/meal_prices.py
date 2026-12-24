"""School-specific, pre-tax meal pricing, in stock units and company currency."""

from collections import defaultdict
from datetime import timedelta
from decimal import Decimal

import frappe
from frappe.utils import getdate

from tongjianyun.ingredient_library import MARKER
from tongjianyun.nutrition_math import number, positive
from tongjianyun.tongjianyun_supervision import pricing_rules, regional_board as board
from tongjianyun.canteen_ops.common import permission, require

GUIDE = "Tongjianyun Meal Guide Rate"
GUIDE_FIELDS = "name company item_code stock_uom currency unit_rate valid_from valid_to authority voided"
DAYS = 90


def _indexed(dt, names, fields, **filters):
    if not names:
        return {}
    return {r.name: r for r in board._rows(dt, dict(filters, name=board._inside(names)), "name " + fields)}


def orders(company, week, as_of, first):
    """Never shift a purchase to a later meal when its delivery date changes."""
    fields = "name company custom_meal_week transaction_date"
    base = dict(company=company, docstatus=1)
    docs = board._rows(
        "Purchase Order", dict(base, custom_meal_week=week, transaction_date=("<=", as_of)), fields
    )
    previous = board._rows(
        "Purchase Order",
        dict(
            base,
            custom_meal_week=("is", "set"),
            transaction_date=("between", [first - timedelta(days=DAYS - 1), as_of]),
        ),
        fields,
    )
    parents = {r.name: r for r in docs + previous if r.company == company and r.custom_meal_week}
    if not parents:
        return [], 0
    weeks = _indexed(
        board.c.WEEK, {r.custom_meal_week for r in parents.values()}, "company", company=company, docstatus=1
    )
    lines = board._rows(
        "Purchase Order Item",
        dict(parenttype="Purchase Order", parentfield="items", parent=board._inside(parents)),
        "parent item_code stock_uom stock_qty conversion_factor base_net_rate base_net_amount received_qty returned_qty is_free_item material_request_item material_request",
    )
    sources = _indexed(
        "Material Request Item",
        {r.material_request_item for r in lines if r.material_request_item},
        "parent production_plan item_code",
        parenttype="Material Request",
        parentfield="items",
    )
    requests = _indexed(
        "Material Request", {r.parent for r in sources.values()}, "company", company=company, docstatus=1
    )
    plans = _indexed(
        "Production Plan",
        {r.production_plan for r in sources.values() if r.production_plan},
        "company custom_meal_week custom_meal_date custom_meal_type",
        company=company,
    )
    result = []
    unlinked = 0
    for r in lines:
        po = parents.get(r.parent)
        if not po or po.custom_meal_week not in weeks:
            continue
        source = sources.get(r.material_request_item)
        plan = plans.get(source.production_plan) if source else None
        if not (
            plan
            and plan.company == company
            and plan.custom_meal_week == po.custom_meal_week
            and plan.custom_meal_date
            and source.item_code == r.item_code
            and source.parent == r.material_request
            and source.parent in requests
            and requests[source.parent].company == company
        ):
            unlinked += int(po.custom_meal_week == week)
            continue
        qty, factor, rate = positive(r.stock_qty), positive(r.conversion_factor), positive(r.base_net_rate)
        # ERPNext received_qty is net of returns, including any replacement receipts.
        # Do not subtract returned_qty twice or revalue the original purchase amount.
        net = positive(r.get("received_qty")) if r.returned_qty else None
        weight = (min(qty, net * factor) if qty and net and factor else None) if r.returned_qty else qty
        usable = bool(weight and factor and rate and not r.is_free_item)
        result.append(
            dict(
                order=po.name,
                week=po.custom_meal_week,
                day=str(plan.custom_meal_date),
                meal=plan.custom_meal_type,
                plan=plan.name,
                date=getdate(po.transaction_date),
                code=r.item_code,
                unit=r.stock_uom,
                qty=qty,
                price_weight=weight,
                rate=rate / factor if usable else None,
                amount=number(r.base_net_amount),
            )
        )
    return result, unlinked


def guides(companies, first, last):
    from tongjianyun.tongjianyun_supervision.diet_guidance import regional_rates
    return school_rates(companies, first, last) + regional_rates(companies, first, last)


def school_rates(companies, first, last):
    if not companies:
        return []
    return board._rows(
        GUIDE,
        dict(company=board._inside(companies), valid_from=("<=", last), valid_to=(">=", first), voided=0),
        GUIDE_FIELDS,
    )


def contracts(company, first, last):
    docs = board._rows(
        "Blanket Order",
        dict(
            company=company,
            docstatus=1,
            blanket_order_type="Purchasing",
            from_date=("<=", last),
            to_date=(">=", first),
        ),
        "name company supplier from_date to_date status",
    )
    valid = {
        d.name: d
        for d in docs
        if d.company == company and d.supplier and d.status not in ("Cancelled", "Closed")
    }
    if not valid:
        return []
    return [
        dict(
            code=r.item_code,
            unit=r.stock_uom,
            supplier=valid[r.parent].supplier,
            start=getdate(valid[r.parent].from_date),
            end=getdate(valid[r.parent].to_date),
            rate=positive(r.base_rate),
            source=r.parent,
        )
        for r in board._rows(
            "Blanket Order Item",
            dict(parenttype="Blanket Order", parentfield="items", parent=board._inside(valid)),
            "parent item_code stock_uom base_rate closed",
        )
        if r.parent in valid and not r.closed and positive(r.base_rate)
    ]


def preferred(rows):
    level = max((r.get("priority") or 3 for r in rows), default=0)
    return [r for r in rows if (r.get("priority") or 3) == level]


def _weight(rows, label):
    qty = sum(r["qty"] for r in rows)
    return dict(
        rate=str(sum(r["qty"] * r["rate"] for r in rows) / qty),
        kind=label,
        source="、".join(sorted({r["order"] for r in rows})),
    )


class PriceBook:
    def __init__(self, company, week, currency, as_of, first, last, site=None):
        from tongjianyun.tongjianyun_supervision import supply_pricing
        self.regional = pricing_rules.index(company, first, last)
        self.currency = currency
        self.supply = supply_pricing.candidates(company, currency, first, last, site)
        self.week = week
        self.as_of = as_of
        self.orders, self.unlinked = orders(company, week, as_of, min(as_of, first))
        self.by_item = defaultdict(list)
        self.contracts = defaultdict(list)
        self.guides = defaultdict(list)
        for row in self.orders:
            if row["rate"]:
                self.by_item[row["code"], row["unit"]].append(
                    {**row, "qty": row.get("price_weight", row["qty"])}
                )
        from tongjianyun.tongjianyun_supervision.admission_rules import Gate
        agreements = contracts(company, first, last)
        vendors = {r["supplier"] for r in agreements if r.get("supplier")}
        self.gate = Gate(company, vendors) if vendors else None
        self.site = site
        for row in agreements:
            self.contracts[row["code"], row["unit"]].append(row)
        for r in guides([company], first, last):
            if r.company == company and r.currency == currency and positive(r.unit_rate):
                self.guides[r.item_code, r.stock_uom].append(
                    dict(
                        start=getdate(r.valid_from),
                        end=getdate(r.valid_to),
                        rate=positive(r.unit_rate),
                        source=r.authority,
                        priority=r.get("priority") or 3,
                    )
                )

    def lookup(self, code, unit, day, plan):
        key = code, unit
        rows = self.by_item[key]
        exact = [r for r in rows if r["week"] == self.week and r["plan"] == plan]
        if exact:
            return _weight(exact, "本餐订单")
        same = [r for r in rows if r["week"] == self.week]
        if same:
            return _weight(same, "本周订单")
        when = getdate(day)
        rule = pricing_rules.match(self.regional, code, when)
        if rule and not pricing_rules.compatible(rule, unit, self.currency):
            return dict(rate=None, kind="待核价", source="区域定价单位或币种不符")
        if rule and rule["mode"] == pricing_rules.FIXED:
            return dict(rate=rule["rate"], kind="统一执行价", source=rule["source"])
        for pool, label in ((self.contracts, "协议价"), (self.guides, "指导价")):
            if pool is self.guides:
                from tongjianyun.tongjianyun_supervision import supply_pricing
                offer = supply_pricing.select(self.supply[key], when)
                if offer:
                    return dict(rate=str(offer.unit_rate), kind="供货价估算", source="最低有效供货价 · " + offer.name)
                if rule and rule["mode"] == pricing_rules.GUIDE:
                    return dict(rate=rule["rate"], kind="区域指导价", source=rule["source"])
            valid = [r for r in pool[key] if r["start"] <= when <= r["end"]]
            if pool is self.contracts and self.gate:
                valid = [
                    r for r in valid
                    if not self.gate.reason(r["supplier"], getdate(), self.site)
                    and not self.gate.reason(r["supplier"], when, self.site)
                ]
            valid = preferred(valid)
            if len({r["rate"] for r in valid}) > 1:
                return dict(rate=None, kind="价格冲突", source=label + "存在多个有效价格")
            if valid:
                return dict(
                    rate=str(valid[0]["rate"]),
                    kind=label,
                    source="、".join(sorted({r["source"] for r in valid})),
                )
        if rule:
            return dict(rate=rule["rate"], kind="限价估算", source=rule["source"])
        until = min(when, self.as_of)
        history = [r for r in rows if until - timedelta(days=DAYS - 1) <= r["date"] <= until]
        if history:
            return _weight(history, "90 天均价")
        return dict(rate=None, kind="待补价", source="")


def admin_items():
    return [
        dict(code=r.name, title=r.item_name, unit=r.stock_uom)
        for r in board._rows("Item", {MARKER: 1, "disabled": 0}, "name item_name stock_uom")
    ]


def publish(company, currency, code, rate, first, last, source):
    require(
        all(isinstance(x, str) and x.strip() for x in (code, source, first, last)) and len(source) <= 180,
        "请填写食材、有效期及发布单位和文件依据。",
    )
    from datetime import date

    try:
        start, end = date.fromisoformat(first), date.fromisoformat(last)
    except ValueError:
        frappe.throw("指导价格日期无效。")
    value = positive(rate)
    require(
        start <= end and value and value <= Decimal("1000000") and value.as_tuple().exponent >= -6,
        "请核对价格有效期和正数单价，最多六位小数。",
    )
    item = frappe.db.get_value(
        "Item", {"name": code, "disabled": 0, MARKER: 1}, ["name", "stock_uom"], as_dict=True, for_update=True
    )
    permission(item and item.name == code and item.stock_uom and currency)
    existing = frappe.db.get_value(
        GUIDE,
        dict(company=company, item_code=code, voided=0, valid_from=("<=", end), valid_to=(">=", start)),
        "name",
        for_update=True,
    )
    require(not existing, "有效期与已发布的指导价重叠，请核对后再发布。")
    return (
        frappe.get_doc(
            dict(
                doctype=GUIDE,
                company=company,
                currency=currency,
                item_code=code,
                unit_rate=format(value, "f"),
                stock_uom=item.stock_uom,
                valid_from=start,
                valid_to=end,
                authority=source.strip(),
            )
        )
        .insert(ignore_permissions=True)
        .name
    )
