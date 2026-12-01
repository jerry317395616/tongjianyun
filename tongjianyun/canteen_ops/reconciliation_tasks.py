"""Build the finance work queue from accepted, still unsettled purchase receipt lines."""

from datetime import timedelta

import frappe
from frappe.utils import getdate, get_first_day, get_last_day

from tongjianyun.canteen_ops import common, finance


def settlement_period(policy, posting_date, today):
    day = getdate(posting_date)
    if policy.settlement_cycle == "按月":
        start, end = get_first_day(day), get_last_day(day)
    elif policy.settlement_cycle == "按周":
        start = day - timedelta(days=day.weekday())
        end = start + timedelta(days=6)
    else:
        start = end = day
    return max(start, getdate(policy.from_date)), min(end, getdate(policy.to_date), getdate(today))


def open_groups(site, today, supplier=None, *, lock=False):
    if common.restricted_supplier() or not all(frappe.has_permission(dt, perm) for dt, perm in (
        (common.STATEMENT, "create"), (common.RECEIVING, "read"), (finance.RECEIPT, "read")
    )):
        return []
    scope = {"company": site.company, "canteen": site.name, "docstatus": 1, "purchase_receipt": ("is", "set")}
    if supplier:
        scope["supplier"] = supplier
    accepted = common.records(common.RECEIVING, scope, ["purchase_receipt"])
    if not accepted:
        return []
    receipts = common.records(finance.RECEIPT, {"name": ("in", [r.purchase_receipt for r in accepted]),
        "company": site.company, "is_return": 0, "docstatus": 1, "posting_date": ("<=", today)},
        ["name", "supplier", "currency", "posting_date"], order_by="posting_date asc, name asc")
    if not receipts:
        return []
    names = [r.name for r in receipts]
    allocated, disputes = finance.allocated_receipt_lines(names, lock=lock)
    candidates = {r.parent for r in frappe.get_all("Purchase Receipt Item",
        filters={"parenttype": finance.RECEIPT, "parent": ("in", names)}, fields=["name", "parent", "qty"])
        if common.decimal(r.qty) > allocated.get(r.name, common.ZERO)}
    groups, policies = {}, {}
    for receipt in receipts:
        if receipt.name not in candidates:
            continue
        day = getdate(receipt.posting_date)
        if day not in policies:
            policies[day] = common.active_policy(site.name, day, required=False)
        policy = policies[day]
        start, end = settlement_period(policy, day, today) if policy else (day, day)
        separate = receipt.name if policy and policy.settlement_cycle == "按送货验收" else None
        key = (receipt.supplier, receipt.currency, start, end, separate)
        # Use ERPNext's native return mapping, including returns from accepted stock only.
        doc = frappe.get_doc(finance.RECEIPT, receipt.name)
        for row, net_qty in finance.net_receipt_lines(doc).values():
            quantity = net_qty - allocated.get(row.name, common.ZERO)
            if quantity <= 0:
                continue
            group = groups.setdefault(key, frappe._dict(supplier=receipt.supplier, currency=receipt.currency,
                start=start, end=end, policy=policy.name if policy else None, lines=[]))
            group.lines.append(dict(purchase_receipt=doc.name, receipt_item=row.name, item_code=row.item_code,
                                    quantity=float(quantity), item_name=row.item_name or row.item_code, uom=row.uom,
                                    disputed=int(row.name in disputes), reason=disputes.get(row.name)))
    return list(groups.values())


def add_to_queue(q, site):
    for group in open_groups(site, q.today):
        anchor = group.lines[0]
        title = "复核暂缓对账明细" if all(r["disputed"] for r in group.lines) else "为已验收食材对账"
        q.add(("settlement-source", anchor["receipt_item"]),
              title if group.policy else "验收日期缺少对账规则",
              dict(kind="start-statement", receipt=anchor["purchase_receipt"], item=anchor["receipt_item"],
                   label="生成对账草稿" if group.policy else "查看处理方式"),
              group="buying", date=group.end, priority=18,
              detail=f"{group.supplier} · {group.start} 至 {group.end} · {len(group.lines)} 行",
              context={"title": "待对账食材", "rows": [
                  (r["item_name"], f'{r["quantity"]:g} {frappe._(r["uom"])}') for r in group.lines[:4]
              ]})


def invoice_tasks(q, site):
    if common.restricted_supplier() or not frappe.has_permission(common.STATEMENT, "read"):
        return
    can_register = frappe.has_permission(finance.INVOICE, "create") and frappe.has_permission(common.STATEMENT, "write")
    if not can_register and not frappe.has_permission(finance.INVOICE, "submit") and not frappe.has_permission("Payment Entry", "read"):
        return
    docs = common.records(common.STATEMENT, {"company": site.company, "canteen": site.name, "docstatus": 1},
                          ["name", "supplier", "policy", "to_date"])
    if not docs:
        return
    lines = frappe.get_all(finance.STATEMENT_ITEM,
        filters={"parenttype": common.STATEMENT, "parent": ("in", [d.name for d in docs]), "disputed": 0},
        fields=["parent", "purchase_receipt", "purchase_invoice"])
    linked = {r.purchase_invoice for r in lines if r.purchase_invoice}
    active = set(frappe.get_all(finance.INVOICE,
        filters={"name": ("in", list(linked)), "docstatus": ("<", 2)}, pluck="name")) if linked else set()
    if active and frappe.has_permission(finance.INVOICE, "read"):
        from tongjianyun.canteen_ops import supplier_payments

        supplier_payments.add_tasks(q, active, site)
        drafts = common.records(finance.INVOICE, {"name": ("in", list(active)), "docstatus": 0},
                                ["name", "supplier", "bill_no", "bill_date", "owner"])
        for draft in drafts:
            reviewer = frappe.has_permission(finance.INVOICE, "submit", doc=draft.name)
            if reviewer or draft.owner == q.user:
                q.add((finance.INVOICE, draft.name), "复核采购发票" if reviewer else "等待财务复核发票",
                      dict(kind="form", doctype=finance.INVOICE, name=draft.name,
                           label="复核发票" if reviewer else "查看进度"),
                      group="buying", date=draft.bill_date, priority=23, waiting=not reviewer,
                      detail=f"{draft.name} · {draft.supplier} · {draft.bill_no or ''}")
    if not can_register:
        return
    pending = {}
    for row in lines:
        if row.purchase_invoice not in active:
            pending.setdefault(row.parent, set()).add(row.purchase_receipt)
    policies = {r.name: r.cost_center for r in frappe.get_all(common.POLICY,
                filters={"name": ("in", [d.policy for d in docs if d.name in pending])}, fields=["name", "cost_center"])} if pending else {}
    for doc in docs:
        if doc.name not in pending or not frappe.has_permission(common.STATEMENT, "write", doc=doc.name):
            continue
        configured = bool(policies.get(doc.policy))
        q.add(("invoice-source", doc.name), "登记供应商发票" if configured else "核对开票成本中心",
              dict(kind="form", doctype=common.STATEMENT, name=doc.name, label="查看开票明细"),
              group="buying", priority=28, date=doc.to_date,
              detail=f"{doc.name} · {doc.supplier} · {len(pending[doc.name])} 张收货单待开票")


@frappe.whitelist(methods=["POST"])
def start_statement(receipt, item):
    source = common.submitted(common.linked(finance.RECEIPT, receipt))
    common.permission(not common.restricted_supplier() and frappe.has_permission(common.STATEMENT, "create"))
    common.lock_company(source.company)
    common.require(any(r.name == item for r in source.items), "请选择该收货单的食材明细。")
    inspections = common.records(common.RECEIVING, {"purchase_receipt": source.name, "company": source.company,
                                "docstatus": 1}, ["canteen"])
    common.require(inspections, "这张采购收货单尚无可用于对账的合格验收记录。")
    site = common.linked(common.CANTEEN, inspections[0].canteen)
    groups = open_groups(site, getdate(), source.supplier, lock=True)
    for group in groups:
        if not any(r["receipt_item"] == item for r in group.lines):
            continue
        common.require(group.policy, "验收日期没有有效的对账规则。请在「地方采购与财务流程」核对生效日期和对账周期，再回来生成。")
        doc = frappe.new_doc(common.STATEMENT)
        doc.update(dict(company=source.company, canteen=site.name, supplier=source.supplier,
                        currency=group.currency, from_date=group.start, to_date=group.end))
        for r in group.lines:
            doc.append("items", {k: r[k] for k in ("purchase_receipt", "receipt_item", "item_code", "quantity", "disputed", "reason")})
        doc.insert()
        return doc.name
    previous = frappe.qb.get_query(finance.STATEMENT_ITEM, filters={"parenttype": common.STATEMENT,
        "purchase_receipt": source.name, "receipt_item": item, "docstatus": ("<", 2)},
        fields=["parent"], order_by="creation desc, name desc", for_update=True).run(as_dict=True)
    for row in previous:
        statement = frappe.get_doc(common.STATEMENT, row.parent, for_update=True)
        if statement.has_permission("read"):
            return statement.name
    frappe.throw("这笔验收已无待对账数量。请刷新首页查看最新进度。")
