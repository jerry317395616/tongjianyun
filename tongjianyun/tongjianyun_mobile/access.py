"""School staff only. Rebuild menu, role and canteen scope on every request."""

import hashlib
import json
from datetime import date
import frappe
from tongjianyun import business_roles as r
from tongjianyun.canteen_ops import common as c, meal_operations as ops, inventory
from tongjianyun.tongjianyun_school import access as school, registers
from tongjianyun.tongjianyun_supervision import menu_access, school_ledgers, food_scope
from tongjianyun.tongjianyun_cockpit.access import text

DT = "Tongjianyun Mobile Operation"
PAGE = "Page:mobile-work"
STAFF = (r.SAFETY, r.HEALTH, r.BUYER, r.RECEIVER, r.STOCK, r.KITCHEN)
MR = "Material Request"
PR = "Purchase Receipt"
PO = "Purchase Order"
ST = "Stock Entry"
SC = "Stock Reconciliation"
CAT = "Library:Ingredient"
REG = ("issue", "loss", "mealphoto", "checks", "exam", "test")
CONTROLS = {"daily": "日管控", "weekly": "周排查", "monthly": "月调度"}
MOVES = {"in": "补录入库", "out": "补录出库", "return": "采购退库", "count": "库存盘点"}
LABELS = {
    "request": "采购申请",
    "orders": "采购订单",
    "accept": "验收入库",
    "inventory": "实时库存",
    "history": "出入库记录",
    "dispatch": "出库办理",
    "sample": "食品留样",
    "visit": "陪餐拍照",
    "training": "安全培训",
    "fix": "整改复核",
    "food": "食材审核",
    "devices": "智能设备",
    **MOVES,
    **CONTROLS,
    **{k: registers.RULES[k][0] for k in REG},
    **{k: k for k in school_ledgers.FORMS},
}


def enabled(ctx):
    return school.can(ctx, STAFF, PAGE)


def schools():
    roles, admin = school.identity()
    if not (admin or roles.intersection((*STAFF, r.DIRECTOR))):
        return {}
    denied = menu_access.restrictions()[0].get(PAGE, ())
    return {co: v for co, v in school.schools().items() if v and co not in denied}


def allowed(ctx):
    def can(roles, *features):
        return school.can(ctx, roles, *features)

    def read(dt):
        return "DocType:" + dt not in ctx.denied and frappe.has_permission(dt, "read")

    result = set(registers.catalog(ctx)).intersection(REG)
    if CAT in ctx.denied:
        result.difference_update(("loss", "issue"))
    if can((r.KITCHEN, r.STOCK, r.BUYER), "DocType:" + MR, CAT):
        result.add("request")
    if can((r.BUYER, r.STOCK, r.RECEIVER, r.KITCHEN)) and read(PO):
        result.add("orders")
    if (
        can(
            (
                r.RECEIVER,
                r.STOCK,
            )
        )
        and read(c.RECEIVING)
        and read(c.DELIVERY)
    ):
        result.add("accept")
    if can((r.STOCK, r.KITCHEN, r.RECEIVER, r.BUYER), registers.STORE, CAT):
        result.add("inventory")
        if any(read(dt) for dt in (PR, ST, SC)):
            result.add("history")
        if registers.stock_allowed(ctx):
            result.update(("in", "out"))
            if frappe.has_permission(ST, "submit"):
                result.add("dispatch")
        if can([r.STOCK]) and read(PR) and frappe.has_permission(PR, "create"):
            result.add("return")
        if can([r.STOCK], "DocType:" + SC):
            result.add("count")
    if can((r.SAFETY, r.HEALTH, r.KITCHEN)) and read(c.SAMPLE):
        result.add("sample")
    if can((r.SAFETY, r.HEALTH, r.KITCHEN), "DocType:" + c.COMPANION):
        result.add("visit")
    if can((r.SAFETY, r.HEALTH)) and read(c.TRAINING):
        result.add("training")
    if can((r.SAFETY, r.HEALTH)) and read(ops.SAFETY):
        result.update(("daily", "weekly"))
        if ctx.manager:
            result.add("monthly")
    if read(c.FINDING):
        result.add("fix")
    if ctx.id in school_ledgers.local_sites():
        result.update(school_ledgers.FORMS)
    if ctx.manager and can((), CAT):
        try:
            scopes, admin = food_scope.scope()
            if ctx.co in scopes and (
                "food_review" in scopes[ctx.co]["rights"] or admin
            ):
                result.add("food")
        except frappe.PermissionError:
            frappe.clear_last_message()
    if result.intersection(
        {"issue", "in", "out", "return", "count", "accept", "sample", "dispatch"}
    ):
        result.add("devices")
    return {k: v for k, v in LABELS.items() if k in result}


def context(company, canteen, kind=None, day=None):
    ctx = school.context(company, canteen)
    c.permission(enabled(ctx))
    ctx.actor = frappe.session.user
    ctx.manager = ctx.admin or r.DIRECTOR in ctx.roles
    ctx.actions = allowed(ctx)
    if kind is not None:
        c.permission(
            isinstance(kind, str) and kind in ctx.actions, "请核对当前岗位和菜单权限"
        )
    try:
        ctx.day = date.fromisoformat(text(day, 10, True)) if day else ctx.today
    except ValueError:
        frappe.throw("请核对日期")
    ctx.stores = registers.options(ctx, "issue")["store"]
    mapping = inventory.site_warehouses(ctx.co)
    ctx.stores = {w: w for w in ctx.stores if mapping.get(w, (None,))[0] == ctx.id}
    return ctx


def checked(ctx, dt, key, lock=False):
    key = text(key, 140, True)
    c.permission(frappe.db.exists(dt, dict(ctx.filters, name=key)), "本食堂没有该记录")
    doc = frappe.get_doc(dt, key, for_update=lock)
    c.permission(doc.company == ctx.co and doc.canteen == ctx.id)
    return doc


def digest(*parts):
    return hashlib.sha256(
        json.dumps(parts, default=str, sort_keys=True).encode()
    ).hexdigest()


def scoped_user():
    return digest(frappe.local.site, frappe.session.user)
