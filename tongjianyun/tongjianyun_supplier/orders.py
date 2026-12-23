"""Read the native order/receipt chain. Only the open order balance can become new delivery rows."""

from collections import defaultdict
from contextvars import ContextVar

import frappe

from tongjianyun.canteen_ops import common as c
from tongjianyun.canteen_ops import purchasing as p

from . import access as a

_PLAN = ContextVar("tjy_supplier_plan", default=None)


def supplier_order(ctx, name, *, lock=False):
    name = a.text(name)
    company = frappe.db.get_value(
        a.PO, dict(name=name, supplier=ctx.vendor, docstatus=["in", [1, 2]]), "company"
    )
    a.scope(ctx, company)
    if lock:
        c.lock_company(company)
    doc = frappe.get_doc(a.PO, name, for_update=lock)
    c.permission(
        doc.supplier == ctx.vendor
        and doc.company == company
        and doc.docstatus in (1, 2)
    )
    site = p.order_site(doc, strict=lock)
    c.permission(site)
    a.scope(ctx, company, site, lock)
    if lock:
        c.require(
            doc.docstatus == 1 and doc.status not in p.FINAL_ORDER_STATES,
            "订单已暂停或办结",
        )
    return doc, site


def source_sites(ctx, headers):
    ids = [h.name for h in headers]
    if not ids:
        return {}
    by_order = defaultdict(set)
    for l in frappe.get_all(
        "Purchase Order Item",
        filters=dict(parenttype=a.PO, parent=["in", ids]),
        fields=["parent", "material_request"],
    ):
        by_order[l.parent].add(l.material_request)
    requests = set().union(*by_order.values()) - {None, ""}
    sites = defaultdict(set)
    if requests:
        for d in frappe.get_all(
            c.DISPATCH,
            filters=dict(
                material_request=["in", list(requests)],
                docstatus=1,
                company=["in", list(ctx.companies)],
            ),
            fields=["company", "material_request", "canteen"],
        ):
            sites[(d.company, d.material_request)].add(d.canteen)
    out = {}
    for h in headers:
        groups = [sites[h.company, k] for k in by_order[h.name]]
        if not groups or not all(groups):
            continue
        matches = set().union(*groups)
        if len(matches) != 1:
            continue
        site = matches.pop()
        if site in ctx.sites and ctx.sites[site].company == h.company:
            out[h.name] = site
    return out


def pricing(ctx):
    return bool(ctx.rights.intersection({"quote", "money"}))


def purchase_lines(doc, visible):
    return [
        dict(
            id=r.name,
            code=r.item_code,
            title=r.item_name or r.item_code,
            unit=r.uom,
            qty=r.qty,
            due=str(r.schedule_date or doc.schedule_date),
            received=r.received_qty or 0,
            **(dict(rate=r.rate, amount=r.amount) if visible else {}),
        )
        for r in doc.items
    ]


def snapshot(ctx):
    heads = frappe.get_all(
        a.PO,
        filters=dict(
            company=["in", list(ctx.companies)],
            supplier=ctx.vendor,
            docstatus=["in", [1, 2]],
        ),
        fields="name company docstatus currency grand_total status transaction_date schedule_date modified per_received".split(),
        order_by="transaction_date desc,name desc",
    )
    sites = source_sites(ctx, heads)
    money = pricing(ctx)
    if not sites:
        return [], []
    batches = (
        frappe.get_list(
            c.DELIVERY,
            filters=dict(
                supplier=ctx.vendor,
                purchase_order=["in", list(sites)],
                docstatus=["<", 2],
            ),
            fields="name purchase_order company canteen expected_on progress modified progress_at".split(),
            order_by="expected_on,name",
            limit_page_length=0,
        )
        if frappe.has_permission(c.DELIVERY, "read")
        else []
    )
    ids = [b.name for b in batches]
    inspections = (
        {
            d.delivery: d
            for d in frappe.get_all(
                c.RECEIVING,
                filters=dict(
                    delivery=["in", ids], supplier=ctx.vendor, docstatus=["<", 2]
                ),
                fields="name delivery company canteen docstatus".split(),
            )
        }
        if ids
        else {}
    )
    result, deliveries = [], []
    by_order = defaultdict(list)
    for b in batches:
        if (
            b.canteen != sites[b.purchase_order]
            or b.company != ctx.sites[b.canteen].company
        ):
            continue
        r = inspections.get(b.name)
        if r and (r.company != b.company or r.canteen != b.canteen):
            continue
        row = dict(
            id=b.name,
            order=b.purchase_order,
            co=b.company,
            site=b.canteen,
            day=str(b.expected_on),
            version=str(b.modified),
            stage=("已验收" if r.docstatus else "验收中") if r else b.progress,
            updated=str(b.progress_at or "")[:16],
        )
        deliveries.append(row)
        by_order[b.purchase_order].append(row)
    blocked = set(
        frappe.get_all(
            a.DT,
            filters=dict(
                supplier=ctx.vendor, kind="change", stage=["in", ["待审核", "待换单"]]
            ),
            pluck="reference",
        )
    )
    for h in heads:
        if h.name not in sites:
            continue
        bs = by_order[h.name]
        pending = any(b["stage"] == "待接单" for b in bs)
        accepted = any(b["stage"] not in ("待接单", "拒接") for b in bs)
        status = {"Closed": "已关闭", "Completed": "已完成", "On Hold": "已暂停"}.get(
            h.status
        )
        if h.docstatus == 2:
            status = "已取消"
            accepted = False
        if not status and h.name in blocked:
            status = "调价处理中"
        live = not status and (h.per_received or 0) < 100
        can = live and "accept" in ctx.rights
        accept_day = min((b["day"] for b in bs if b["stage"] == "待接单"), default=str(h.schedule_date or ""))
        supplement = False
        if can and accepted and not pending:
            doc = frappe.get_doc(a.PO, h.name)
            drafts = [b["id"] for b in bs if b["stage"] in ("已接单", "备货", "分拣")]
            _, balance = p.dispatch_balance(list(p.remaining_delivery_items(doc)), h.schedule_date, drafts)
            can = bool(balance)
            if can:
                accept_day = str(p.first_delivery_date(balance, h.schedule_date))
                supplement = bool(drafts)
        state = status or (
            "已收齐" if not live else "待接单" if pending or not accepted else "履约中"
        )
        result.append(
            dict(
                id=h.name,
                site=sites[h.name],
                co=h.company,
                day=str(h.transaction_date),
                due=str(h.schedule_date),
                stage=state,
                accepted=accepted,
                canAccept=can,
                accept_day=accept_day if can else None,
                supplement=supplement,
                overdue=bool(can and accept_day and accept_day < str(ctx.today)),
                canChange=live
                and not h.per_received
                and "quote" in ctx.rights
                and not any(
                    x["stage"] in ("配送", "到货", "验收中", "已验收") for x in bs
                ),
                version=str(h.modified),
                percent=h.per_received or 0,
                **(dict(currency=h.currency, total=h.grand_total) if money else {}),
            )
        )
    return result, deliveries


def detail(ctx, name):
    doc, site = supplier_order(ctx, name)
    return dict(
        id=doc.name,
        site=site,
        co=doc.company,
        lines=purchase_lines(doc, pricing(ctx)),
        version=str(doc.modified),
    )


def fulfilment(ctx):
    """Use accepted quantities for quality and posted receipts/returns for money."""
    results, ledger = [], []
    if not ctx.sites:
        return results, ledger
    proof = {}
    for h in frappe.get_all(
        c.RECEIVING,
        filters=dict(
            supplier=ctx.vendor,
            company=["in", list(ctx.companies)],
            canteen=["in", list(ctx.sites)],
            docstatus=1,
        ),
        fields="name company canteen delivery purchase_receipt modified".split(),
        order_by="modified desc",
    ):
        if ctx.sites[h.canteen].company != h.company:
            continue
        if h.purchase_receipt:
            proof[h.purchase_receipt] = h
        doc = frappe.get_doc(c.RECEIVING, h.name)
        results.append(
            dict(
                id=h.name,
                co=h.company,
                site=h.canteen,
                day=str(doc.arrived_at or h.modified)[:10],
                batch=h.delivery,
                receipt=h.purchase_receipt,
                stage="有拒收" if any(l.rejected_qty for l in doc.items) else "已验收",
                lines=[
                    dict(
                        code=l.item_code,
                        unit=l.uom,
                        expected=l.expected_qty,
                        qty=l.accepted_qty,
                        rejected=l.rejected_qty,
                        reason=l.reason,
                    )
                    for l in doc.items
                ],
            )
        )
    if not proof:
        return results, ledger
    money = pricing(ctx)
    for h in frappe.get_all(
        a.PR,
        filters=dict(
            supplier=ctx.vendor, company=["in", list(ctx.companies)], docstatus=1
        ),
        or_filters=dict(name=["in", list(proof)], return_against=["in", list(proof)]),
        fields="name company posting_date return_against is_return currency".split(),
        order_by="posting_date desc",
    ):
        d = proof.get(h.return_against if h.is_return else h.name)
        if not d or d.company != h.company:
            continue
        for line in frappe.get_doc(a.PR, h.name).items:
            ledger.append(
                dict(
                    id=h.name,
                    co=h.company,
                    site=d.canteen,
                    day=str(h.posting_date),
                    stage="退货" if h.is_return else "入库",
                    batch=d.delivery,
                    order=line.purchase_order,
                    code=line.item_code,
                    title=line.item_name or line.item_code,
                    qty=line.qty,
                    unit=line.uom,
                    **(
                        dict(
                            rate=line.net_rate,
                            amount=line.net_amount,
                            currency=h.currency,
                        )
                        if money
                        else {}
                    ),
                )
            )
    return results, ledger


def accept(ctx, selection):
    c.permission("accept" in ctx.rights and frappe.has_permission(c.DELIVERY, "write"))
    c.require(
        isinstance(selection, list) and 1 <= len(selection) <= 40,
        "每次请选 1 至 40 张订单",
    )
    out = []
    for item in sorted(selection, key=lambda x: x["id"]):
        order, site = supplier_order(ctx, item["id"], lock=True)
        a.version(order, item.get("version"))
        c.require(
            not frappe.db.exists(
                a.DT,
                dict(
                    supplier=ctx.vendor,
                    reference=order.name,
                    kind="change",
                    stage=["in", ["待审核", "待换单"]],
                ),
            ),
            "存在待处理的订单变更，请先核对",
        )
        drafts = frappe.get_all(
            c.DELIVERY,
            filters=dict(
                purchase_order=order.name, docstatus=0, progress=["!=", "拒接"]
            ),
            fields=["name", "progress"],
        )
        rescheduled = {}
        pending = [r.name for r in drafts if r.progress == "待接单"]
        if not pending:
            _, remaining = p.dispatch_balance(
                list(p.remaining_delivery_items(order)), order.schedule_date, [r.name for r in drafts]
            )
            c.require(remaining, "已安排所有待收食材，请刷新")
            if drafts:
                # Other accepted days remain intact. Only pick up the first shortage.
                _, remaining = p.next_delivery(remaining, order.schedule_date)
            while remaining:
                expected, lines = p.next_delivery(remaining, order.schedule_date)
                doc = frappe.get_doc(
                    dict(
                        doctype=c.DELIVERY,
                        company=order.company,
                        supplier=ctx.vendor,
                        purchase_order=order.name,
                        canteen=site,
                        expected_on=p.delivery_date(expected, item.get("agreed_day")),
                        package_reference=order.name,
                    )
                )
                for line, n in lines:
                    doc.append(
                        "items",
                        dict(
                            order_item=line.name,
                            item_code=line.item_code,
                            uom=line.uom,
                            quantity=float(n),
                        ),
                    )
                token = _PLAN.set(doc)
                try:
                    doc.insert(ignore_permissions=True)
                finally:
                    _PLAN.reset(token)
                if str(doc.expected_on) != str(expected):
                    rescheduled[doc.name] = [str(expected), str(doc.expected_on)]
                pending.append(doc.name)
                assigned = {l.name for l, _ in lines}
                remaining = [(l, q) for l, q in remaining if l.name not in assigned]
        for name in pending:
            b = c.linked(c.DELIVERY, name, "write", lock=True)
            c.permission(
                b.supplier == ctx.vendor
                and b.company == order.company
                and b.canteen == site
                and b.progress == "待接单"
            )
            if b.expected_on and str(b.expected_on) < str(ctx.today):
                rescheduled[name] = [str(b.expected_on), str(item.get("agreed_day"))]
            p.advance_delivery(name, "已接单", agreed_day=item.get("agreed_day"))
            out.append(name)
        a.new(
            ctx.vendor,
            "accepted",
            order.name,
            dict(batches=pending, rescheduled=rescheduled),
            co=order.company,
            site=site,
            ref=order.name,
            stage="已接单",
        )
    return dict(id=out[0], message=f"接单成功，共 {len(out)} 批")


def request(ctx, d):
    kind = d["kind"]
    doc, site = supplier_order(ctx, d["order"], lock=kind == "change")
    a.version(doc, d.get("version"))
    c.require(doc.docstatus == 1, "原单已取消，仅供查阅")
    reason = a.text(d.get("reason"), 500)
    data = dict(reason=reason)
    if kind == "change":
        c.permission("quote" in ctx.rights)
        row = next((l for l in doc.items if l.name == d.get("line")), None)
        c.require(
            row
            and not doc.per_received
            and not frappe.db.exists(
                c.DELIVERY, dict(purchase_order=doc.name, docstatus=1)
            ),
            "已发货或收货订单不能调价",
        )
        rate = a.amount(d.get("rate"))
        c.require(
            rate != c.decimal(row.rate)
            and not frappe.db.exists(
                a.DT,
                dict(
                    supplier=ctx.vendor,
                    reference=doc.name,
                    kind=kind,
                    stage=["in", ["待审核", "待换单"]],
                ),
            ),
            "价格未变或已有待处理申请",
        )
        data.update(
            item=row.item_code,
            title=row.item_name,
            unit=row.uom,
            line=row.name,
            old=row.rate,
            rate=str(rate),
            currency=doc.currency,
            version=str(doc.modified),
        )
    return a.new(
        ctx.vendor,
        kind,
        doc.name,
        data,
        co=doc.company,
        site=site,
        ref=doc.name,
        stage="待审核",
    ).name
