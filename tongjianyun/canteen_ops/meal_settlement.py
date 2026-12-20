"""One outstanding balance per application. Approval never posts or sends a payment."""

import hashlib
import json
from collections import defaultdict

import frappe
from frappe.utils import now_datetime, today

from tongjianyun import business_roles as roles
from tongjianyun.business_admin import allowed_companies
from tongjianyun.canteen_ops import common as c, finance

DT = "Tongjianyun Meal Settlement"
PAY = "Payment Entry"
REF = "Payment Entry Reference"
OPEN = ("待审核", "已通过")
CHANGED = "结算依据已变化，请刷新采购发票后重新核对。"
FIELDS = "name company canteen supplier statement_id invoice_id currency applied_on amount_text baseline_paid state owner creation reviewer reviewed_at modified"


def authority(company):
    user = frappe.session.user
    if user == "Administrator":
        return True, True, True
    assigned = c.roles()
    if (
        user == "Guest"
        or assigned.intersection((*roles.PORTAL_ROLES, *roles.SUPERVISION_ROLES))
        or company not in allowed_companies(user)
    ):
        return False, False, False
    admin = roles.ADMIN in assigned
    return (
        admin or roles.FINANCE in assigned,
        admin or roles.DIRECTOR in assigned,
        admin or roles.CASHIER in assigned,
    )


def applications(names, lock=False):
    grouped = defaultdict(list)
    if not names:
        return grouped
    items = frappe.qb.get_query(
        DT,
        filters={"invoice_id": ("in", sorted(names))},
        fields=FIELDS.split() + ["reason"],
        order_by="creation desc, name desc",
        for_update=lock,
    ).run(as_dict=True)
    for row in items:
        grouped[row.invoice_id].append(row)
    return grouped


def _snapshot(invoice, lock=False):
    c.permission(isinstance(invoice, str) and 0 < len(invoice) <= 140)
    inv = c.linked(finance.INVOICE, invoice, lock=lock)
    apply, review, pay = authority(inv.company)
    if not (apply or review or pay) or inv.docstatus != 1 or inv.is_return:
        return
    parents = set(
        frappe.get_all(
            finance.STATEMENT_ITEM,
            filters={
                "parenttype": c.STATEMENT,
                "parentfield": "items",
                "purchase_invoice": inv.name,
                "docstatus": 1,
                "disputed": 0,
            },
            pluck="parent",
        )
    )
    if len(parents) != 1:
        return
    statement = c.linked(c.STATEMENT, parents.pop())
    site = c.linked(c.CANTEEN, statement.canteen)
    rows = {
        (i.purchase_receipt, i.receipt_item)
        for i in statement.items
        if i.purchase_invoice == inv.name and not i.disputed
    }
    c.permission(
        statement.docstatus == 1
        and not site.disabled
        and site.company == inv.company == statement.company
        and statement.supplier == inv.supplier
        and rows
        and len(rows) == len(inv.items)
        and rows == {(i.purchase_receipt, i.pr_detail) for i in inv.items}
    )
    history = applications([inv.name], lock)[inv.name]
    c.permission(
        all(
            (x.company, x.supplier, x.canteen, x.statement_id)
            == (inv.company, inv.supplier, site.name, statement.name)
            for x in history
        )
    )
    active = next((row for row in history if row.state in OPEN), None)
    currency = frappe.get_cached_value("Company", inv.company, "default_currency")
    balance = c.decimal(inv.outstanding_amount)
    refs = frappe.qb.get_query(
        REF,
        filters={
            "parenttype": PAY,
            "reference_doctype": finance.INVOICE,
            "reference_name": inv.name,
            "docstatus": ("<", 2),
        },
        fields=["parent", "docstatus", "allocated_amount"],
        order_by="name asc",
        for_update=lock,
    ).run(as_dict=True)
    allocated = sum(
        (c.decimal(r.allocated_amount) for r in refs if r.docstatus == 1), c.ZERO
    )
    blocked = ""
    if inv.on_hold:
        blocked = "发票已暂缓付款"
    elif (inv.party_account_currency or inv.currency) != currency:
        blocked = "往来账户为外币，请由财务在原单核对"
    elif balance <= 0:
        blocked = "发票暂无待付余额"
    elif any(r.docstatus == 0 for r in refs):
        blocked = "已有付款草稿，请先核对"
    elif (
        active
        and active.state == "待审核"
        and (
            balance != c.decimal(active.amount_text)
            or allocated != c.decimal(active.baseline_paid)
            or currency != active.currency
        )
    ):
        blocked = CHANGED
    basis = [
        inv.name,
        str(inv.modified),
        str(balance),
        currency,
        statement.name,
        site.name,
        inv.supplier,
        blocked,
        [(r.parent, int(r.docstatus), str(r.allocated_amount)) for r in refs],
        [(r.name, r.state, str(r.modified)) for r in history],
    ]
    token = hashlib.sha256(json.dumps(basis).encode()).hexdigest()
    return frappe._dict(
        invoice_id=inv.name,
        company=inv.company,
        canteen=site.name,
        supplier=inv.supplier,
        statement_id=statement.name,
        currency=currency,
        amount_text=str(balance),
        baseline_paid=str(allocated),
        token=token,
        blocked=blocked,
        history=history,
        active=active,
        can_apply=apply,
        can_review=review,
        can_pay=pay,
    )


def _actions(info):
    x = info.active
    if not x:
        return ["发起结算"] if info.can_apply and not info.blocked else []
    if x.state == "已通过":
        return (
            ["登记付款"]
            if info.can_pay
            and not info.blocked
            and frappe.has_permission(PAY, "create")
            else []
        )
    if x.owner == frappe.session.user:
        return ["撤回"] if info.can_apply else []
    if info.can_review:
        return ["驳回"] if info.blocked else ["审核通过", "驳回"]
    return []


@frappe.whitelist(methods=["GET"])
def preview(invoice):
    s = _snapshot(invoice)
    if not s:
        return
    return dict(
        invoice=s.invoice_id,
        statement=s.statement_id,
        company=s.company,
        canteen=s.canteen,
        supplier=s.supplier,
        amount=s.amount_text,
        currency=s.currency,
        token=s.token,
        blocked=s.blocked,
        actions=_actions(s),
        history=[
            {
                k: r[k]
                for k in (
                    "name",
                    "state",
                    "owner",
                    "creation",
                    "reviewer",
                    "reviewed_at",
                    "amount_text",
                    "currency",
                    "reason",
                )
            }
            for r in s.history
        ],
    )


@frappe.whitelist(methods=["POST"])
def decide(invoice, token, action, reason=""):
    s = _snapshot(invoice, lock=True)
    c.permission(s)
    c.require(s.token == token, CHANGED)
    c.permission(action in _actions(s) and action != "登记付款")
    if action == "发起结算":
        record = frappe.new_doc(DT)
        for key in (
            "company",
            "canteen",
            "supplier",
            "statement_id",
            "invoice_id",
            "currency",
            "amount_text",
            "baseline_paid",
        ):
            record.set(key, s[key])
        record.update(dict(applied_on=today(), state="待审核"))
        record.insert(ignore_permissions=True)
        return record.name
    c.require(
        isinstance(reason, str)
        and len(reason.strip()) <= 300
        and (action == "审核通过" or reason.strip()),
        "驳回或撤回请填写原因，最多 300 字。",
    )
    record = frappe.get_doc(DT, s.active.name, for_update=True)
    c.permission((record.owner == frappe.session.user) == (action == "撤回"))
    c.require(
        record.state == "待审核" and str(record.modified) == str(s.active.modified),
        CHANGED,
    )
    record.update(
        dict(
            state={"撤回": "已撤回", "驳回": "已驳回", "审核通过": "已通过"}[action],
            reviewer=frappe.session.user,
            reviewed_at=now_datetime(),
            reason=reason.strip(),
        )
    )
    record.save(ignore_permissions=True)
    return record.name


def ensure_authorized(inv, requests, allocated=0):
    """Native invoices outside this workflow keep the existing ERPNext process."""
    if not requests:
        return
    request = next((x for x in requests if x.state in OPEN), None)
    c.require(
        request and request.state == "已通过",
        "该发票已进入线上结算，请先由另一位授权人员审核通过。",
    )
    balance = c.decimal(inv.outstanding_amount)
    c.require(
        not inv.on_hold
        and inv.docstatus == 1
        and not inv.is_return
        and inv.company == request.company
        and inv.supplier == request.supplier
        and (inv.party_account_currency or inv.currency) == request.currency
        and c.ZERO <= c.decimal(allocated) <= balance <= c.decimal(request.amount_text),
        CHANGED,
    )


def check_payment(doc, method=None):
    """Check the native submit boundary as well as the quick payment dialog."""
    if (
        doc.payment_type != "Pay"
        or doc.party_type != "Supplier"
        or not frappe.db.table_exists(DT)
    ):
        return
    amounts = defaultdict(lambda: c.ZERO)
    for r in doc.references:
        if r.reference_doctype == finance.INVOICE and r.reference_name:
            amounts[r.reference_name] += c.decimal(r.allocated_amount)
    for name in sorted(amounts):
        inv = frappe.db.get_value(
            finance.INVOICE,
            name,
            [
                "docstatus",
                "company",
                "supplier",
                "currency",
                "party_account_currency",
                "outstanding_amount",
                "is_return",
                "on_hold",
            ],
            as_dict=True,
            for_update=True,
        )
        requests = applications([name], lock=True)[name]
        if not requests:
            continue
        c.require(
            inv and doc.company == inv.company and doc.party == inv.supplier, CHANGED
        )
        ensure_authorized(inv, requests, amounts[name])
        entry = next(x for x in requests if x.state == "已通过")
        paid = frappe.qb.get_query(
            REF,
            filters={
                "parenttype": PAY,
                "reference_doctype": finance.INVOICE,
                "reference_name": name,
                "docstatus": 1,
                "parent": ("!=", doc.name),
            },
            fields=["allocated_amount"],
            for_update=True,
        ).run(as_dict=True)
        previous = sum(
            (c.decimal(r.allocated_amount) for r in paid), c.ZERO
        ) - c.decimal(entry.baseline_paid)
        c.require(
            previous >= 0 and previous + amounts[name] <= c.decimal(entry.amount_text),
            CHANGED,
        )


def pending_task(q, invoice, site, requests, permissions, detail):
    apply, review, pay = permissions
    active = next((x for x in requests if x.state in OPEN), None)
    if active and active.state == "已通过":
        return False
    if active:
        can_review = review and active.owner != q.user
        label = "审核线上结算" if can_review else "等待结算审核"
        detail = f"{active.name} · {detail}"
    elif apply:
        label = "重新发起线上结算" if requests else "发起线上结算"
        can_review = True
    elif pay:
        can_review = False
        label = "等待会计发起结算"
    else:
        return bool(requests)
    q.add(
        ("meal-settlement", invoice.name),
        label,
        dict(
            kind="form",
            doctype=finance.INVOICE,
            name=invoice.name,
            label="查看结算" if not can_review else label,
        ),
        group="buying",
        date=invoice.due_date,
        priority=24,
        waiting=not can_review,
        detail=detail,
    )
    return True
