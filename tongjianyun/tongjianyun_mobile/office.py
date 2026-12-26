"""Mobile staffing and settlement use school organization and original accounting documents."""

from datetime import date
import frappe

from tongjianyun.canteen_ops import common as c, finance, reconciliation_tasks as recon
from tongjianyun.tongjianyun_cockpit.access import text
from tongjianyun.tongjianyun_school import organization

from . import access as a, reviews


def personnel(ctx, key):
    data = organization.overview(ctx.co)
    caps = data["rights"]
    is_new = key == "hire"
    c.permission(caps.staff and (caps.hire if is_new else caps.transfer))
    employee = (
        {}
        if is_new
        else next(
            (
                r
                for r in data["employees"]
                if r["id"] == key and r["status"] == "Active"
            ),
            None,
        )
    )
    c.permission(is_new or employee)
    result = dict(
        editor="hire" if is_new else "transfer",
        person=employee,
        depts={r["id"]: r["title"] for r in data["departments"] if not r["disabled"]},
        jobs={r["id"]: r["title"] for r in data["jobs"] if not r["disabled"]}
        if caps.jobs
        else {},
        genders={g: frappe._(g) for g in data.get("genders", [])} if is_new else {},
        today=str(ctx.today),
    )
    result["stamp"] = a.digest(result)
    return result


def change_personnel(ctx, d):
    # Only the two explicit staff actions can reach the school service. Never pass through
    # a caller's user, role, external identity or other staffing options.
    op = d.get("op")
    c.permission(op in ("hire", "transfer") and not ctx.regional)
    key = "hire" if op == "hire" else text(d.get("key"), 140, True)
    view = personnel(ctx, key)
    c.permission(view["editor"] == op)
    c.require(view["stamp"] == d.get("stamp"), "人员或部门已变化，请重新核对。")
    fields = dict(
        action=op, dept=text(d.get("dept"), 140, True), job=text(d.get("job", ""), 140)
    )
    c.require(
        fields["dept"] in view["depts"]
        and (not fields["job"] or fields["job"] in view["jobs"]),
        "请选择本校启用的部门和职务。",
    )
    if op == "hire":
        fields.update(
            name=text(d.get("name"), 60, True),
            gender=text(d.get("gender"), 140, True),
            birth=text(d.get("birth"), 10, True),
            joined=text(d.get("joined"), 10, True),
        )
        c.require(fields["gender"] in view["genders"], "请选择性别。")
    else:
        fields.update(id=key, version=view["person"]["version"])
    name = organization.staffing(ctx.co, fields)
    return dict(
        id=name or key,
        type="Employee",
        state="已建员工档案" if op == "hire" else "已调整任职",
    )


def _groups(ctx, lock=False):
    if not all(
        reviews.accessible(ctx, dt) for dt in (c.STATEMENT, c.RECEIVING, a.PR)
    ) or not frappe.has_permission(c.STATEMENT, "create"):
        return []
    groups = []
    for g in recon.open_groups(ctx.site, ctx.today, lock=lock):
        if not g.lines or not all(
            frappe.has_permission(a.PR, "read", doc=n)
            for n in {r["purchase_receipt"] for r in g.lines}
        ):
            continue
        # Pin the exact eligible quantities and the settlement rule the clerk viewed.
        stamp = a.digest(
            ctx.co,
            ctx.id,
            g.supplier,
            g.start,
            g.end,
            g.policy,
            g.currency,
            sorted(g.lines, key=lambda line: line["receipt_item"]),
        )
        groups.append(
            dict(
                supplier=g.supplier,
                period=f"{g.start} 至 {g.end}",
                currency=g.currency,
                stamp=stamp,
                eligible=bool(g.policy),
                lines=g.lines,
            )
        )
    return groups


def pending(ctx):
    return [
        dict(
            group="待建对账单",
            title=g["supplier"],
            detail=g["period"],
            info=f"{len(g['lines'])} 行 · {g['currency']}",
            state="核对收货" if g["eligible"] else "规则待补",
            open_key="new/" + g["stamp"],
        )
        for g in _groups(ctx)
    ]


def statement(ctx, key, lock=False):
    c.permission(reviews.accessible(ctx, c.STATEMENT))
    if key.startswith("new/"):
        result = next((g for g in _groups(ctx, lock) if g["stamp"] == key[4:]), None)
        c.require(result, "可结算数量或规则已变化，请重新查看待对账清单。")
        return dict(editor="settlement", **result)
    c.permission(key.startswith("bill/"))
    doc = c.linked(c.STATEMENT, key[5:], lock=lock)
    c.permission(doc.company == ctx.co and doc.canteen == ctx.id and doc.docstatus < 2)
    writable = doc.has_permission("write") and not c.restricted_supplier()
    pending, invoices = [], []
    if doc.docstatus == 1 and reviews.accessible(ctx, finance.INVOICE):
        pending, invoices = finance.invoice_sources(doc.items)
        if not (
            writable
            and reviews.accessible(ctx, a.PR)
            and frappe.has_permission(finance.INVOICE, "create")
        ):
            pending = []
        pending = [n for n in pending if frappe.has_permission(a.PR, "read", doc=n)]
    acknowledged = bool(
        doc.supplier_confirmed_at
        or (doc.supplier_statement_no and doc.supplier_response)
    )
    lines = [
        dict(
            id=r.name,
            code=r.item_code,
            quantity=r.quantity,
            price=r.unit_rate,
            net=r.net_value,
            receipt=r.purchase_receipt,
            disputed=bool(r.disputed),
            reason=r.reason or "",
        )
        for r in doc.items
    ]
    view = dict(
        editor="bill",
        name=doc.name,
        version=str(doc.modified),
        supplier=doc.supplier,
        period=f"{doc.from_date} 至 {doc.to_date}",
        currency=doc.currency,
        total=doc.net_total,
        lines=lines,
        pending=pending,
        invoices=invoices,
        state="已复核"
        if doc.docstatus
        else "待园方复核"
        if acknowledged
        else "待供应商确认",
        today=str(ctx.today),
        can_resolve=bool(
            not doc.docstatus and writable and any(r["disputed"] for r in lines)
        ),
    )
    view["stamp"] = a.digest(view)
    return view


def change_funds(ctx, d):
    key = text(d.get("key"), 170, True)
    op = d.get("op")
    c.permission(op in ("reconcile", "resolve", "invoice") and not ctx.regional)
    c.lock_company(ctx.co)
    view = statement(ctx, key, True)
    c.require(d.get("stamp") == view["stamp"], "对账单、权限或凭据已变化，请重新核对。")
    if op == "reconcile":
        c.permission(view["editor"] == "settlement" and view["eligible"])
        first = view["lines"][0]
        name = recon.start_statement(first["purchase_receipt"], first["receipt_item"])
        c.permission(
            frappe.db.exists(c.STATEMENT, dict(ctx.filters, name=name, docstatus=0))
        )
        return dict(
            type=c.STATEMENT, id=name, state="已生成对账草稿", open_key="bill/" + name
        )
    c.permission(view["editor"] == "bill")
    if op == "resolve":
        row = text(d.get("row"), 140, True)
        c.permission(
            view["can_resolve"]
            and any(x["id"] == row and x["disputed"] for x in view["lines"])
        )
        name = finance.resolve_statement_row(
            view["name"], row, text(d.get("note"), 500, True), view["version"]
        )
        return dict(type=c.STATEMENT, id=name, state="已登记核实依据", open_key=key)
    receipt = text(d.get("receipt"), 140, True)
    c.permission(receipt in view["pending"])
    try:
        day = date.fromisoformat(text(d.get("date"), 10, True))
    except ValueError:
        frappe.throw("请核对发票日期。")
    c.require(day <= ctx.today, "发票日期不能晚于今天。")
    name = finance.make_invoice(
        view["name"], receipt, text(d.get("bill_no"), 140, True), str(day)
    )
    return dict(type=finance.INVOICE, id=name, state="已关联采购发票草稿", open_key=key)
