"""Independent planning and review within the term's weekly task assignments."""

import frappe
from datetime import timedelta

from frappe.utils import escape_html, getdate

from tongjianyun.canteen_ops.common import TASK, TERM, WEEK, linked, permission, require


def assignments(week):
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
    tasks = frappe.get_all(TASK, filters={"term_project":term.name, "canteen":canteen, "week_start":monday,
        "docstatus":["<",2], "task_kind":["in",["编排周食谱","食谱审核"]]}, fields=["task_kind","assigned_to"])
    from tongjianyun.canteen_ops.term_schedule import term_weeks
    if not tasks and monday not in term_weeks(frappe.get_doc(TERM,term.name)):
        return None
    require(len(tasks) == 2 and {t.task_kind for t in tasks} == {"编排周食谱","食谱审核"}, "请先在学期项目中补齐本周的编排和审核任务。")
    users = {t.task_kind:t.assigned_to for t in tasks}
    return users["编排周食谱"], users["食谱审核"]


def context(doc):
    pair = assignments(doc)
    if not pair:
        return None
    planner, reviewer = pair
    user = frappe.session.user
    return dict(pending=bool(doc.review_pending), note=doc.review_return_note, planner=planner, reviewer=reviewer,
                can_send=doc.docstatus == 0 and not doc.review_pending and user == planner and doc.has_permission("write"),
                can_review=doc.docstatus == 0 and bool(doc.review_pending) and user == reviewer
                and user not in (planner, doc.owner) and doc.has_permission("submit"))


@frappe.whitelist(methods=["GET"])
def get_handoff(name):
    return context(linked(WEEK, name))


@frappe.whitelist(methods=["POST"])
def handoff(name, modified, action, reason=None):
    doc = linked(WEEK, name, lock=True)
    state = context(doc)
    require(state and doc.docstatus == 0, "请从该学期项目的待办打开食谱。")
    require(str(doc.modified) == str(modified), "食谱已更新，请刷新后再办理。")
    if action == "send":
        permission(state["can_send"], "请由本周编排责任人送审。")
        require(state["reviewer"] not in (doc.owner, state["planner"]), "请选择独立于编排人及创建人的审核人。")
        from tongjianyun.meal_planning import verify_purchase_weight_basis
        from tongjianyun.weekly_menu_checks import check_required_meals, check_submission

        check_required_meals(doc)
        check_submission(doc)
        require(len(doc.meals) == 25 and doc.stock_reviewed, "请先编排完整餐次并完成账面库存核对。")
        verify_purchase_weight_basis(doc)
        values = {"review_pending": 1, "review_return_note": None}
        message = "编排完成，已送交食谱审核。"
    elif action == "return":
        permission(state["can_review"], "请由本周独立审核人退回。")
        note = str(reason or "").strip()
        require(note and len(note) <= 500, "请填写 1 至 500 字的退回原因。")
        values = {"review_pending": 0, "review_return_note": note}
        message = "退回编排：" + escape_html(note)
    else:
        frappe.throw("未知的食谱办理动作。")
    frappe.db.set_value(WEEK, name, values)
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
        compare = lambda value: str(value if value is not None else "")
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
