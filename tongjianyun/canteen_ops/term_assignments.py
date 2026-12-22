"""School-scoped assignments for the stages of an academic meal project."""

import frappe
from frappe.utils import escape_html, getdate

from tongjianyun.business_admin import can_manage
from tongjianyun.canteen_ops.common import (
    DAY, TASK, TERM, WEEK, allowed_values, linked, permission, require, roles, submitted,
)

PLAN = "编排周食谱"
REVIEW = "食谱审核"
PROCURE = "准备采购"
KITCHEN = "逐餐供餐与日结"
CLOSE = "周核销"
OUTSIDE_MENU = "供餐方菜单公示"
OUTSIDE_DELIVERY = "到园成品交接"

# Role and permissions on the document where the assignee actually works.
RULES = {
    PLAN: ("menu_planner", {"保健与食品安全员"}, WEEK, "write"),
    REVIEW: ("menu_reviewer", {"园务负责人"}, WEEK, "submit"),
    PROCURE: ("procurement_owner", {"采购经办员", "Purchase User"}, "Material Request", "create"),
    KITCHEN: ("kitchen_owner", {"厨房经办员", "Stock User"}, DAY, "write"),
    CLOSE: ("week_close_owner", {"库存主管", "Stock Manager", "System Manager"}, WEEK, "read"),
    OUTSIDE_MENU: ("outside_menu_owner", {"保健与食品安全员", "园务负责人"}, "Tongjianyun Meal Publication", "write"),
    OUTSIDE_DELIVERY: ("outside_delivery_owner", {"现场验收员", "园务负责人"}, "Tongjianyun Meal Delivery Handover", "write"),
}


def kinds(canteen):
    from tongjianyun.canteen_ops.outside_meals import external

    return (OUTSIDE_MENU, OUTSIDE_DELIVERY) if external(canteen) else (PLAN, REVIEW, PROCURE, KITCHEN, CLOSE)


def assignee(term, kind):
    field = RULES.get(kind, (None,))[0]
    if kind == REVIEW and not term.get("separate_week_tasks"):
        return term.responsible_user
    return (term.get(field) if field else None) or term.responsible_user


def eligible(company, kind, user):
    if not user or user == "Guest":
        return False
    if not frappe.db.exists("User", {"name": user, "enabled": 1, "user_type": "System User"}):
        return False
    assigned = roles(user)
    schools = allowed_values("Company", user)
    if "童健云管理员" in assigned:
        from tongjianyun.business_admin import allowed_companies
        if company not in allowed_companies(user):
            return False
    elif company not in schools and (schools or "System Manager" not in assigned):
        return False
    from tongjianyun.account_policy import blocked
    _, required, doctype, action = RULES[kind]
    if doctype + "." + action in blocked(user):
        return False
    return bool((required | {"童健云管理员"}) & assigned and frappe.has_permission(TASK, "read", user=user)
                and frappe.has_permission(doctype, action, user=user))


def validate_assignee(term, kind, user):
    require(eligible(term.company, kind, user), f"「{kind}」请选择本园已启用且具有对应岗位权限的账号。")


def validate_project(term):
    selected = kinds(term.canteen)
    for kind in selected:
        validate_assignee(term, kind, term.get(RULES[kind][0]))
    if REVIEW in selected:
        require(term.menu_planner != term.menu_reviewer, "食谱编排与审核须由不同账号负责。")


def may_transfer(term):
    return can_manage(term.company) or "System Manager" in roles() or term.responsible_user == frappe.session.user


@frappe.whitelist()
@frappe.validate_and_sanitize_search_inputs
def eligible_users(doctype, txt, searchfield, start, page_len, filters):
    filters = frappe.parse_json(filters) or {}
    company, kind = filters.get("company"), filters.get("kind")
    if not company or kind not in RULES:
        return []
    permission(doctype == "User")
    linked("Company", company)
    if project := filters.get("term_project"):
        term = linked(TERM, project, "write")
        permission(term.company == company and (term.docstatus == 0 or may_transfer(term)))
    else:
        permission(frappe.has_permission(TERM, "create"))

    names = set(frappe.get_all("User Permission", filters={"allow": "Company", "for_value": company}, pluck="user"))
    names.update(frappe.get_all("Has Role", filters={"role": ["in", ["System Manager", "童健云管理员"]], "parenttype": "User"}, pluck="parent"))
    if not names:
        return []
    users = frappe.get_all(
        "User", filters={"name": ["in", sorted(names)], "enabled": 1, "user_type": "System User"},
        or_filters={key: ["like", f"%{txt}%"] for key in ("name", "full_name")},
        fields=["name", "full_name"], order_by="full_name asc, name asc", limit_page_length=0,
    )
    available = [(user.name, user.full_name) for user in users if eligible(company, kind, user.name)]
    return available[start:start + min(page_len, 50)]


def _frozen_menu_tasks(menu, current, proposed):
    if menu and menu.review_pending:
        return True
    planner = proposed.get(PLAN, current.get(PLAN))
    reviewer = proposed.get(REVIEW, current.get(REVIEW))
    return bool(planner and planner == reviewer or menu and reviewer == menu.owner)


@frappe.whitelist(methods=["POST"])
def transfer(term_project, assignments, modified):
    from tongjianyun.canteen_ops.term_projects import _progress, _queue
    from tongjianyun.canteen_ops.term_schedule import term_weeks
    from tongjianyun.canteen_ops.task_menus import WeekMenus

    term = submitted(linked(TERM, term_project, "write", lock=True))
    term.check_permission("submit")
    permission(may_transfer(term))
    require(term.separate_week_tasks, "请先启用分岗办理。")
    require(str(term.modified) == str(modified), "项目已更新，请刷新后重新分派。")
    incoming = frappe.parse_json(assignments)
    require(isinstance(incoming, dict) and incoming and set(incoming) <= set(kinds(term.canteen)),
            "请选择需要转交的任务和新责任人。")
    for kind, user in incoming.items():
        require(isinstance(user, str) and user.strip() == user, "请选择有效的责任人账号。")
        validate_assignee(term, kind, user)
    if REVIEW in kinds(term.canteen):
        require(incoming.get(PLAN, assignee(term, PLAN)) != incoming.get(REVIEW, assignee(term, REVIEW)),
                "食谱编排与审核须由不同账号负责。")

    schedule = term_weeks(term)
    scope = WeekMenus(term.company, schedule, lock=True)
    progress = {
        (getdate(row["monday"]), step["kind"]): step["complete"]
        for row in _progress(term, schedule) for step in row["steps"]
    }
    tasks = frappe.qb.get_query(
        TASK, filters={"term_project": term.name, "company": term.company, "canteen": term.canteen, "docstatus": ["<", 2]},
        fields=["name", "week_start", "task_kind", "docstatus", "assigned_to"],
        for_update=True, ignore_permissions=True,
    ).run(as_dict=True)
    by_week = {}
    for task in tasks:
        by_week.setdefault(getdate(task.week_start), {})[task.task_kind] = task

    changed = dict.fromkeys(incoming, 0)
    preserved = dict.fromkeys(incoming, 0)
    for monday, group in by_week.items():
        selected, options = scope.match(term.canteen, monday)
        menu = frappe.get_doc(WEEK, selected.name) if selected else None
        current = {kind: task.assigned_to for kind, task in group.items()}
        proposed = {
            kind: user for kind, user in incoming.items() if kind in group
            and not group[kind].docstatus and (monday, kind) in progress and not progress[(monday, kind)]
        }
        hold_menu = bool(REVIEW in group and (
            not selected and options or _frozen_menu_tasks(menu, current, proposed)
        ))
        for kind, user in incoming.items():
            task = group.get(kind)
            if not task or task.assigned_to == user:
                continue
            if kind not in proposed or (kind in (PLAN, REVIEW) and hold_menu):
                preserved[kind] += 1
                continue
            frappe.db.set_value(TASK, task.name, "assigned_to", user)
            changed[kind] += 1

    fields = {RULES[kind][0]: user for kind, user in incoming.items()}
    if any(changed.values()) or any(term.get(field) != user for field, user in fields.items()):
        frappe.db.set_value(TERM, term.name, fields)
        lines = [
            f"{kind}：{escape_html(assignee(term, kind))} → {escape_html(user)}，"
            f"转交 {changed[kind]} 项，保留 {preserved[kind]} 项"
            for kind, user in incoming.items()
        ]
        term.add_comment("Comment", "调整学期任务分工<br>" + "<br>".join(lines))
        _queue(term.name)
    return {"changed": changed, "preserved": preserved}
