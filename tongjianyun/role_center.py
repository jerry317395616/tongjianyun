"""On-demand school role review. Account maintenance stays with Frappe User managers."""
from collections import defaultdict

import frappe
from frappe.utils import today

from tongjianyun import business_roles as r
from tongjianyun.account_policy import blocked
from tongjianyun.business_admin import allowed_companies, is_business_admin
from tongjianyun.canteen_ops import common as c
from tongjianyun.role_controls import conflicts

BATCH = "Student Batch Name"
# These are checkpoints, not an alternate permission engine. The document's own
# role, workflow, company, assignment and business validations still apply.
CHECKS = {
    r.ADMIN: [(c.CANTEEN, "维护食堂", "write"), (c.TERM, "配置学期", "create")],
    r.DIRECTOR: [(c.WEEK, "审核食谱", "submit"), ("Material Request", "审批采购", "submit"),
                 ("Purchase Order", "确认订单", "submit"), ("Tongjianyun Weekly Meal Service", "归档", "submit")],
    r.HEALTH: [(c.WEEK, "编排食谱", "write"), (c.COMPANION, "陪餐", "create")],
    r.SAFETY: [("Tongjianyun Meal Safety Check", "食安检查", "submit"), (c.FINDING, "整改", "write")],
    r.BUYER: [("Material Request", "申请采购", "create"), ("Request for Quotation", "提交询价", "submit"),
              ("Purchase Order", "拟单", "create")],
    r.RECEIVER: [(c.RECEIVING, "登记验收", "create")],
    r.STOCK: [(c.RECEIVING, "复核验收", "submit"), ("Purchase Receipt", "入库", "submit"),
              (c.DAY, "复核日结", "submit")],
    r.KITCHEN: [(c.DAY, "登记供餐", "write"), (c.SAMPLE, "留样", "create")],
    r.TEACHER: [("Student Attendance", "点名", "submit"), ("Tongjianyun Meal Class Feedback", "进餐反馈", "create")],
    r.FINANCE: [(c.STATEMENT, "对账", "write"), ("Purchase Invoice", "发票制单", "create"),
                ("Tongjianyun Weekly Meal Service", "送交归档", "write")],
    r.OFFICE: [("Asset", "资产台账", "write"), ("Asset Movement", "调拨草稿", "create")],
    r.ACADEMIC: [("Student", "维护学籍", "write"), (BATCH, "管理班级", "write"), ("Course", "管理课程", "write")],
    r.CASHIER: [("Purchase Invoice", "核对发票", "read"), ("Payment Entry", "付款草稿", "create")],
}
ACTIONS = {"read": "查看", "write": "编辑", "create": "新建", "submit": "提交"}


def _system():
    return frappe.session.user == "Administrator" or "System Manager" in frappe.get_roles()


def _scope(company, canteen=None):
    c.permission(bool(company) and (_system() or is_business_admin()))
    if not _system():
        c.permission(company in allowed_companies())
    c.linked("Company", company)
    sites = c.allowed_values(c.CANTEEN)
    if not canteen:
        c.permission(not sites)
        return None
    site = c.linked(c.CANTEEN, canteen)
    c.permission(site.company == company and not site.disabled and (not sites or canteen in sites))
    return site


def _staff(company, canteen):
    members = set(frappe.get_all("User Permission", filters={
        "allow": "Company", "for_value": company, "apply_to_all_doctypes": 1,
    }, pluck="user")) - {"Administrator", "Guest"}
    if not members:
        return {}, {}
    limits = defaultdict(lambda: defaultdict(set))
    for row in frappe.get_all("User Permission", filters={
        "user": ["in", list(members)], "allow": ["in", ["Company", c.CANTEEN, BATCH]],
        "apply_to_all_doctypes": 1,
    }, fields=["user", "allow", "for_value"]):
        limits[row.user][row.allow].add(row.for_value)
    users = {u.name: u for u in frappe.get_all("User", filters={
        "name": ["in", list(members)], "user_type": "System User",
    }, fields=["name", "full_name", "enabled"], order_by="full_name, name")
             if not canteen or not limits[u.name][c.CANTEEN] or canteen in limits[u.name][c.CANTEEN]}
    if not users:
        return {}, {}
    for u in users.values():
        u.assigned = set()
        u.departed = False
    for row in frappe.get_all("Has Role", filters={"parenttype": "User", "parent": ["in", list(users)]},
                              fields=["parent", "role"]):
        users[row.parent].assigned.add(row.role)
    if frappe.db.exists("DocType", "Employee"):
        statuses = defaultdict(set)
        for e in frappe.get_all("Employee", {"company": company, "user_id": ["in", list(users)]},
                                ["user_id", "status"]):
            statuses[e.user_id].add(e.status)
        for name, states in statuses.items():
            users[name].departed = "Left" in states and "Active" not in states
    return users, limits


def _checkpoints(role, external):
    if external and role == r.HEALTH:
        return [("Tongjianyun Meal Publication", "供餐方菜单公示", "write")]
    if external and role == r.BUYER:
        return [("Tongjianyun Weekly Meal Service", "建立周总单", "create")]
    if external and role == r.RECEIVER:
        return [("Tongjianyun Meal Delivery Handover", "到园交接", "write")]
    return CHECKS.get(role, [])


def _workflow_review(external, ready):
    """Check actual active transitions, including local role changes, without modifying them."""
    dt = "Tongjianyun Weekly Meal Service"
    workflow = frappe.db.get_value("Workflow", {"document_type": dt, "is_active": 1}, "name")
    if not workflow:
        return ["本周供餐工作流未启用，请核对园所使用的办理方式。"]
    transitions = frappe.get_all("Workflow Transition", {"parent": workflow, "parenttype": "Workflow"},
                                 ["action", "allowed"])
    actions = {"核验本周供餐", "送交归档复核", "核实全部业务并归档"}
    if external:
        actions.update(("开始园外供餐", "按已公示菜单交接", "送交园外周核验"))
    else:
        actions.update(("开始园内供餐", "送交食谱审核", "食谱审核通过", "按缺口采购备料", "送交园内周核验"))
    missing = []
    for action in sorted(actions):
        allowed = {t.allowed for t in transitions if t.action == action}
        if not allowed:
            missing.append(f"未匹配「{action}」，请核对自定义流程。")
        elif not allowed.intersection(ready):
            missing.append(f"「{action}」缺少通过检查的账号 · {'、'.join(sorted(allowed))}")
    return missing


def _pending(company, canteen, active):
    from tongjianyun.canteen_ops.term_assignments import RULES
    filters = {"company": company, "docstatus": 0}
    if canteen:
        filters["canteen"] = canteen
    counts = defaultdict(int)
    for task in frappe.get_all(c.TASK, filters, ["assigned_to", "task_kind", "term_project"]):
        rule = RULES.get(task.task_kind)
        user = active.get(task.assigned_to)
        if rule and (not user or not user.assigned.intersection(rule[1])):
            counts[(task.task_kind, task.term_project)] += 1
    return [{"kind": k, "project": project, "count": n}
            for (k, project), n in sorted(counts.items())]


@frappe.whitelist(methods=["GET"])
def overview(company: str, canteen: str | None = None):
    site = _scope(company, canteen)
    external = site and site.service_mode == "园外供餐"
    manage = _system() and bool(frappe.has_permission("User", "write"))
    users, limits = _staff(company, canteen)
    active = {n: u for n, u in users.items() if u.enabled and not u.departed}
    clashes = {n: conflicts(u.assigned) for n, u in active.items()}
    issues = [{"name": active[n].full_name if manage else "本园账号", "issues": sorted(items)}
              for n, items in clashes.items() if items]
    batches = set()
    if frappe.db.exists("DocType", BATCH):
        batches = {b.name for b in frappe.get_all(BATCH, {"company": company, "disabled": 0},
                   ["name", "start_date", "end_date"]) if (not b.start_date or str(b.start_date) <= today())
                   and (not b.end_date or str(b.end_date) >= today())}
    installed = set(frappe.get_all("DocType", filters={"name": ["in", list({
        dt for checks in CHECKS.values() for dt, _, _ in checks
    } | {"Tongjianyun Meal Delivery Handover"})]}, pluck="name"))
    enabled = set(frappe.get_all("Role", filters={"name": ["in", r.APP_ROLES], "disabled": 0}, pluck="name"))
    required = set(r.CORE_ROLES)
    if external:
        required.difference_update({r.STOCK, r.KITCHEN})
    from tongjianyun.canteen_ops.home_opening import _suppliers
    from tongjianyun.canteen_ops.quote_channels import portal_suppliers
    from tongjianyun.www.meal_parent import guardian_links
    suppliers = _suppliers(company)
    linked = portal_suppliers(suppliers)
    parents = set() if c.allowed_values(c.CANTEEN) else {g.account for g in guardian_links(company=company)}
    rows = []
    available = set()
    for role in r.APP_ROLES:
        people = [u for u in active.values() if role in u.assigned]
        checks = _checkpoints(role, external)
        reasons = set()
        passed = 0
        if role not in enabled:
            reasons.add("角色停用或未安装")
        for u in people:
            missing = [label for dt, label, action in checks if dt not in installed
                       or not frappe.has_permission(dt, action, user=u.name) or dt + "." + action in blocked(u.name)]
            if role == r.TEACHER and not batches.intersection(limits[u.name][BATCH]):
                missing.append("未授权有效班级")
            if clashes[u.name]:
                missing.append("存在兼岗冲突")
            if not missing and role in enabled:
                passed += 1
                if frappe.has_permission("Tongjianyun Weekly Meal Service", "write", user=u.name):
                    available.add(role)
            reasons.update(missing)
        if any(role in u.assigned and u.name not in active for u in users.values()):
            reasons.add("有离职或停用账号，请核对交接")
        count = len(people)
        if role == r.SUPPLIER:
            count, passed = len(suppliers), len(linked)
            if count > passed:
                reasons.add(f"{count - passed} 家供应商未关联可用门户")
        if role == r.PARENT:
            count = passed = len(parents)
            if c.allowed_values(c.CANTEEN):
                reasons.add("仅园级账号可核对家长关联")
        rows.append(dict(role=role, title=r.LABELS.get(role, role), duty=r.DUTIES[role],
                         required=role in required, portal=role in r.PORTAL_ROLES,
                         checks=[dict(label=label, action=ACTIONS[action]) for dt, label, action in checks],
                         count=count, ready=passed, issues=sorted(reasons),
                         accounts=[dict(user=u.name, label=u.full_name) for u in people] if manage else []))
    return dict(rows=rows, workflow=_workflow_review(external, available), conflicts=issues, handovers=_pending(company, canteen, active), manage=manage,
                candidates=[dict(user=n, label=u.full_name) for n, u in active.items()
                            if manage and n != frappe.session.user and "System Manager" not in u.assigned
                            and limits[n]["Company"] == {company}])


@frappe.whitelist(methods=["POST"])
def assign(company: str, user: str, role: str, canteen: str | None = None):
    """Add one role, never replace permissions, grant school scope or alter other schools."""
    c.permission(_system() and frappe.has_permission("User", "write"))
    c.permission(role in r.SCHOOL_ROLES and user not in (frappe.session.user, "Guest", "Administrator"))
    _scope(company, canteen)
    target = frappe.get_doc("User", user, for_update=True)
    target.check_permission("write")
    members, limits = _staff(company, canteen)
    entry = members.get(user)
    c.permission(bool(entry and entry.enabled and not entry.departed and "System Manager" not in entry.assigned
                      and limits[user]["Company"] == {company}), "请选择本园独立授权的在岗账号。")
    c.require(frappe.db.exists("Role", {"name": role, "disabled": 0, "desk_access": 1}), "岗位未启用。")
    if role in entry.assigned:
        return
    if role == r.TEACHER:
        c.require(limits[user][BATCH] and frappe.db.exists(BATCH, {
            "name": ["in", list(limits[user][BATCH])], "company": company, "disabled": 0,
        }), "请先在用户权限中分配本园班级。")
    extra = conflicts(entry.assigned | {role}) - conflicts(entry.assigned)
    c.require(not extra, "不能兼任，请分开办理。" + "、".join(sorted(extra)))
    target.append("roles", {"role": role})
    target.save()
    c.require(frappe.db.exists("Has Role", {"parenttype": "User", "parent": user, "role": role}), "角色配置已变动，请核对角色配置文件。")
