"""Queued visual review. Nothing in the queue contains images, prompts, or API credentials."""

import json
import time
from datetime import timedelta

import frappe
from frappe.utils import get_datetime, now_datetime
from tongjianyun.tongjianyun_supervision import regional_video

from . import access as a, alerts, budget, capture, media, provider, reports, rules as r


def _terminal(task, state, note):
    task.state = state
    task.note = note
    task.deadline = None
    task.save(ignore_permissions=True)
    a.signal()


def _stop(task, state, note):
    # A review outage must not hide a positive or uncertain first observation.
    if task.kind in r.CAPTURES and (task.stage == 2 or task.state == "待复拍"):
        state = "待核查"
    _terminal(task, state, note)


def _locked(task_id):
    # Same lock order for ingestion and settlement. Never hold a DB lock over a network call.
    ref = frappe.db.get_value(a.TASK, task_id, ["company", "camera"], as_dict=True)
    point = (
        frappe.db.get_value(
            regional_video.POINT, ref.camera, regional_video.FIELDS.split(), as_dict=True, for_update=True
        )
        if ref.camera
        else None
    )
    policy, cfg = a.get_policy(ref.company, True)
    task = frappe.get_doc(a.TASK, task_id, for_update=True)
    return task, point, policy, cfg


def _valid(task, point, policy, cfg):
    if not (
        policy
        and policy.company == task.company
        and policy.revision == task.revision
        and a.valid_site(task.company, task.canteen)
    ):
        return False
    if task.kind == "图片测试":
        return True  # separately consented one-off test, never creates an alarm
    if not policy.enabled:
        return False
    if task.kind in r.CAPTURES:
        return bool(
            point
            and not point.disabled
            and point.name == task.camera
            and point.zone == task.zone
            and point.company == task.company
            and point.canteen == task.canteen
            and cfg["cameras"].get(point.name, {}).get("enabled")
            and r.for_point(cfg, point.name, point.zone) == json.loads(task.rules)
        )
    return task.kind in (*r.TEXT, "整改对比")


def _allowed_actor(task, policy):
    if not task.request_user:
        return True
    old = frappe.session.user
    try:
        if not frappe.db.get_value("User", task.request_user, "enabled"):
            return False
        frappe.set_user(task.request_user)
        if task.kind == r.CROSS:
            return bool(reports.validate_comparison(task))
        ctx = a.context(task.canteen, "manage" if task.kind in r.TEXT else "patrol")
        if task.kind == "整改对比" and not (ctx.can["handle"] or ctx.can["review"]):
            return False
        if task.kind == "手动" and not ctx.can["video"]:
            return False
        if task.kind == "图片测试" and not ctx.can["manage"]:
            return ctx.co == task.company and ctx.local and bool(policy and policy.enabled)
        return ctx.co == task.company
    except frappe.PermissionError:
        return False
    finally:
        frappe.set_user(old)


def _review(task, images):
    return task.stage > 1 or (task.kind == "图片测试" and len(images) == 3)


def _finish(task, point, cfg, checks, images, reply):
    report = json.loads(task.result)
    if task.kind in r.TEXT:
        obj = json.loads(reply)
        r.check(isinstance(obj, dict))
        report["summary"] = r.bounded_text(obj.get("summary"), 1200)
        task.result = a.encode(report)
        _terminal(task, "已完成", "仅供工作人员参考")
        return
    rows = r.parse(reply, checks, review=_review(task, images))
    previous = (report.get("rounds") or [None])[-1]
    report.setdefault("rounds", []).append(rows)
    task.result = a.encode(report)
    if task.kind not in r.CAPTURES:
        _terminal(
            task, "已完成", "试测不产生预警" if task.kind == "图片测试" else "仅供人工复核，不自动销项"
        )
        return
    emit, more, unknown = r.decisions(checks, rows, previous)
    links = report.setdefault("alarms", {})
    for rule, row in zip(checks, rows, strict=True):
        k = rule["id"]
        if k in emit and k not in links:
            frame = row.get("frame", 1)
            links[k] = alerts.emit(task, point, rule, images[frame - 1], cfg, frame=frame)
    task.result = a.encode(report)
    if more:
        if now_datetime() - get_datetime(task.occurred_at) > timedelta(minutes=2):
            _terminal(task, "待核查", "补传画面已超过复拍时限，请人工核查。")
            return
        task.state = "待复拍"
        task.note = "已提醒，请补充现场画面。" if links else "已要求采集端连续复拍两张图片。"
        task.deadline = now_datetime() + timedelta(seconds=90)
        task.save(ignore_permissions=True)
        a.signal()
    elif unknown:
        _terminal(task, "待核查", "画面不足或初检与复拍不一致，请人工核查。")
        budget.notify(task.company, cfg, "待核查", "存在需要人工核查的巡检记录")
    elif links:
        _terminal(task, "已预警", f"关联 {len(links)} 条预警，待人工核实。")
    elif rows and all(row["status"] == "不适用" for row in rows):
        _terminal(task, "不适用", "可见范围内没有应检人员，不计入正常率。")
    else:
        _terminal(task, "正常", "在适用的检查项中未发现疑似问题。")


def run(task_id):
    """Server-side job only. Atomic reservation prevents duplicate workers calling DeepSeek."""
    old = frappe.session.user
    try:
        frappe.set_user("Administrator")
        _run(task_id)
    except Exception:
        # Never allow an exception carrying a frame, provider secret or raw model reply into a job traceback.
        frappe.db.rollback()
        task, _, _, _ = _locked(task_id)
        if task.state in ("排队中", "分析中"):
            _stop(task, "失败", "巡检处理异常，请检查配置、图片和用量记录。")
            record = frappe.db.get_value(
                a.USAGE, dict(task=task.name, state="预占"), "name", for_update=True
            )
            if record:
                frappe.db.set_value(a.USAGE, record, "state", "待核对")
    finally:
        frappe.set_user(old)


def _run(task_id):
    task, point, policy, cfg = _locked(task_id)
    now = now_datetime()
    if task.state != "排队中":
        return
    if task.deadline and now > get_datetime(task.deadline):
        return _stop(task, "已超时", "任务等待过久，未发送图片。")
    if not _valid(task, point, policy, cfg) or not _allowed_actor(task, policy):
        return _stop(task, "已取消", "授权、点位或规则已变化，请重新发起。")
    secret = provider.credential()
    if not secret:
        return _stop(task, "失败", "请核对 Flow Provider 中的 DeepSeek 配置。")
    checks = json.loads(task.rules)
    images = [media.read(row) for row in json.loads(task.media)]
    instruction, limit = provider.plan(
        task.kind, checks, _review(task, images), json.loads(task.result).get("facts")
    )
    estimate = provider.request_keycost(instruction, limit, len(images))
    rec, reason = budget.reserve(task, policy, cfg, estimate, now)
    if not rec:
        return _stop(task, "预算暂停", reason)
    task.state = "分析中"
    task.deadline = now + timedelta(minutes=3)
    task.save(ignore_permissions=True)
    frappe.db.commit()
    start = time.monotonic()
    metrics = reply = None
    reason = ""
    try:
        metrics, reply = provider.send(instruction, limit, images, secret)
    except provider.Unavailable as error:
        reason = str(error)
    finally:
        del secret
    ms = round((time.monotonic() - start) * 1000)
    task, point, policy, cfg = _locked(task_id)
    rec = frappe.get_doc(a.USAGE, rec.name, for_update=True)
    budget.settle(rec, metrics, ms, reason)
    if task.state != "分析中" or rec.event_key != a.key(task.name, task.stage):
        return
    if not _valid(task, point, policy, cfg) or not _allowed_actor(task, policy):
        return _stop(task, "已取消", "分析期间授权变化，未采用返回内容。")
    if policy.enabled:
        budget.check_budget(policy, cfg, 0, now_datetime())
    if reason or not reply:
        return _stop(task, "失败", reason or "未取得完整分析，不能判定正常。")
    frappe.db.savepoint("patrol_result")
    try:
        _finish(task, point, cfg, checks, images, reply)
    except (TypeError, ValueError, KeyError):
        frappe.db.rollback(save_point="patrol_result")
        task.reload()
        _stop(task, "失败", "分析结果格式或检查项不完整，未判定正常。")
    except Exception:
        frappe.db.rollback(save_point="patrol_result")
        task.reload()
        _stop(task, "失败", "分析记录写入异常，已保留费用，请重新核查该任务。")


def _timeout(task):
    if task.state == "分析中":
        rec = frappe.db.get_value(a.USAGE, dict(task=task.name, state="预占"), "name", for_update=True)
        if rec:
            frappe.db.set_value(a.USAGE, rec, "state", "待核对")
    _stop(
        task,
        "已超时",
        {"待采集": "采集端未响应", "待复拍": "复拍超时，请人工核查"}.get(
            task.state, "分析超时，请核查用量。"
        ),
    )


def _maintenance(now):
    for name in frappe.get_all(
        a.TASK,
        filters=dict(deadline=["<", now], state=["in", r.ACTIVE]),
        pluck="name",
        limit_page_length=200,
    ):
        task = frappe.get_doc(a.TASK, name, for_update=True)
        if task.state in r.ACTIVE and task.deadline and get_datetime(task.deadline) < now:
            _timeout(task)
    for name in frappe.get_all(
        a.TASK, filters=dict(expires_at=["<", now]), pluck="name", limit_page_length=500
    ):
        task = frappe.get_doc(a.TASK, name, for_update=True)
        if task.expires_at and get_datetime(task.expires_at) < now and task.state not in r.ACTIVE:
            meta = json.loads(task.media)
            media.expire(meta, True)
            frappe.db.set_value(
                a.TASK, task.name, dict(media=a.encode(meta), expires_at=None), update_modified=False
            )
    # Queue outages are recoverable while still inside the request deadline.
    for name in frappe.get_all(
        a.TASK,
        filters=dict(state="排队中", modified=["<", now - timedelta(seconds=45)]),
        pluck="name",
        limit_page_length=100,
    ):
        capture.queue(frappe.get_doc(a.TASK, name))


def _offline(doc, cfg, now):
    points = [k for k, plan in cfg["cameras"].items() if plan["enabled"] and r.in_hours(plan, now)]
    if not points or "离线" not in cfg["notify"] or not cfg["alert_users"]:
        return
    rows = frappe.get_all(
        a.CHANNEL,
        filters=dict(company=doc.company, camera=["in", points], offline_notice=0),
        fields=["name", "camera", "seen_at", "health", "canteen"],
        limit_page_length=0,
    )
    for ch in rows:
        if (
            not ch.seen_at
            or now - get_datetime(ch.seen_at) > timedelta(seconds=90)
            or ch.health in ("断流", "缓存已满")
        ):
            if a.valid_site(doc.company, ch.canteen) and frappe.db.exists(
                regional_video.POINT,
                dict(name=ch.camera, company=doc.company, canteen=ch.canteen, disabled=0),
            ):
                budget.notify(doc.company, cfg, "离线", "采集端离线或断流，请检查点位")
                frappe.db.set_value(a.CHANNEL, ch.name, "offline_notice", 1, update_modified=False)


def tick():
    """Native Frappe minute job. The collector controls sub-minute cadence, even without a browser."""
    lock = frappe.cache.lock(f"tjy-patrol-tick:{frappe.local.site}", timeout=300, blocking_timeout=0)
    if lock.acquire(blocking=False):
        try:
            _process(now_datetime())
            frappe.cache.set_value("tjy_patrol_heartbeat", str(now_datetime())[:19], expires_in_sec=210)
        finally:
            if lock.owned():
                lock.release()


def _process(now):
    _maintenance(now)
    frappe.db.commit()
    for co in frappe.get_all(a.POLICY, filters=dict(enabled=1), pluck="company", limit_page_length=0):
        try:
            doc, cfg = a.get_policy(co, True)
            if doc and doc.enabled:
                _offline(doc, cfg, now)
                if now.hour == 6 and now.minute < 10:
                    reports.scheduled(doc, cfg, now)
            frappe.db.commit()
        except Exception:
            frappe.db.rollback()
            frappe.logger("tjy_patrol").error("Patrol service failed for school %s", a.key(co)[:12])
