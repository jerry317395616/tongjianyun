"""Supplier and school endpoints intentionally use different principals."""

import frappe
from frappe.utils import now_datetime

from tongjianyun import meal_supplier_portal as old
from tongjianyun.canteen_ops import common as c
from tongjianyun.tongjianyun_supervision import directory

from . import access as a
from . import finance, orders, records


@frappe.whitelist(methods=["GET"])
def overview(supplier):
    ctx = a.portal(supplier)
    purchase, delivery = orders.snapshot(ctx)
    inspected, ledger = orders.fulfilment(ctx)
    statements, invoices, payments = finance.statements(ctx)
    kinds = records.visible(ctx)
    own = list(records.package_rows(ctx, a.rows(ctx, kinds)))
    pending = (
        len(old.dashboard(ctx.vendor, "work")["pending"])
        if "quote" in ctx.rights
        else 0
    )
    return dict(
        now=str(now_datetime())[:19],
        today=str(ctx.today),
        rights=sorted(ctx.rights),
        job=ctx.job,
        sites={
            k: dict(title=v.canteen_name or k, co=v.company)
            for k, v in ctx.sites.items()
        },
        companies=sorted(ctx.companies),
        orders=purchase,
        deliveries=delivery,
        inspected=inspected,
        ledger=ledger,
        statements=statements,
        invoices=invoices,
        payments=payments,
        records=own,
        labels=a.LABELS,
        fields=records.FIELDS,
        pending=pending,
        team=records.accounts(supplier) if "team" in ctx.rights else [],
        jobs=[x for x in a.JOBS if x != "供应商管理员"],
    )


@frappe.whitelist(methods=["GET"])
def details(supplier, selection):
    ctx = a.portal(supplier, "orders")
    ids = frappe.parse_json(selection)
    c.require(isinstance(ids, list) and 0 < len(ids) <= 50, "每批读取 1 至 50 张订单")
    return [orders.detail(ctx, k) for k in ids]


@frappe.whitelist(methods=["GET"])
def catalog(supplier):
    a.portal(supplier, "quote")
    return records.catalog()


@frappe.whitelist(methods=["GET"])
def lots(supplier):
    ctx = a.portal(supplier, "pack")
    out = []
    assigned = records.defaultdict_qty(ctx)
    for batch in orders.snapshot(ctx)[1]:
        if batch["stage"] not in ("已接单", "备货", "分拣"):
            continue
        doc = c.linked(c.DELIVERY, batch["id"], "write")
        a.scope(ctx, doc.company, doc.canteen)
        c.permission(doc.supplier == supplier)
        for l in doc.items:
            lot = l.lot_number or l.receipt_trace_no
            remaining = c.decimal(l.quantity) - assigned[l.name]
            if (
                lot
                and l.manufactured_on
                and l.expires_on
                and remaining > 0
                and a.day(str(l.expires_on)) >= ctx.today
            ):
                out.append(
                    dict(
                        batch=doc.name,
                        version=str(doc.modified),
                        co=doc.company,
                        site=doc.canteen,
                        lot=lot,
                        code=l.item_code,
                        unit=l.uom,
                        qty=float(remaining),
                        line=l.name,
                        made=str(l.manufactured_on),
                        expires=str(l.expires_on),
                    )
                )
    return out


@frappe.whitelist(methods=["POST"])
def act(supplier, data):
    d = directory._object(data)
    a.locked()
    ctx = a.portal(supplier)
    op = a.text(d.get("op"))
    if op == "accept":
        return orders.accept(ctx, d.get("selection"))
    if op == "case":
        c.require(d.get("kind") in ("change", "support"), "请选择业务类型")
        key = orders.request(ctx, d)
    elif op == "assign":
        key = records.assign(ctx.vendor, d)
    elif op == "profile":
        key = records.profile(ctx, d)
    elif op == "pack":
        key = records.pack(ctx, d)
    elif op == "void":
        key = records.void_pack(ctx, d)
    elif op in ("confirm", "dispute"):
        key = finance.reconcile(ctx, d)
    elif op == "upload":
        key = finance.upload(ctx, d)
    elif op == "file":
        doc = a.record(ctx.vendor, d.get("id"))
        a.check_row(ctx, doc)
        c.permission(doc.kind in records.visible(ctx))
        return records.download(doc)
    elif op == "withdraw":
        row = a.record(ctx.vendor, d["id"], lock=True)
        a.check_row(ctx, row)
        c.permission(
            row.actor == ctx.actor
            and row.kind in ("change", "support")
            and records.PRIV[row.kind] in ctx.rights
        )
        a.version(row, d.get("version"))
        c.require(row.stage == "待审核", "已受理的申请不能撤回")
        key = a.revise(row, a.body(row), "已撤回").name
    else:
        frappe.throw("不支持的办理操作")
    return dict(id=key, message="已办理")


@frappe.whitelist(methods=["GET"])
def options():
    schools = a.reviewers()
    c.permission(schools)
    return schools


def decisions(ctx, doc):
    if doc.kind == "bill" and ctx.finance:
        if doc.stage == "待审核":
            return ["审核通过", "退回"]
        if doc.stage == "已核验":
            return ["生成发票草稿", "退回"]
    if ctx.buy and doc.kind == "change":
        if doc.stage == "待审核":
            return ["同意换单", "退回"]
        if doc.stage == "待换单":
            return ["关联新订单", "退回"]
    if ctx.buy and doc.kind == "support" and doc.stage == "待审核":
        return ["已解决", "退回"]
    return []


def entries(ctx):
    kinds = (["bill"] if ctx.finance else []) + (
        ["change", "support"] if ctx.buy else []
    )
    if not kinds:
        return []
    out = []
    for row in frappe.get_all(
        a.DT,
        filters=dict(ctx.filters, kind=["in", kinds]),
        fields="name supplier company canteen kind title stage reference business_day payload history modified".split(),
        order_by="modified desc",
    ):
        if not frappe.has_permission(
            c.STATEMENT if row.kind == "bill" else a.PO, "read", doc=row.reference
        ):
            continue
        out.append(dict(records.describe(row), actions=decisions(ctx, row)))
    return out


@frappe.whitelist(methods=["GET"])
def school_board(company, canteen, vendor=""):
    ctx = a.school_context(company, canteen)
    team = []
    vendors = {}
    if ctx.admin:
        vendors = {
            x.name: x.supplier_name or x.name
            for x in frappe.get_all(
                "Supplier", filters=dict(disabled=0), fields=["name", "supplier_name"]
            )
            if frappe.db.exists(
                "Portal User",
                dict(parenttype="Supplier", parent=x.name, parentfield="portal_users"),
            )
        }
        if vendor:
            c.permission(isinstance(vendor, str) and vendor in vendors)
            team = records.accounts(vendor)
    return dict(
        rows=entries(ctx),
        vendors=vendors,
        team=team,
        jobs=list(a.JOBS),
        labels=a.LABELS,
    )


def decision(ctx, row, d):
    c.permission(
        row.company == ctx.co
        and row.canteen == ctx.id
        and row.actor != frappe.session.user
    )
    a.version(row, d.get("version"))
    action = a.text(d.get("op"))
    c.permission(action in decisions(ctx, row))
    note = a.text(d.get("note"), 300)
    data = a.body(row)
    if row.kind == "bill":
        finance.review(ctx, row, data, action)
    else:
        order = c.linked(a.PO, row.reference, "read", lock=True)
        c.permission(order.supplier == row.supplier and order.company == ctx.co)
        if action == "同意换单":
            c.require(
                order.docstatus == 1
                and not order.per_received
                and not frappe.db.exists(
                    c.DELIVERY, dict(purchase_order=order.name, docstatus=1)
                ),
                "已发货或收货订单不能调价",
            )
            a.version(order, data["version"])
            data["reviewer"] = frappe.session.user
        if action == "关联新订单":
            c.require(
                order.docstatus == 2 or order.status == "Closed",
                "先按原有采购审批流程关闭或撤销原单",
            )
            new = c.linked(a.PO, a.text(d.get("replacement")))
            c.require(
                new.docstatus == 1
                and new.name != order.name
                and new.company == ctx.co
                and new.supplier == row.supplier
                and new.currency == data["currency"]
                and orders.p.order_site(new) == ctx.id
                and any(
                    x.item_code == data["item"]
                    and x.uom == data["unit"]
                    and c.decimal(x.rate) == c.decimal(data["rate"])
                    for x in new.items
                ),
                "请核对新单的学校、供应商、食材及核准价格",
            )
            data["replacement"] = new.name
    stage = {
        "审核通过": "已核验",
        "生成发票草稿": "已生成草稿",
        "退回": "已退回",
        "同意换单": "待换单",
        "关联新订单": "已换单",
        "已解决": "已解决",
    }[action]
    return a.revise(row, data, stage, note).stage


@frappe.whitelist(methods=["POST"])
def handle(company, canteen, data):
    d = directory._object(data)
    a.locked()
    ctx = a.school_context(company, canteen)
    vendor = a.text(d.get("vendor"))
    if d.get("op") == "assign":
        c.permission(
            ctx.admin and frappe.db.exists("Supplier", dict(name=vendor, disabled=0))
        )
        key = records.assign(vendor, d, True)
        directory._event("供应商岗位调整", key, d["job"], company)
        return "已更新"
    row = a.record(vendor, d["id"], lock=True)
    c.permission(row.company == company and row.canteen == canteen)
    if d["op"] == "file":
        c.permission(row.kind == "bill" and ctx.finance)
        c.linked(c.STATEMENT, row.reference)
        return records.download(row)
    stage = decision(ctx, row, d)
    directory._event("供应商协同办理", row.name, stage, company)
    return stage
