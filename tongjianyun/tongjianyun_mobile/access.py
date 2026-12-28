"""Resolve the original school or regional scope on every mobile request."""

import hashlib
import json
from datetime import date
import frappe
from frappe.utils import getdate, now_datetime
from frappe.utils.modules import is_module_visible
from tongjianyun import business_roles as r
from tongjianyun.canteen_ops import common as c, meal_operations as ops, inventory
from tongjianyun.tongjianyun_school import access as school, registers
from tongjianyun.tongjianyun_supervision import menu_access, school_ledgers, food_scope
from tongjianyun.tongjianyun_cockpit.access import text
from .setup import MODULE, SHELL

DT = "Tongjianyun Mobile Operation"
PAGE = "Page:mobile-work"
SCHOOL_ONLY = "__school__"
OFFICE_POSTS = {r.OFFICE, r.ACADEMIC, r.DIRECTOR, r.TEACHER, r.ADMIN}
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
    return is_module_visible(MODULE) and school.can(ctx, r.SCHOOL_ROLES, PAGE)


def _region():
    if frappe.session.user in (None, "", "Guest", "Administrator"):
        return None
    return r.supervision_role(frappe.get_roles())


def schools():
    if (
        frappe.flags.in_install
        or frappe.flags.in_migrate
        or not is_module_visible(MODULE)
    ):
        return {}
    if frappe.session.user in (None, "", "Guest"):
        return {}
    disabled = menu_access.restrictions()[0].get(PAGE, ())
    if _region():
        from .regional import schools as regional_schools

        return {
            co: v for co, v in regional_schools().items() if co not in disabled and v
        }
    roles, admin = school.identity()
    return {
        co: v
        or {
            SCHOOL_ONLY: frappe._dict(
                company=co, name=SCHOOL_ONLY, canteen_name="校务 · 尚未设食堂"
            )
        }
        for co, v in school.schools().items()
        if co not in disabled and (v or admin or roles.intersection(OFFICE_POSTS))
    }


def visible_routes():
    if (
        frappe.flags.in_install
        or frappe.flags.in_migrate
        or not frappe.db.table_exists("Tjy Mobile Policy")
    ):
        return set()
    try:
        if not schools():
            return set()
    except frappe.PermissionError:
        frappe.clear_last_message()
        return set()
    routes = {"", "access", "work", "shortcuts", "messages", "operations", "sync"}
    roles, admin = school.identity()
    if admin or r.DIRECTOR in roles:
        routes.update(("roles", "permissions", "devices"))
    return routes


def filter_boot(bootinfo):
    sidebars = bootinfo.get("module_sidebars") or {}
    side = sidebars.get(SHELL)
    dock = bootinfo.get("dock") or {}
    rows = dock.get("tongjianyun", [])
    if not side and not any(i.get("link_to") == SHELL for i in rows):
        return
    routes = visible_routes()
    items = [
        row
        for row in (side or {}).get("items", [])
        if row.get("link_to") == "mobile-work" and (row.get("route") or "") in routes
    ]
    if side:
        bootinfo["module_sidebars"] = {
            **sidebars,
            SHELL: frappe._dict({**side, "items": items}),
        }
    if not any(not row.get("hidden") for row in items):
        bootinfo["dock"] = {
            **dock,
            "tongjianyun": [
                row
                for row in rows
                if not (
                    row.get("link_type") == "Sidebar" and row.get("link_to") == SHELL
                )
            ],
        }


def allowed(ctx):
    if ctx.regional or ctx.school_only or not school.can(ctx, STAFF):
        return {}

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


def features(ctx):
    from .preferences import FEATURES

    keys = set()
    if ctx.regional:
        keys.add("regional")
    elif ctx.school_only:
        if school.can(ctx, (r.OFFICE, r.ACADEMIC)):
            keys.add("office")
        if school.can(ctx, (r.OFFICE,), "DocType:Employee"):
            keys.add("staff")
        if school.can(ctx, (r.TEACHER, r.ACADEMIC), "DocType:Student Batch Name"):
            keys.add("classes")
    else:

        def can(jobs, *menus):
            return school.can(ctx, jobs, *menus)

        if can((*STAFF, r.FINANCE, r.TEACHER), "DocType:" + c.WEEK):
            keys.add("progress")
        if can(
            [r.HEALTH, r.KITCHEN, r.SAFETY, r.TEACHER, r.STOCK], "DocType:" + c.WEEK
        ):
            keys.add("today_menu")
        if (
            can([r.KITCHEN, r.STOCK, r.HEALTH], "DocType:" + c.DAY, "DocType:" + c.WEEK)
            and frappe.has_permission(c.DAY, "read")
            and ctx.site.service_mode != "园外供餐"
        ):
            keys.add("kitchen")
        if (
            ctx.site.service_mode != "园外供餐"
            and can([r.HEALTH], "DocType:" + c.WEEK)
            and frappe.has_permission(c.WEEK, "read")
        ):
            keys.add("nutrition")
        if can(
            [r.HEALTH, r.SAFETY], "DocType:" + ops.PUBLIC, "DocType:" + c.WEEK
        ) and frappe.has_permission(ops.PUBLIC, "read"):
            keys.add("publication")
        from tongjianyun.canteen_ops import service_flow, supply_outlook

        # A full closing checklist reconciles across jobs, including finance and production records.
        if can(
            [], "DocType:" + service_flow.SERVICE, "DocType:" + c.WEEK
        ) and frappe.has_permission(service_flow.SERVICE, "read"):
            keys.add("closure")
        if (
            ctx.site.service_mode != "园外供餐"
            and "inventory" in ctx.actions
            and can([r.STOCK, r.BUYER], "DocType:" + c.WEEK)
            and supply_outlook.is_allowed()
        ):
            keys.add("forecast")
        if can([r.TEACHER, r.ACADEMIC], "DocType:Student Batch Name"):
            keys.add("classes")
        if can([r.BUYER, r.RECEIVER, r.STOCK, r.FINANCE], "DocType:" + PO):
            keys.add("supply")
        if can([r.FINANCE, r.CASHIER]):
            keys.add("funds")
        if can([r.OFFICE, r.ACADEMIC]):
            keys.add("office")
        if can([r.OFFICE], "DocType:Employee"):
            keys.add("staff")
        if can([r.HEALTH, r.SAFETY, r.STOCK, r.BUYER, r.RECEIVER, r.KITCHEN]):
            keys.update(("warnings", "assistant"))
        if can([r.HEALTH, r.SAFETY], "DocType:" + c.CREDENTIAL) and frappe.has_permission(c.CREDENTIAL, "create"):
            keys.add("credential")
        if can([r.SAFETY, r.HEALTH]) and "daily" in ctx.actions:
            keys.add("places")
        if can(
            [
                r.STOCK,
                r.BUYER,
                r.SAFETY,
                r.FINANCE,
                r.HEALTH,
                r.RECEIVER,
                r.KITCHEN,
                r.CASHIER,
            ]
        ):
            keys.add("reviews")
        if {"inventory", "accept", "sample", "devices"} & set(
            ctx.actions
        ) or "places" in keys:
            keys.add("scan")
    if (
        not ctx.school_only
        and (ctx.manager or ctx.regional or r.SAFETY in ctx.roles)
        and "Page:ai-patrol" not in ctx.denied
    ):
        from tongjianyun.tongjianyun_patrol import access as patrol

        sites = patrol.scoped()
        if "alarms" in patrol.visible_routes(sites) and ctx.id in sites:
            keys.add("alarms")
    return {
        key: title
        for key, title in FEATURES.items()
        if key in keys and key not in ctx.blocked
    }


def context(company, canteen, kind=None, day=None):
    from . import preferences

    c.permission(
        isinstance(company, str)
        and isinstance(canteen, str)
        and is_module_visible(MODULE)
    )
    regional = _region()
    if regional:
        site = schools().get(company, {}).get(canteen)
        c.permission(bool(site), "该食堂不在监管范围。")
        ctx = frappe._dict(
            co=company,
            id=canteen,
            site=site,
            filters=dict(company=company, canteen=canteen),
            roles={regional},
            admin=False,
            now=now_datetime(),
            today=getdate(),
            denied={
                key
                for key, values in menu_access.restrictions()[0].items()
                if company in values
            },
        )
    else:
        if canteen == SCHOOL_ONLY:
            ctx = school.context(company, "", need_site=False)
            c.permission(ctx.admin or ctx.roles.intersection(OFFICE_POSTS))
            ctx.id = canteen
            ctx.site = frappe._dict(
                company=company, name=canteen, canteen_name="校务 · 尚未设食堂"
            )
            ctx.filters = dict(company=company, canteen=canteen)
        else:
            ctx = school.context(company, canteen)
        c.permission(enabled(ctx))
    ctx.school_only = canteen == SCHOOL_ONLY
    ctx.regional = regional
    ctx.actor = frappe.session.user
    ctx.manager = ctx.admin or r.DIRECTOR in ctx.roles
    try:
        ctx.day = date.fromisoformat(text(day, 10, True)) if day else ctx.today
    except ValueError:
        frappe.throw("请核对日期")
    ctx.policy = {} if regional else preferences.policy(ctx)
    ctx.blocked = preferences.blocked(ctx)
    ctx.actions = {k: v for k, v in allowed(ctx).items() if k not in ctx.blocked}
    ctx.features = features(ctx)
    if kind is not None:
        c.permission(
            isinstance(kind, str) and kind in ctx.actions, "请核对当前岗位和菜单权限"
        )
    ctx.stores = {}
    ctx.loss_stores = {}
    if ctx.actions.keys() & {
        "request",
        "issue",
        "loss",
        "accept",
        "inventory",
        "dispatch",
        *MOVES,
    }:
        stores = registers.options(ctx, "issue")["store"]
        mapping = inventory.site_warehouses(ctx.co)
        ctx.stores = {w: w for w in stores if mapping.get(w, (None,))[0] == ctx.id}
        if "loss" in ctx.actions:
            ctx.loss_stores = {w: w for w in registers.options(ctx, "loss")["store"]
                               if mapping.get(w, (None,))[0] == ctx.id}
    return ctx


def require_feature(ctx, feature):
    c.permission(
        isinstance(feature, str) and feature in ctx.features,
        "当前账号在该食堂未获此项移动权限。",
    )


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
