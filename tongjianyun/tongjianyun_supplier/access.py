"""Supplier workspace. A team post never adds an ERP or school grant."""

import hashlib
import json
from datetime import date

import frappe
from frappe.utils import getdate, now_datetime

from tongjianyun import business_roles as r
from tongjianyun.canteen_ops import common as c
from tongjianyun.tongjianyun_school import access as school
from tongjianyun.tongjianyun_supervision import directory

DT = "Tongjianyun Supplier Record"
PO = "Purchase Order"
PI = "Purchase Invoice"
PR = "Purchase Receipt"
PAGE = "Page:supplier-desk"
JOBS = {
    "供应商管理员": (
        "orders",
        "quote",
        "accept",
        "pack",
        "ship",
        "money",
        "team",
        "profile",
    ),
    "销售业务员": ("orders", "quote", "accept"),
    "仓库分拣员": ("orders", "pack"),
    "配送员": ("orders", "ship"),
    "供应商财务": ("orders", "money"),
    "暂停协同": (),
}
LEGACY = "原有权限"
LABELS = {
    "product": "我的商品",
    "driver": "配送人员",
    "vehicle": "配送车辆",
    "pack": "拆包分装",
    "change": "订单变更",
    "support": "退货售后",
    "bill": "发票",
    "company": "企业资料",
    "team": "人员岗位",
    "cert": "资质证照",
}


def text(value, limit=140, required=True):
    c.require(
        isinstance(value, str)
        and len(value.strip()) <= limit
        and (not required or value.strip()),
        f"请完整填写内容，长度不超过 {limit} 字",
    )
    return value.strip()


def day(value):
    try:
        return date.fromisoformat(text(value, 10))
    except ValueError:
        frappe.throw("请填写有效的日期")


def amount(value, zero=False):
    v = c.decimal(value)
    c.require(
        (v >= 0 if zero else v > 0)
        and v < 100000000000
        and v.as_tuple().exponent >= -6,
        "请核对数量、单价或金额，小数最多六位",
    )
    return v


def digest(*parts):
    return hashlib.sha256(frappe.as_json(parts).encode()).hexdigest()


def encode(obj):
    return json.dumps(obj, ensure_ascii=False, default=str)


def body(doc):
    return json.loads(doc.payload)


def version(doc, stamp):
    c.require(str(doc.modified) == stamp, "记录已经更新，请刷新后核对")


def key(vendor, kind, *parts):
    return digest(vendor, kind, *parts)


def post(vendor, user=None):
    if not vendor or not frappe.db.table_exists(DT):
        return LEGACY
    return (
        frappe.db.get_value(
            DT, {"identity": key(vendor, "team", user or frappe.session.user)}, "stage"
        )
        or LEGACY
    )


def rights(vendor, user=None):
    job = post(vendor, user)
    return set(
        JOBS[job]
        if job in JOBS
        else ("orders", "quote", "accept", "pack", "ship", "money", "profile")
    )


def enforce(vendor, right, user=None):
    c.permission(right in rights(vendor, user), "本账号的供应商岗位不能办理此业务")


def portal(vendor, right=None):
    from tongjianyun import meal_supplier_portal as old

    vendor = text(vendor)
    old._supplier_scope(vendor)
    c.permission(c.restricted_supplier() and vendor in c.allowed_values("Supplier"))
    companies = c.allowed_values("Company")
    allowed = c.allowed_values(c.CANTEEN)
    c.permission(companies, "请先绑定合作学校")
    perms = rights(vendor)
    c.permission(perms and (not right or right in perms), "请核对供应商岗位权限")
    sites = {
        x.name: x
        for x in frappe.get_all(
            c.CANTEEN,
            filters={"company": ["in", list(companies)]},
            fields=["name", "company", "canteen_name", "disabled"],
        )
        if not allowed or x.name in allowed
    }
    return frappe._dict(
        vendor=vendor,
        sites=sites,
        companies=companies,
        rights=perms,
        actor=frappe.session.user,
        job=post(vendor),
        today=getdate(),
    )


def scope(ctx, co, site="", active=False):
    c.permission(
        co in ctx.companies
        and (
            not site
            or (
                site in ctx.sites
                and ctx.sites[site].company == co
                and (not active or not ctx.sites[site].disabled)
            )
        ),
        "请核对合作学校、食堂和授权",
    )


def record(vendor, name, kind=None, lock=False):
    name = text(name)
    c.permission(frappe.db.exists(DT, dict(name=name, supplier=vendor)))
    doc = frappe.get_doc(DT, name, for_update=lock)
    c.permission(doc.supplier == vendor and (kind is None or kind == doc.kind))
    return doc


def check_row(ctx, doc):
    c.permission(doc.supplier == ctx.vendor)
    if doc.company:
        scope(ctx, doc.company, doc.canteen)


def rows(ctx, kinds):
    if not kinds:
        return []
    return [
        x
        for x in frappe.get_all(
            DT,
            filters=dict(supplier=ctx.vendor, kind=["in", list(kinds)]),
            fields="name supplier company canteen kind title reference actor stage business_day payload history modified".split(),
            order_by="modified desc",
        )
        if (not x.company or x.company in ctx.companies)
        and (
            not x.canteen
            or x.canteen in ctx.sites
            and ctx.sites[x.canteen].company == x.company
        )
    ]


def event(stage, note=""):
    return dict(
        by=frappe.session.user, at=str(now_datetime())[:19], stage=stage, note=note
    )


def new(
    vendor, kind, title, data, *, co="", site="", ref="", stage="有效", unique=None
):
    return frappe.get_doc(
        dict(
            doctype=DT,
            identity=unique or key(vendor, kind, frappe.generate_hash(length=32)),
            company=co,
            canteen=site,
            supplier=vendor,
            kind=kind,
            title=text(title),
            stage=stage,
            actor=frappe.session.user,
            reference=ref,
            business_day=getdate(),
            payload=encode(data),
            history=encode([event(stage)]),
        )
    ).insert(ignore_permissions=True)


def revise(doc, data, stage, note=""):
    doc.payload = encode(data)
    doc.history = encode([*json.loads(doc.history), event(stage, note)])
    doc.stage = stage
    doc.save(ignore_permissions=True)
    return doc


def school_context(co, site):
    ctx = school.context(co, site)
    c.permission(school.can(ctx, [r.FINANCE, r.BUYER], PAGE))
    ctx.finance = school.can(
        ctx, [r.FINANCE], "DocType:" + c.STATEMENT
    ) and frappe.has_permission(c.STATEMENT, "read")
    ctx.buy = school.can(ctx, [r.BUYER], "DocType:" + PO) and frappe.has_permission(
        PO, "read"
    )
    return ctx


def reviewers():
    roles, admin = school.identity()
    if not admin and not roles.intersection({r.DIRECTOR, r.FINANCE, r.BUYER}):
        return {}
    from tongjianyun.tongjianyun_supervision import menu_access

    denied = menu_access.restrictions()[0].get(PAGE, ())
    return {
        co: {k: v.canteen_name or k for k, v in sites.items()}
        for co, sites in school.schools().items()
        if sites and co not in denied
    }


def locked():
    directory._locked()
