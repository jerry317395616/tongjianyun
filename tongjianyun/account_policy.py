"""Local job presets may narrow operations. They never edit a shared role or grant DocPerm."""
import json

import frappe

from tongjianyun import business_roles as roles
from tongjianyun.role_controls import conflicts

LOG = "Tongjianyun Account Log"
POSITION = "Tongjianyun School Position"
POLICY = "Tongjianyun Account Policy"
MANAGED = tuple(role for role in roles.SCHOOL_ROLES if role not in roles.ADMIN_ROLES)
SCOPE = {"sites": "Tongjianyun Canteen", "classes": "Student Batch Name", "warehouses": "Warehouse"}
ACTIONS = {"create": "新建", "write": "编辑", "submit": "提交"}
# Only operations with a document-level check and a persistence hook are editable.
DOCUMENTS = {
    "Material Request": "采购申请", "Request for Quotation": "食材询价",
    "Supplier Quotation": "供应商报价", "Purchase Order": "采购订单",
    "Tongjianyun Canteen Delivery": "配送批次", "Tongjianyun Canteen Receiving": "食材验收",
    "Purchase Receipt": "采购入库", "Stock Entry": "库存调拨", "Meal Planning Week": "周食谱",
    "Meal Kitchen Day": "逐餐供餐与日结", "Tongjianyun Food Sample": "食品留样",
    "Tongjianyun Meal Safety Check": "食安检查", "Tongjianyun Canteen Finding": "整改",
    "Tongjianyun Meal Class Feedback": "进餐反馈", "Tongjianyun Meal Diet Handover": "特殊餐交接",
    "Tongjianyun Canteen Reconciliation": "供应商对账", "Purchase Invoice": "采购发票",
    "Payment Entry": "付款记录", "Journal Entry": "会计凭证", "Student": "学籍",
    "Student Attendance": "幼儿考勤", "Student Batch Name": "班级管理",
    "Asset": "资产台账", "Asset Movement": "资产调拨", "Asset Repair": "资产维修",
}


def require(condition, message="当前账号不可办理这项操作。", *, denied=False):
    if not condition:
        frappe.throw(message, frappe.PermissionError if denied else frappe.ValidationError)


def authorize(company, *, lock=False):
    user = frappe.session.user
    require(isinstance(company, str) and bool(company) and user != "Guest", denied=True)
    # Never accept a default company or a canteen-restricted administrator.
    if user != "Administrator":
        granted = frappe.get_roles(user)
        if "System Manager" not in granted:
            require(roles.ADMIN in granted and not set(granted).intersection(roles.PORTAL_ROLES), denied=True)
            limits = frappe.get_all("User Permission", filters={"user": user},
                                    fields=["allow", "for_value", "apply_to_all_doctypes"])
            require(any(p.allow == "Company" and p.for_value == company and p.apply_to_all_doctypes
                        for p in limits) and not any(p.allow in SCOPE.values() for p in limits), denied=True)
        else:
            require(frappe.has_permission("User", "write"), denied=True)
    require(frappe.has_permission("Company", "read", doc=company), denied=True)
    if lock:
        require(frappe.db.get_value("Company", company, "name", for_update=True), denied=True)


def names(value, max_size=100):
    require(isinstance(value, list) and len(value) <= max_size
            and all(isinstance(v, str) and 0 < len(v) <= 140 for v in value), "请核对所选项目。")
    return sorted(set(value))


def check_roles(values, *, portal=False):
    selected = names(values, 15)
    allowed = MANAGED + (roles.PORTAL_ROLES if portal else ())
    require(selected and set(selected).issubset(allowed), "该角色需要系统管理员单独授权。", denied=True)
    require(not conflicts(selected), "不能兼任。" + "、".join(sorted(conflicts(selected))))
    enabled = set(frappe.get_all("Role", filters={"name": ["in", selected], "disabled": 0}, pluck="name"))
    require(enabled == set(selected), "所选岗位已停用，请重新选择。")
    return selected


def matrix():
    result = {}
    for dt, title in DOCUMENTS.items():
        if not frappe.db.exists("DocType", dt):
            continue
        grants = {}
        for p in frappe.get_meta(dt).permissions:
            if p.role in MANAGED and not p.permlevel and not p.if_owner:
                grants[p.role] = [op for op in ("read", *ACTIONS, "export") if p.get(op)]
        if grants:
            result[dt] = dict(title=title, grants=grants)
    return result


def validate_limits(value, selected):
    disabled = names(value, len(DOCUMENTS) * len(ACTIONS))
    if disabled:
        allowed = {dt + "." + op for dt, data in matrix().items()
                   for role in selected for op in data["grants"].get(role, []) if op in ACTIONS}
        require(set(disabled) <= allowed, "只可收紧已授权的操作。")
    return disabled


def blocked(user):
    if user in ("Administrator", "Guest") or not frappe.db.table_exists(POLICY):
        return set()
    # Request-local cache only. Remove stale restrictions when an account is
    # deliberately returned to the standard template.
    cache = frappe.flags.setdefault("tjy_account_limits", {})
    if user not in cache:
        data = frappe.db.get_value(POLICY, {"account": user}, "restrictions")
        cache[user] = set(json.loads(data or "[]"))
    return cache[user]


def document_access(doc, user=None, ptype=None, **kwargs):
    if ptype not in ACTIONS:
        return True
    return doc.doctype + "." + ptype not in blocked(user or frappe.session.user)


def enforce(doc, method=None):
    if frappe.session.user in ("Administrator", "Guest"):
        return
    actions = ["create" if doc.is_new() else "write"]
    if doc.get("docstatus") == 1:
        actions.append("submit")
    for op in actions:
        require(document_access(doc, ptype=op),
                f"本园岗位未授权{ACTIONS[op]}「{DOCUMENTS[doc.doctype]}」。", denied=True)


def audit(company, target, action, summary):
    frappe.get_doc(dict(doctype=LOG, company=company, target_account=target, actor=frappe.session.user,
                        operation=action, summary=summary)).insert(ignore_permissions=True)


def templates(company):
    result = []
    for row in frappe.get_all(POSITION, {"company": company}, ["name", "title", "role_set", "restrictions", "modified"],
                              order_by="title"):
        result.append(dict(id=row.name, title=row.title, roles=json.loads(row.role_set),
                           disabled=json.loads(row.restrictions), modified=str(row.modified)))
    return result


@frappe.whitelist(methods=["POST"])
def save_template(company: str, title: str, role_set, disabled, template: str = "", modified: str = ""):
    authorize(company, lock=True)
    title = title.strip()
    require(1 <= len(title) <= 32 and title not in set(roles.APP_ROLES) | set(roles.LABELS.values())
            and not any(s in title for s in "<>\r\n"), "请使用 1 至 32 字的不重复岗位名称。")
    selected = check_roles(frappe.parse_json(role_set))
    limits = validate_limits(frappe.parse_json(disabled), selected)
    other = frappe.db.get_value(POSITION, {"company": company, "title": title}, "name")
    require(not other or other == template, "本园已有同名岗位。")
    if template:
        require(frappe.db.exists(POSITION, {"name": template, "company": company}), denied=True)
        doc = frappe.get_doc(POSITION, template, for_update=True)
        require(str(doc.modified) == modified, "岗位模板已更新，请刷新。")
    else:
        doc = frappe.new_doc(POSITION)
    doc.update(dict(company=company, title=title, role_set=frappe.as_json(selected), restrictions=frappe.as_json(limits)))
    doc.save(ignore_permissions=True)
    audit(company, title, "修改模板" if template else "新建模板",
          "、".join(selected) + f" · 限制 {len(limits)} 项操作。已分配账号保留原配置。")
    return doc.name
