"""Buyer handoffs. Only create from submitted dispatches assigned to the current buyer."""

from datetime import datetime
import json
import frappe
from frappe.utils import get_datetime
from tongjianyun.canteen_ops import (
    common as c,
    inquiry_board as ib,
    purchasing,
    quote_channels,
    ui,
)
from tongjianyun.tongjianyun_supervision import admission_rules, vendor_scope
from tongjianyun.tongjianyun_cockpit.access import text
from . import access as a, reviews


def allowed(ctx):
    from . import sourcing

    return (
        not ctx.regional
        and (ctx.manager or a.r.BUYER in ctx.roles)
        and sourcing.can_compare(ctx)
        and reviews.accessible(ctx, "Supplier")
        and frappe.has_permission(ib.RFQ, "create")
    )


def _linked(requests):
    return purchasing.native_parents(
        "Request for Quotation Item", "material_request", requests, ib.RFQ
    )


def queue(ctx):
    if not allowed(ctx):
        return []
    pending = []
    handoffs = reviews._list(
        c.DISPATCH,
        dict(ctx.filters, docstatus=1, assigned_to=ctx.actor),
        "name material_request needed_by",
    )
    if not handoffs:
        return []
    names = [r.material_request for r in handoffs]
    linked = set(
        frappe.get_all(
            "Request for Quotation Item",
            filters={
                "parenttype": ib.RFQ,
                "material_request": ["in", names],
                "docstatus": ["<", 2],
            },
            pluck="material_request",
        )
    )
    requests = {
        r.name: r
        for r in reviews._list(
            a.MR,
            dict(
                company=ctx.co,
                docstatus=1,
                name=["in", names],
                material_request_type="Purchase",
            ),
            "name title status custom_meal_superseded_by per_ordered",
        )
    }
    for d in handoffs:
        req = requests.get(d.material_request)
        if (
            not req
            or req.name in linked
            or req.custom_meal_superseded_by
            or req.status in ("Stopped", "Cancelled")
            or (req.per_ordered or 0) >= 100
        ):
            continue
        pending.append(
            dict(
                open_key="dispatch/" + d.name,
                group="待询价",
                title=req.title or req.name,
                detail=f"{d.name} · {req.name}",
                info=f"需用日 {d.needed_by}" if d.needed_by else "",
                state="发起询价",
            )
        )
    return pending


def suppliers(ctx):
    # Both a current local relationship and the original permission to read the supplier are required.
    scoped = [s for s, orgs in vendor_scope.affiliations().items() if ctx.co in orgs]
    if not scoped:
        return {}
    vendors = {
        v.name: v.supplier_name or v.name
        for v in reviews._list(
            "Supplier",
            dict(name=["in", scoped], disabled=0),
            "name supplier_name represents_company",
        )
        if not v.represents_company
    }
    if not vendors:
        return {}
    blocked = admission_rules.unavailable(ctx.co, vendors, ctx.id, ctx.today)
    for link in frappe.get_all(
        vendor_scope.COOP,
        filters=dict(company=ctx.co, supplier=["in", list(vendors)]),
        fields=["supplier", "sites", "stage", "starts_on", "ends_on"],
    ):
        sites = json.loads(link.sites or "[]")
        if vendor_scope.stage(link, ctx.today) != "合作中" or (
            sites and ctx.id not in sites
        ):
            blocked[link.supplier] = "不可用"
    portal = quote_channels.portal_suppliers(set(vendors) - set(blocked))
    return {k: vendors[k] for k in sorted(portal) if k in vendors and k not in blocked}


def prepare(ctx, name, lock=False):
    c.permission(allowed(ctx))
    doc = c.submitted(c.linked(c.DISPATCH, text(name, 140, True), lock=lock))
    c.permission(
        doc.company == ctx.co and doc.canteen == ctx.id and doc.assigned_to == ctx.actor
    )
    req = c.submitted(c.linked(a.MR, doc.material_request, lock=lock))
    c.permission(req.company == ctx.co)
    c.require(not _linked([req.name]), "该下发单已有询价，请刷新采购与配送后打开原单。")
    draft = ui.inquiry_draft(doc.name)
    c.permission(
        draft.company == ctx.co
        and all(r.material_request == req.name for r in draft.items)
    )
    view = dict(
        editor="dispatch",
        name=doc.name,
        request=req.name,
        title=req.title or req.name,
        lines=[
            dict(
                code=r.item_code,
                title=r.item_name or r.item_code,
                qty=r.qty,
                unit=r.uom,
                date=str(r.schedule_date or ""),
            )
            for r in draft.items
        ],
        vendors=suppliers(ctx),
        today=str(ctx.today),
    )
    view["stamp"] = a.digest(view, req.modified, doc.modified)
    return view, draft


def create(ctx, d):
    c.lock_company(ctx.co)
    view, doc = prepare(ctx, d.get("key"), True)
    c.require(
        d.get("stamp") == view["stamp"],
        "采购申请、下发关系或可用供应商已变化，请刷新。",
    )
    vendors = d.get("vendors")
    c.require(
        isinstance(vendors, list)
        and vendors
        and all(isinstance(v, str) and v in view["vendors"] for v in vendors)
        and len(set(vendors)) == len(vendors),
        "请选择可用且不重复的本校供应商。",
    )
    try:
        limit = datetime.fromisoformat(text(d.get("deadline"), 16, True))
    except ValueError:
        frappe.throw("请填写有效的报价截止时间。")
    c.require(limit.tzinfo is None and limit > ctx.now, "报价截止时间需晚于当前时间。")
    doc.transaction_date = ctx.today
    doc.subject = text(d.get("subject"), 140, True)
    doc.set(ib.CUTOFF, limit)
    doc.set("suppliers", [])
    for supplier in vendors:
        doc.append(
            "suppliers",
            dict(
                supplier=supplier, supplier_name=view["vendors"][supplier], send_email=0
            ),
        )
    doc.insert()
    c.require(
        not any(s.send_email for s in doc.suppliers),
        "请在电脑端核对询价中配置的发送方式。",
    )
    return dict(type=ib.RFQ, id=doc.name, state="已创建询价草稿", open_key=doc.name)


def can_open(ctx, doc):
    if (
        doc.docstatus
        or not allowed(ctx)
        or doc.owner != ctx.actor
        or not doc.has_permission("submit")
        or not doc.get(ib.CUTOFF)
        or get_datetime(doc.get(ib.CUTOFF)) <= ctx.now
        or not doc.suppliers
        or any(s.send_email for s in doc.suppliers)
    ):
        return False
    if not frappe.db.exists(
        a.DT,
        dict(
            ctx.filters,
            kind="supply",
            actor=ctx.actor,
            record_type=ib.RFQ,
            reference=doc.name,
        ),
    ):
        return False
    requests = {r.material_request for r in doc.items}
    if len(requests) != 1 or not all(requests) or set(_linked(requests)) != {doc.name}:
        return False
    still_assigned = frappe.db.exists(
        c.DISPATCH,
        dict(
            ctx.filters,
            assigned_to=ctx.actor,
            docstatus=1,
            material_request=next(iter(requests)),
        ),
    )
    return bool(
        still_assigned and {s.supplier for s in doc.suppliers}.issubset(suppliers(ctx))
    )


def release(ctx, card):
    c.permission(card["can_open"])
    doc = c.linked(ib.RFQ, card["name"], "submit", lock=True)
    c.permission(doc.company == ctx.co and can_open(ctx, doc))
    doc.submit()
    return dict(type=ib.RFQ, id=doc.name, state="已开放门户报价", open_key=doc.name)
