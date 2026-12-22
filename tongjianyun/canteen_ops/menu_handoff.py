"""Independent planning and review within the term's weekly task assignments."""

import frappe
from contextvars import ContextVar
from datetime import timedelta

from frappe.utils import escape_html, getdate

from tongjianyun.canteen_ops.common import TASK, TERM, WEEK, linked, permission, require


_review_change = ContextVar('tjy_single_week_reviewer', default=None)


def _assignments(week):
    monday = getdate(week.week_start)
    terms = frappe.get_all(TERM, filters={"company":week.company, "from_date":["<=", monday + timedelta(days=6)],
        "to_date":[">=",monday], "docstatus":1, "separate_week_tasks":1},
        fields=["name","canteen","responsible_user","menu_reviewer"])
    if not terms:
        return None
    from tongjianyun.canteen_ops.service_flow import _menu_scope
    from tongjianyun.canteen_ops.outside_meals import external
    canteen, _ = _menu_scope(week)
    terms = [t for t in terms if t.canteen == canteen]
    if not terms or external(canteen):
        return None
    require(len(terms) == 1, "本食堂本周存在重叠的学期项目，请先确认归属。")
    term = terms[0]
    tasks = frappe.get_all(TASK, filters={"term_project": term.name, "canteen": canteen, "week_start": monday,
        "docstatus": ["<", 2], "task_kind": ["in", ["编排周食谱", "食谱审核", "准备采购"]]},
        fields=["task_kind", "assigned_to"])
    from tongjianyun.canteen_ops.term_schedule import term_weeks
    if not tasks and monday not in term_weeks(frappe.get_doc(TERM, term.name)):
        return None
    users = {t.task_kind: t.assigned_to for t in tasks}
    require(len(users) == len(tasks) and users.get("编排周食谱") and users.get("食谱审核"),
            "请先在学期项目中补齐本周的编排和审核任务。")
    return users


def assignments(week):
    users = _assignments(week)
    if users:
        return users["编排周食谱"], users["食谱审核"]


def context(doc):
    users = _assignments(doc)
    if not users:
        return None
    planner, reviewer = users["编排周食谱"], users["食谱审核"]
    buyer = users.get("准备采购") or reviewer
    user = frappe.session.user
    pending = bool(doc.review_pending and not doc.docstatus)
    snapshot = frappe.parse_json(doc.procurement_snapshot) or {}
    review = snapshot.get("menu_review") or {}
    weight = frappe.parse_json(doc.requirement_weight_snapshot) or {}
    conflict = bool(not doc.docstatus and not pending and reviewer in (doc.owner, planner))
    return dict(pending=pending, note=doc.review_return_note, planner=planner, reviewer=reviewer, buyer=buyer,
                reviewer_conflict=conflict,
                reviewed=bool((pending or doc.docstatus == 1) and review.get("by") == reviewer),
                stock=bool(doc.stock_reviewed), automatic=weight.get("confirmed_by") == "系统自动识别",
                weight=doc.requirement_weight_basis == "采购毛重" and bool(weight),
                can_send=doc.docstatus == 0 and not pending and user == planner and doc.has_permission("write"),
                can_review=pending and user == reviewer and user not in (planner, doc.owner)
                and doc.has_permission("submit"),
                can_purchase=pending and user == buyer and _purchase_access(doc))


def _purchase_access(doc):
    from tongjianyun.business_admin import can_manage
    return bool({"System Manager", "Purchase Manager"}.intersection(frappe.get_roles()) or can_manage(doc.company))


def check_purchase_actor(doc, *, stock=False):
    """During a handoff, ordinary company access alone is insufficient to sign off."""
    if doc.docstatus or not doc.get("review_pending"):
        return
    roles = {"System Manager", "Purchase Manager", "园务负责人", "童健云管理员"}
    if stock:
        roles.update({"Stock Manager", "库存主管"})
    if roles.intersection(frappe.get_roles()):
        return
    state = context(doc)
    permission(state and state["can_purchase"], "请由本周采购责任人或主管核对采购需求。")


def _check_menu(doc):
    from tongjianyun.meal_weights import published_weight_basis
    from tongjianyun.weekly_menu_checks import _report, check_required_meals, check_submission

    require(len(doc.meals) == 25, "请先初始化本周餐次，并补齐应供餐次。")
    plans = check_required_meals(doc)
    report = _report(doc, for_submission=True)
    check_submission(doc, report=report, for_review=True)
    return report, bool(plans) and published_weight_basis(plans)


def _purchase_progress(doc):
    """Preview only an aggregate. Procurement issues never prevent the planner from handing off."""
    from tongjianyun.meal_procurement import get_procurement_preview

    try:
        preview = get_procurement_preview(doc.name)
    except (frappe.PermissionError, frappe.ValidationError, frappe.DoesNotExistError):
        frappe.clear_last_message()
        return {"demand": None, "issues": None, "stale": False}
    snapshot = frappe.parse_json(doc.procurement_snapshot) or {}
    return dict(demand=preview["totals"]["ingredient_count"], issues=len(preview["blockers"]),
                stale=bool(doc.stock_reviewed and snapshot.get("reviewed_basis_hash") != preview["basis_hash"]))


@frappe.whitelist(methods=["GET"])
def review_checks(name, modified):
    doc = linked(WEEK, name)
    state = context(doc)
    permission(state and (state["can_send"] or state["can_review"]), "请由本周编排人或审核人办理。")
    require(str(doc.modified) == str(modified), "食谱已更新，请刷新后再核对。")
    if state.get("reviewer_conflict"):
        return {"blocker": "审核人与食谱创建人或编排人重复，请联系园方管理员在本页改派本周审核人。"}
    try:
        report, automatic = _check_menu(doc)
    except (frappe.ValidationError, frappe.DoesNotExistError) as error:
        frappe.clear_last_message()
        return {"blocker": str(error)}
    return dict(meals=len(report["meals"]), foods=report["ingredient_count"], purchase=_purchase_progress(doc),
                automatic=automatic and not state["weight"], rate=report["compliance"]["week"]["rate"],
                deviations=[{field: row.get(field) for field in
                             ("date", "scope", "label", "status", "value", "unit", "min", "max", "delta", "estimated")}
                            for row in report["compliance"]["comparisons"] if row["status"] != "达标"],
                estimated=any(row.get("estimated") for row in report["metrics"]),
                cautions=sum(bool(row["caution"]) for row in report["allergies"]),
                stock=state["stock"], weight=state["weight"], reviewer=state["reviewer"], buyer=state["buyer"])


@frappe.whitelist(methods=["GET"])
def get_handoff(name):
    state = context(linked(WEEK, name))
    if state:
        state["names"] = {role: frappe.utils.get_fullname(state[role]) or state[role]
                          for role in ("planner", "reviewer", "buyer")}
    return state


@frappe.whitelist(methods=["POST"])
def handoff(name, modified, action, reason=None):
    doc = linked(WEEK, name, lock=True)
    state = context(doc)
    require(state and doc.docstatus == 0, "请从该学期项目的待办打开食谱。")
    require(str(doc.modified) == str(modified), "食谱已更新，请刷新后再办理。")
    if action == "send":
        permission(state["can_send"], "请由本周编排责任人送审。")
        require(state["reviewer"] not in (doc.owner, state["planner"]), "请选择独立于编排人及创建人的审核人。")
        from tongjianyun.meal_weights import weight_evidence

        _, automatic = _check_menu(doc)
        values = {"review_pending": 1, "review_return_note": None}
        if automatic and not state["weight"]:
            values.update(weight_evidence(doc, automatic=True))
        snapshot = frappe.parse_json(doc.procurement_snapshot) or {}
        if snapshot.pop("menu_review", None):
            values["procurement_snapshot"] = frappe.as_json(snapshot) if snapshot else None
        message = "已送交食谱审核和采购核对。"
    elif action == "review":
        from frappe.utils import now_datetime

        permission(state["can_review"], "请由本周独立审核人核对食谱。")
        require(not state["reviewed"], "本版食谱已审核，请刷新后查看采购进度。")
        _check_menu(doc)
        snapshot = frappe.parse_json(doc.procurement_snapshot) or {}
        snapshot["menu_review"] = {"by": frappe.session.user, "at": str(now_datetime())}
        frappe.db.set_value(WEEK, name, "procurement_snapshot", frappe.as_json(snapshot))
        doc.add_comment("Comment", "已完成食谱审核。" if state["stock"] and state["weight"]
                        else "已完成食谱审核，待采购核对完成后发布。")
        return name
    elif action == "return":
        permission(state["can_review"], "请由本周独立审核人退回。")
        note = str(reason or "").strip()
        require(note and len(note) <= 500, "请填写 1 至 500 字的退回原因。")
        values = {"review_pending": 0, "review_return_note": note}
        message = "退回编排：" + escape_html(note)
    else:
        frappe.throw("未知的食谱办理动作。")
    frappe.db.set_value(WEEK, name, values)
    doc.update(values)
    from tongjianyun.canteen_ops.menu_workflow import sync
    sync(doc, "送交食谱审核" if action == "send" else "退回食谱编排")
    doc.add_comment("Comment", message)
    from tongjianyun.canteen_ops.term_projects import _queue
    for term in frappe.get_all(TASK, filters={"meal_week": name, "task_kind": "编排周食谱", "docstatus": ["<",2]}, pluck="term_project"):
        _queue(term)
    return name


def guard_save(doc):
    old = doc.get_doc_before_save()
    # These are server-owned fields. A draft save invalidates the handed-off version.
    doc.review_pending = int(bool(old and old.review_pending and doc.docstatus != 0))
    doc.review_return_note = old.review_return_note if old else None
    if old and old.review_pending and doc.docstatus == 1:
        fields = ("company","custom_tjy_canteen","week_start","raw_material_warehouse","kitchen_warehouse","revision",
                  "population_snapshot","requirement_weight_snapshot","procurement_snapshot","stock_reviewed")
        def compare(value):
            return str(value if value is not None else "")
        require(all(compare(doc.get(k)) == compare(old.get(k)) for k in fields), "送审后的食谱有改动，请保存并重新送审。")
        keys = ("name","meal_date","meal_type","production_plan","menu","planned_headcount","excluded_count",
                "adjustment_reason","service_suspended","suspension_reason")
        def content(rows):
            return [[compare(row.get(k)) for k in keys] for row in rows]
        require(content(doc.meals) == content(old.meals), "送审后的餐次有改动，请保存并重新送审。")


def guard_submit(doc):
    pair = assignments(doc)
    if pair:
        require(doc.review_pending, "请由编排人先送审本周食谱。")
        permission(frappe.session.user == pair[1] and pair[0] != pair[1], "请由本周任务指定的独立审核人提交。")


@frappe.whitelist(methods=["POST"])
def assign_week_reviewer(name, modified, reviewer):
    """Change one unstarted review task only. The term defaults and all other weeks are preserved."""
    from tongjianyun.canteen_ops import term_assignments as owners
    from tongjianyun.canteen_ops.common import lock_company
    from tongjianyun.canteen_ops.service_flow import _menu_scope

    doc = linked(WEEK, name, "write", lock=True)
    lock_company(doc.company)
    require(str(doc.modified) == str(modified) and not doc.docstatus and not doc.review_pending,
            "仅可调整尚未送审且未被他人修改的草稿，请刷新后再试。")
    pair = assignments(doc)
    require(pair and (pair[1] == doc.owner or pair[1] == pair[0]), "当前分工没有冲突，请在周任务中办理常规调整。")
    require(isinstance(reviewer, str) and reviewer not in (doc.owner, pair[0]), "审核人须独立于创建人和编排人。")
    site, monday = _menu_scope(doc)
    matches = frappe.get_all(TASK, filters=dict(company=doc.company, canteen=site, week_start=monday,
        assigned_to=pair[1], task_kind=owners.REVIEW, docstatus=0), pluck="name")
    require(len(matches) == 1, "请核对这周唯一的食谱审核任务。")
    task = linked(TASK, matches[0], "write", lock=True)
    term = linked(TERM, task.term_project, "write")
    permission(owners.may_transfer(term) and term.company == doc.company and term.canteen == site
               and term.docstatus == 1 and task.assigned_to == pair[1] and not task.docstatus)
    owners.validate_assignee(term, owners.REVIEW, reviewer)
    permission(doc.has_permission("submit", user=reviewer) and task.has_permission("read", user=reviewer))
    task.assigned_to = reviewer
    token = _review_change.set(task)
    try:
        task.save()
    finally:
        _review_change.reset(token)
    task.add_comment("Comment", "仅本周改派审核人 · " + escape_html(pair[1]) + " → " + escape_html(reviewer))
    return task.name
