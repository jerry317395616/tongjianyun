"""Assignable roles owned by Tongjianyun."""

import frappe

ADMIN = "童健云管理员"
DIRECTOR = "园务负责人"
HEALTH = "保健与食品安全员"
BUYER = "采购经办员"
RECEIVER = "现场验收员"
STOCK = "库存主管"
KITCHEN = "厨房经办员"
TEACHER = "班级教师"
FINANCE = "财务经办员"
SUPPLIER = "供应商门户"
OFFICE = "园务经办员"
ACADEMIC = "教务主任"
SAFETY = "食品安全员"
CASHIER = "出纳"
PARENT = "家长"

ADMIN_ROLES = (ADMIN, DIRECTOR)
CORE_ROLES = (DIRECTOR, HEALTH, SAFETY, BUYER, RECEIVER, STOCK, KITCHEN, TEACHER, FINANCE)
SCHOOL_ROLES = (ADMIN, *CORE_ROLES, OFFICE, ACADEMIC, CASHIER)
# The private Flow resources have an explicit audience. Adding a job must not
# change their stored allowlist or silently grant access to an external model.
FLOW_ROLES = (ADMIN, DIRECTOR, HEALTH, BUYER, RECEIVER, STOCK, KITCHEN, TEACHER, FINANCE)
PORTAL_ROLES = (SUPPLIER, PARENT)
APP_ROLES = (*SCHOOL_ROLES, *PORTAL_ROLES)
# These are never offered by the in-school role editor or given document rights.
SUPERVISION_ROLES = ("市级监管员", "区县监管员", "集团管理员", "监管检查员")


def supervision_role(assigned):
    # Suite adds its personal mail/calendar role before every native User insert.
    roles = set(assigned) - {"All", "Guest", "Desk User", "Suite User", "Flow User"}
    if len(roles) == 1:
        role = roles.pop()
        if role in SUPERVISION_ROLES:
            return role
    return None


# Stored role keys also occur in Frappe workflows and historical assignments.
LABELS = {DIRECTOR: "园长", HEALTH: "保健医生", BUYER: "采购员", RECEIVER: "验收员",
          STOCK: "库管员", KITCHEN: "厨房人员", FINANCE: "会计", SUPPLIER: "供应商"}
DUTIES = {
    ADMIN: "管理本站全部学校和食堂，办理童健云业务、跨校监管与账号管理，制单和复核须由不同人员完成。",
    DIRECTOR: "审核食谱和采购，独立核验本周供餐并复核归档。",
    HEALTH: "编排和送审周食谱，核对营养、陪餐及特殊膳食。",
    SAFETY: "执行食品安全检查，跟进问题整改、证照与培训。",
    BUYER: "建立周总单，按备料缺口发起采购申请、询价和订单。",
    RECEIVER: "登记实收、拒收和凭证，办理园外成品交接与送核。",
    STOCK: "确认备料或转入采购，复核验收入库、厨房日结和周核销。",
    KITCHEN: "登记领料、供餐、留样和日结依据，办理园内供餐送核。",
    TEACHER: "在授权班级点名、反馈进餐情况并确认特殊餐交接。",
    FINANCE: "核对账单、发票和付款依据，编制凭证并送交归档复核。",
    OFFICE: "维护本园资产台账，登记维修与调拨草稿。",
    ACADEMIC: "管理本园学籍、班级、课程和招生资料。",
    CASHIER: "核对本园食堂发票，登记付款草稿，交由其他授权人员审核。",
    SUPPLIER: "在供应商门户办理受邀询价的报价、供货与对账确认。",
    PARENT: "通过监护人关联查看孩子所在园所已公示的食谱，预约陪餐并反馈意见。",
}


def ensure_roles():
    frappe.only_for("System Manager")
    for role in (*APP_ROLES, *SUPERVISION_ROLES):
        desk_access = int(role not in PORTAL_ROLES)
        existing = frappe.db.get_value("Role", role, ["desk_access", "disabled"], as_dict=True)
        if existing is None:
            frappe.get_doc(doctype="Role", role_name=role, desk_access=desk_access).insert()
        elif existing.desk_access != desk_access:
            doc = frappe.get_doc("Role", role)
            doc.desk_access = desk_access
            doc.save()


def is_school_user(user=None):
    user = user or frappe.session.user
    return user not in ("Administrator", "Guest") and bool(set(SCHOOL_ROLES) & set(frappe.get_roles(user)))


def is_app_admin(user=None):
    """Application authority does not imply a system or external portal identity."""
    user = user or frappe.session.user
    if user in ("Administrator", "Guest"):
        return False
    assigned = set(frappe.get_roles(user))
    return ADMIN in assigned and assigned.isdisjoint((*PORTAL_ROLES, *SUPERVISION_ROLES))
