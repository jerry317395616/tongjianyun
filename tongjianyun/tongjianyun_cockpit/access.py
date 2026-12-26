"""Server side school, kitchen and feature boundaries for the cockpit."""

import json
from datetime import timedelta

import frappe
from frappe.utils import getdate, now_datetime, today
from tongjianyun import business_admin, business_roles as roles
from tongjianyun.canteen_ops import common as c
from tongjianyun.tongjianyun_supervision import (
    directory,
    menu_access,
    regional_board as board,
)

ENTRY = "Tongjianyun Cockpit Entry"
DEVICE = "Tongjianyun Smart Device"
READING = "Tongjianyun Device Reading"
PAGE = "canteen-cockpit"
GROUPS = "食堂管理领导小组 校园食品安全包保干部 校园食品安全监管人员 伙食费标准工作小组 校园膳食监督家长委员会".split()
JOBS = "校长 副校长 书记 总务 采购 膳食班长 安全主任 家长代表 教师代表 学生代表 市场监管包保干部 监管人员".split()
MODES = "校长负责制 标准制定民主监管 家校共管全程监督".split()
NOTICES = "营业执照 食品经营许可证 食品安全量化等级 健康合格证明 食品安全管理制度 食品安全质量承诺书 食品添加剂使用 预制菜使用 转基因食品使用 陪餐公示 反食品浪费 投诉举报电话".split()
ENV = "紫外线消毒灯 高温消毒柜 食材库温湿度 可燃气体 感烟火灾 挡鼠板".split()
DEVICES = ENV + ["智能电子秤", "智能留样柜", "AI分析盒"]
LEDGERS = [
    "工作会议及培训",
    "监督检查",
    "岗前健康检查",
    "食堂陪餐",
    "食品及相关用品",
    "食品留样",
    "取样",
    "餐厨垃圾回收",
    *ENV,
    "病媒生物防控",
    "投诉处理",
    "日管控",
    "周排查",
    "月调度",
    "反食品浪费登记",
]
ZONES = "验收入库 食材仓库 粗加工间 切配间 热加工间 备餐间 洗消间 留样区 就餐区".split()
SCHOOL = {
    "cockpit",
    "ledgers",
    "ledger_export",
    "workers",
    "companion",
    "alarms",
    "alarm_image",
    "video",
    "video_live",
    "dishes",
    "receipts",
    "orders",
    "vendors",
    "meal_cost",
}
DIRECTOR = SCHOOL | {
    "receipt_amount",
    "vendor_cert",
    "vendor_proof",
    "funds",
    "expenses",
    "video_manage",
    "manage",
    "review",
}


def encode(data):
    return json.dumps(data, ensure_ascii=False, allow_nan=False, default=str)


def text(value, size=140, required=False):
    c.require(
        isinstance(value, str)
        and len(value) <= size
        and (not required or value.strip()),
        "请核对必填项和内容长度",
    )
    return value.strip()


def scope(*, page=PAGE):
    u = frappe.session.user
    c.permission(
        u
        and u != "Guest"
        and frappe.db.exists(
            "User", {"name": u, "enabled": 1, "user_type": "System User"}
        )
    )
    assigned = set(frappe.get_roles(u))
    admin = u == "Administrator" or roles.is_app_admin(u)
    local = not admin and not roles.supervision_role(assigned)
    allowed = {}
    if local:
        c.permission(
            assigned & {roles.DIRECTOR, roles.SAFETY}
            and not assigned.intersection(roles.PORTAL_ROLES)
        )
        for co in business_admin.allowed_companies(u):
            allowed[co] = set(DIRECTOR if roles.DIRECTOR in assigned else SCHOOL) | {
                "register"
            }
    else:
        role, companies = board._scope()
        for r in directory._records(role, companies)[0]:
            if (
                r["company"]
                and not r["disabled"]
                and (admin or ("cockpit" in r["rights"] if page == PAGE else "alarms" in r["rights"]))
            ):
                allowed[r["company"]] = set(r["rights"]) | (
                    {"manage", "register", "review"} if admin else set()
                )
        if admin:
            for co in frappe.get_all("Company", filters={"is_group": 0}, pluck="name"):
                allowed.setdefault(
                    co, set(directory.ACTIONS) | {"manage", "register", "review"}
                )
    from tongjianyun.tongjianyun_supervision import geography

    if allowed:
        for r in board._rows(
            geography.PROFILE,
            dict(company=board._inside(allowed), disabled=1),
            "company",
        ):
            allowed.pop(r.company, None)
    denied = menu_access.restrictions(u)[0]
    sites = c.allowed_values(c.CANTEEN, u) if local else set()
    result = {}
    cols = "name company canteen_name service_mode raw_warehouse kitchen_warehouse"
    for r in (
        board._rows(c.CANTEEN, dict(company=board._inside(allowed), disabled=0), cols)
        if allowed
        else []
    ):
        if (sites and r.name not in sites) or r.company in denied.get(
            "Page:" + page, ()
        ):
            continue
        rights = set(allowed[r.company])
        for key, actions in {
            "DocType:Tongjianyun Canteen Credential": [
                "workers",
                "vendor_cert",
                "vendor_proof",
            ],
            "DocType:Tongjianyun Meal Companion": ["companion"],
            "DocType:Student": ["students"],
            "DocType:Student Leave Application": ["leaves"],
            "DocType:Purchase Order": ["orders"],
            "DocType:Purchase Receipt": ["receipts", "receipt_amount"],
            "DocType:Supplier": ["vendors", "vendor_cert", "vendor_proof"],
            "DocType:Meal Planning Week": ["meal_cost", "dishes"],
            "Page:school-ledgers": ["ledgers", "ledger_export"],
        }.items():
            if r.company in denied.get(key, ()):
                rights.difference_update(actions)
        if sites and local:
            rights.difference_update({"funds", "expenses"})
        if "ledgers" not in rights:
            rights.discard("ledger_export")
        result[r.name] = frappe._dict(
            site=r,
            co=r.company,
            id=r.name,
            title=r.canteen_name or r.name,
            rights=rights,
            local=local,
            aggregate_students=not any(
                r.company in denied.get("DocType:" + key, ())
                for key in ("Student", "Student Leave Application")
            ),
        )
    return result


def context(site, right="cockpit"):
    ctx = scope().get(text(site))
    c.permission(
        ctx and right in ctx.rights, "请核对当前学校、食堂及驾驶舱功能的授权。"
    )
    ctx.filters = dict(company=ctx.co, canteen=ctx.id)
    ctx.currency = frappe.db.get_value("Company", ctx.co, "default_currency")
    ctx.now = now_datetime()
    return ctx


def query(ctx, filters):
    raw = directory._object(filters or {})
    q = frappe._dict(
        {
            k: text(raw.get(k, ""))
            for k in ["start", "end", "slot", "person", "search", "kind", "supplier"]
        }
    )
    q.start, q.end = board._period(
        q.start or q.end or today(), q.end or q.start or today(), getdate()
    )
    q.site = ctx.id
    return q


def match(q, row):
    return (
        (not q.slot or row.get("slot") == q.slot)
        and (not q.kind or row.get("kind") == q.kind)
        and q.person.casefold() in (row.get("person") or "").casefold()
        and q.search.casefold() in " ".join(str(x) for x in row.values()).casefold()
    )


def window(day):
    first = getdate(day) - timedelta(days=getdate(day).weekday())
    return first, first + timedelta(days=6)


def get_scoped(ctx, dt, key, lock=False):
    c.permission(frappe.db.exists(dt, dict(ctx.filters, name=text(key, 140, True))))
    doc = frappe.get_doc(dt, key, for_update=lock)
    c.permission(doc.company == ctx.co and doc.canteen == ctx.id)
    return doc


def signal():
    frappe.publish_realtime("tjy_cockpit_refresh", {}, after_commit=True)


def audit(ctx, action, key, summary=""):
    directory._event(action, key, summary, ctx.co)
    signal()
