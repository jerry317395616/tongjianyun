"""Opt-in retention for supervised phone sessions. Staff references never enter this store."""

from datetime import datetime, timedelta
import base64
import json
import secrets

import frappe
from frappe.utils import get_datetime, now_datetime
from frappe.utils.password import get_encryption_key

from . import access as a, capture, ledger, media_codec as codec, rules as r

TABLE = "Tjy Visual Media"
FIELDS = "name event_id employee grant_id captured kind expires size_bytes".split()
DEFAULT = dict(mode="off", automatic=False, photo=3, video=1)
KINDS = {"photo": "照片", "video": "视频"}


def limits(mode, auto, photo, video):
    a.c.require(mode in ("off", "photo", "video") and type(auto) is bool, "请检查采集方式。")
    days = a.guard(r.integer, photo, 1, 7, "照片保留天数")
    clip = a.guard(r.integer, video, 1, 3, "短视频保留天数")
    a.c.require(mode != "video" or clip <= days, "短视频保留期不能超过照片。")
    return dict(mode=mode, automatic=auto, photo=days, video=clip)


def _allows(grant, setting, day):
    mode = setting["mode"]
    return bool(
        grant
        and grant["until"] >= str(day)
        and (not setting["automatic"] or grant["automatic"])
        and (mode == "off" or (grant["mode"] in ("photo", "video") and grant["photo"] >= setting["photo"]))
        and (mode != "video" or (grant["mode"] == "video" and grant["video"] >= setting["video"]))
    )


def choices(cfg, staff, day):
    setting = cfg.get("archive", DEFAULT)
    missing = (
        sum(not _allows(cfg["roster"][k].get("extra"), setting, day) for k in staff)
        if setting["mode"] != "off" or setting["automatic"]
        else 0
    )
    available = setting["mode"] != "video" or codec.video_available()
    if missing or not available or not staff:
        return dict(**DEFAULT, missing=missing, supported=available)
    return {**{k: setting[k] for k in DEFAULT}, "missing": 0, "supported": True}


def storage(ctx):
    doc, cfg = a.policy(ctx)
    now = now_datetime()
    staff = capture._refs(ctx, cfg, now.date()).values()
    people = a.employees(ctx)
    rows = frappe.get_all(TABLE, filters={**ctx.filters,"expires":[">",now]}, fields=["kind", "size_bytes"])
    setting = cfg.get("archive", DEFAULT)
    return dict(
        revision=doc.revision if doc else "",
        policy=setting,
        ready=choices(cfg, staff, now.date()),
        people=[
            dict(
                id=k,
                label=people[k].employee_name or k,
                until=cfg["roster"][k]["until"],
                extra=cfg["roster"][k].get("extra"),
            )
            for k in staff
            if k in people
        ],
        stats={k: sum(row.kind == k for row in rows) for k in KINDS},
        size=sum(row.size_bytes for row in rows),
        supported=codec.video_available(),
    )


@frappe.whitelist(methods=["POST"])
def configure(site, revision, action, values):
    a.directory._locked()
    ctx = a.context(site, "storage")
    doc, cfg = a.policy(ctx, True)
    a.c.require(doc and doc.revision == revision, "请先登记视频考勤授权并刷新。")
    data = a.parse(values)
    today = now_datetime().date()
    if action in ("grant", "withdraw"):
        employee = data.get("employee")
        a.c.permission(isinstance(employee, str) and employee in cfg["roster"])
        item = cfg["roster"][employee]
    if action == "withdraw":
        a.c.require(item.pop("extra", None), "尚未登记影像授权。")
        label = "撤回影像授权"
    else:
        setting = limits(data.get("mode"), data.get("automatic"), data.get("photo"), data.get("video"))
        enabled = setting["automatic"] or setting["mode"] != "off"
        if enabled:
            a.c.require(data.get("confirm") is True, "请核实用途、单独授权和现场管理要求。")
            proof = a.guard(r.text, data.get("proof"), 80)
            setting.update(proof=proof, operator=ctx.user, at=str(now_datetime()))
        if action == "grant":
            a.c.require(
                enabled and employee in capture._refs(ctx, cfg, today).values(), "请核对有效授权及新增用途。"
            )
            until = a.guard(r.day_value, data.get("until"))
            a.c.require(today <= until and str(until) <= item["until"], "不能超过本人比对授权有效期。")
            item["extra"] = dict(**setting, until=str(until), id=secrets.token_hex(16))
            label = "登记影像授权"
        else:
            a.c.require(action == "policy", "请核对设置操作。")
            if setting["mode"] == "video":
                a.c.require(codec.video_available(), "当前环境未安装视频编码组件。")
            cfg["archive"] = setting
            label = "设置影像策略"
    a.persist(ctx, doc, cfg, json.loads(doc.approval or "{}"), label)
    return True


def _end(day):
    return datetime.combine(r.day_value(day) + timedelta(days=1), datetime.min.time())


def expiry(item, cfg, approval, day):
    """Never broaden an existing record by changing a policy or issuing another grant."""
    setting = cfg.get("archive", DEFAULT)
    person = cfg["roster"].get(item.employee, {})
    extra = person.get("extra")
    if (
        not extra
        or extra["id"] != item.grant_id
        or not approval.get("until")
        or setting["mode"] == "off"
        or (item.kind == "video" and setting["mode"] != "video")
        or extra["until"] < str(day)
        or extra["mode"] == "off"
        or (item.kind == "video" and extra["mode"] != "video")
    ):
        return None
    return min(
        get_datetime(item.captured) + timedelta(days=min(setting[item.kind],extra[item.kind])),
        _end(extra["until"]),
        _end(person["until"]),
        _end(approval["until"]),
    )


def prune(filters, cfg, approval, now):
    if not frappe.db.table_exists(TABLE):
        return
    rows = frappe.get_all(TABLE, filters=filters, fields=FIELDS)
    if not rows:
        return
    staff = frappe.get_all(
        "Employee",
        filters={
            "company": filters["company"],
            "status": "Active",
            "name": ["in", list({row.employee for row in rows})],
        },
        fields=["name", "date_of_joining", "relieving_date"],
    )
    active = {p.name for p in staff if capture.sources.employed(p, now.date())}
    remove = []
    for row in rows:
        end = expiry(row, cfg, approval, now.date()) if row.employee in active else None
        if not end or min(end, get_datetime(row.expires)) <= now:
            remove.append(row.name)
        elif end < get_datetime(row.expires):
            frappe.db.set_value(TABLE, row.name, "expires", end, update_modified=False)
    if remove:
        frappe.db.delete(TABLE, {**filters, "name": ["in", remove]})


def _secret():
    value = get_encryption_key()
    return value if isinstance(value, bytes) else value.encode()


def _aad(ctx, row):
    return a.encode(
        [frappe.local.site, ctx.co, ctx.id, row.event_id, row.employee, row.grant_id, row.kind]
    ).encode()


def validate(packet, ctx, cfg):
    mode = packet.pop("retain", "off")
    auto = packet.pop("automatic", False)
    frames = packet.pop("clip", None)
    a.c.require(mode in ("off", "photo", "video") and type(auto) is bool, "请核对采集方式。")
    if mode == "video":
        a.guard(codec.check_clip, frames)
    else:
        a.c.require(frames is None, "请关闭视频录制。")
    if mode == "off" and not auto:
        return mode, frames
    day = now_datetime().date()
    allowed = choices(cfg, capture._refs(ctx, cfg, day).values(), day)
    a.c.permission(
        mode in ("off", allowed["mode"]) and (not auto or allowed["automatic"]),
        "影像授权已变化，请重启终端。",
    )
    return mode, frames


def keep(ctx, event, packet, mode, frames):
    """Called only for a freshly matched phone shot after re-locking the policy."""
    doc, cfg = a.policy(ctx, True)
    now = now_datetime()
    emp = event.employee
    extra = cfg["roster"].get(emp, {}).get("extra")
    if not (
        doc
        and event.revision == doc.revision
        and extra
        and emp in capture._refs(ctx, cfg, now.date()).values()
        and choices(cfg, [emp], now.date())["mode"] == mode
    ):
        return False
    approval = json.loads(doc.approval or "{}")
    plan = cfg["cameras"][event.camera]
    photo = capture.v._protect(capture.v._photo(packet["shot"]), plan)
    photo.thumbnail((720, 720))
    parts = {"photo": capture.v.jpeg(photo)}
    if mode == "video":
        parts["video"] = codec.movie(frames, plan)
    for kind, binary in parts.items():
        item = frappe._dict(
            event_id=event.name,
            employee=emp,
            grant_id=extra["id"],
            captured=event.captured,
            kind=kind,
            size_bytes=len(binary),
        )
        item.expires = expiry(item, cfg, approval, now.date())
        if not item.expires or item.expires <= now:
            raise ValueError("影像授权已到期。")
        item.sealed = codec.seal(binary, _secret(), _aad(ctx, item))
        frappe.get_doc(dict(doctype=TABLE, **ctx.filters, **item)).insert(ignore_permissions=True)
    return True


def annotate(ctx, rows, first, last):
    if not ctx.manage or not rows:
        return
    now = now_datetime()
    meta = {}
    for item in frappe.get_all(
        TABLE,
        filters={
            **ctx.filters,
            "expires": [">", now],
            "captured": ["between", [first, last + timedelta(days=1)]],
        },
        fields=FIELDS,
    ):
        meta.setdefault(item.event_id, {})[item.kind] = str(item.expires)[:19]
    for row in rows:
        if row.get("source") in meta:
            row["media"] = meta[row["source"]]


def _mine(ctx, employee, event, cfg):
    # Never grant self access based on a model guess. Rebuild the same decision fingerprint.
    if event.employee != employee or event.state != r.READY:
        return False
    subject = a.key(ctx.co, ctx.id, ledger.PASS, event.name)
    data = json.loads(event.result)
    if not data.get("quality") == "清晰" or data.get("score", 0) < cfg["min_score"]:
        return False
    stamp = a.key(
        subject,
        [
            event.name,
            event.state,
            employee,
            event.direction,
            get_datetime(event.captured),
            data,
            cfg["min_score"],
        ],
        "候选通行",
    )
    decision = frappe.get_all(
        a.DECISION,
        filters=dict(**ctx.filters, subject=subject, scene=ledger.PASS),
        fields=["employee", "decision", "input_version", "actor"],
        order_by="creation desc,name desc",
        limit_page_length=1,
    )
    return bool(
        decision
        and decision[0].employee == employee
        and decision[0].decision == ledger.TRACK
        and decision[0].input_version == stamp
        and decision[0].actor != frappe.session.user
    )


def _personal(site, company):
    from .terminal import _personal as identity

    ctx, employee = identity(company, site)
    a.c.permission("Page:" + a.PAGE not in ctx.denied and "DocType:Employee" not in ctx.denied)
    return ctx, employee


@frappe.whitelist(methods=["POST"])
def mine(site, company):
    from .terminal import _private

    _private()
    ctx, employee = _personal(site, company)
    now = now_datetime()
    doc, cfg = a.policy(ctx)
    if not doc:
        return []
    approval = json.loads(doc.approval or "{}")
    rows = {}
    for item in frappe.get_all(
        TABLE,
        filters=dict(**ctx.filters, employee=employee, expires=[">", now]),
        fields=FIELDS,
        order_by="captured desc",
        limit_page_length=200,
    ):
        end = expiry(item, cfg, approval, now.date())
        if not end or end <= now:
            continue
        if item.event_id not in rows:
            event = _event(ctx, item.event_id)
            if not event or not _mine(ctx, employee, event, cfg):
                continue
            rows[item.event_id] = dict(
                source=event.name, captured=str(event.captured)[:19], direction=event.direction, media={}
            )
        rows[item.event_id]["media"][item.kind] = str(item.expires)[:19]
    return list(rows.values())


def _event(ctx, key):
    return frappe.db.get_value(
        a.EVENT,
        dict(**ctx.filters, name=key, scene=r.STAFF, state=r.READY),
        ["name", "state", "direction", "captured", "employee", "result"],
        as_dict=True,
    )


@frappe.whitelist(methods=["POST"])
def read(site, source, kind, purpose="view", company=""):
    from .terminal import _private

    _private()
    a.c.permission(
        isinstance(source, str)
        and 0 < len(source) <= 140
        and isinstance(kind, str)
        and kind in KINDS
        and purpose in ("view", "download", "mine", "thumb")
    )
    employee = None
    if purpose == "mine":
        ctx, employee = _personal(site, company)
    else:
        ctx = a.context(site, "photos" if kind == "photo" else "videos")
        a.c.permission(ctx.manage)
    doc, cfg = a.policy(ctx, True)
    now = now_datetime()
    item = frappe.db.get_value(
        TABLE,
        dict(**ctx.filters, event_id=source, kind=kind, expires=[">", now]),
        [*FIELDS, "sealed"],
        as_dict=True,
        for_update=True,
    )
    event = _event(ctx, source)
    a.c.permission(
        doc
        and item
        and event
        and item.employee == event.employee
        and item.employee in capture._refs(ctx, cfg, now.date()).values(),
        "影像已失效或无权访问。",
    )
    end = expiry(item, cfg, json.loads(doc.approval or "{}"), now.date())
    a.c.permission(
        end and end > now and (not employee or _mine(ctx, employee, event, cfg)), "影像已失效或无权访问。"
    )
    data = codec.unseal(item.sealed, _secret(), _aad(ctx, item))
    if purpose == "thumb":
        a.c.permission(kind == "photo")
        image = capture.v._photo(base64.b64encode(data).decode("ascii"))
        image.thumbnail((120, 120))
        data = capture.v.jpeg(image)
    a.audit(
        ctx,
        {"thumb": "查看缩略", "view": "查看", "mine": "本人查看", "download": "下载"}[purpose] + KINDS[kind],
        source,
        item.name,
    )
    return dict(
        data=base64.b64encode(data).decode("ascii"),
        ttl=max(1, min(120, int((get_datetime(item.expires) - now).total_seconds()))),
    )
