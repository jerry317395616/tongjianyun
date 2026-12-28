"""Campus context for school pages. Shared operations enforce their own checks too."""

import frappe
from frappe.utils import getdate, now_datetime
from tongjianyun import business_admin, business_roles as r
from tongjianyun.canteen_ops import common as c
from tongjianyun.tongjianyun_supervision import (
    menu_access,
    geography,
    regional_board as board,
)

PAGE = "school-center"
ENTRY = "Tongjianyun School Record"
AREAS = {
    "home": ("学校工作台", r.SCHOOL_ROLES),
    "profile": (
        "学校基础管理",
        (r.OFFICE, r.ACADEMIC, r.TEACHER, r.HEALTH, r.SAFETY, r.STOCK),
    ),
    "people": ("组织与人员", (r.OFFICE,)),
    "nutrition": (
        "营养膳食",
        (r.HEALTH, r.KITCHEN, r.TEACHER, r.BUYER, r.STOCK, r.FINANCE, r.SAFETY),
    ),
    "purchase": ("采购管理", (r.BUYER, r.RECEIVER, r.STOCK, r.FINANCE)),
    "suppliers": ("供应商管理", (r.BUYER, r.RECEIVER, r.STOCK, r.FINANCE, r.SAFETY)),
    "stock": ("库存管理", (r.BUYER, r.RECEIVER, r.STOCK, r.KITCHEN, r.FINANCE)),
    "service": (
        "供餐与陪餐",
        (r.HEALTH, r.KITCHEN, r.TEACHER, r.SAFETY, r.STOCK, r.RECEIVER),
    ),
    "safety": ("食品安全", (r.HEALTH, r.SAFETY, r.KITCHEN, r.RECEIVER, r.TEACHER)),
    "monitor": ("智慧监控", (r.SAFETY,)),
    "finance": ("膳食经费", (r.FINANCE, r.CASHIER)),
    "warnings": (
        "预警中心",
        (r.HEALTH, r.SAFETY, r.BUYER, r.RECEIVER, r.STOCK, r.KITCHEN),
    ),
    "reports": ("统计报表", r.CORE_ROLES + (r.CASHIER,)),
}
LINKS = {
    "home": "我的工作台 每周膳食任务 逐餐供餐与日结 食品安全检查 采购申请 采购订单 食材扫码验收 食品留样",
    "profile": "校区 学年 学期 学生档案 班级管理 学生请假 学生考勤记录 员工档案 部门 职务 食堂资质与场所档案 食堂证照与健康证 食堂岗位配置 人员配置分析",
    "people": "员工档案 食堂岗位配置 人员配置分析 排班安排",
    "nutrition": "本校食材库 标准食材库 标准菜品库 标准菜品配方审核 配餐推荐规则 自定义周食谱 周食谱报表 食谱公示 食谱分析 本校膳食参考 学期膳食项目 特殊膳食安排",
    "purchase": "采购申请 食材询价 供应商报价审核 采购订单 供应商配送批次 食材采购报表",
    "suppliers": "供应商档案 本校供应商准入 本校供货价 供应商配送批次 供应商对账单 食材采购报表",
    "stock": "食材扫码验收 采购收货记录 实时库存与效期 食堂盘点报表 食材批次流转 食材采购与消耗分析",
    "service": "每周膳食任务 逐餐供餐与日结 到园成品交接 班级进餐反馈 陪餐预约与审核 陪餐登记与评价 特殊膳食安排 特殊餐交接 食品留样",
    "safety": "食品留样 食品安全检查 专项台账填报 从业人员培训记录 食堂证照与健康证 监管整改 本校投诉办理 家长膳食意见 监管数据质量",
    "monitor": "驾驶舱总览 AI抓拍 厨房环境 设备点位 智慧台账 食材溯源",
    "finance": "地方采购与财务流程 供应商对账单 供应商对账与结算 采购发票 付款记录 食堂会计凭证申请 食堂账务记录 食堂收支报表 缴费记录",
    "warnings": "本校预警设置 食堂证照到期提醒 实时库存与效期 监管整改 本校投诉办理 AI抓拍",
    "reports": "本校营养餐报表 膳食台账 周食谱报表 食谱分析 食材采购报表 食材采购与消耗分析 食堂经营报表 食堂收支报表 供应商对账与结算",
}


def identity():
    u = frappe.session.user
    if not u or u == "Guest":
        return set(), False
    roles = set(frappe.get_roles(u))
    admin = u == "Administrator" or r.is_app_admin(u)
    if not admin and (
        not roles.intersection(r.SCHOOL_ROLES)
        or roles.intersection(r.PORTAL_ROLES + r.SUPERVISION_ROLES)
    ):
        return set(), False
    if not frappe.db.exists("User", dict(name=u, enabled=1, user_type="System User")):
        return set(), False
    return roles, admin


def areas(roles, admin):
    return [
        key
        for key, (_, jobs) in AREAS.items()
        if admin or r.DIRECTOR in roles or roles.intersection(jobs)
        or (key == "people" and roles and frappe.has_permission("Department", "read"))
    ]


def schools():
    roles, admin = identity()
    if not roles:
        return {}
    companies = business_admin.allowed_companies()
    if admin:
        companies = set(
            frappe.get_all("Company", filters={"is_group": 0}, pluck="name")
        )
    denied = menu_access.restrictions()[0]
    companies = companies - set(denied.get("Page:" + PAGE, ()))
    if companies and frappe.db.table_exists(geography.PROFILE):
        companies -= set(
            frappe.get_all(
                geography.PROFILE,
                filters=dict(company=board._inside(companies), disabled=1),
                pluck="company",
            )
        )
    if not companies:
        return {}
    restricted = c.allowed_values(c.CANTEEN) if not admin else set()
    options = {}
    for co in sorted(companies):
        options[co] = {}
    for site in board._rows(
        c.CANTEEN,
        dict(company=board._inside(companies), disabled=0),
        "name company canteen_name service_mode raw_warehouse kitchen_warehouse quarantine_warehouse",
    ):
        if not restricted or site.name in restricted:
            options[site.company][site.name] = site
    return {k: v for k, v in options.items() if v or not restricted}


def context(company, canteen="", *, need_site=True):
    c.permission(isinstance(company, str) and isinstance(canteen, str))
    options = schools()
    c.permission(company in options, "请核对本校访问权限")
    sites = options[company]
    c.permission(
        canteen in sites or (not need_site and not canteen and not sites),
        "请选择已授权的食堂",
    )
    roles, admin = identity()
    denied = {k for k, v in menu_access.restrictions()[0].items() if company in v}
    return frappe._dict(
        co=company,
        id=canteen,
        site=sites.get(canteen),
        roles=roles,
        admin=admin,
        denied=denied,
        areas=areas(roles, admin),
        filters=dict(company=company, canteen=canteen),
        currency=frappe.db.get_value("Company", company, "default_currency"),
        now=now_datetime(),
        today=getdate(),
    )


def can(ctx, jobs, *keys):
    return bool(
        (ctx.admin or r.DIRECTOR in ctx.roles or ctx.roles.intersection(jobs))
        and not ctx.denied.intersection(keys)
    )


def scoped_week(ctx, key):
    from tongjianyun.tongjianyun_cockpit import business

    c.permission(can(ctx, [r.BUYER, r.STOCK, r.HEALTH, r.FINANCE], "DocType:" + c.WEEK))
    doc = frappe.get_doc(c.WEEK, key)
    doc.check_permission("read")
    c.permission(
        doc.company == ctx.co
        and board._menu_site(doc, business.kitchens(ctx)) == ctx.id
    )
    return doc
