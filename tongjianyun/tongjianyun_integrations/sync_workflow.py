"""Read-only school checks following a successful internal directory pull.

Only counters go into the directory snapshot. The existing two-pass school
preview must fetch current source records again before any administrator action.
"""

from time import monotonic

import frappe
from frappe.utils import now, today

from . import directory as dd
from . import school_sync as school
from .class_matching import class_rows

STEPS = ("classes", "teachers", "students", "families")
NO_ACCESS = "当前账号无此项查看权限。"
NEED_CLASSES = "请先确认本学年班级关联。"


@frappe.whitelist(methods=["POST"])
def start(company, revision):
    row = dd._locked(company, revision)
    dd._queue(row, dd.WORKFLOW)
    return {"ok": True}


def _step(state, note="", *, total=0, pending=0):
    return dict(state=state, total=total, pending=pending, note=note)


def _counts(rows, note=""):
    return _step("成功", note, total=len(rows), pending=sum(r["status"] != "已关联" for r in rows))


def _class_checks(ctx, client, report):
    groups = client.classes()
    for key, group in groups.items():
        group["staff"] = client.members(key, "teacher")
    rows = class_rows(ctx.company, groups, ctx.links, ctx.local, ctx.people)
    report["classes"] = _counts(rows)
    # Compare teaching assignments, including removals, multiple classes per
    # teacher, adviser changes and teachers missing from the new directory.
    total = pending = 0
    for row in rows:
        key = row["key"]
        old = ctx.links.get(key, {}).get("teachers", {})
        current = groups.get(key, {}).get("staff", {})
        before = pending
        for uid in old.keys() | current.keys():
            total += 1
            if (
                uid not in current
                or old.get(uid) != current[uid]
                or ctx.people.get(uid, {}).get("name") != current[uid]["name"]
            ):
                pending += 1
        # The ordinary class matcher drops teachers without a matching
        # employee identity. Make those cases visible on the class to-do too.
        if pending > before and row["status"] == "已关联":
            report["classes"]["pending"] += 1
    report["teachers"] = _step("成功", "按班级统计任教关系。", total=total, pending=pending)
    # The same school, name, grade, path and an active local target are required
    # before fetching children. Never trust a proposed name match or an old link.
    return [
        r["key"]
        for r in rows
        if r["status"] in ("已关联", "任教变更") and ctx.links[r["key"]].get("grade") == r["grade"]
    ]


def _roster_checks(ctx, client, scope, report):
    if not scope:
        report["students"] = report["families"] = _step("跳过", NEED_CLASSES)
        return
    note = f"仅核对已关联的 {len(scope)} 个班级。" if len(scope) < report["classes"]["total"] else ""
    sources = {}
    for mode in ("students", "families"):
        if not school._can_read(ctx.company, mode):
            report[mode] = _step("跳过", NO_ACCESS)
            continue
        ctx.mode = mode
        if mode == "students":
            sources = {key: dict(students=client.members(key, "student")) for key in scope}
        else:
            for key in scope:
                sources[key]["relations"] = [
                    dict(parent=p, child=s, **data) for (p, s), data in client.families(key).items()
                ]
        # Reuse the manual preview's cross-class duplicate / transfer checks.
        rows, _ = school._multi_rows(ctx, sources)
        report[mode] = _counts(rows, note)


def _inspect(row, snap, deadline, report):
    if row.root_id != "1":
        return "只接入了内部子部门，请核对全园授权范围。"
    if not school._can_read(row.company, "classes"):
        return NO_ACCESS
    day = today()
    periods = school._years(row.company)
    active = [y for y, period in periods.items() if y <= day <= period["end"]]
    if len(active) != 1:
        return "请在学校管理中核对本园当前学年。"
    report["year"] = active[0]
    report["year_end"] = periods[active[0]]["end"]
    ctx = school._context(row.company, row.revision, "classes", active[0])
    ctx.people = snap["people"]
    if monotonic() >= deadline:
        return "读取通讯录用时较长，请稍后重试家校核对。"
    client = school.SchoolClient(row.app_key, dd._credentials(row), row.root_id)
    client.deadline = min(client.deadline, deadline)
    client.check_school(row.root_title)
    scope = _class_checks(ctx, client, report)
    report["covered"] = len(scope)
    _roster_checks(ctx, client, scope, report)


def inspect_school(row, snap, deadline):
    """A failed stage cannot discard a good directory or expose upstream data."""
    report = dict(year="", covered=0)
    try:
        reason = _inspect(row, snap, deadline, report)
    except Exception:
        # Keep raw exceptions (which can include children's data) out of logs.
        reason = "请核对钉钉家校通讯录权限和本园资料后重试。"
        step = next(key for key in STEPS if key not in report)
        report[step] = _step("失败", reason)
        reason = "请先完成上一项核对。"
    for key in STEPS:
        if key not in report:
            report[key] = _step("跳过", reason)
    complete = (
        all(report[key]["state"] == "成功" for key in STEPS)
        and report["covered"] == report["classes"]["total"]
    )
    report.update(checked=now(), state="成功" if complete else "部分完成")
    return report


def log_note(report):
    # The run log is shared by admins with different school record permissions.
    if report["state"] == "成功":
        return "家校资料已核对，待确认事项请在集成中心查看。"
    return "家校核对未全部完成，请在集成中心查看原因并重试。"


def summary(row, snap):
    """Return counts only for records the current administrator can still see."""
    report = snap.get("workflow")
    if not report:
        return {}
    admin, companies = dd.access.scope()
    if not admin or row.company not in companies or not school._can_read(row.company, "classes"):
        return {}
    stale = report["revision"] != row.revision or bool(
        report.get("year_end") and today() > report["year_end"]
    )
    visible = dict(checked=report["checked"], year=report["year"], state=report["state"], stale=stale)
    for key in STEPS:
        if key in ("students", "families") and not school._can_read(row.company, key):
            visible[key] = _step("跳过", NO_ACCESS)
        else:
            visible[key] = dict(report[key])
    return visible
