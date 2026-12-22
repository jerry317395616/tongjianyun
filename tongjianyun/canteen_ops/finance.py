import frappe
from frappe.utils import cint, getdate, now_datetime

from tongjianyun.canteen_ops.common import (
    CANTEEN, RECEIVING, STATEMENT, VOUCHER, ZERO, Handler,
    active_policy, attached_file, company_doc, dates, decimal, linked, lock_company, locked_rows, permission,
    positive, records, require, restricted_supplier, submitted, unique_active,
)

RECEIPT, INVOICE, JOURNAL = "Purchase Receipt", "Purchase Invoice", "Journal Entry"
STATEMENT_ITEM = "Tongjianyun Canteen Reconciliation Item"


def amount(value, decimals=2):
    return decimal(value).quantize(decimal(1).scaleb(-decimals))


def active_receipts(company, canteen, supplier, start, end):
    names = [row.purchase_receipt for row in records(RECEIVING, {
        "company": company, "canteen": canteen, "supplier": supplier, "docstatus": 1,
        "purchase_receipt": ("is", "set"),
    }, ["purchase_receipt"])]
    if not names:
        return []
    return [linked(RECEIPT, row.name) for row in records(RECEIPT, {
        "name": ("in", names), "docstatus": 1, "is_return": 0, "posting_date": ("between", [start, end]),
    }, order_by="posting_date asc, name asc")]


def net_receipt_lines(receipt):
    from erpnext.stock.doctype.purchase_receipt.mapper import get_returned_qty_map

    returned_qty = get_returned_qty_map(receipt.name)
    return {row.name: (row, max(ZERO, decimal(row.qty) - abs(decimal(returned_qty.get(row.name)))))
            for row in receipt.items}


def committed_qty(receipt_item, current=None, lock=False):
    filters = {
        "parenttype": STATEMENT, "receipt_item": receipt_item, "docstatus": 1, "disputed": 0,
        "parent": ("!=", current or ""),
    }
    rows = locked_rows(STATEMENT_ITEM, filters, ["quantity"]) if lock else frappe.get_all(
        STATEMENT_ITEM, filters=filters, fields=["quantity"],
    )
    return sum((decimal(row.quantity) for row in rows), ZERO)


def allocated_receipt_lines(receipts, exclude=None, lock=False):
    """Drafts reserve their quantities. Submitted disputes remain open with their explanation."""
    filters = {"parenttype": STATEMENT, "purchase_receipt": ("in", receipts), "docstatus": ("<", 2)}
    if exclude:
        filters["parent"] = ("!=", exclude)
    allocated, disputes = {}, {}
    if receipts:
        query = dict(filters=filters, fields=["receipt_item", "quantity", "docstatus", "disputed", "reason"],
                     order_by="modified asc, name asc")
        rows = (frappe.qb.get_query(STATEMENT_ITEM, for_update=True, **query).run(as_dict=True)
                if lock else frappe.get_all(STATEMENT_ITEM, **query))
        for row in rows:
            key = row.receipt_item
            if row.docstatus == 1 and row.disputed:
                disputes[key] = row.reason
            else:
                allocated[key] = allocated.get(key, ZERO) + decimal(row.quantity)
    return allocated, disputes


def _statement_policy(doc):
    policy = active_policy(doc.canteen, getdate(doc.to_date))
    doc.policy = policy.name
    return policy


def independent_reviewer(doc, policy):
    from tongjianyun.canteen_ops.reviewers import issue

    if doc.is_new() or doc.docstatus == 1:
        message = issue(policy, doc.owner or frappe.session.user)
        require(not message, message)
    if doc.docstatus == 1:
        permission(doc.owner != frappe.session.user, "财务单据不得由制单人自行复核。")


class Statement(Handler):
    def validate(self):
        doc = self.doc
        old = doc.get_doc_before_save()
        if restricted_supplier():
            permission(bool(old and doc.flags.get("supplier_confirming")), "供应商可确认对账结果。")
            return
        dates(doc.from_date, doc.to_date)
        linked("Supplier", doc.supplier)
        require(doc.items, "请通过对账明细预览加入已验收食材。")
        policy = _statement_policy(doc)
        independent_reviewer(doc, policy)
        require(policy.settlement_cycle != "按周" or (getdate(doc.to_date) - getdate(doc.from_date)).days <= 6,
                "本食堂按周对账，单次范围不得超过七天。")
        require(policy.settlement_cycle != "按月" or
                (getdate(doc.from_date).year, getdate(doc.from_date).month) ==
                (getdate(doc.to_date).year, getdate(doc.to_date).month), "本食堂按月对账，日期不得跨月。")
        receipts = {}
        totals = ZERO
        keys = set()
        for row in doc.items:
            if row.purchase_receipt not in receipts:
                receipt = submitted(company_doc(doc, RECEIPT, row.purchase_receipt))
                require(not receipt.is_return and receipt.supplier == doc.supplier and receipt.currency == doc.currency,
                        "对账明细须来自本供应商、同币种的合格收货单。")
                require(getdate(doc.from_date) <= getdate(receipt.posting_date) <= getdate(doc.to_date),
                        "采购收货日期超出对账期间。")
                require(bool(frappe.db.exists(RECEIVING, {"canteen": doc.canteen, "docstatus": 1,
                                                        "purchase_receipt": receipt.name})),
                        "采购收货须对应本食堂的合格验收。")
                receipts[receipt.name] = net_receipt_lines(receipt)
            pair = receipts[row.purchase_receipt].get(row.receipt_item)
            require(pair and row.receipt_item not in keys, "采购收货明细无效或重复。")
            keys.add(row.receipt_item)
            origin, net_qty = pair
            qty = positive(row.quantity)
            require(qty <= net_qty, "对账数量超过扣除退货后的合格数量。")
            if row.disputed:
                require(row.reason, "请填写争议原因。")
            row.item_code = origin.item_code
            row.unit_rate = origin.get("net_rate") if origin.get("net_rate") is not None else origin.rate
            row.net_value = float(amount(decimal(row.unit_rate) * qty, doc.precision("net_total")))
            if not row.disputed:
                totals += decimal(row.net_value)
        doc.net_total = float(totals)
        attached_file(doc, doc.supplier_response)
        # Any changes to a confirmed basis reopen supplier confirmation.
        changed = old and statement_signature(old) != statement_signature(doc)
        doc.supplier_confirmed_at = old.supplier_confirmed_at if old and not changed else None
        if changed and old.supplier_response and doc.supplier_response == old.supplier_response:
            doc.supplier_response = None
            if doc.supplier_statement_no == old.supplier_statement_no:
                doc.supplier_statement_no = None

    def before_submit(self):
        doc = self.doc
        lock_company(doc.company)
        require(not restricted_supplier(), "对账须由校方财务审核。")
        if not doc.supplier_confirmed_at:
            require(doc.supplier_statement_no, "请输入供应商书面确认回执号或请对方在线确认。")
            attached_file(doc, doc.supplier_response, required=True)
        policy = _statement_policy(doc)
        if policy.finance_reviewer:
            permission(frappe.session.user == policy.finance_reviewer, "须由地方流程指定财务审核人提交。")
        if policy.settlement_limit:
            require(decimal(doc.net_total) <= decimal(policy.settlement_limit),
                    "对账金额超过本食堂单批授权限额，请按当地流程复核。")
        require(any(not row.disputed for row in doc.items), "本单无可确认结算的明细。")
        checked = {}
        for row in doc.items:
            if row.disputed:
                continue
            if row.purchase_receipt not in checked:
                receipt = submitted(linked(RECEIPT, row.purchase_receipt, lock=True))
                checked[receipt.name] = net_receipt_lines(receipt)
            _origin, net_qty = checked[row.purchase_receipt][row.receipt_item]
            require(decimal(row.quantity) + committed_qty(row.receipt_item, doc.name, lock=True) <= net_qty,
                    "该验收明细的余额不足，可能已退货或由另一份对账单确认。")

    def before_update_after_submit(self):
        permission(self.doc.flags.get("assigning_invoice"), "只可通过财务办理操作关联发票草稿。")

    def before_cancel(self):
        for invoice in {r.purchase_invoice for r in self.doc.items if r.purchase_invoice}:
            require(frappe.db.get_value(INVOICE, invoice, "docstatus") in (None, 2),
                    "关联采购发票仍有效，请先处理发票或付款。")


def statement_signature(doc):
    return doc.company, doc.canteen, doc.supplier, doc.currency, str(doc.from_date), str(doc.to_date), tuple(
        (row.receipt_item, decimal(row.quantity), cint(row.disputed), row.reason or "", decimal(row.unit_rate), decimal(row.net_value)) for row in doc.items
    )


@frappe.whitelist(methods=["GET"])
def preview_statement(canteen, supplier, from_date, to_date, currency, name=None):
    site = linked(CANTEEN, canteen)
    permission(not restricted_supplier() and frappe.has_permission(STATEMENT, "create"))
    linked("Supplier", supplier)
    dates(from_date, to_date)
    current = linked(STATEMENT, name, "write") if name else None
    if current:
        require(not current.docstatus, "只有草稿可以重新加载验收明细。")
    own_rows = {r.receipt_item: r for r in current.items} if current else {}
    receipts = active_receipts(site.company, site.name, supplier, getdate(from_date), getdate(to_date))
    allocated, disputes = allocated_receipt_lines([r.name for r in receipts], name)
    result = []
    for receipt in receipts:
        if receipt.currency != currency:
            continue
        for row, qty in net_receipt_lines(receipt).values():
            pending = qty - allocated.get(row.name, ZERO)
            existing = own_rows.get(row.name)
            reason = existing.reason if existing else disputes.get(row.name)
            if pending > 0:
                result.append({"purchase_receipt": receipt.name, "receipt_item": row.name, "item_code": row.item_code,
                               "quantity": float(pending), "unit_rate": row.get("net_rate") or row.rate,
                               "disputed": cint(existing.disputed if existing else bool(reason)), "reason": reason})
    return result


def check_viewed_statement(doc, modified):
    require(not modified or str(doc.modified) == str(modified), "对账明细已有更新。请刷新并核对最新数量、金额和争议原因。")


@frappe.whitelist(methods=["POST"])
def dispute_statement_row(name, row_name, reason, modified):
    doc = linked(STATEMENT, name, "write", lock=True)
    permission(restricted_supplier(), "请用本供应商的账号反馈对账差异。")
    from tongjianyun.tongjianyun_supplier.access import enforce
    enforce(doc.supplier, "money")
    require(not doc.docstatus, "该对账单已结束审核，请联系园方财务处理后续差异。")
    row = next((r for r in doc.items if r.name == row_name), None)
    require(row, "请选择本张对账单的食材明细。")
    reason = str(reason or "").strip()
    require(reason, "请说明哪一项数量、单价或凭证需要核对。")
    if row.disputed and row.reason == reason:
        return doc.name
    check_viewed_statement(doc, modified)
    row.disputed, row.reason = 1, reason
    doc.net_total = float(sum((decimal(r.net_value) for r in doc.items if not r.disputed), ZERO))
    doc.supplier_confirmed_at = None
    doc.supplier_statement_no = doc.supplier_response = None
    doc.flags.supplier_confirming = True
    doc.save()
    return doc.name


@frappe.whitelist(methods=["POST"])
def resolve_statement_row(name, row_name, explanation, modified):
    doc = linked(STATEMENT, name, "write", lock=True)
    permission(not restricted_supplier(), "请由园方财务登记核实结果。")
    require(not doc.docstatus, "请在待核对的对账草稿中登记核实结果。")
    row = next((r for r in doc.items if r.name == row_name), None)
    require(row, "请选择本张对账单的食材明细。")
    explanation = str(explanation or "").strip()
    require(explanation, "请写明核对了哪份凭证，以及本行可以结算的依据。")
    entry = f"园方核实：{explanation}"
    if not row.disputed and (row.reason or "").endswith("\n" + entry):
        return doc.name
    check_viewed_statement(doc, modified)
    require(row.disputed, "该行已完成核实，请刷新查看最新结果。")
    row.disputed, row.reason = 0, f"{row.reason}\n{entry}"
    doc.save()
    return doc.name


@frappe.whitelist(methods=["POST"])
def confirm_statement(name, modified=None):
    doc = linked(STATEMENT, name, "write", lock=True)
    permission(restricted_supplier(), "须由本供应商账号确认。")
    from tongjianyun.tongjianyun_supplier.access import enforce
    enforce(doc.supplier, "money")
    require(not doc.docstatus, "须在财务提交前确认。")
    if not doc.supplier_confirmed_at:
        check_viewed_statement(doc, modified)
        require(any(not r.disputed for r in doc.items), "所有明细均有争议。请联系园方财务核对后再确认。")
        doc.flags.supplier_confirming = True
        doc.supplier_confirmed_at = now_datetime()
        doc.save()
    return doc.name


def invoice_setup_message(policy):
    return f"本单使用的「地方采购与财务流程」{policy} 缺少食堂成本中心。请由园方财务负责人核对该规则的成本归属后再登记发票。"


def invoice_sources(rows):
    """Separate receipts still to invoice from links to existing, readable invoices."""
    links = {r.purchase_invoice for r in rows if r.purchase_invoice}
    states = {r.name: r.docstatus for r in frappe.get_all(INVOICE,
        filters={"name": ("in", list(links))}, fields=["name", "docstatus"])} if links else {}
    active = {name for name, status in states.items() if status < 2}
    seen, pending, invoices = set(), [], []
    for row in rows:
        if row.disputed:
            continue
        if row.purchase_invoice in active:
            if row.purchase_invoice not in seen:
                seen.add(row.purchase_invoice)
                if frappe.has_permission(INVOICE, "read", doc=row.purchase_invoice):
                    invoices.append(row.purchase_invoice)
        elif row.purchase_receipt not in pending:
            pending.append(row.purchase_receipt)
    return pending, invoices


@frappe.whitelist(methods=["POST"])
def make_invoice(name, receipt, bill_no, bill_date):
    from erpnext.stock.doctype.purchase_receipt.mapper import make_purchase_invoice

    current = submitted(linked(STATEMENT, name, "write"))
    lock_company(current.company)
    doc = submitted(linked(STATEMENT, name, "write", lock=True))
    permission(not restricted_supplier())
    source = submitted(company_doc(doc, RECEIPT, receipt))
    items = {row.receipt_item: row for row in doc.items if row.purchase_receipt == source.name and not row.disputed}
    require(items, "请选择本对账单有合格结算数量的收货单。")
    previous = {row.purchase_invoice for row in items.values() if row.purchase_invoice
                and frappe.db.get_value(INVOICE, row.purchase_invoice, "docstatus", for_update=True) in (0, 1)}
    if previous:
        require(len(previous) == 1, "对账发票链接存在冲突。")
        return linked(INVOICE, next(iter(previous)), lock=True).name
    policy = frappe.get_doc("Tongjianyun Canteen Policy", doc.policy)
    require(policy.cost_center, invoice_setup_message(doc.policy))
    require(str(bill_no or "").strip() and bill_date and getdate(bill_date) <= getdate(), "请录入供应商发票号码，发票日期不能晚于今天。")
    from tongjianyun.business_admin_scope import mapping_invoice
    target = frappe.new_doc(INVOICE)
    target.company, target.supplier = source.company, source.supplier
    with mapping_invoice(target, source):
        invoice = make_purchase_invoice(source.name, target_doc=target, args={"filtered_children": list(items)})
    permission(invoice is target and invoice.company == doc.company and invoice.supplier == doc.supplier)
    buyer = {row.pr_detail: row for row in invoice.items}
    require(set(buyer) == set(items), "部分明细已开票或已退货，请先处理差异。")
    invoice.bill_no, invoice.bill_date, invoice.update_stock = str(bill_no).strip(), getdate(bill_date), 0
    invoice.set_posting_time = 0
    for key, row in items.items():
        target = buyer[key]
        require(decimal(target.qty) >= decimal(row.quantity), "本次开票数量超过原生待开票数量。")
        target.qty = row.quantity
        target.cost_center = policy.cost_center
        target.project = None
    invoice.project = None
    invoice.flags.canteen_statement = doc.name
    invoice.run_method("calculate_taxes_and_totals")
    invoice.insert()
    for row in items.values():
        row.purchase_invoice = invoice.name
    # Invoice creation uses the clerk's native permissions. The generated document link is
    # the only change to the locked, already approved statement and is recorded in its history.
    doc.flags.assigning_invoice = True
    doc.save(ignore_permissions=True)
    return invoice.name


def check_invoice(invoice, method=None):
    if invoice.is_return or not frappe.db.table_exists(STATEMENT):
        return
    references = {row.purchase_receipt for row in invoice.items if row.get("purchase_receipt")}
    tracked = {receipt for receipt in references if frappe.db.exists(RECEIVING, {
        "purchase_receipt": receipt, "docstatus": 1,
    })}
    from tongjianyun.canteen_ops.purchasing import order_site

    managed = {order for order in {row.purchase_order for row in invoice.items if row.get("purchase_order")}
               if order_site(frappe.get_doc("Purchase Order", order), strict=False)}
    if not tracked and not managed:
        return
    if managed:
        require(all(row.purchase_receipt in tracked for row in invoice.items if row.get("purchase_order") in managed),
                "食堂采购发票须关联合格验收和已核对的收货明细。")
    require(not invoice.update_stock, "通过验收已经完成入库。采购发票须引用验收，不重复更新库存。")
    name = frappe.db.get_value(STATEMENT_ITEM, {"purchase_invoice": invoice.name, "docstatus": 1}, "parent")
    require(name, "请从已确认的供应商对账单生成此采购发票。")
    statement = linked(STATEMENT, name)
    require(invoice.company == statement.company and invoice.supplier == statement.supplier and invoice.currency == statement.currency,
            "发票账套、供应商与币种须与对账一致。")
    current = {row.receipt_item: row for row in statement.items if row.purchase_invoice == invoice.name and not row.disputed}
    require(len(invoice.items) == len(current) and {row.pr_detail for row in invoice.items} == set(current),
            "发票明细须与对账确认结果一致。")
    policy = frappe.get_doc("Tongjianyun Canteen Policy", statement.policy)
    for row in invoice.items:
        origin = current[row.pr_detail]
        require(row.purchase_receipt == origin.purchase_receipt
                and row.item_code == origin.item_code and decimal(row.qty) == decimal(origin.quantity)
                and amount(row.net_rate, statement.precision("net_total")) ==
                amount(origin.unit_rate, statement.precision("net_total"))
                and row.cost_center == policy.cost_center and not row.project,
                "发票数量、单价、来源、成本中心和会计项目须与原对账一致。")


class Voucher(Handler):
    def validate(self):
        doc = self.doc
        require(doc.posting_date and getdate(doc.posting_date) <= getdate(), "拟入账日期不能晚于今天。")
        positive(doc.amount, "凭证金额必须大于零。")
        policy = active_policy(doc.canteen, getdate(doc.posting_date))
        doc.policy = policy.name
        independent_reviewer(doc, policy)
        if doc.financial_project:
            company_doc(doc, "Project", doc.financial_project)
        require(doc.debit_account and doc.credit_account and doc.debit_account != doc.credit_account and policy.cost_center,
                "请配置不同的借贷明细科目与食堂成本中心。")
        currency = linked("Company", doc.company).default_currency
        for account in (doc.debit_account, doc.credit_account):
            source = company_doc(doc, "Account", account)
            require(not source.disabled and not source.is_group and source.account_currency == currency
                    and source.account_type not in ("Receivable", "Payable"),
                    "凭证须使用有效的本位币账户，往来科目应使用对应原生单据。")
        attached_file(doc, doc.evidence)

    def before_submit(self):
        doc = self.doc
        attached_file(doc, doc.evidence, required=True)
        policy = active_policy(doc.canteen, getdate(doc.posting_date))
        if policy.finance_reviewer:
            permission(frappe.session.user == policy.finance_reviewer, "须由指定财务审核人提交。")
        unique_active(doc, {"canteen": doc.canteen, "external_reference": doc.external_reference,
                            "operation": doc.operation}, "同一业务依据已有有效凭证申请。")

    def before_update_after_submit(self):
        permission(self.doc.flags.get("assigning_journal"), "只可通过凭证生成操作关联会计凭证。")

    def before_cancel(self):
        require(not self.doc.journal_entry or frappe.db.get_value(JOURNAL, self.doc.journal_entry, "docstatus") in (None, 2),
                "请先处理已关联会计凭证。")


@frappe.whitelist(methods=["POST"])
def make_journal_entry(name):
    from tongjianyun.business_admin_scope import from_source

    source = submitted(linked(VOUCHER, name, "write", lock=True))
    if source.journal_entry and frappe.db.get_value(JOURNAL, source.journal_entry, "docstatus") in (0, 1):
        return linked(JOURNAL, source.journal_entry).name
    policy = frappe.get_doc("Tongjianyun Canteen Policy", source.policy)
    value = float(decimal(source.amount))
    journal = frappe.get_doc({"doctype": JOURNAL, "voucher_type": "Journal Entry", "company": source.company,
                              "posting_date": source.posting_date, "user_remark": f"{source.operation} {source.name}",
                              "accounts": []})
    for account, debit, credit in ((source.debit_account, value, 0), (source.credit_account, 0, value)):
        journal.append("accounts", {"account": account, "cost_center": policy.cost_center,
                                    "project": source.financial_project,
                                    "debit_in_account_currency": debit, "credit_in_account_currency": credit})
    with from_source(source, "Journal Entry"):
        journal.insert()
    source.flags.assigning_journal = True
    source.journal_entry = journal.name
    source.save()
    return journal.name


def check_journal(journal, method=None):
    if not frappe.db.table_exists(VOUCHER):
        return
    name = frappe.db.get_value(VOUCHER, {"journal_entry": journal.name, "docstatus": 1}, "name")
    if not name:
        return
    source = submitted(linked(VOUCHER, name))
    policy = frappe.get_doc("Tongjianyun Canteen Policy", source.policy)
    require(journal.company == source.company and getdate(journal.posting_date) == getdate(source.posting_date)
            and len(journal.accounts) == 2, "记账凭证须与已审核的食堂资金申请一致。")
    expected = {source.debit_account: (decimal(source.amount), ZERO),
                source.credit_account: (ZERO, decimal(source.amount))}
    for row in journal.accounts:
        require(expected.get(row.account) == (decimal(row.debit_in_account_currency), decimal(row.credit_in_account_currency))
                and row.cost_center == policy.cost_center and (row.project or None) == (source.financial_project or None),
                "凭证金额、科目、成本中心或会计项目须与已审核依据一致。")
