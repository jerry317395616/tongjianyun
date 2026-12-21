"""Authenticated device adapters. Measurements never post stock or dispose of samples."""

import hashlib
import hmac
import json
import math
import secrets
from datetime import timedelta
import frappe
from frappe.utils import get_datetime, getdate, now_datetime
from tongjianyun.canteen_ops import common as c
from tongjianyun.tongjianyun_supervision import (
    directory,
    regional_board as board,
    regional_video as video,
    alarm_input,
)
from .access import (
    DEVICE,
    READING,
    DEVICES,
    ZONES,
    audit,
    context,
    encode,
    get_scoped,
    signal,
    text,
)

VALUE = {
    "minutes": "累计运行 min",
    "temp": "温度 ℃",
    "rh": "湿度 %",
    "gas": "浓度 %LEL",
    "count": "报警次数",
    "closed": "关闭 min",
    "kg": "称重 kg",
    "grams": "留样 g",
    "running": "识别运行",
}
KEYS = [
    ["minutes"],
    ["minutes"],
    ["temp", "rh"],
    ["gas"],
    ["count"],
    ["closed"],
    ["kg"],
    ["temp", "grams"],
    ["running"],
]
RANGES = {
    "temp": (-100, 300),
    "rh": (0, 100),
    "gas": (0, 100),
    "kg": (0, 100000),
    "grams": (0, 1000000),
    "running": (0, 1),
}


def number(v, lo, hi):
    try:
        n = float(v)
    except (TypeError, ValueError):
        n = math.nan
    c.require(math.isfinite(n) and lo <= n <= hi, "请核对读数、阈值或坐标范围")
    return n


def _hash(key):
    return hashlib.sha256(key.encode()).hexdigest()


@frappe.whitelist(methods=["POST"])
def configure(site, data, key="", version="", rotate=0):
    directory._locked()
    ctx = context(site, "manage")
    d = directory._object(data)
    c.require(
        d.get("kind") in DEVICES and d.get("zone") in ZONES, "请选择设备类型和区域"
    )
    token = ""
    if key:
        doc = get_scoped(ctx, DEVICE, key, True)
        c.require(
            doc.kind == d["kind"] and str(doc.modified) == version,
            "设备已变更或类型不符",
        )
    else:
        doc = frappe.get_doc(dict(doctype=DEVICE, kind=d["kind"], **ctx.filters))
    if not key or str(rotate) == "1":
        token = secrets.token_urlsafe(32)
        doc.secret = _hash(token)
    cfg = dict(
        zone=d["zone"],
        x=number(d.get("x", 50), 0, 100),
        z=number(d.get("z", 50), 0, 100),
        ttl=number(d.get("ttl", 300), 30, 86400),
    )
    for name in ("min", "max", "wet"):
        v = d.get(name)
        if v not in ("", None):
            cfg[name] = number(v, -100, 10000000)
    if "max" in cfg and "min" in cfg:
        c.require(cfg["min"] < cfg["max"], "上下限设置有误")
    if doc.kind == "可燃气体":
        c.require(0 < cfg.get("max", 0) <= 100, "请按设备参数填写 %LEL 告警阈值")
    if doc.kind == "AI分析盒":
        camera = get_scoped(ctx, video.POINT, d.get("camera"))
        c.require(not camera.disabled, "视频点位已停用")
        cfg["camera"] = camera.name
    was_enabled = bool(doc.enabled) if key else None
    doc.update(
        dict(
            title=text(d.get("title"), 80, True),
            enabled=int(str(d.get("enabled", 1)) == "1"),
            payload=encode(cfg),
        )
    )
    if key and not was_enabled and doc.enabled:
        doc.last_seen = None
        doc.last_reading = None
    doc.save(ignore_permissions=True)
    if not key or was_enabled != bool(doc.enabled):
        from . import incidents

        incidents.record(
            doc,
            ctx.now,
            "启用" if doc.enabled else "停用",
            cfg["zone"],
            person=frappe.session.user,
        )
    audit(ctx, "设备配置", doc.name, doc.kind)
    return dict(id=doc.name, token=token)


def measure(kind, config, event):
    row = {}
    keys = KEYS[DEVICES.index(kind)]
    for k in keys:
        if k == "grams" and "grams" not in event:
            continue
        row[k] = number(event.get(k), *RANGES.get(k, (0, 100000000)))
        if k in ("running", "count"):
            c.require(row[k].is_integer(), "需要整数读数")
    v = row[keys[0]]
    alarm = v > 0 if kind == "感烟火灾" else not v if kind == "AI分析盒" else False
    alarm = (
        alarm
        or ("max" in config and v >= config["max"])
        or ("min" in config and v < config["min"])
        or ("wet" in config and row.get("rh", 0) >= config["wet"])
    )
    if kind == "智能电子秤":
        row["purpose"] = text(event.get("purpose", "采购"))
        c.require(
            row["purpose"] in ("采购", "供餐", "剩余", "入库", "出库", "退库", "盘点"),
            "请核对称重用途",
        )
        if row["purpose"] in ("入库", "出库", "退库", "盘点") or any(
            k in event for k in ("gross_kg", "tare_kg", "stable")
        ):
            c.require(
                event.get("stable") is True and text(event.get("reference", ""), 140),
                "需要稳定读数和关联行号",
            )
            row["stable"] = True
            row["gross_kg"] = number(event.get("gross_kg", row["kg"]), 0, 100000000)
            row["tare_kg"] = number(event.get("tare_kg", 0), 0, 100000000)
            c.require(
                abs(row["gross_kg"] - row["tare_kg"] - row["kg"]) < 0.000001,
                "净重与毛重、皮重不一致",
            )
        if row["purpose"] in ("供餐", "剩余"):
            c.require(
                text(event.get("slot", "")) and text(event.get("reference", "")),
                "餐余称重需填写餐次和称重批号",
            )
    if kind == "智能电子秤" or "grams" in row:
        c.require(
            (
                row.get("kg", row.get("grams", 0)) > 0
                or row.get("purpose") in ("剩余", "盘点")
            )
            and event.get("title"),
            "请提供食品名称及有效重量",
        )
        row["reference"] = text(event.get("reference", ""))
        if "grams" in row:
            c.require(event.get("slot") and event.get("person"), "请登记餐次和留样人")
    row["value"] = " · ".join(
        f"{VALUE[k].split()[0]} {row[k]:g} " + VALUE[k].partition(" ")[2]
        for k in keys
        if k in row
    )
    return row, "告警" if alarm else "正常"


@frappe.whitelist(methods=["POST"])
def ingest(device, event):
    # Only a token-authenticated integration identity on this site plus a device secret.
    token = frappe.get_request_header("X-Device-Key") or ""
    c.permission(
        frappe.session.user not in ("Guest", "Administrator")
        and frappe.session.user == frappe.conf.get("tjy_cockpit_gateway_user")
        and (frappe.get_request_header("Authorization") or "")
        .lower()
        .startswith("token ")
        and 30 <= len(token) <= 128
    )
    c.permission(
        frappe.db.exists(
            DEVICE, dict(name=text(device), enabled=1, secret=_hash(token))
        )
    )
    doc = frappe.get_doc(DEVICE, device, for_update=True)
    c.permission(
        doc.enabled
        and hmac.compare_digest(doc.secret, _hash(token))
        and frappe.db.exists(
            c.CANTEEN, {"name": doc.canteen, "company": doc.company, "disabled": 0}
        )
    )
    e = directory._object(event)
    when = get_datetime(text(e.get("at"), 32, True))
    c.require(when and not when.tzinfo, "请使用不带时区的站点本地时间")
    now = now_datetime()
    c.require(
        now - timedelta(days=7) <= when <= now + timedelta(seconds=30),
        "上报时间超出范围，请使用站点本地时间",
    )
    fingerprint = _hash(json.dumps(e, sort_keys=True, allow_nan=False))
    key = _hash(device + "|" + text(e.get("event_id"), 120, True))
    old = frappe.db.get_value(
        READING, {"event_key": key}, ["name", "payload"], as_dict=True, for_update=True
    )
    if old:
        c.require(
            json.loads(old.payload)["fingerprint"] == fingerprint,
            "事件编号重复且内容不同",
        )
        return dict(id=old.name, duplicate=True)
    cfg = json.loads(doc.payload)
    row, state = measure(doc.kind, cfg, e)
    row.update(
        fingerprint=fingerprint,
        device_title=doc.title,
        zone=cfg["zone"],
        threshold=cfg.get("max"),
    )
    title = text(e.get("title") or doc.title)
    slot = text(e.get("slot", ""), 30)
    person = text(e.get("person", ""))
    if doc.kind == "AI分析盒":
        row["camera"] = cfg["camera"]
        if e.get("alarm"):
            alarm = directory._object(e["alarm"])
            c.permission(alarm.get("camera") == cfg["camera"])
            row["alarm"] = alarm_input.ingest(alarm)["id"]
            state = "告警"
    r = frappe.get_doc(
        dict(
            doctype=READING,
            company=doc.company,
            canteen=doc.canteen,
            device=device,
            event_key=key,
            kind=doc.kind,
            day=getdate(when),
            observed=when,
            title=title,
            slot=slot,
            person=person,
            state=state,
            payload=encode(row),
        )
    )
    r.insert(ignore_permissions=True)
    from . import incidents

    latest = not doc.last_seen or when >= get_datetime(doc.last_seen)
    incidents.observed(doc, r, when, latest, row)
    if latest:
        frappe.db.set_value(
            DEVICE,
            device,
            dict(last_seen=when, last_reading=encode(dict(row, state=state))),
            update_modified=False,
        )
    signal()
    return dict(id=r.name, state=state, duplicate=False)


def current(ctx):
    result = []
    for d in board._rows(
        DEVICE,
        ctx.filters,
        "name title kind enabled modified payload last_reading last_seen",
    ):
        if d.kind == "智能电子秤" and not ctx.rights.intersection(
            {"orders", "receipts"}
        ):
            continue
        if d.kind == "智能留样柜" and "ledgers" not in ctx.rights:
            continue
        if not d.enabled and "manage" not in ctx.rights:
            continue
        if d.kind == "AI分析盒" and not ctx.rights.intersection({"alarms", "video"}):
            continue
        cfg = json.loads(d.payload)
        if "video" not in ctx.rights:
            cfg.pop("camera", None)
        last = json.loads(d.last_reading or "{}")
        online = bool(
            d.enabled
            and d.last_seen
            and ctx.now - get_datetime(d.last_seen) <= timedelta(seconds=cfg["ttl"])
        )
        state = (
            "停用"
            if not d.enabled
            else "未接入"
            if not d.last_seen
            else last["state"]
            if online
            else "离线"
        )
        result.append(
            dict(
                id=d.name,
                title=d.title,
                kind=d.kind,
                enabled=d.enabled,
                version=str(d.modified),
                online=online,
                state=state,
                at=str(d.last_seen or ""),
                value=last.get("value")
                if last.get("purpose") not in ("供餐", "剩余")
                or "ledgers" in ctx.rights
                else None,
                **cfg,
            )
        )
    return result


def history(ctx, first, last, kinds=None):
    rows = []
    for d in board._rows(
        READING,
        dict(
            ctx.filters,
            day=("between", [first, last]),
            kind=board._inside(kinds or DEVICES),
        ),
        "name device kind title observed slot person state payload",
    ):
        if d.kind == "AI分析盒" and "alarms" not in ctx.rights:
            continue
        if d.kind == "智能电子秤" and not ctx.rights.intersection(
            {"orders", "receipts"}
        ):
            continue
        if d.kind == "智能留样柜" and "ledgers" not in ctx.rights:
            continue
        p = json.loads(d.payload)
        purpose = p.get("purpose", "采购" if d.kind == "智能电子秤" else "")
        if purpose in ("供餐", "剩余") and "ledgers" not in ctx.rights:
            continue
        rows.append(
            dict(
                purpose=purpose,
                id=d.name,
                device=d.device,
                kind=d.kind,
                title=d.title,
                day=str(d.observed)[:10],
                time=str(d.observed),
                slot=d.slot,
                person=d.person,
                state=d.state,
                note=(purpose + " " if purpose else "") + p["value"],
                unit=p["device_title"],
                reference=p.get("reference"),
                grams=p.get("grams"),
                kg=p.get("kg"),
                temperature=p.get("temp"),
                threshold=p.get("threshold"),
            )
        )
    return sorted(rows, key=lambda r: r["time"], reverse=True)


def cameras(ctx):
    s = dict(
        sites={ctx.id: ctx.title},
        video_manage="video_manage" in ctx.rights,
        video_live="video_live" in ctx.rights,
    )
    schools = {ctx.co: s}
    return schools, video._points(schools) if "video" in ctx.rights else {}


def monitoring(ctx, q):
    schools, points = cameras(ctx)
    cfg = video.gateway.config() if points else None
    enabled = {k: p for k, p in points.items() if not p.disabled}
    states = video.gateway.status(enabled, cfg) if cfg else {}
    cards = [
        video._card(p, schools[ctx.co], states.get(k, "unknown" if cfg else "unbound"))
        for k, p in enabled.items()
    ]
    alarms = []
    alarm_boxes = {}
    if "alarms" in ctx.rights:
        for r in board._rows(
            READING,
            dict(
                ctx.filters,
                kind="AI分析盒",
                state="告警",
                day=("between", [q.start, q.end]),
            ),
            "device payload",
        ):
            p = json.loads(r.payload)
            if p.get("alarm"):
                alarm_boxes[p["alarm"]] = r.device
    if "alarms" in ctx.rights:
        filters = dict(
            ctx.filters,
            occurred_at=(
                "between",
                [str(q.start) + " 00:00:00", str(q.end) + " 23:59:59.999999"],
            ),
        )
        for a in board._rows(
            alarm_input.DT,
            filters,
            "name camera point_label zone occurred_at alarm_type severity confidence decision snapshot_id",
        ):
            alarms.append(
                dict(
                    id=a.name,
                    camera=a.camera,
                    title=a.alarm_type,
                    kind=a.alarm_type,
                    unit=a.point_label,
                    zone=a.zone,
                    time=str(a.occurred_at),
                    state=a.decision,
                    confidence=a.confidence,
                    device=alarm_boxes.get(a.name),
                    uploaded=bool(a.snapshot_id),
                    image=bool(a.snapshot_id and "alarm_image" in ctx.rights),
                )
            )
    return dict(
        cameras=cards,
        configured=bool(cfg),
        alarms=sorted(alarms, key=lambda a: a["time"], reverse=True),
    )


@frappe.whitelist(methods=["POST"])
def stream(site, items):
    ctx = context(site, "video_live")
    c.permission("video" in ctx.rights)
    return video._play(items, cameras(ctx)[0])


@frappe.whitelist(methods=["POST"])
def snapshot(site, key):
    ctx = context(site, "alarm_image")
    c.permission("alarms" in ctx.rights)
    d = get_scoped(ctx, alarm_input.DT, key)
    directory._event("调阅抓拍", key, "智慧食堂驾驶舱", ctx.co)
    return alarm_input.picture(d, "抓拍")


@frappe.whitelist(methods=["POST"])
def camera(site, label, zone, channel):
    directory._locked()
    ctx = context(site, "manage")
    c.permission("video_manage" in ctx.rights)
    return video._save_point(cameras(ctx)[0], ctx.co, ctx.id, label, zone, channel)


@frappe.whitelist(methods=["POST"])
def disable_models(site, key):
    from .access import ENTRY

    directory._locked()
    ctx = context(site, "manage")
    rows = board._rows(
        ENTRY, dict(ctx.filters, kind="场景模型", state="在用"), "name modified"
    )
    c.require(rows and max(rows, key=lambda x: x.modified).name == key, "模型已有变化")
    for r in rows:
        frappe.db.set_value(ENTRY, r.name, "state", "已停用")
    audit(ctx, "恢复示意布局", ctx.id)
