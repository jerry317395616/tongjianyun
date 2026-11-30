"""Trace weekly costs to accepted receipt lines or accepted external meal portions."""
from collections import defaultdict

import frappe
from frappe.utils import getdate

from tongjianyun.canteen_ops import common as c, finance, meal_operations as ops

HANDOVER_FIELD = "custom_tjy_meal_handover"


def install_fields():
    from frappe.custom.doctype.custom_field.custom_field import create_custom_fields

    def field(name, label, kind, after, **values):
        return dict(fieldname=name, label=label, fieldtype=kind, insert_after=after, module="Tongjianyun", **values)

    create_custom_fields({
        c.POLICY: [
            field("custom_tjy_portion_item", "园外供餐服务物料（按份）", "Link", "settlement_cycle", options="Item",
                  description="园外合同使用非库存服务物料，库存单位为份。"),
            field("custom_tjy_portion_rate", "合同每份未税单价（本位币）", "Currency", "custom_tjy_portion_item",
                  depends_on="custom_tjy_portion_item"),
            field("custom_tjy_class_feedback", "本期要求逐班逐餐反馈", "Check", "companion_required", default="0"),
            field("custom_tjy_safety_schedule", "本期检查计划", "Select", "custom_tjy_class_feedback",
                  options="日管控、周排查、月调度\n日管控、周排查\n日管控\n按已登记专项检查",
                  default="日管控、周排查、月调度"),
        ],
        "Purchase Invoice Item": [field(HANDOVER_FIELD, "供餐接收记录", "Link", "purchase_receipt",
                                       options=ops.DELIVERY, no_copy=1)]
    })


def accepted_terms(source):
    policy = c.active_policy(source.canteen, source.service_date, required=False)
    item = policy and policy.get("custom_tjy_portion_item")
    rate = c.decimal(policy.get("custom_tjy_portion_rate") if policy else 0)
    unit = frappe.db.get_value("Item", item, ["stock_uom", "is_stock_item", "disabled"], as_dict=True) if item else None
    if not unit or unit.disabled or unit.is_stock_item or rate <= 0 or unit.stock_uom != "份":
        return None
    return item, rate, unit.stock_uom


def credits_for(originals, fields):
    if not originals:
        return []
    return frappe.get_all("Purchase Invoice Item", filters={"purchase_invoice_item": ("in", list(originals)),
        "parenttype": "Purchase Invoice", "docstatus": 1, "qty": ("<", 0)}, fields=fields, limit_page_length=0)


def invoice_rows(names):
    names = list(names)
    result = defaultdict(list)
    if not names:
        return result
    fields = ["name", "parent", HANDOVER_FIELD, "purchase_invoice_item", "item_code", "qty", "net_rate", "uom"]
    explicit = frappe.get_all("Purchase Invoice Item", filters={HANDOVER_FIELD: ("in", names),
        "parenttype": "Purchase Invoice", "docstatus": 1}, fields=fields, limit_page_length=0)
    owners = {r.name: r[HANDOVER_FIELD] for r in explicit if c.decimal(r.qty) > 0}
    entries = {r.name: r for r in explicit}
    for credit in credits_for(owners, fields):
        # Standard ERPNext debit notes reference their original invoice item.
        credit[HANDOVER_FIELD] = owners[credit.purchase_invoice_item]
        entries[credit.name] = credit
    for line in entries.values():
        result[line[HANDOVER_FIELD]].append(line)
    return result


def confirm_portions(invoice, method=None):
    """Enforce origin, price and unused accepted portions even on direct invoice submission."""
    if invoice.is_return and invoice.return_against:
        for row in invoice.items:
            if row.purchase_invoice_item:
                original = frappe.db.get_value("Purchase Invoice Item", row.purchase_invoice_item,
                                               ["parent", HANDOVER_FIELD], as_dict=True)
                if original and original[HANDOVER_FIELD]:
                    c.require(original.parent == invoice.return_against and
                              row.get(HANDOVER_FIELD) in (None, "", original[HANDOVER_FIELD]),
                              "供餐红冲须引用原发票上的接收记录。")
                    row.set(HANDOVER_FIELD, original[HANDOVER_FIELD])
    if not any(r.get(HANDOVER_FIELD) for r in invoice.items):
        return
    c.lock_company(invoice.company)
    current = defaultdict(lambda: c.ZERO)
    for row in invoice.items:
        name = row.get(HANDOVER_FIELD)
        if not name:
            continue
        src = frappe.get_doc(ops.DELIVERY, name, for_update=True)
        terms = accepted_terms(src)
        c.require(src.docstatus == 1 and src.result == "接收" and src.company == invoice.company
                  and src.supplier == invoice.supplier and getdate(src.service_date) <= getdate(invoice.posting_date),
                  "供餐发票须匹配本供应商、公司和已接收的餐次。")
        c.require(terms and terms == (row.item_code, c.decimal(row.net_rate), row.uom)
                  and invoice.currency == frappe.db.get_value("Company", invoice.company, "default_currency"),
                  "请按接收当天生效的合同服务物料、每份未税单价和本位币开票。")
        current[name] += c.decimal(row.qty)
    past = invoice_rows(current)
    for name, qty in current.items():
        billed = sum((c.decimal(r.qty) for r in past[name] if r.parent != invoice.name), c.ZERO)
        c.require(0 <= billed + qty <= c.decimal(frappe.db.get_value(ops.DELIVERY, name, "portions")),
                  "开票份数应在扣除红冲后的实际接收范围内。")


def receipt_issues(names, bill, paid, trace):
    """Reconcile each receipt item, including split statements and subsequent returns."""
    for name in names:
        receipt = frappe.get_doc("Purchase Receipt", name)
        if receipt.docstatus != 1 or receipt.is_return:
            continue
        for key, (source, net) in finance.net_receipt_lines(receipt).items():
            lines = frappe.get_all(finance.STATEMENT_ITEM, filters={"receipt_item": key, "docstatus": 1,
                "parenttype": c.STATEMENT, "disputed": 0}, fields=["parent", "purchase_invoice", "quantity"])
            total = sum((c.decimal(r.quantity) for r in lines), c.ZERO)
            if total != net:
                bill.append(f"{name} 第 {source.idx} 行应对账 {net}，已确认 {total}")
            expected_invoices = defaultdict(lambda: c.ZERO)
            for row in lines:
                expected_invoices[row.purchase_invoice] += c.decimal(row.quantity)
                trace.add((key, str(net), row.parent, row.purchase_invoice or "", str(row.quantity), str(source.net_rate)))
            for invoice, qty in expected_invoices.items():
                inv = frappe.db.get_value("Purchase Invoice", invoice,
                    ["name", "docstatus", "outstanding_amount", "supplier", "currency", "company"], as_dict=True) if invoice else None
                if not inv or inv.docstatus != 1 or inv.supplier != receipt.supplier or inv.company != receipt.company or inv.currency != receipt.currency:
                    paid.append(f"{name} 第 {source.idx} 行待核实有效采购发票")
                    continue
                fields = ["name", "parent", "qty", "net_rate"]
                match = frappe.get_all("Purchase Invoice Item", filters={"parent": inv.name, "docstatus": 1,
                    "pr_detail": key}, fields=fields)
                credits = credits_for([r.name for r in match], fields)
                booked = sum((c.decimal(r.qty) for r in match + credits), c.ZERO)
                if booked != qty or any(c.decimal(r.net_rate) != c.decimal(source.net_rate) for r in match + credits):
                    paid.append(f"{name} 第 {source.idx} 行开票净数量或单价待核对")
                for credit in credits:
                    trace.add((key, credit.name, str(credit.qty), str(credit.net_rate)))
                    if c.decimal(frappe.db.get_value("Purchase Invoice", credit.parent, "outstanding_amount")) != 0:
                        paid.append(f"{credit.parent} 红冲款项待结清")
                if c.decimal(inv.outstanding_amount) != 0:
                    paid.append(f"{inv.name} 尚有未结款项")


def external_issues(sources, bill, paid, trace):
    invoices = invoice_rows(s.name for s in sources)
    currency_cache = {}
    for src in sources:
        terms = accepted_terms(src)
        if not terms:
            bill.append(f"{src.service_date} {src.meal_type} 缺少有效的按份合同价格")
            continue
        if src.company not in currency_cache:
            currency_cache[src.company] = frappe.db.get_value("Company", src.company, "default_currency")
        billed = c.ZERO
        for line in invoices[src.name]:
            inv = frappe.get_doc("Purchase Invoice", line.parent)
            if (inv.docstatus != 1 or inv.supplier != src.supplier or inv.company != src.company
                    or inv.currency != currency_cache[src.company] or terms != (line.item_code, c.decimal(line.net_rate), line.uom)):
                bill.append(f"{src.service_date} {src.meal_type} 发票与合同不符")
                continue
            trace.add((src.name, inv.name, line.name, str(line.qty), str(line.net_rate), line.uom))
            billed += c.decimal(line.qty)
            if c.decimal(inv.outstanding_amount) != 0:
                paid.append(f"{inv.name} 尚有未结款项")
        if billed != c.decimal(src.portions):
            bill.append(f"{src.service_date} {src.meal_type} 已接收 {src.portions} 份，已开票 {billed} 份")


@frappe.whitelist(methods=["POST"])
def external_invoice(name):
    """Return an unsaved normal ERPNext invoice, with one outstanding line per accepted handover."""
    from tongjianyun.canteen_ops.service_flow import SERVICE, site_for_user, weekly_links

    parent = c.linked(SERVICE, name)
    site = site_for_user(parent.canteen)
    c.permission(site.company == parent.company and site.service_mode == "园外供餐"
                 and frappe.has_permission("Purchase Invoice", "create"))
    sources = weekly_links(site, getdate(parent.week_start))[ops.DELIVERY]
    billed = invoice_rows(sources)
    invoice = frappe.new_doc("Purchase Invoice")
    invoice.company, invoice.supplier = site.company, site.service_supplier
    invoice.currency = frappe.db.get_value("Company", site.company, "default_currency")
    for key in sources:
        src = c.linked(ops.DELIVERY, key)
        if src.docstatus != 1 or src.result != "接收":
            continue
        qty = c.decimal(src.portions) - sum((c.decimal(r.qty) for r in billed[key]), c.ZERO)
        if qty <= 0:
            continue
        terms = accepted_terms(src)
        c.require(terms and src.supplier == site.service_supplier, "请核对供餐单位和每个接收日适用的按份合同价格。")
        item, rate, uom = terms
        invoice.append("items", dict(item_code=item, qty=qty, rate=rate, uom=uom, **{HANDOVER_FIELD: key}))
    c.require(invoice.items, "本周没有待开票的已接收份数。")
    invoice.run_method("set_missing_values")
    invoice.run_method("calculate_taxes_and_totals")
    return invoice.as_dict()
