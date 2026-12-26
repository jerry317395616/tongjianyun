"""Per-company DingTalk directory. No mutations of Employee, Department, User or permissions."""

import json
import re
import secrets
from datetime import timedelta
from time import monotonic

import frappe
from frappe.utils import get_datetime, now_datetime
from frappe.utils.password import get_decrypted_password, remove_encrypted_password, set_encrypted_password
from frappe.utils.scheduler import is_scheduler_inactive

from tongjianyun.canteen_ops.common import permission, require

from . import access, dingtalk, matching

LINK = "Tjy DingTalk Link"
RUN = "Tjy DingTalk Run"
JOB = "tongjianyun.tongjianyun_integrations.directory.run_pull"
WORKFLOW = "一键同步"
FIELDS = "name company app_key root_id root_title revision schedule daily_hour checked_at synced_at attempted_at active_run".split()
POLICIES = {"manual": "手动", "hourly": "每小时", "daily": "每日"}
PANELS = {"organization", "people", "matching", "classes", "policy", "history"}


def _json(value):
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"))


def _guard(company):
    admin, schools = access.scope()
    permission(
        admin and isinstance(company, str) and company in schools, "请使用有本园管理权限的童健云管理员账号。"
    )


def _row(company, *, lock=False, full=False):
    fields = FIELDS + (["snapshot", "bindings"] if full else [])
    return frappe.db.get_value(LINK, {"company": company}, fields, as_dict=True, for_update=lock)


def _stale(row, now):
    return row.active_run and (
        not row.attempted_at or now - get_datetime(row.attempted_at) > timedelta(minutes=15)
    )


def _audit(company, action, state, note):
    doc = frappe.get_doc({"doctype": RUN, "company": company, "action": action, "state": state, "note": note})
    if state not in ("排队中", "同步中"):
        doc.finished_at = now_datetime()
    return doc.insert(ignore_permissions=True).name


def _finish(run, state, note):
    frappe.db.set_value(RUN, run, dict(state=state, note=note, finished_at=now_datetime()))


def _write(row, *, workflow=None, **values):
    values["revision"] = secrets.token_hex(12)
    if workflow is not None:
        # Bind counts to the exact directory version published in this transaction.
        snap = json.loads(values["snapshot"])
        snap["workflow"] = dict(workflow, revision=values["revision"])
        values["snapshot"] = _json(snap)
    frappe.db.set_value(LINK, row.name, values)
    row.update(values)


def _expire(row):
    if _stale(row, now_datetime()):
        _finish(row.active_run, "失败", "任务超时，已保留前次数据。")
        _write(row, active_run=None)


def _check_revision(row, revision):
    require((row.revision if row else "") == revision, "配置或通讯录已变化，请刷新后再操作。")


def _locked(company, revision, full=False):
    _guard(company)
    row = _row(company, lock=True, full=full)
    require(row and row.app_key, "请先验证并保存本园钉钉应用。")
    _check_revision(row, revision)
    _expire(row)
    require(not row.active_run, "正在同步，请等待任务完成。")
    return row


def view(company, admin, panel):
    permission(isinstance(panel, str) and panel in PANELS | {"", "dingtalk", "home"})
    if panel in PANELS:
        permission(admin, "仅童健云管理员可以管理通讯录。")
    full = panel in ("organization", "people", "matching")
    row = _row(company, full=full)
    connected = bool(row and row.app_key)
    result = dict(
        manager=admin,
        configured=connected,
        synced_at=str(row.synced_at)[:19] if connected and row.synced_at else "",
    )
    if not admin:
        return result
    stale = bool(row and _stale(row, now_datetime()))
    result.update(
        revision=row.revision if row else "",
        busy=bool(row and row.active_run and not stale),
        stale=stale,
        scheduler=not is_scheduler_inactive(verbose=False),
    )
    if connected:
        result.update(
            key_hint="••••" + row.app_key[-4:],
            root=row.root_id,
            title=row.root_title,
            checked=str(row.checked_at)[:19],
            schedule=row.schedule,
            hour=row.daily_hour,
        )
    if connected and full:
        snap = json.loads(row.snapshot or "{}")
        result["departments"] = snap.get("departments", [])
        if panel in ("people", "matching"):
            people, employees = matching.display(
                snap, json.loads(row.bindings or "{}"), matching.roster(company)
            )
            result.update(people=people, employees=employees)
    logs = frappe.get_all(
        RUN,
        filters=dict(company=company),
        fields=["creation", "owner", "action", "state", "note", "finished_at"],
        order_by="creation desc",
        limit_page_length=100 if panel == "history" else 1,
    )
    result["logs"] = logs
    return result


def _credentials(row):
    return get_decrypted_password(LINK, row.name, "app_secret", raise_exception=False)


@frappe.whitelist(methods=["POST"])
def connect(company, revision, root, app_key="", app_secret=""):
    _guard(company)
    before = _row(company)
    _check_revision(before, revision)
    require(all(isinstance(x, str) for x in (app_key, app_secret, root)), "请核对接入参数。")
    key, secret, root = app_key.strip(), app_secret.strip(), root.strip()
    if before and before.app_key:
        require(
            root == before.root_id and key in ("", before.app_key), "更换应用或根部门前，请先解除旧连接。"
        )
        key = before.app_key
        secret = secret or _credentials(before)
    require(
        re.fullmatch(r"[A-Za-z0-9_.-]{6,140}", key)
        and secret
        and 6 <= len(secret) <= 256
        and re.fullmatch(r"[1-9][0-9]{0,18}", root),
        "请填写有效的应用凭据及根部门编号。",
    )
    try:
        root_name = dingtalk.Client(key, secret, root).verify()
    except dingtalk.DirectoryError as exc:
        _audit(company, "验证连接", "失败", str(exc))
        return {"error": str(exc)}
    # Serialize first use and key uniqueness after the network call, never during it.
    frappe.db.get_value("DocType", LINK, "name", for_update=True)
    row = _row(company, lock=True)
    _check_revision(row, revision)
    if row:
        _expire(row)
        require(not row.active_run, "正在同步，请稍后再试。")
    other = frappe.db.get_value(LINK, {"app_key": key}, "company", for_update=True)
    require(not other or other == company, "应用已用于其他园所，请使用本园专属应用。")
    if not row:
        row = frappe.get_doc(dict(doctype=LINK, company=company, schedule="manual", daily_hour=8)).insert(
            ignore_permissions=True
        )
    set_encrypted_password(LINK, row.name, secret, "app_secret")
    _write(row, app_key=key, root_id=root, root_title=root_name, checked_at=now_datetime())
    _audit(company, "验证连接", "成功", "企业内部应用与部门、人员读取权限已验证。")
    return {"ok": True}


@frappe.whitelist(methods=["POST"])
def disconnect(company, revision, confirm):
    _guard(company)
    require(confirm == company, "请输入本园全称以确认解除连接。")
    row = _row(company, lock=True)
    _check_revision(row, revision)
    require(row and row.app_key, "本园尚未接入。")
    if row.active_run:
        _finish(row.active_run, "已取消", "已解除连接，不再保存同步结果。")
    remove_encrypted_password(LINK, row.name, "app_secret")
    _write(
        row,
        app_key=None,
        root_id=None,
        root_title=None,
        checked_at=None,
        snapshot=None,
        bindings=None,
        department_links=None,
        provisioning=None,
        school_links=None,
        active_run=None,
        synced_at=None,
        attempted_at=None,
        schedule="manual",
        daily_hour=8,
    )
    _audit(company, "解除连接", "成功", "本园连接凭据、通讯录快照和集成关联已清除，保留日志。")
    return {"ok": True}


@frappe.whitelist(methods=["POST"])
def policy(company, revision, schedule, hour="8"):
    row = _locked(company, revision)
    require(
        isinstance(schedule, str)
        and schedule in POLICIES
        and re.fullmatch(r"([0-9]|1[0-9]|2[0-3])", str(hour)),
        "请选择有效的同步频率和小时。",
    )
    _write(row, schedule=schedule, daily_hour=int(hour))
    note = POLICIES[schedule] + (f" {hour} 时" if schedule == "daily" else "")
    _audit(company, "调整策略", "成功", note)
    return {"ok": True}


@frappe.whitelist(methods=["POST"])
def bind(company, revision, key, employee, employee_version=""):
    row = _locked(company, revision, full=True)
    require(isinstance(key, str) and isinstance(employee, str), "请核对人员选择。")
    if employee:
        require(
            frappe.db.get_value(
                "Employee",
                {"name": employee, "company": company, "status": "Active"},
                "name",
                for_update=True,
            ),
            "请选择本园在职员工。",
        )
    bindings = json.loads(row.bindings or "{}")
    action = matching.change(
        json.loads(row.snapshot or "{}"), bindings, matching.roster(company), key, employee, employee_version
    )
    _write(row, bindings=_json(bindings))
    _audit(company, action, "成功", "仅调整集成中心关联，未改动员工档案和登录账号。")
    return {"ok": True}


def _queue(row, action):
    run = _audit(row.company, action, "排队中", "等待后台读取组织及人员。")
    _write(row, active_run=run, attempted_at=now_datetime())
    frappe.enqueue(JOB, queue="long", timeout=600, enqueue_after_commit=True, company=row.company, run=run)


@frappe.whitelist(methods=["POST"])
def sync(company, revision):
    row = _locked(company, revision)
    _queue(row, "手动同步")
    return {"ok": True}


def _due(row, now):
    if not row.app_key or row.active_run:
        return False
    last = get_datetime(row.attempted_at) if row.attempted_at else None
    if row.schedule == "hourly":
        return not last or now - last >= timedelta(hours=1)
    if row.schedule == "daily":
        today = now.replace(hour=row.daily_hour, minute=0, second=0, microsecond=0)
        return now >= today and (not last or last < today)
    return False


def dispatch_due():
    if is_scheduler_inactive(verbose=False):
        return
    for company in frappe.get_all(
        LINK, filters={"app_key": ["is", "set"]}, pluck="company", limit_page_length=0
    ):
        row = _row(company, lock=True)
        if not row:
            continue
        _expire(row)
        if _due(row, now_datetime()) and company in access.scope()[1]:
            _queue(row, "定时同步")


def _pull(row):
    secret = _credentials(row)
    if not secret:
        raise dingtalk.DirectoryError("无法读取本园凭据，请更新密钥。")
    departments, people = dingtalk.Client(row.app_key, secret, row.root_id).fetch(row.root_title)
    snap = matching.snapshot(departments, people, matching.roster(row.company))
    payload = _json(snap)
    if len(payload.encode("utf-8")) > 6_000_000:
        raise dingtalk.DirectoryError("通讯录数据量过大，请缩小授权范围。")
    return payload, len(departments), len(people)


def run_pull(company, run):
    """Worker only. Claim once, release the lock before I/O, publish the full snapshot atomically."""
    row = _row(company, lock=True)
    if not row or row.active_run != run or frappe.db.get_value(RUN, run, "state") != "排队中":
        return
    workflow = frappe.db.get_value(RUN, run, "action") == WORKFLOW
    admin, schools = access.scope()
    wrong_user = workflow and frappe.db.get_value(RUN, run, "owner") != frappe.session.user
    if wrong_user or not admin or company not in schools or _stale(row, now_datetime()):
        _finish(run, "已取消", "授权已变化或任务超时，请重新发起。")
        _write(row, active_run=None)
        return
    frappe.db.set_value(RUN, run, {"state": "同步中", "note": "正在读取授权范围内的部门和人员。"})
    frappe.db.commit()
    deadline = monotonic() + 530  # Leave time to publish before the 600-second worker timeout.
    error = None
    report = None
    try:
        payload, departments, people = _pull(row)
    except dingtalk.DirectoryError as exc:
        error = str(exc)
    except Exception:
        error = "同步失败，请核对应用权限、网络和本园员工档案后重试。"
    if workflow and not error:
        from . import sync_workflow

        # The school context must see any disconnect during the first pull.
        frappe.db.rollback()
        report = sync_workflow.inspect_school(row, json.loads(payload), deadline)
    # Finish the read transaction before rechecking the active job and publishing.
    frappe.db.rollback()
    current = _row(company, lock=True, full=not workflow and not error and bool(row.synced_at))
    if not current or current.active_run != run:
        return
    admin, schools = access.scope()
    if (
        not admin or company not in schools
        or _stale(current, now_datetime()) or current.revision != row.revision
    ):
        _finish(run, "已取消", "授权或配置已变化，或任务超时，请重新发起。")
        _write(current, active_run=None)
        return
    if error:
        _finish(run, "失败", error)
        _write(current, active_run=None)
        return
    note = f"已更新 {departments} 个部门、{people} 名人员，未自动关联或更改账号。"
    if report is not None:
        _write(current, active_run=None, snapshot=payload, synced_at=now_datetime(), workflow=report)
        _finish(run, report["state"], note + sync_workflow.log_note(report))
    else:
        # Directory-only jobs must not fetch school data or silently erase the
        # previous check. Its old revision marks it as historical in the UI.
        previous = json.loads(current.snapshot or "{}").get("workflow")
        if previous:
            payload = _json(dict(json.loads(payload), workflow=previous))
        _write(current, active_run=None, snapshot=payload, synced_at=now_datetime())
        _finish(run, "成功", note)
