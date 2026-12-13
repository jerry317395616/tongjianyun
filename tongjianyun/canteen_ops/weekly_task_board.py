"""Week-scoped meal task board, backed by the same evidence as term project progress."""

import re
from datetime import timedelta

import frappe
from frappe.desk.form.load import get_attachments
from frappe.model import get_permitted_fields
from frappe.utils import getdate, strip_html

from tongjianyun.canteen_ops import term_assignments, term_projects, weekly_task_form
from tongjianyun.canteen_ops.common import CANTEEN, TASK, TERM, WEEK, linked, permission, records, require
from tongjianyun.canteen_ops.desk_labels import lookup_labels
from tongjianyun.canteen_ops.term_schedule import term_weeks

FIELDS = [
    "name",
    "docstatus",
    "task_kind",
    "due_date",
    "week_start",
    "assigned_to",
    "canteen",
    "company",
    "term_project",
    "management_task",
    "creation",
    "modified",
    "confirmed_at",
]
PRIORITY = {"Urgent": "紧急", "High": "重要", "Medium": "普通", "Low": "低"}


def week_of(value):
    day = getdate(value)
    return day - timedelta(days=day.weekday())


def projection(state, step, review_pending=False):
    note = step.get("status") or ""
    if state == 2:
        return "已取消", None
    if step.get("kind") == "准备采购" and not step.get("complete") and note in (
        "申请已审核，待下单", "部分下单", "采购明细待核对", "采购申请待核对", "申请已停止或替代，待核对", "申请已取消",
    ):
        return "进行中", None
    if state == 1 or step.get("complete"):
        return "已完成", 100
    if review_pending:
        return "待审核", None
    fraction = re.search(r"(\d+)\s*/\s*(\d+)", note)
    if fraction:
        done, total = map(int, fraction.groups())
        if total:
            return ("进行中" if done else "待开始"), round(100 * done / total)
    if note in ("编排中", "退回待修改", "待采购审核", "待核对采购需求", "已核对，待发布"):
        return ("待审核" if note == "待采购审核" else "进行中"), None
    return ("待开始", 0) if step else ("待办理", None)


def stages_for(rows, monday):
    result, requests = {}, {}
    visible = term_projects._visible(TERM, (r.term_project for r in rows))
    for name in visible:
        term = linked(TERM, name)
        scheduled = term_weeks(term).get(monday)
        if not scheduled:
            continue
        week = term_projects._progress(term, {monday: scheduled})[0]
        pending = bool(
            week["week"]
            and frappe.has_permission(WEEK, "read", doc=week["week"])
            and frappe.db.get_value(WEEK, week["week"], "review_pending")
        )
        for step in week["steps"]:
            kind = step["kind"]
            result[name, kind] = (step, bool(pending and kind == "食谱审核"))
            if kind == "准备采购" and not step["complete"] and week["request"]:
                requests[week["request"]] = step
    if requests and frappe.has_permission("Material Request", "read"):
        from tongjianyun.canteen_ops import request_progress
        names = list(requests)
        for start in range(0, len(names), 80):
            for name, stage in request_progress.list_status(names[start:start + 80]).items():
                if stage["group"] == "active":
                    requests[name]["next_stage"] = stage["stage"]
    return result


@frappe.whitelist()
def board(week=None, filters=None):
    permission(frappe.has_permission(TASK, "read"))
    monday = week_of(week)
    native = frappe.parse_json(filters) if filters else []
    permitted = set(get_permitted_fields(TASK)) | {"name", "docstatus", "creation", "modified", "owner"}
    require(
        isinstance(native, list)
        and all(
            isinstance(f, list)
            and len(f) in (4, 5)
            and f[0] == TASK
            and isinstance(f[1], str)
            and f[1] in permitted
            for f in native
        ),
        "请使用每周膳食任务的筛选条件。",
    )
    rows = records(
        TASK,
        [[TASK, "week_start", "=", monday], *[f[:4] for f in native]],
        FIELDS,
        order_by="due_date asc, name asc",
    )
    labels = lookup_labels(
        {
            CANTEEN: [r.canteen for r in rows],
            "User": [r.assigned_to for r in rows],
            TERM: [r.term_project for r in rows],
        }
    )
    priorities = {}
    managed = {r.management_task for r in rows if r.management_task}
    if managed and frappe.has_permission("Task", "read"):
        priorities = {
            r.name: PRIORITY.get(r.priority, r.priority)
            for r in records("Task", {"name": ["in", list(managed)]}, ["name", "priority"])
        }
    stages = stages_for(rows, monday)
    for row in rows:
        step, pending = stages.get((row.term_project, row.task_kind), ({}, False))
        row.stage, row.percent = projection(row.docstatus, step, pending)
        row.modified = str(row.modified)
        row.note = step.get("next_stage") or step.get("status")
        row.site = labels.get(CANTEEN, {}).get(row.canteen, row.canteen)
        row.person = labels.get("User", {}).get(row.assigned_to, row.assigned_to)
        row.term_title = labels.get(TERM, {}).get(row.term_project, row.term_project)
        row.priority = priorities.get(row.management_task)
        row.pop("management_task", None)
    return dict(
        rows=rows,
        week=str(monday),
        end=str(monday + timedelta(days=6)),
        number=monday.isocalendar().week,
        today=str(getdate()),
        create=frappe.has_permission(TASK, "create"),
        exportable=frappe.has_permission(TASK, "export"),
        write=frappe.has_permission(TASK, "write"),
        submit=frappe.has_permission(TASK, "submit"),
        delete=frappe.has_permission(TASK, "delete"),
    )


@frappe.whitelist()
def detail(name):
    task = linked(TASK, name)
    context = weekly_task_form.get_context(name)
    history = [dict(at=task.creation, by=task.owner, text="创建任务")]
    for change in frappe.get_all(
        "Version",
        filters={"ref_doctype": TASK, "docname": name},
        fields=["owner", "creation", "data"],
        order_by="creation desc",
        limit_page_length=50,
    ):
        delta = frappe.parse_json(change.data) or {}
        labels = {
            "assigned_to": "责任人",
            "due_date": "截止日期",
            "remarks": "办理说明",
            "docstatus": "单据状态",
            "meal_week": "关联食谱",
        }
        changed = [labels[x[0]] for x in delta.get("changed", []) if x and x[0] in labels]
        if changed:
            history.append(dict(at=change.creation, by=change.owner, text="更新" + "、".join(changed)))
    if task.confirmed_at:
        history.append(dict(at=task.confirmed_at, by=None, text="任务已办结"))
    for log in frappe.get_all(
        "Comment",
        filters={"reference_doctype": TASK, "reference_name": name, "comment_type": "Comment"},
        fields=["owner", "creation", "content"],
        order_by="creation desc",
        limit_page_length=30,
    ):
        history.append(dict(at=log.creation, by=log.owner, text=strip_html(log.content or "")))
    labels = lookup_labels({"User": [r["by"] for r in history if r["by"]]})
    for row in history:
        row["by"] = labels.get("User", {}).get(row["by"], row["by"])
    menu_name = context.get("menu", {}).get("menu") if context.get("handoff") else None
    menu_modified = str(frappe.db.get_value(WEEK, menu_name, "modified")) if menu_name else None
    return dict(
        context=context,
        menu_modified=menu_modified,
        remarks=task.remarks,
        history=sorted(history, key=lambda r: str(r["at"]), reverse=True),
        attachments=get_attachments(TASK, name),
        modified=str(task.modified),
        write=not task.docstatus and task.has_permission("write"),
        submit=not task.docstatus and task.has_permission("submit"),
        delete=not task.docstatus and task.has_permission("delete"),
    )


@frappe.whitelist(methods=["POST"])
def update_tasks(tasks, action, value=None, remarks=None):
    incoming = frappe.parse_json(tasks)
    require(
        isinstance(incoming, list)
        and 0 < len(incoming) <= 100
        and all(
            isinstance(x, dict) and isinstance(x.get("name"), str) and x.get("modified") for x in incoming
        ),
        "请一次选择 1 至 100 项任务。",
    )
    require(len({x["name"] for x in incoming}) == len(incoming), "请勿重复选择任务。")
    permission_type = {
        "assign": "write",
        "date": "write",
        "edit": "write",
        "complete": "submit",
        "delete": "delete",
    }.get(action)
    require(permission_type, "请选择有效的任务操作。")
    for entry in sorted(incoming, key=lambda x: x["name"]):
        task = linked(TASK, entry["name"], permission_type, lock=True)
        require(not task.docstatus, "仅草稿任务可执行此操作。")
        require(
            str(task.modified) == entry["modified"],
            "任务已更新，请刷新后再操作。",
            frappe.TimestampMismatchError,
        )
        if action == "complete":
            task.submit()
        elif action == "delete":
            frappe.delete_doc(TASK, task.name)
        else:
            if action == "assign":
                term = linked(TERM, task.term_project)
                if term.separate_week_tasks:
                    term_assignments.validate_assignee(term, task.task_kind, value)
                else:
                    require(
                        value
                        and frappe.db.exists("User", {"name": value, "enabled": 1})
                        and task.has_permission("read", user=value),
                        "请选择能够查看该任务的在用账号。",
                    )
                task.assigned_to = value
            else:
                require(value and re.fullmatch(r"\d{4}-\d{2}-\d{2}", str(value)), "请选择有效截止日期。")
                task.due_date = getdate(value)
                if action == "edit":
                    task.remarks = str(remarks or "").strip()
            task.save()
    return len(incoming)
