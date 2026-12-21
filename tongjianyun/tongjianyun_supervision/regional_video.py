"""School-scoped kitchen cameras, temporary viewing permissions and inspection records."""

import hashlib
import re
from datetime import timedelta

import frappe
from frappe.utils import cint, get_datetime, getdate, now_datetime, today

from tongjianyun.canteen_ops import common as c
from tongjianyun.tongjianyun_supervision import (
    directory,
    regional_board as board,
    video_gateway as gateway,
)

POINT = "Tongjianyun Video Point"
LOG = "Tongjianyun Video Log"
CHECKS = ("未见异常", "发现异常", "画面不清")
FIELDS = "name company canteen point_label zone channel_id modified disabled"
RIGHTS = ("video_live", "video_manage", "video_patrol", "video_audit")
STALE = "设备或权限已有变化，请刷新后重试。"


def _scope(*, alarms=False):
    core = "alarms" if alarms else "video"
    rights = ("alarm_image", "alarm_handle", "alarm_review") if alarms else RIGHTS
    role, allowed = board._scope()
    rows, _ = directory._records(role, allowed)
    schools = {
        r["company"]: dict(
            id=r["company"],
            title=r["school_name"],
            area=r["area_label"] or "未划分区域",
            sites={},
            **{k: k in r["rights"] for k in rights},
        )
        for r in rows
        if r["company"] and not r["disabled"] and core in r["rights"]
    }
    c.permission(
        schools or role in directory.ADMIN, "请联系管理员逐校开通 AI 报警查看。" if alarms else "请联系管理员逐校开通视频设备目录。"
    )
    if schools:
        for r in board._rows(
            c.CANTEEN,
            dict(company=board._inside(schools), disabled=0),
            "name company canteen_name",
        ):
            if r.company in schools:
                schools[r.company]["sites"][r.name] = r.canteen_name or r.name
    return schools


def _points(schools, names=None):
    if not schools:
        return {}
    filters = dict(company=board._inside(schools))
    if names is not None:
        filters["name"] = board._inside(names)
    return {
        p.name: p
        for p in board._rows(POINT, filters, FIELDS)
        if p.company in schools
        and p.canteen in schools[p.company]["sites"]
        and (names is None or p.name in names)
    }


def _text(value, size, required=True):
    c.require(
        isinstance(value, str)
        and len(value.strip()) <= size
        and not re.search(r"[<>\x00-\x1f]|://", value)
        and (value.strip() or not required),
        f"请填写不超过 {size} 字的普通文本，不要填写地址、账号或密码。",
    )
    return value.strip()


def _card(p, s, state):
    return dict(
        id=p.name,
        company=p.company,
        canteen=p.canteen,
        label=p.point_label,
        zone=p.zone,
        disabled=bool(p.disabled),
        version=str(p.modified),
        state=state,
        channel=p.channel_id if s["video_manage"] else None,
    )


@frappe.whitelist(methods=["GET"])
def dashboard():
    schools = _scope()
    points = _points(schools)
    cfg = gateway.config()
    enabled = {k: p for k, p in points.items() if not p.disabled}
    statuses = gateway.status(enabled, cfg) if cfg else {}
    default = "unknown" if cfg else "unbound"
    return dict(
        schools=list(schools.values()),
        configured=bool(cfg),
        today=today(),
        checked=str(now_datetime())[:19],
        points=[
            _card(
                p,
                schools[p.company],
                "disabled" if p.disabled else statuses.get(p.name, default),
            )
            for p in points.values()
        ],
    )


def _write_event(p, kind, result, description="", source="", expires=None):
    doc = frappe.get_doc(
        dict(
            doctype=LOG,
            company=p.company,
            canteen=p.canteen,
            camera=p.name,
            point_label=p.point_label,
            zone=p.zone,
            event_kind=kind,
            result=result,
            description=description,
            source_log=source,
            expires_at=expires,
        )
    )
    doc.insert(ignore_permissions=True)
    return doc.name


@frappe.whitelist(methods=["POST"])
def save_point(
    company, canteen, label, zone, channel, disabled=0, camera="", version=""
):
    directory._locked()
    return _save_point(_scope(),company,canteen,label,zone,channel,disabled,camera,version)


def _save_point(schools,company,canteen,label,zone,channel,disabled=0,camera="",version=""):
    c.permission(
        isinstance(company, str)
        and company in schools
        and schools[company]["video_manage"]
        and isinstance(canteen, str)
        and canteen in schools[company]["sites"]
    )
    c.require(
        isinstance(channel, str)
        and re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]{0,95}", channel),
        "请填写视频平台的通道编号，不能填写播放地址或设备密码。",
    )
    c.require(
        str(disabled) in ("0", "1") and isinstance(camera, str), "请检查设备状态。"
    )
    key = hashlib.sha256(f"{company}\0{canteen}\0{channel}".encode()).hexdigest()
    if camera:
        c.permission(camera in _points({company: schools[company]}, [camera]))
        doc = frappe.get_doc(POINT, camera, for_update=True)
        c.require(
            doc.company == company
            and doc.canteen == canteen
            and doc.channel_id == channel
            and version == str(doc.modified),
            STALE,
        )
        action = (
            "修改点位"
            if cint(disabled) == doc.disabled
            else "停用点位"
            if cint(disabled)
            else "启用点位"
        )
    else:
        c.require(
            not frappe.db.exists(POINT, {"binding_key": key}),
            "本食堂已登记此通道，请编辑已有点位。",
        )
        doc = frappe.new_doc(POINT)
        doc.update(
            dict(company=company, canteen=canteen, channel_id=channel, binding_key=key)
        )
        action = "新增点位"
    doc.update(
        dict(
            point_label=_text(label, 45), zone=_text(zone, 32), disabled=cint(disabled)
        )
    )
    doc.save(ignore_permissions=True)
    _write_event(doc, "设备管理", action)
    return doc.name


def _selection(items, schools):
    if isinstance(items, str):
        c.require(len(items) < 6000, "一次最多调阅 16 路。")
        items = frappe.parse_json(items)
    c.require(
        isinstance(items, list) and 1 <= len(items) <= 16, "一次请选择 1 至 16 路。"
    )
    versions = {}
    for item in items:
        c.require(
            isinstance(item, dict)
            and isinstance(item.get("id"), str)
            and 1 <= len(item["id"]) <= 140
            and item["id"] not in versions,
            "点位无效或重复。",
        )
        versions[item["id"]] = item.get("version")
    points = _points(schools, versions)
    c.permission(
        set(points) == set(versions)
        and all(
            schools[p.company]["video_live"]
            and not p.disabled
            and str(p.modified) == versions[p.name]
            for p in points.values()
        ),
        STALE,
    )
    return points


@frappe.whitelist(methods=["POST"])
def play(items):
    return _play(items, _scope())


def _play(items, schools):
    points = _selection(items, schools)
    cfg = gateway.config()
    c.require(cfg, "本站尚未接入视频平台。")
    started = now_datetime()
    streams = gateway.open_streams(points, cfg)
    result = []
    for key, p in points.items():
        stream = streams.get(key)
        if stream:
            end = started + timedelta(seconds=stream["ttl"])
            log = _write_event(p, "实时调阅", "已签发", expires=end)
            result.append(dict(id=key, log=log, **stream))
        else:
            _write_event(p, "实时调阅", "未取得画面")
            result.append(
                dict(id=key, error="平台未返回可用视频，请核对通道绑定和设备状态。")
            )
    return result


def _session(log, right):
    c.permission(isinstance(log, str) and 1 <= len(log) <= 140)
    schools = _scope()
    c.permission(
        frappe.db.exists(
            LOG, dict(name=log, owner=frappe.session.user, event_kind="实时调阅")
        )
    )
    entry = frappe.get_doc(LOG, log, for_update=True)
    points = _points(schools, [entry.camera])
    p = points.get(entry.camera)
    c.permission(
        p
        and not p.disabled
        and p.company == entry.company
        and p.canteen == entry.canteen
        and schools[p.company][right]
        and entry.owner == frappe.session.user
        and entry.event_kind == "实时调阅"
    )
    c.require(
        entry.expires_at
        and get_datetime(entry.expires_at) > now_datetime()
        and get_datetime(p.modified) <= get_datetime(entry.creation),
        STALE,
    )
    return p, entry


@frappe.whitelist(methods=["POST"])
def playback(log, result):
    c.require(result in ("开始播放", "播放失败"), "请核对播放状态。")
    _, entry = _session(log, "video_live")
    c.require(
        entry.result == "已签发"
        or (entry.result == "开始播放" and result == "播放失败"),
        STALE,
    )
    entry.result = result
    entry.confirmed_at = now_datetime()
    entry.save(ignore_permissions=True)
    return True


@frappe.whitelist(methods=["POST"])
def patrol(log, result, description=""):
    p, entry = _session(log, "video_patrol")
    c.require(entry.result == "开始播放" and entry.confirmed_at, "请先打开实时画面。")
    c.require(result in CHECKS, "请选择巡查结果。")
    note = _text(description, 300, result != "未见异常")
    c.require(
        not c.locked_rows(LOG, dict(source_log=log, event_kind="视频巡查"), ["name"]),
        "本次调阅已登记巡查。",
    )
    return _write_event(p, "视频巡查", result, note, log)


@frappe.whitelist(methods=["GET"])
def records(kind="视频巡查", company="", camera="", start="", end="", page=1):
    c.require(kind in ("视频巡查", "实时调阅", "设备管理"), "请选择记录类型。")
    c.require(
        isinstance(company, str) and isinstance(camera, str) and cint(page) > 0,
        "请选择有效的学校或设备。",
    )
    schools = _scope()
    visible = {
        k: v
        for k, v in schools.items()
        if (not company or company == k)
        and (v["video_audit"] or (kind == "视频巡查" and v["video_patrol"]))
    }
    c.permission(visible)
    if camera:
        c.permission(camera in _points(visible, [camera]))
    last = getdate(end or today())
    first = getdate(start) if start else last - timedelta(days=29)
    c.require(
        0 <= (last - first).days < 93 and last <= getdate(today()),
        "请选择截至今天、最多 93 天的记录。",
    )
    filters = {
        "event_kind": kind,
        "creation": (
            "between",
            [str(first) + " 00:00:00", str(last) + " 23:59:59.999999"],
        ),
    }
    if camera:
        filters["camera"] = camera
    rows = []
    size = 30
    limit = size * min(500, cint(page))
    total = 0
    for audit in (True, False):
        ids = [k for k, v in visible.items() if v["video_audit"] == audit]
        if not ids:
            continue
        query = dict(filters, company=board._inside(ids))
        if not audit:
            query["owner"] = frappe.session.user
        total += frappe.db.count(LOG, query)
        rows.extend(
            frappe.get_all(
                LOG,
                filters=query,
                fields=[
                    "name",
                    "company",
                    "canteen",
                    "camera",
                    "point_label",
                    "zone",
                    "owner",
                    "creation",
                    "result",
                    "description",
                ],
                order_by="creation desc, name desc",
                limit_page_length=limit,
            )
        )
    rows.sort(key=lambda x: (x.creation, x.name), reverse=True)
    return dict(
        rows=rows[limit - size : limit],
        total=total,
        page=limit // size,
        size=size,
        kind=kind,
        start=str(first),
        end=str(last),
    )
