"""Only settled, non-disputed receipt lines can be invoiced. Keep invoice posting in Finance."""

from collections import defaultdict

import frappe
from frappe.utils import getdate

from tongjianyun.canteen_ops import common as c
from tongjianyun.canteen_ops import finance

from . import access as a
from . import records


def statement(ctx, name, write=False):
    c.permission("money" in ctx.rights)
    doc = c.linked(c.STATEMENT, a.text(name), "write" if write else "read", lock=write)
    a.scope(ctx, doc.company, doc.canteen)
    c.permission(ctx.vendor == doc.supplier and doc.docstatus != 2)
    return doc


def totals(doc):
    amounts = defaultdict(lambda: c.ZERO)
    for l in doc.items:
        if not l.disputed:
            amounts[l.purchase_receipt] += c.decimal(l.net_value)
    return amounts


def live_invoices(doc):
    return {
        r.purchase_invoice
        for r in doc.items
        if r.purchase_invoice
        and frappe.db.exists(
            a.PI,
            {
                "name": r.purchase_invoice,
                "supplier": doc.supplier,
                "company": doc.company,
                "docstatus": ["<", 2],
            },
        )
    }


def statements(ctx):
    if "money" not in ctx.rights or not frappe.has_permission(c.STATEMENT, "read"):
        return [], [], []
    output = []
    invoices = {}
    payments = []
    for name in frappe.get_list(
        c.STATEMENT,
        filters=dict(
            company=["in", list(ctx.companies)],
            canteen=["in", list(ctx.sites)],
            supplier=ctx.vendor,
            docstatus=["<", 2],
        ),
        pluck="name",
        limit_page_length=0,
    ):
        doc = statement(ctx, name)
        refs = live_invoices(doc)
        stage = (
            "已审核"
            if doc.docstatus
            else "已确认"
            if doc.supplier_confirmed_at
            else "有差异"
            if any(l.disputed for l in doc.items)
            else "待确认"
        )
        shared = dict(site=doc.canteen, co=doc.company, currency=doc.currency)
        charges = totals(doc)
        for l in doc.items:
            if l.purchase_invoice in refs:
                charges.pop(l.purchase_receipt, None)
        output.append(
            dict(
                **shared,
                id=doc.name,
                day=str(doc.to_date),
                start=str(doc.from_date),
                total=doc.net_total,
                version=str(doc.modified),
                stage=stage,
                write=not doc.docstatus and doc.has_permission("write"),
                receipts={r: str(v) for r, v in charges.items() if v > 0}
                if doc.docstatus
                else {},
                lines=[
                    dict(
                        id=l.name,
                        receipt=l.purchase_receipt,
                        code=l.item_code,
                        qty=l.quantity,
                        rate=l.unit_rate,
                        amount=l.net_value,
                        disputed=l.disputed,
                        reason=l.reason,
                        invoice=l.purchase_invoice,
                    )
                    for l in doc.items
                ],
            )
        )
        for inv in refs:
            pi = frappe.get_doc(a.PI, inv)
            if pi.docstatus != 1:
                continue
            invoices[inv] = dict(
                **shared,
                id=inv,
                ref=name,
                number=pi.bill_no,
                day=str(pi.posting_date),
                total=pi.grand_total,
                outstanding=pi.outstanding_amount,
                stage="已结清" if not pi.outstanding_amount else "待结清",
            )
    if invoices:
        links = frappe.get_all(
            "Payment Entry Reference",
            filters=dict(
                reference_doctype=a.PI,
                reference_name=["in", list(invoices)],
                parenttype="Payment Entry",
                docstatus=1,
            ),
            fields=["parent", "reference_name", "allocated_amount"],
        )
        for link in links:
            inv = invoices[link.reference_name]
            pay = frappe.db.get_value(
                "Payment Entry",
                dict(
                    name=link.parent,
                    company=inv["co"],
                    party_type="Supplier",
                    party=ctx.vendor,
                    docstatus=1,
                ),
                ["payment_type", "posting_date"],
                as_dict=True,
            )
            if pay:
                payments.append(
                    dict(
                        id=link.parent,
                        ref=link.reference_name,
                        site=inv["site"],
                        co=inv["co"],
                        day=str(pay.posting_date),
                        total=link.allocated_amount,
                        currency=inv["currency"],
                        stage="已付款" if pay.payment_type == "Pay" else "退款",
                    )
                )
    return output, list(invoices.values()), payments


def reconcile(ctx, d):
    doc = statement(ctx, d["id"], True)
    a.version(doc, d.get("version"))
    if d["op"] == "dispute":
        return finance.dispute_statement_row(
            doc.name, a.text(d["line"]), a.text(d["reason"], 400), d["version"]
        )
    c.require(not any(l.disputed for l in doc.items), "请等学校处理差异后再确认")
    return finance.confirm_statement(doc.name, d["version"])


def check_charge(doc, vendor, data):
    c.permission(doc.docstatus == 1 and doc.supplier == vendor)
    key = data["receipt"]
    c.require(
        key in totals(doc) and c.decimal(data["net"]) == totals(doc)[key],
        "开票不含税金额必须与本次对账净额一致",
    )
    c.require(
        not any(
            l.purchase_receipt == key and l.purchase_invoice in live_invoices(doc)
            for l in doc.items
            if l.purchase_invoice
        ),
        "已关联财务发票，请核对原单",
    )
    c.require(
        not frappe.db.exists(
            a.PI,
            dict(
                company=doc.company,
                supplier=vendor,
                bill_no=data["number"],
                docstatus=["<", 2],
            ),
        ),
        "发票号码已登记",
    )


def upload(ctx, d):
    doc = statement(ctx, d["id"], True)
    a.version(doc, d.get("version"))
    number = a.text(d.get("number"), 80).upper()
    issued = a.day(d.get("issued"))
    c.require(issued <= getdate(), "开票日期不能晚于今天")
    net = a.amount(d.get("net"))
    gross = a.amount(d.get("gross"))
    c.require(gross >= net, "价税合计不得小于不含税金额")
    data = dict(
        receipt=a.text(d.get("receipt")),
        number=number,
        issued=str(issued),
        net=str(net),
        gross=str(gross),
        currency=doc.currency,
    )
    check_charge(doc, ctx.vendor, data)
    others = [
        a.body(r)
        for r in frappe.get_all(
            a.DT,
            filters=dict(supplier=ctx.vendor, kind="bill", stage=["!=", "已退回"]),
            fields=["payload"],
        )
    ]
    c.require(
        not any(
            x["number"] == number
            or x["receipt"] == data["receipt"]
            and x.get("statement") == doc.name
            for x in others
        ),
        "该票号或对账收货单已有发票，请勿重复上传",
    )
    data["statement"] = doc.name
    rec = a.new(
        ctx.vendor,
        "bill",
        number,
        data,
        co=doc.company,
        site=doc.canteen,
        ref=doc.name,
        stage="待审核",
    )
    data.update(records.upload(rec, d.get("file"), d.get("ext")))
    c.require(
        not any(x.get("_digest") == data["_digest"] for x in others), "发票附件已使用"
    )
    rec.payload = a.encode(data)
    rec.save(ignore_permissions=True)
    return rec.name


def review(ctx, row, data, action):
    c.permission(ctx.finance)
    doc = c.linked(c.STATEMENT, row.reference, "write", lock=True)
    c.permission(
        doc.company == ctx.co and doc.canteen == ctx.id and row.supplier == doc.supplier
    )
    if action == "退回":
        return
    check_charge(doc, row.supplier, data)
    if action == "生成发票草稿":
        ref = finance.make_invoice(
            doc.name, data["receipt"], data["number"], data["issued"]
        )
        pi = c.linked(a.PI, ref)
        c.require(
            pi.supplier == row.supplier
            and pi.bill_no == data["number"]
            and pi.currency == data["currency"]
            and abs(c.decimal(pi.net_total) - c.decimal(data["net"]))
            < c.decimal("0.01")
            and abs(c.decimal(pi.grand_total) - c.decimal(data["gross"]))
            < c.decimal("0.01"),
            "财务草稿价税与原件不符，请核对税费设置或退回发票",
        )
        data["invoice"] = ref
