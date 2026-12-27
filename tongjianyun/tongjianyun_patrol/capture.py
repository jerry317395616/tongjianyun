"""Authenticated push capture; a camera is always resolved to its registered school on the server."""

import json
import re
import secrets
from datetime import timedelta

import frappe
from frappe.utils import now_datetime, get_datetime

from tongjianyun.canteen_ops import common as c
from tongjianyun.tongjianyun_supervision import alarm_input as incoming
from . import access as a, rules as r, media, budget

CALL = "tongjianyun.tongjianyun_patrol.jobs.run"
TEST_CONSENT = "仅本次检测发送至DeepSeek"


def queue(task):
    frappe.enqueue(
        CALL,
        task_id=task.name,
        queue="default",
        timeout=150,
        enqueue_after_commit=True,
        job_id="patrol-" + task.name + "-" + str(task.stage),
        deduplicate=True,
    )


def new_task(
    co,
    site,
    kind,
    policy,
    checks,
    point=None,
    *,
    event=None,
    when=None,
    wait=False,
    source=None,
    context=None,
    user=None,
):
    now = now_datetime()
    when = when or now
    return frappe.get_doc(
        dict(
            doctype=a.TASK,
            event_key=event or secrets.token_hex(32),
            company=co,
            canteen=site,
            camera=point.name if point else "",
            point_label=point.point_label if point else "",
            zone=point.zone if point else "",
            day=when.date(),
            occurred_at=when,
            kind=kind,
            request_user=user or "",
            source_alarm=source or "",
            state="待采集" if wait else "排队中",
            deadline=now + timedelta(seconds=90 if wait else 600),
            stage=1,
            rules=a.encode(checks),
            media="[]",
            revision=policy.revision,
            result=a.encode(context or {}),
        )
    )


def put(task, images=None, times=None, keep=1):
    if images:
        task.media = a.encode(media.store(images, times or [now_datetime()] * len(images), keep))
        task.expires_at = now_datetime() + timedelta(days=keep)
    task.insert(ignore_permissions=True)
    if task.state == "排队中":
        queue(task)
    return task.name


def _channel(p):
    name = frappe.db.get_value(a.CHANNEL, dict(camera=p.name), "name", for_update=True)
    if name:
        doc = frappe.get_doc(a.CHANNEL, name, for_update=True)
        c.permission(doc.company == p.company and doc.canteen == p.canteen)
        return doc
    return frappe.get_doc(dict(doctype=a.CHANNEL, camera=p.name, company=p.company, canteen=p.canteen))


def _source(camera):
    c.permission(isinstance(camera, str) and camera in a.devices())
    return a.valid_point(camera, True)


def _plan(p, locked=False):
    doc, cfg = a.get_policy(p.company, locked)
    plan = cfg["cameras"].get(p.name)
    if not (doc and doc.enabled and plan and plan["enabled"] and r.for_point(cfg, p.name, p.zone)):
        return None, cfg, None
    return doc, cfg, plan


@frappe.whitelist(methods=["POST"])
def poll(camera, health="就绪"):
    """Short polling also acts as a heartbeat. Return only capture controls for this point."""
    c.require(health in ("就绪", "断流", "缓存已满", "启动中"), "采集状态无效。")
    return _poll(_source(camera), camera, health)


def _poll(p, camera, health):
    doc, cfg, plan = _plan(p)
    channel = _channel(p)
    now = now_datetime()
    paused = ""
    if doc and not r.in_hours(plan, now):
        paused = "时段外"
    elif doc and not budget.affordable(
        cfg, budget.preflight(p.company, now), r.for_point(cfg, camera, p.zone)
    ):
        paused = "预算暂停"
        if channel.health != paused and cfg["alert_users"] and "预算" in cfg["notify"]:
            locked, fresh, current = _plan(p, True)
            if locked and current and locked.revision == doc.revision:
                budget.check_budget(
                    locked, fresh, budget.camera_estimate(r.for_point(fresh, camera, p.zone)), now
                )
    if paused:
        health = paused
    if (
        not channel.seen_at
        or health != channel.health
        or now - get_datetime(channel.seen_at) >= timedelta(seconds=20)
    ):
        channel.update(
            dict(
                health=health,
                seen_at=now,
                offline_notice=0 if health == "就绪" else channel.offline_notice,
            )
        )
        channel.save(ignore_permissions=True)
    if not doc:
        return dict(active=False)
    pending = frappe.get_all(
        a.TASK,
        filters=dict(
            camera=camera,
            company=p.company,
            canteen=p.canteen,
            revision=doc.revision,
            state=["in", ["待采集", "待复拍"]],
            deadline=[">", now],
        ),
        fields=["name", "state"],
        order_by="creation asc",
        limit_page_length=8,
    )
    return dict(
        active=True,
        paused=paused,
        revision=doc.revision,
        plan={k: v for k, v in plan.items() if k != "rule_ids"},
        timezone=frappe.utils.get_system_timezone(),
        jobs=[] if paused else [dict(id=t.name, review=t.state == "待复拍") for t in pending],
    )


def _times(values, now):
    c.require(isinstance(values, list) and 1 <= len(values) <= 2, "请提交单帧或两张连续复拍。")
    tz = frappe.utils.get_system_timezone()
    times = [incoming._when(x, now, tz) for x in values]
    c.require(
        all(now - timedelta(hours=12) <= x <= now + timedelta(seconds=30) for x in times),
        "采集时间超过补传窗口。",
    )
    if len(times) == 2:
        c.require(
            timedelta(seconds=1) <= times[1] - times[0] <= timedelta(seconds=15),
            "连续复拍须间隔 1 至 15 秒。",
        )
    return times


def _decode(frames, count, plan=None):
    c.require(isinstance(frames, list) and len(frames) == count, "请检查抓拍图片数量。")
    return [media.sanitize(media.decode(frame), plan) for frame in frames]


@frappe.whitelist(methods=["POST"])
def upload(camera, packet):
    """The collector masks private areas first. Re-apply the school crop and masks before storage."""
    return _upload(_source(camera), camera, packet)


def _upload(p, camera, packet):
    packet = a.data(packet, 6 * 1024 * 1024)
    eid = packet.get("id")
    kind = packet.get("kind")
    c.require(
        isinstance(eid, str)
        and re.fullmatch(r"[a-zA-Z0-9_.-]{1,100}", eid)
        and kind in ("定时", "变化", "手动", "复拍"),
        "采集事件标识无效。",
    )
    policy, cfg, plan = _plan(p)
    c.permission(policy and policy.revision == packet.get("revision"), "授权或策略已变更，请清除旧缓存。")
    event = a.key(camera, eid)
    fingerprint = a.key(packet.get("at"), kind, packet.get("frames"))
    task = None
    if kind in ("手动", "复拍"):
        c.permission(
            frappe.db.exists(
                a.TASK,
                dict(
                    name=eid,
                    camera=camera,
                    company=p.company,
                    canteen=p.canteen,
                    revision=policy.revision,
                ),
            )
        )
        task = frappe.get_doc(a.TASK, eid, for_update=True)
        if task.payload_hash == fingerprint or (
            kind == "手动"
            and task.kind == "手动"
            and json.loads(task.result or "{}").get("first_hash") == fingerprint
        ):
            return dict(id=eid, duplicate=True)
    else:
        old = frappe.db.get_value(
            a.TASK, dict(event_key=event), ["name", "payload_hash", "result"], as_dict=True
        )
        if old:
            fingerprint0 = json.loads(old.result or "{}").get("first_hash", old.payload_hash)
            c.require(fingerprint0 == fingerprint, "同一事件编号内容发生变化。")
            return dict(id=old.name, duplicate=True)
    now = now_datetime()
    c.require(
        budget.affordable(cfg, budget.totals(p.company, now), r.for_point(cfg, camera, p.zone)),
        "当前预算不足，已暂停采集。",
    )
    times = _times(packet.get("at"), now)
    c.require(all(r.in_hours(plan, t) for t in times), "不在点位授权的采集时段内。")
    c.require(len(times) == (2 if kind == "复拍" else 1), "请核对复拍图片数量。")
    when = times[0]
    if task:
        required = "待复拍" if kind == "复拍" else "待采集"
        c.require(
            task.state == required
            and now <= get_datetime(task.deadline)
            and when >= get_datetime(task.occurred_at) - timedelta(seconds=2),
            "采集任务已过期或已办理。",
        )
        if kind == "复拍":
            c.require(
                when > get_datetime(task.occurred_at)
                and when >= get_datetime(task.deadline) - timedelta(seconds=92),
                "复拍时间无效。",
            )
            task.stage = 2
        else:
            task.occurred_at = when
            task.day = when.date()
        task.state = "排队中"
        task.deadline = now + timedelta(minutes=10)
    else:
        c.require(
            r.in_hours(plan, when) and (kind == "定时" or plan["motion"]), "当前点位未启用该时段或模式。"
        )
        ch = _channel(p)
        attr = "periodic_at" if kind == "定时" else "motion_at"
        gap = plan["interval" if kind == "定时" else "motion_gap"]
        stamp = ch.get(attr)
        c.require(
            not stamp or (when - get_datetime(stamp)).total_seconds() >= gap - 1,
            "点位采集频率超过策略限额或时间早于已收记录。",
        )
        ch.set(attr, when)
        ch.save(ignore_permissions=True)
        task = new_task(
            p.company,
            p.canteen,
            kind,
            policy,
            r.for_point(cfg, camera, p.zone),
            p,
            event=event,
            when=when,
        )
    images = _decode(packet.get("frames"), len(times), plan)
    task.payload_hash = fingerprint
    if task.stage == 1:
        task.result = a.encode(dict(first_hash=fingerprint))
    task.media = a.encode(json.loads(task.media) + media.store(images, times, cfg["keep_days"]))
    task.expires_at = now + timedelta(days=cfg["keep_days"])
    task.save(ignore_permissions=True)
    queue(task)
    return dict(id=task.name, duplicate=False)


@frappe.whitelist(methods=["POST"])
def request(site, camera=""):
    ctx = a.context(site, "patrol")
    c.permission(ctx.can["video"] and isinstance(camera, str))
    points = a.cameras(ctx.co, [site])
    c.permission(not camera or camera in points)
    requested = []
    skipped = []
    now = now_datetime()
    usage = budget.totals(ctx.co, now)
    for name in sorted([camera] if camera else points):
        if points[name].disabled:
            continue
        p = a.valid_point(name, True)
        c.permission(p.company == ctx.co and p.canteen == site)
        policy, cfg, plan = _plan(p)
        ch = _channel(p)
        if (
            not policy
            or not ch.seen_at
            or ch.health != "就绪"
            or now - get_datetime(ch.seen_at) > timedelta(seconds=75)
        ):
            skipped.append(p.point_label + " · 未授权、未启用或采集离线")
            continue
        if not r.in_hours(plan, now):
            skipped.append(p.point_label + " · 当前在授权时段外")
            continue
        if not budget.affordable(cfg, usage, r.for_point(cfg, name, p.zone)):
            skipped.append(p.point_label + " · 预算不足")
            continue
        if ch.last_manual and now - get_datetime(ch.last_manual) < timedelta(seconds=20):
            skipped.append(p.point_label + " · 刚刚已请求")
            continue
        ch.db_set("last_manual", now)
        task = new_task(
            ctx.co,
            site,
            "手动",
            policy,
            r.for_point(cfg, name, p.zone),
            p,
            wait=True,
            user=frappe.session.user,
        )
        requested.append(put(task))
    a.audit(ctx, "一键巡检", site, f"已请求 {len(requested)} 路，跳过 {len(skipped)} 路")
    return dict(tasks=requested, skipped=skipped)


@frappe.whitelist(methods=["POST"])
def test_image(site, frames, consent="", rule=None):
    """Explicit, one-shot photo tests. Never issue alarms, even for a positive high-risk result."""
    ctx = a.context(site, "patrol")
    c.permission((ctx.local or ctx.can["manage"]) and consent == TEST_CONSENT, "请确认本次图片测试授权。")
    policy, cfg = a.get_policy(ctx.co, True)
    c.permission(ctx.can["manage"] or (policy and policy.enabled), "请联系园长确认学校授权。")
    if not policy:
        policy = frappe.get_doc(
            dict(
                doctype=a.POLICY,
                company=ctx.co,
                enabled=0,
                revision=secrets.token_hex(12),
                config=a.encode(cfg),
                notices="{}",
            )
        ).insert(ignore_permissions=True)
    checks = [x for x in cfg["rules"] if x["enabled"]]
    if rule:
        c.permission(ctx.can["manage"])
        try:
            checks = [r.normalize_rule(a.data(rule))]
        except ValueError as err:
            frappe.throw(str(err))
    c.require(checks, "请先选择至少一项检查。")
    if isinstance(frames, str):
        c.require(len(frames) < 9 * 1024 * 1024, "图片总量太大。")
        frames = frappe.parse_json(frames)
    c.require(isinstance(frames, list) and 1 <= len(frames) <= 3, "请选择 1 至 3 张已授权图片。")
    imgs = _decode(frames, len(frames))
    task = new_task(ctx.co, site, "图片测试", policy, checks, user=frappe.session.user)
    put(task, imgs)
    a.audit(ctx, "单次图片测试授权", task.name, f"{len(imgs)} 张 · 不生成预警")
    return task.name
