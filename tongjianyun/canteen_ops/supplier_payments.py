"""Hand off supplier invoice payments from the meal workspace to native accounting."""

import frappe
from frappe.utils import getdate

from tongjianyun.canteen_ops import common, finance

PAYMENT = "Payment Entry"
REFERENCE = "Payment Entry Reference"


def draft_references(invoices, lock=False):
    if not invoices:
        return {}
    rows = frappe.qb.get_query(REFERENCE, filters={"parenttype": PAYMENT, "docstatus": 0,
        "reference_doctype": finance.INVOICE, "reference_name": ("in", list(invoices))},
        fields=["parent", "reference_name"], order_by="creation asc, name asc", for_update=lock).run(as_dict=True)
    grouped = {}
    for row in rows:
        grouped.setdefault(row.reference_name, set()).add(row.parent)
    return grouped


def add_tasks(q, active, site):
    if not active or not frappe.has_permission(PAYMENT, "read"):
        return
    invoices = common.records(finance.INVOICE, {"name": ("in", list(active)), "docstatus": 1,
        "company": site.company, "is_return": 0, "outstanding_amount": (">", 0)},
        ["name", "supplier", "due_date", "on_hold", "party_account_currency", "currency", "outstanding_amount"])
    from tongjianyun.canteen_ops import meal_settlement

    drafts = draft_references([r.name for r in invoices])
    requests = meal_settlement.applications([r.name for r in invoices])
    permissions = meal_settlement.authority(site.company)
    can_create = frappe.has_permission(PAYMENT, "create")
    # One draft may reference several invoices. Its earliest outstanding due date wins.
    for invoice in sorted(invoices, key=lambda x: (str(x.due_date or "9999-12-31"), x.name)):
        refs = drafts.get(invoice.name, ())
        money = f"{common.decimal(invoice.outstanding_amount):,f} {invoice.party_account_currency or invoice.currency}"
        detail = f"{invoice.name} · {invoice.supplier} · 发票未结 {money}"
        visible_draft = False
        for name in sorted(refs):
            if not frappe.has_permission(PAYMENT, "read", doc=name):
                continue
            visible_draft = True
            approve = frappe.has_permission(PAYMENT, "submit", doc=name)
            if approve:
                approve = frappe.db.get_value(PAYMENT, name, "owner") != frappe.session.user
            q.add((PAYMENT, name), "复核供应商付款" if approve else "跟进付款草稿",
                  dict(kind="form", doctype=PAYMENT, name=name, label="核对付款单", view="payment-review"),
                  group="accounts", date=invoice.due_date, deadline=True, waiting=not approve,
                  waiting_for="等财务复核", priority=25, detail=f"{name} · {detail}")
        if refs and not visible_draft:
            q.add(("payment-progress", invoice.name), "等待付款草稿复核",
                  dict(kind="form", doctype=finance.INVOICE, name=invoice.name, label="查看发票"),
                  group="accounts", date=invoice.due_date, deadline=True, waiting=True, detail=detail)
        if not refs and not invoice.on_hold and meal_settlement.pending_task(
            q, invoice, site, requests[invoice.name], permissions, detail
        ):
            continue
        if refs or not can_create:
            continue
        held = bool(invoice.on_hold)
        q.add(("supplier-payment", invoice.name), "核对暂缓付款发票" if held else "登记供应商付款",
              dict(kind="form", doctype=finance.INVOICE, name=invoice.name, label="查看发票") if held else
              dict(kind="supplier-payment", invoice=invoice.name, canteen=site.name, label="登记付款"),
              group="accounts", date=invoice.due_date, deadline=True, priority=27, detail=detail)


def payment_source(invoice, canteen, lock=False):
    common.permission(not common.restricted_supplier() and frappe.has_permission(PAYMENT, "create"))
    source = common.submitted(common.linked(finance.INVOICE, invoice, lock=lock))
    site = common.linked(common.CANTEEN, canteen)
    common.require(site.company == source.company and not source.is_return, "请选择本园所已入账的供应商采购发票。")
    parents = frappe.get_all(finance.STATEMENT_ITEM, filters={"parenttype": common.STATEMENT, "docstatus": 1,
                             "purchase_invoice": source.name, "disputed": 0}, pluck="parent")
    common.permission(bool(parents and common.records(common.STATEMENT, {"name": ("in", parents),
                      "company": site.company, "canteen": site.name, "docstatus": 1})), "该发票须来自本食堂有权查看的已复核对账单。")
    from tongjianyun.canteen_ops import meal_settlement

    meal_settlement.ensure_authorized(source, meal_settlement.applications([source.name], lock)[source.name])
    return source


def existing_draft(source, lock=False):
    refs = draft_references([source.name], lock=lock).get(source.name, ())
    for name in sorted(refs):
        doc = frappe.get_doc(PAYMENT, name, for_update=lock)
        if doc.docstatus == 0 and doc.has_permission("read"):
            return name
    common.require(not refs, "这张发票已有付款草稿，请联系办理该单的财务人员。")


def add_report_link(doc, method=None):
    if doc.payment_type != "Pay" or doc.party_type != "Supplier" or common.restricted_supplier():
        return
    invoices = {r.reference_name for r in doc.references if r.reference_doctype == finance.INVOICE}
    if not invoices or not frappe.has_permission(common.STATEMENT, "report") or not frappe.has_permission(common.CANTEEN, "read"):
        return
    parents = frappe.get_all(finance.STATEMENT_ITEM, filters={"parenttype": common.STATEMENT,
        "docstatus": 1, "purchase_invoice": ("in", list(invoices)), "disputed": 0}, pluck="parent")
    if not parents:
        return
    statements = common.records(common.STATEMENT, {"name": ("in", parents), "company": doc.company,
        "supplier": doc.party, "docstatus": 1}, ["canteen", "from_date", "to_date"])
    if not statements or not frappe.get_cached_doc("Report", "Tongjianyun Canteen Supplier Accounts").is_permitted():
        return
    filters = {"company": doc.company, "supplier": doc.party}
    canteens = {s.canteen for s in statements}
    if len(canteens) == 1:
        filters["canteen"] = canteens.pop()
    start, end = min(getdate(s.from_date) for s in statements), max(getdate(s.to_date) for s in statements)
    if (end - start).days <= 731:
        filters.update(from_date=str(start), to_date=str(end))
    doc.set_onload("canteen_settlement", filters)


def payment_mapper(source, reference_date=None):
    from importlib.util import find_spec

    from erpnext.accounts.doctype.payment_entry.payment_entry import get_bank_cash_account, get_payment_entry

    if not find_spec("erpnext.accounts.doctype.payment_entry.record_payment") or frappe.db.get_single_value(
        "Accounts Settings", "make_payment_via_journal_entry"
    ):
        return None, "请从采购发票按本站设置登记付款。"
    if not get_bank_cash_account(source, None):
        return None, "这张发票没有可带入的付款账户。请由财务人员核对本园所的默认银行或现金账户。"
    payment = get_payment_entry(finance.INVOICE, source.name, reference_date=reference_date)
    if (payment.payment_type != "Pay" or not payment.references or payment.taxes or payment.deductions
            or payment.apply_tds or payment.paid_from_account_currency != payment.paid_to_account_currency
            or any(r.payment_request for r in payment.references)):
        return None, "这张发票的付款条件需在原单核对，请查看发票上的收付款操作。"
    return payment, None


@frappe.whitelist(methods=["GET"])
def prepare(invoice, canteen):
    source = payment_source(invoice, canteen)
    draft = existing_draft(source)
    if draft:
        return dict(draft=draft)
    common.require(not source.on_hold and common.decimal(source.outstanding_amount) > 0, "发票已结清或已暂缓付款，请刷新待办。")
    payment, reason = payment_mapper(source)
    if not payment:
        return dict(full_form=True, reason=reason)
    return dict(supplier=source.supplier, company=source.company, currency=payment.paid_to_account_currency,
                outstanding=source.outstanding_amount, account=payment.paid_from, account_type=payment.paid_from_account_type,
                date=str(getdate()), bill_no=source.bill_no)


@frappe.whitelist(methods=["POST"])
def save_draft(invoice, canteen, outstanding, amount, account, posting_date, reference_no=None, reference_date=None):
    source = payment_source(invoice, canteen, lock=True)
    previous = existing_draft(source, lock=True)
    if previous:
        return previous
    balance = common.decimal(source.outstanding_amount)
    common.require(not source.on_hold and balance > 0 and common.decimal(outstanding) == balance,
                   "发票未付余额或暂缓状态已变化，请刷新待办后重新核对。")
    value = common.positive(amount, "请填写大于零的本次付款金额。")
    common.require(value <= balance, "本次付款超过发票未付余额，请核对金额。")
    common.require(posting_date and account, "请选择付款日期和付款账户。")
    bank = common.company_doc(source, "Account", account)
    common.require(not bank.disabled and not bank.is_group and bank.account_type in ("Bank", "Cash"),
                   "请选择园所的有效银行或现金明细账户。")
    if bank.account_type == "Bank":
        common.require(reference_no and reference_date, "银行付款请填写银行凭证号和凭证日期。")
    mapped, reason = payment_mapper(source, reference_date or posting_date)
    common.require(mapped, reason)
    common.require(bank.account_currency == mapped.paid_to_account_currency, "付款账户币种不同，请从采购发票打开完整付款单核对汇率。")
    from erpnext.accounts.doctype.payment_entry.record_payment import RecordPayment

    values = dict(party_amount=float(value), account=bank.name, posting_date=posting_date,
                  reference_no=reference_no, reference_date=reference_date or posting_date)
    draft = RecordPayment(finance.INVOICE, [source.name], values).payment_entry
    common.require(not draft.deductions and sum((common.decimal(r.allocated_amount) for r in draft.references), common.ZERO) == value,
                   "付款条件已有变化，请从发票打开完整付款单核对折扣和分摊。")
    draft.insert()
    return draft.name
