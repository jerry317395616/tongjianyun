"""School-scoped integration overview. Read local records only, never initiate a sync."""

import json
from collections import Counter

import frappe
from frappe.utils import today

from tongjianyun.tongjianyun_school import organization
from tongjianyun.tongjianyun_supervision import menu_access

from . import directory as dd
from . import provisioning, school_sync, sync_workflow

TASKS = (dd.WORKFLOW, "手动同步", "定时同步")
METRICS = (
    "classes students families linked people pending review deferred active "
    "departments_pending departments_review"
).split()


def _tasks(company):
    # The audit log also contains local edits. Neither those nor the operator or
    # free-text notes belong in the list of sync jobs.
    return frappe.get_all(
        dd.RUN,
        filters={"company": company, "action": ["in", list(TASKS)]},
        fields=["action", "state", "creation", "finished_at"],
        order_by="creation desc",
        limit_page_length=20,
    )


def _todo(todos, title, panel, detail, action, *, exception=False, count=None, unit="", status=""):
    todos.append(
        dict(
            title=title,
            panel=panel,
            detail=detail,
            action=action,
            exception=exception,
            count=count,
            unit=unit,
            filter=status,
        )
    )


def _school(company, allowed, counts):
    # Use the same eligibility dates as school account assignment. A guardian
    # with multiple children in this school counts once, even across classes.
    if not allowed(school_sync.BATCH) or not school_sync._can_read(company, "classes"):
        return
    day = today()
    active = {
        b.name
        for b in frappe.get_all(
            school_sync.BATCH,
            filters={"company": company, "disabled": 0},
            fields=["name", "start_date", "end_date"],
            limit_page_length=0,
        )
        if (not b.start_date or str(b.start_date) <= day) and (not b.end_date or str(b.end_date) >= day)
    }
    counts["classes"] = len(active)
    if not (
        active
        and allowed("Student")
        and school_sync._can_read(company, "students")
        and frappe.db.has_column("Student", "custom_student_batch")
    ):
        return active
    batches = sorted(active)
    filters = {"enabled": 1, "custom_student_batch": ["in", batches]}
    counts["students"] = frappe.db.count("Student", filters)
    if allowed("Guardian") and allowed("Student Guardian") and school_sync._can_read(company, "families"):
        counts["families"] = frappe.db.sql(
            """SELECT COUNT(DISTINCT g.name) FROM `tabStudent` s
               JOIN `tabStudent Guardian` sg ON sg.parent=s.name
                   AND sg.parenttype='Student' AND sg.parentfield='guardians'
               JOIN `tabGuardian` g ON g.name=sg.guardian
               WHERE s.enabled=1 AND s.custom_student_batch IN %s""",
            (tuple(batches),),
        )[0][0]
    return active


def _linked(row, active, counts, todos):
    if active is None or row.root_id != "1":
        return
    day = today()
    years = school_sync._config(row).get("years", {})
    groups = [v for start, v in years.items() if start <= day <= v["end"]]
    if groups:
        targets = {link["target"] for g in groups for link in g["links"].values()}
        counts["linked"] = len(targets & active)
        if targets - active:
            _todo(
                todos,
                "关联班级已失效",
                "classes",
                "请检查本学年的班级及有效期。",
                "核对班级",
                exception=True,
                count=len(targets - active),
                unit="个班级",
            )


def _departments(row, counts, todos):
    comparison = organization._comparison(row.company, organization._departments(row.company))
    if comparison["revision"] != row.revision:
        return
    states = Counter(x["state"] for x in comparison["rows"])
    counts["departments_review"] = states["差异待核对"] + states["需复核"]
    counts["departments_pending"] = states["待选择"] + states["待确认"]
    if counts["departments_review"]:
        _todo(
            todos,
            "部门关联有变化",
            "organization",
            "核对部门名称、上下级及本次未返回的部门。",
            "核对部门",
            exception=True,
            status="review",
            count=counts["departments_review"],
            unit="个部门",
        )
    if counts["departments_pending"]:
        _todo(
            todos,
            "部门待关联",
            "organization",
            "确认钉钉部门对应的本校部门。",
            "关联部门",
            status="pending",
            count=counts["departments_pending"],
            unit="个部门",
        )


def _people(row, snap, counts, todos):
    if not isinstance(snap.get("people"), dict) or not provisioning.available(row.company):
        return
    try:
        ctx = provisioning._load(row.company)
    except frappe.PermissionError:
        # Integration membership alone does not confer account administration.
        frappe.clear_last_message()
        return
    if not ctx or ctx.row.revision != row.revision:
        return
    # Match quick onboarding exactly, including previously bound people now
    # absent from the directory. Multiple jobs/classes do not add people.
    totals = Counter(
        provisioning._state(ctx, item, provisioning._employee(ctx, item))[0]
        for item in ctx.directory.values()
    )
    counts["people"] = len(snap["people"])
    counts["active"] = totals["active"]
    for key, title, detail, action in (
        ("review", "人员关联待核对", "核对同名、档案冲突或人员变动。", "核对人员"),
        ("deferred", "已开通待补档", "补齐入职资料或核对本人已提交的资料。", "补齐档案"),
        ("pending", "人员待开通", "确认身份、岗位和数据范围后再开通账号。", "查看人员"),
    ):
        counts[key] = totals[key]
        if totals[key]:
            _todo(
                todos,
                title,
                "provision",
                detail,
                action,
                exception=key == "review",
                count=totals[key],
                unit="人",
                status=key,
            )


def _workflow(row, snap, todos, busy):
    report = sync_workflow.summary(row, snap)
    if not report:
        return {}
    if report["stale"] and not busy:
        _todo(todos, "上次核对结果已过期", "tasks", "资料已变化，请重新同步后核对。", "查看任务")
    # Teacher differences are included in class results; never add them twice.
    for stage, title in (
        ("classes", "班级与教师"),
        ("teachers", "任教关系"),
        ("students", "学生名册"),
        ("families", "家长关联"),
    ):
        part = report.get(stage)
        if not part:
            continue
        if part["state"] != "成功" or report["stale"]:
            report[stage] = dict(part, pending=None, total=None)
        if report["stale"]:
            continue
        if stage == "classes" and part["state"] == "跳过" and part["note"] != sync_workflow.NO_ACCESS:
            _todo(todos, "家校资料未核对", "tasks", part["note"], "查看任务", exception=True)
        elif part["state"] == "失败":
            panel = "classes" if stage == "teachers" else stage
            _todo(todos, title + "读取失败", panel, part["note"], "查看详情", exception=True)
        elif stage != "teachers" and part["state"] == "成功" and part["pending"]:
            detail = part["note"] or "查看差异后再决定是否关联或更新。"
            _todo(todos, title + "待核对", stage, detail, "去核对", count=part["pending"], unit="项")
    return report


def build(company, directory):
    """Called only after the integration overview's administrator and school checks."""
    if not directory.get("manager"):
        return {}
    dd._guard(company)
    counts, todos, tasks = dict.fromkeys(METRICS), [], _tasks(company)
    result = dict(counts=counts, todos=todos, tasks=tasks, workflow={})
    blocked = menu_access.restrictions()[0]

    def allowed(dt):
        return company not in blocked.get("DocType:" + dt, ()) and frappe.db.exists("DocType", dt)

    active = _school(company, allowed, counts)
    if not directory.get("configured"):
        _todo(todos, "尚未接入钉钉", "dingtalk", "验证本校应用及通讯录读取范围。", "配置接入")
        return result
    row = dd._row(company, full=True)
    if not row or not row.app_key or row.revision != directory["revision"]:
        _todo(todos, "同步状态已变化", "tasks", "请刷新后查看最新结果。", "查看任务")
        return result
    if directory.get("stale"):
        if tasks and tasks[0]["state"] in ("排队中", "同步中"):
            tasks[0]["state"] = "超时"
        _todo(
            todos, "同步任务超时", "tasks", "已保留上次成功结果，请重新发起同步。", "查看任务", exception=True
        )
    elif not directory.get("busy"):
        if tasks and tasks[0]["state"] == "失败" and str(tasks[0]["creation"]) >= str(row.checked_at or ""):
            _todo(
                todos,
                "最近一次同步失败",
                "history",
                "查看失败原因，核对授权后重试。",
                "查看日志",
                exception=True,
            )
        elif not row.synced_at:
            _todo(todos, "首次同步待执行", "tasks", "读取已授权的组织和人员。", "查看任务")
    if directory.get("schedule") in ("daily", "hourly") and directory.get("scheduler") is False:
        _todo(
            todos, "定时同步未运行", "policy", "站点调度已关闭，当前可手动同步。", "查看策略", exception=True
        )
    _linked(row, active, counts, todos)
    snap = json.loads(row.snapshot or "{}")
    if row.synced_at and snap:
        if allowed("Department"):
            if snap.get("departments"):
                _departments(row, counts, todos)
            if allowed("Employee"):
                _people(row, snap, counts, todos)
        if active is not None:
            result["workflow"] = _workflow(row, snap, todos, directory.get("busy"))
    todos.sort(key=lambda item: not item["exception"])
    return result
