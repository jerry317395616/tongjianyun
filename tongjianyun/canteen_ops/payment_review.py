"""Read-only evidence for one supplier payment, independent of period totals."""

from collections import defaultdict

import frappe

from tongjianyun.canteen_ops import common as c, finance, meal_settlement as settlement


def _visible(doctype, filters, fields):
    if not frappe.has_permission(doctype, "read"):
        return []
    return [
        row for row in c.records(doctype, filters, fields)
        if frappe.has_permission(doctype, "read", doc=row.name)
    ]


def _chain(invoice, site):
    sources = {i.purchase_receipt for i in invoice.items if i.purchase_receipt}
    scope = dict(company=invoice.company, supplier=invoice.supplier, docstatus=1)
    receipts = _visible(finance.RECEIPT, dict(scope, name=("in", sorted(sources)), is_return=0),
                        ["name", "posting_date"]) if sources else []
    names = [row.name for row in receipts]
    result = dict(receipts=receipts, orders=[], returns=[], receiving=[], partial=len(names) != len(sources))
    if not names:
        return result
    result["receiving"] = _visible(c.RECEIVING, dict(scope, canteen=site, purchase_receipt=("in", names)),
                                   ["name", "purchase_receipt"])
    result["returns"] = _visible(finance.RECEIPT, dict(scope, is_return=1, return_against=("in", names)),
                                 ["name", "return_against", "posting_date"])
    # Restrict order links to the exact lines billed, even on mixed receipts.
    items = [i.pr_detail for i in invoice.items if i.purchase_receipt in names and i.pr_detail]
    orders = set(frappe.get_all("Purchase Receipt Item", filters={
        "parenttype": finance.RECEIPT, "parent": ("in", names), "name": ("in", items),
        "purchase_order": ("is", "set")}, pluck="purchase_order")) if items else set()
    if orders:
        result["orders"] = _visible("Purchase Order", dict(scope, name=("in", sorted(orders))),
                                    ["name", "transaction_date"])
    return result


def _allocations(payment):
    amounts = defaultdict(lambda: c.ZERO)
    for row in payment.references:
        if row.reference_doctype != finance.INVOICE or not row.reference_name:
            return {}
        amounts[row.reference_name] += c.decimal(row.allocated_amount)
    return amounts


def _issues(invoice, amount, currency, draft):
    checks = []
    if currency != (invoice.party_account_currency or invoice.currency):
        checks.append("币种不一致，请在原单核对汇率")
    elif draft and (amount <= 0 or amount > c.decimal(invoice.outstanding_amount)):
        checks.append("本次分摊金额不在发票未结余额范围内")
    if draft and invoice.on_hold:
        checks.append("发票已暂缓付款")
    return checks


@frappe.whitelist(methods=["GET"])
def review(name):
    c.permission(isinstance(name, str) and 0 < len(name) <= 140 and not c.restricted_supplier())
    pay = c.linked(settlement.PAY, name)
    c.permission(pay.party_type == "Supplier" and pay.payment_type == "Pay" and pay.docstatus in (0, 1))
    amounts = _allocations(pay)
    if not amounts or not any(settlement.authority(pay.company)):
        return None
    invoices, sites = [], set()
    for invoice_id, allocated in sorted(amounts.items()):
        # Reuse settlement's company, canteen, invoice and non-disputed receipt line checks.
        try:
            info = settlement._snapshot(invoice_id)
        except frappe.PermissionError:
            # A permitted native payment may refer to an inaccessible statement.
            return None
        if not info:
            return None
        c.permission((info.company, info.supplier) == (pay.company, pay.party))
        sites.add(info.canteen)
        if len(sites) > 1:
            return None
        inv = c.linked(finance.INVOICE, invoice_id)
        invoices.append(dict(
            name=inv.name, bill=inv.bill_no, due=inv.due_date, statement=info.statement_id,
            currency=inv.party_account_currency or inv.currency, total_currency=inv.currency,
            total=inv.grand_total, balance=inv.outstanding_amount, allocated=str(allocated),
            checks=_issues(inv, allocated, pay.paid_to_account_currency, not pay.docstatus),
            history=[{key: r.get(key) for key in ("state", "owner", "creation", "reviewer", "reviewed_at")}
                     for r in info.history],
            **_chain(inv, info.canteen),
        ))
    # Metadata only. Never infer a reviewer from the latest editor.
    events = frappe.get_all("Comment", filters={"reference_doctype": settlement.PAY,
        "reference_name": pay.name, "comment_type": ("in", ["Submitted", "Workflow"])},
        fields=["creation", "owner", "comment_type"], order_by="creation asc")
    return dict(
        name=pay.name, company=pay.company, canteen=sites.pop(), supplier=pay.party, date=pay.posting_date,
        currency=pay.paid_to_account_currency, amount=pay.received_amount, owner=pay.owner,
        created=pay.creation, submitted=bool(pay.docstatus), events=events, invoices=invoices,
        own=pay.owner == frappe.session.user,
        can_review=not pay.docstatus and pay.owner != frappe.session.user and pay.has_permission("submit"),
    )
