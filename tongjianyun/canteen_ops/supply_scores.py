"""Evidence-based scores for a canteen's visible purchases over the past 90 days."""
import json
import math
from collections import Counter, defaultdict
from datetime import timedelta
from statistics import mean, median

import frappe
from frappe.utils import getdate, get_datetime

from tongjianyun.canteen_ops import common as c, delivery_board, home_tasks, inquiry_board, purchasing, supplier_progress

DEFAULT_WEIGHTS = {"price": 30, "quality": 30, "on_time": 20, "quantity": 10, "resolution": 10}


def weights(value=None):
    if value is None:
        value = frappe.conf.get("tjy_supply_weights", DEFAULT_WEIGHTS)
    if isinstance(value, str):
        try:
            value = json.loads(value)
        except ValueError:
            value = None
    c.require(isinstance(value, dict) and set(value) == set(DEFAULT_WEIGHTS)
              and all(type(v) in (int, float) and 0 <= v <= 100 for v in value.values())
              and math.isclose(sum(value.values()), 100, abs_tol=1e-6),
              "请为报价、质量、准时、数量和异常处理分别设置 0 到 100 的权重，合计须为 100。")
    return value


def _score(supplier, batches, samples, factors):
    # Missing observations have no denominator. Keep zero scores in the weighted mean.
    values = {k: mean(samples[k]) if samples.get(k) else None for k in factors}
    basis = sum(factors[k] for k, value in values.items() if value is not None)
    total = sum(factors[k] * value for k, value in values.items() if value is not None)
    for key in ("response", "acceptance"):
        values[key] = mean(samples[key]) if samples.get(key) else None
    return dict(supplier=supplier, batches=batches, coverage=round(basis, 2),
                score=round(total / basis, 1) if basis else None,
                samples={k: len(samples.get(k, [])) for k in values},
                **{k: round(v, 1) if v is not None else None for k, v in values.items()})


def _responses(invited, responded, samples):
    for supplier in set(invited) - {None, ""}:
        samples[supplier]["response"].append(100 if supplier in responded else 0)


def _prices(site, period, samples):
    """Compare complete baskets for the same inquiry. Never count duplicate offers twice."""
    if not frappe.has_permission(purchasing.QUOTE, "read"):
        return
    for row in home_tasks.visible(purchasing.RFQ, dict(company=site.company, docstatus=1, transaction_date=period)):
        if not frappe.has_permission(purchasing.RFQ, "read", doc=row.name):
            continue
        doc = frappe.get_doc(purchasing.RFQ, row.name)
        source = inquiry_board.source_info(doc)
        if not source or source.canteen != site.name:
            continue
        quotes, lines = inquiry_board.offers(doc)
        amounts = {}
        replies = set()
        for quote in sorted(quotes, key=lambda q: (q.creation, q.name)):
            if (quote.docstatus != 1 or quote.status in ("Stopped", "Cancelled")
                    or not frappe.has_permission(purchasing.QUOTE, "read", doc=quote.name)):
                continue
            replies.add(quote.supplier)
            _, total = inquiry_board.basket(doc.items, lines[quote.name])
            if total and total > 0:
                amounts[quote.supplier] = total
        if getattr(doc, "suppliers", None) and not inquiry_board.accepting(doc):
            # Do not penalise suppliers for an unreadable quotation.
            linked = purchasing.native_parents("Supplier Quotation Item", "request_for_quotation", [doc.name],
                                               purchasing.QUOTE)
            submitted = set(frappe.get_all(purchasing.QUOTE, filters={"name": ["in", list(linked)],
                            "docstatus": 1, "company": site.company, "status": ["not in", ["Stopped", "Cancelled"]]},
                            pluck="name")) if linked else set()
            if submitted.issubset({q.name for q in quotes if q.docstatus == 1 and
                                   frappe.has_permission(purchasing.QUOTE, "read", doc=q.name)}):
                _responses((s.supplier for s in doc.suppliers), replies, samples)
        if len(amounts) >= 2:
            reference = median(amounts.values())
            for supplier, amount in amounts.items():
                samples[supplier]["price"].append(min(100, 100 * reference / amount))


def _shipment(samples, delivery, receipt, checks, today):
    arrival = (receipt and receipt.arrived_at) or (delivery.progress == "到货" and delivery.progress_at)
    if arrival and delivery.expected_on:
        samples["on_time"].append(100 if getdate(arrival) <= getdate(delivery.expected_on) else 0)
    # Compare line ratios, not quantities in incompatible units. Rejections count as delivered.
    for row in checks:
        actual = c.decimal(row.accepted_qty) + c.decimal(row.rejected_qty)
        expected = c.decimal(row.expected_qty)
        if actual > 0:
            samples["quality"].append(float(100 * c.decimal(row.accepted_qty) / actual))
        if expected > 0:
            samples["quantity"].append(min(100, float(100 * actual / expected)))
    if receipt or delivery.progress == "拒接":
        state = delivery_board._project(delivery, [], receipt, checks, today)
        if state["issues"]:
            samples["resolution"].append(0 if state["pending"] else 100)


def evaluate(site, factors, today):
    period = ("between", [today - timedelta(days=89), today])
    samples = defaultdict(lambda: defaultdict(list))
    _prices(site, period, samples)
    scope = dict(company=site.company, canteen=site.name)
    visible = [d for d in home_tasks.visible(c.DELIVERY, dict(scope, expected_on=period, docstatus=("<", 2)),
                                            delivery_board.FIELDS)
               if frappe.has_permission(c.DELIVERY, "read", doc=d.name)]
    rule = supplier_progress.policy(site.name)
    if rule:
        times = supplier_progress.events(visible)
        for delivery in visible:
            due = supplier_progress.deadlines(delivery, rule).get("已接单")
            at = times[delivery.name].get("已接单")
            if due and at:
                samples[delivery.supplier]["acceptance"].append(100 if get_datetime(at) <= due else 0)
    batches = [d for d in visible if d.docstatus == 1 or d.progress == "拒接"]
    receipts = {}
    if batches:
        filters = dict(scope, delivery=("in", [b.name for b in batches]), docstatus=1)
        for row in home_tasks.visible(c.RECEIVING, filters, ["name", "delivery", "docstatus", "arrived_at", "supplier"]):
            if frappe.has_permission(c.RECEIVING, "read", doc=row.name):
                receipts[row.delivery] = row
    checks = delivery_board._children(c.RECEIVING, [r.name for r in receipts.values()],
                                      ["delivery_item", "expected_qty", "accepted_qty", "rejected_qty", "reason",
                                       "custom_tjy_pending_quantity"])
    counts = Counter(d.supplier for d in batches)
    for delivery in batches:
        receipt = receipts.get(delivery.name)
        if receipt and receipt.supplier != delivery.supplier:
            continue
        _shipment(samples[delivery.supplier], delivery, receipt, checks[receipt.name] if receipt else [], today)
    rows = [_score(name, counts[name], evidence, factors) for name, evidence in samples.items() if name]
    return sorted(rows, key=lambda row: (row["score"] is None, -(row["score"] or 0), row["supplier"]))
