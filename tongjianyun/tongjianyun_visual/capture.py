"""Camera-scoped, pull-only protocol. No stream address, school name or person ID goes to the model."""

from datetime import datetime, timedelta
import json
import re
import secrets
from zoneinfo import ZoneInfo

import frappe
from frappe.utils import now_datetime, get_system_timezone, get_datetime
from tongjianyun import business_roles as roles
from tongjianyun.canteen_ops import term_schedule
from tongjianyun.tongjianyun_patrol import provider

from . import access as a, meter, rules as r, sources, vision as v

HEALTH = {"在线", "待机", "无画面", "标定缺失", "参考缺失", "画面异常", "上传失败", "用途不符"}
GAP = 6
LEASE = 60


def _source(camera):
    user = frappe.session.user
    sources_map = frappe.conf.get("tjy_visual_sources")
    ids = sources_map.get(user) if isinstance(sources_map, dict) else None
    a.c.permission(
        isinstance(camera, str)
        and isinstance(ids, list)
        and camera in ids
        and user not in ("Guest", "Administrator")
        and (frappe.get_request_header("Authorization") or "").lower().startswith("token ")
        and not set(frappe.get_roles(user)).intersection(
            (
                "System Manager",
                roles.ADMIN,
                *roles.SCHOOL_ROLES,
                *roles.SUPERVISION_ROLES,
                *roles.PORTAL_ROLES,
            )
        ),
        "请使用当前通道的专用核验采集账号。",
    )
    point = a.patrol.valid_point(camera)
    return frappe._dict(
        id=point.canteen,
        co=point.company,
        site=frappe._dict(name=point.canteen, company=point.company),
        filters=dict(company=point.company, canteen=point.canteen),
        staff=True,
        meals=True,
        allowed=None,
        user=user,
    )


def _channel(ctx, camera, create=True):
    name = frappe.db.get_value(a.CHANNEL, dict(**ctx.filters, camera=camera), "name", for_update=True)
    if name:
        return frappe.get_doc(a.CHANNEL, name, for_update=True)
    if create:
        return frappe.get_doc(dict(doctype=a.CHANNEL, **ctx.filters, camera=camera, health="待机"))


def _refs(ctx, cfg, day):
    allowed = {
        k: row for k, row in cfg["roster"].items() if row["until"] >= str(day) and row["at"][:10] <= str(day)
    }
    if not allowed:
        return {}
    employees = frappe.get_all(
        "Employee",
        filters=dict(company=ctx.co, status="Active", name=["in", list(allowed)]),
        fields=["name", "date_of_joining", "relieving_date"],
        order_by="name",
    )
    return {allowed[p.name]["ref"]: p.name for p in employees if sources.employed(p, day)}


def _eligibility(ctx, doc, cfg, camera, at):
    """Return either a usable plan or safe explanations. No meter reservation or heartbeat."""
    plan = cfg["cameras"].get(camera)
    if not plan or not plan["enabled"]:
        return None, [("cameras", "该点位尚未关联或未启用")]
    issues = []
    staff = plan["scene"] == r.STAFF
    slot = ""
    refs = {}
    if staff:
        refs = _refs(ctx, cfg, at.date())
        if not refs:
            issues.append(
                (
                    "rules",
                    "暂无已授权的在职教职工" if not cfg["roster"] else "授权名单中没有当前有效的在职教职工",
                )
            )
        elif len(refs) > v.MAX_REFS:
            issues.append(("rules", f"有效授权名单超过 {v.MAX_REFS} 人"))
    grant = json.loads(doc.approval or "{}") if doc else {}
    if not doc or not doc.enabled or not cfg["staff" if staff else "meal"]:
        issues.append(("privacy", "食堂尚未开启教职工视频比对" if staff else "食堂尚未开启就餐人数核验"))
    elif not grant.get("at") or get_datetime(grant["at"]) > at:
        issues.append(("privacy", "食堂的采集授权尚未生效"))
    elif grant.get("until", "") < str(at.date()):
        issues.append(("privacy", "食堂的采集授权已过期"))
    if staff:
        if not r.in_window(plan["from_time"], plan["to_time"], at):
            issues.append(
                ("cameras", f"未到采集时段或已结束，允许时段为 {plan['from_time']} 至 {plan['to_time']}")
            )
    elif plan["scene"] == r.MEAL:
        slot = r.slot_at(cfg, at)
        if not slot:
            issues.append(("schedule", "当前不在已设置的就餐核验时段内"))
        elif plan["batch"] not in a.groups(ctx, at.date()):
            issues.append(("cameras", "该点位关联的班级当前不可用"))
        elif term_schedule.off_service_day(ctx.site, at.date()):
            issues.append(("schedule", "今天为停供日"))
    else:
        issues.append(("cameras", "请重新设置点位用途"))
    if issues:
        return None, issues
    return (plan, slot, dict(sorted(refs.items()))), []


def _active(ctx, doc, cfg, camera, at):
    """This check is authoritative on pull, upload and after the provider responds."""
    if not doc or not doc.enabled:
        return None
    return _eligibility(ctx, doc, cfg, camera, at)[0]


def _estimate(slot, refs):
    if slot:
        return meter.estimate(v.COUNT, 1)
    return meter.estimate(v.MATCH + "编号范围 1 至 60。", 1 + (len(refs) + 11) // 12)


def _pending(channel, revision, slot, now):
    task = json.loads(channel.pending or "{}")
    if (
        task
        and task.get("revision") == revision
        and task.get("meal") == slot
        and get_datetime(task["until"]) > now
    ):
        return task["id"]
    return ""


def _interval(kind, cfg, manual):
    return GAP if kind == r.STAFF else 20 if manual else cfg["interval"] * 60


def _due(channel, now, interval):
    if not channel.last_shot:
        return 0
    return max(0, int(interval - (now - get_datetime(channel.last_shot)).total_seconds() + 0.999))


@frappe.whitelist(methods=["POST"])
def poll(camera, health="待机"):
    return _poll(_source(camera), camera, health)


def _poll(ctx, camera, health):
    a.c.require(health in HEALTH, "设备状态无效。")
    doc, cfg = a.policy(ctx, True)
    now = now_datetime()
    channel = _channel(ctx, camera)
    active = _active(ctx, doc, cfg, camera, now)
    data = dict(enabled=False, server_time=str(now), timezone=get_system_timezone())
    if active and provider.ready():
        plan, slot, refs = active
        manual = _pending(channel, doc.revision, slot, now)
        delay = _due(channel, now, _interval(plan["scene"], cfg, manual))
        budget = _estimate(slot, refs)
        if meter.available(cfg, meter.totals(ctx, now), budget):
            data.update(
                enabled=True,
                scene=plan["scene"],
                refs=list(refs),
                revision=doc.revision,
                area=plan["area"],
                masks=plan["masks"],
                request=manual,
                wait=delay,
                lease=LEASE,
            )
        else:
            health = "已达预算"
    elif active:
        health = "服务未就绪"
    if not channel.heartbeat or (now - channel.heartbeat).total_seconds() >= 20 or health != channel.health:
        channel.update(dict(health=health, heartbeat=now))
        channel.save(ignore_permissions=True)
    return data


def request(ctx, row):
    """One scoped retry per online meal channel. Staff cameras never permit on-demand capture."""
    doc, cfg = a.policy(ctx, True)
    now = now_datetime()
    a.c.require(doc and provider.ready(), "核验服务暂不可用。")
    sites = a.points(ctx)
    scheduled = 0
    for name, plan in sorted(cfg["cameras"].items()):
        if name not in sites or plan.get("batch") != row["batch"] or not plan["enabled"]:
            continue
        active = _active(ctx, doc, cfg, name, now)
        if not active or active[1] != row["meal"]:
            continue
        channel = _channel(ctx, name, False)
        if (
            not channel
            or not channel.heartbeat
            or (now - channel.heartbeat).total_seconds() > 120
            or channel.health not in ("在线", "待机")
        ):
            continue
        if channel.requested and (now - get_datetime(channel.requested)).total_seconds() < 90:
            continue
        end = min(sources.window(now.date(), cfg["times"][row["meal"]])[1], now + timedelta(seconds=90))
        pending = dict(id=secrets.token_hex(12), revision=doc.revision, meal=row["meal"], until=str(end))
        channel.update(dict(pending=a.encode(pending), requested=str(now)))
        channel.save(ignore_permissions=True)
        scheduled += 1
    a.c.require(scheduled, "无在线点位，或本班在 90 秒内刚刚补采。")
    a.audit(ctx, "请求补采", row["id"], f"{row['meal']} · {scheduled} 个点位")
    return scheduled


def _at(value, now):
    a.c.require(type(value) in (float, int) and 0 < value < 5000000000, "采样时间无效。")
    at = datetime.fromtimestamp(value, ZoneInfo(get_system_timezone())).replace(tzinfo=None)
    a.c.require(0 <= (now - at).total_seconds() <= LEASE, "画面已过期，请校准设备时间并重新采样。")
    return at


def _complete(ctx, name, camera, revision, kind, refs, metrics, answer, error, elapsed, diagram):
    doc, cfg = a.policy(ctx, True)
    row = frappe.get_doc(a.EVENT, name, for_update=True)
    if row.accounted != meter.HOLD:
        return
    meter.charge(row, metrics, elapsed)
    row.state = meter.FAIL if error else r.READY
    data = dict(note=error) if error else answer.copy()
    still = bool(
        doc
        and doc.revision == revision
        and a.patrol.valid_site(ctx.co, ctx.id)
        and frappe.db.exists(a.patrol.video.POINT, dict(**ctx.filters, name=camera, disabled=0))
    )
    active = _active(ctx, doc, cfg, camera, get_datetime(row.captured)) if still else None
    grant = json.loads(doc.approval or "{}") if doc else {}
    if (
        not active
        or refs != active[2]
        or grant.get("until", "") < str(now_datetime().date())
        or kind == r.STAFF
        and refs != _refs(ctx, cfg, now_datetime().date())
    ):
        row.state = "已作废"
        data = {"note": "处理期间点位、策略或授权已改变。"}
    elif kind == r.STAFF and answer:
        i = data.pop("index")
        # An uncertain guess must not name a person in a stored event or preselect a reviewer choice.
        row.employee = list(refs.values())[i - 1] if i and data["score"] >= cfg["min_score"] else ""
    elif kind == r.MEAL and cfg["keep"]:
        row.evidence = diagram
    row.result = a.encode(data)
    row.save(ignore_permissions=True)


@frappe.whitelist(methods=["POST"])
def upload(camera, packet):
    """No persistent queue for sensitive media. Only opaque status is returned to the device."""
    if getattr(frappe.local, "form_dict", None):
        frappe.local.form_dict.pop("packet", None)
    return _upload(_source(camera), camera, packet)


def _upload(ctx, camera, packet):
    payload = a.parse(packet, 6 * 1024 * 1024)
    nonce = payload.get("id")
    a.c.require(isinstance(nonce, str) and re.fullmatch(r"[0-9a-f]{24,64}", nonce), "采样标识无效。")
    doc, cfg = a.policy(ctx, True)
    key = a.key(ctx.co, ctx.id, camera, nonce)
    if meter.existing(ctx, key):
        return dict(accepted=True, repeated=True)
    now = now_datetime()
    at = _at(payload.get("at"), now)
    a.c.permission(doc and doc.revision == payload.get("revision"), r.STALE)
    active = _active(ctx, doc, cfg, camera, at)
    a.c.permission(active and active == _active(ctx, doc, cfg, camera, now), "点位、时段或授权不可用。")
    plan, slot, refs = active
    kind = plan["scene"]
    a.c.permission(kind == payload.get("scene"))
    channel = _channel(ctx, camera, False)
    a.c.permission(
        channel and channel.heartbeat and (now - channel.heartbeat).total_seconds() <= LEASE,
        "请先拉取有效采集策略。",
    )
    manual = _pending(channel, doc.revision, slot, now)
    a.c.require(payload.get("request", "") == manual, r.STALE)
    a.c.require(not _due(channel, at, _interval(kind, cfg, manual)), "未到下一个采样时间。")
    prompt, images, diagram = a.guard(v.prepare, payload, plan, refs)
    del packet, payload
    a.c.require(provider.ready(), "请核对服务配置。")
    secret = provider.credential()
    rev = doc.revision
    event = meter.reserve(
        ctx,
        cfg,
        key,
        kind,
        now,
        prompt,
        images,
        camera=camera,
        captured=at,
        revision=rev,
        batch=plan.get("batch", ""),
        meal=slot,
        direction=plan.get("direction", ""),
    )
    channel.update(dict(heartbeat=now, health="在线", last_shot=at, pending=""))
    channel.save(ignore_permissions=True)
    frappe.db.commit()
    metrics, answer, error, elapsed = meter.run(secret, prompt, images, kind, len(refs))
    del secret, images
    _complete(ctx, event.name, camera, rev, kind, refs, metrics, answer, error, elapsed, diagram)
    return dict(accepted=True, repeated=False)
