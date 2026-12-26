"""Desk projections. Selection is always intersected with live server-side school rights."""

import base64
import json
from datetime import timedelta

import frappe
from frappe.utils import cint, get_datetime, now_datetime
from tongjianyun.canteen_ops import common as c
from tongjianyun.tongjianyun_supervision import regional_video as video
from . import access as a, media, budget, provider, reports, rules as r

SIZE = 20
FIELDS = "name company canteen camera kind state occurred_at zone point_label note stage modified deadline source_alarm request_user"


def _cameras(ctx, config, enabled, now):
    if not ctx.can["video"]:
        return []
    points = a.cameras(ctx.co, [ctx.id])
    records = {
        x.camera: x
        for x in frappe.get_all(
            a.CHANNEL,
            filters=ctx.filters,
            fields=["camera", "seen_at", "health", "periodic_at", "motion_at", "last_manual"],
            limit_page_length=0,
        )
    }
    cards = []
    for key, p in points.items():
        ch = records.get(key)
        if p.disabled and not ctx.can["manage"]:
            continue
        state = "未接入"
        if ch and ch.seen_at:
            state = ch.health if now - get_datetime(ch.seen_at) < timedelta(seconds=75) else "离线"
        st = config["cameras"].get(key)
        active = bool(
            enabled and not p.disabled and st and st["enabled"] and r.for_point(config, key, p.zone)
        )
        card = video._card(p, dict(video_manage=ctx.can["manage"]), state)
        card.update(
            active=active,
            scheduled=bool(active and r.in_hours(st, now)),
            seen=str(ch.seen_at)[:19] if ch and ch.seen_at else "",
            interval=st["interval"] if active else 0,
        )
        cards.append(card)
    return sorted(cards, key=lambda k: (k["disabled"], k["zone"], k["label"]))


def _tasks(ctx, view, start, end, page, status, camera, kind, search):
    c.permission(ctx.can["images"])
    filters = dict(ctx.filters, day=["between", [start, end]])
    if view == "test":
        c.permission(ctx.can["patrol"] and (ctx.local or ctx.can["manage"]))
        kinds = ("图片测试",)
        if not ctx.can["manage"]:
            filters["request_user"] = frappe.session.user
    elif view == "reports":
        c.permission(ctx.can["manage"])
        kinds = r.SINGLE
    else:
        kinds = (*r.CAPTURES, "整改对比") if view == "records" else r.CAPTURES
        if view == "records":
            filters["media"] = ["!=", "[]"]
    filters["kind"] = kind if kind in kinds else ["in", kinds]
    if camera:
        filters["camera"] = camera
    if status:
        filters["state"] = ["in", r.ACTIVE] if status == "进行中" else status
    if search:
        filters["point_label"] = ["like", "%" + search + "%"]
    total = frappe.db.count(a.TASK, filters=filters)
    rows = frappe.get_all(
        a.TASK,
        filters=filters,
        fields=FIELDS.split() + (["result"] if view == "reports" else []),
        order_by="occurred_at desc, creation desc",
        limit_start=(page - 1) * SIZE,
        limit_page_length=SIZE,
    )
    for row in rows:
        row.pop("request_user", None)
        if view == "reports":
            facts = json.loads(row.pop("result") or "{}").get("facts", {})
            row.period = f"{facts.get('开始', '')} 至 {facts.get('结束', '')}"
    return rows, total


def _usage(ctx, start, end, page):
    c.permission(ctx.can["manage"])
    filters = dict(company=ctx.co, day=["between", [start, end]])
    rows = frappe.get_all(
        a.USAGE,
        filters=filters,
        fields=(
            "name task state started_at kind tokens_in tokens_cached tokens_out amount duration_ms peak"
        ).split(),
        order_by="started_at desc",
        limit_start=(page - 1) * SIZE,
        limit_page_length=SIZE,
    )
    for rec in rows:
        rec.amount = r.yuan(rec.amount)
    return rows, frappe.db.count(a.USAGE, filters=filters)


@frappe.whitelist(methods=["GET"])
def board(site="", view="", start="", end="", camera="", status="", kind="", search="", page=1):
    sites = a.scoped()
    c.permission(
        sites and isinstance(site, str) and (not site or site in sites), "请先确认学校、食堂和巡检授权。"
    )
    c.require(
        all(
            isinstance(x, str) and len(x) <= 140 for x in (view, start, end, camera, status, kind, search)
        ),
        "查询条件无效。",
    )
    first, last = reports.date_range(start, end)
    now = now_datetime()
    page = max(1, min(100000, cint(page)))
    ctx = sites.get(site) if site else next(iter(sites.values()))
    scope = sites if not site and view in ("stats", "risk") else {ctx.id: ctx}
    doc, cfg = a.get_policy(ctx.co)
    enabled = bool(doc and doc.enabled)
    out = dict(
        sites=[
            dict(id=x.id, title=x.title, company=x.co, can=x.can, local=x.local) for x in sites.values()
        ],
        site=ctx.id,
        view=view,
        page=page,
        size=SIZE,
        start=str(first),
        end=str(last),
        today=str(now.date()),
        now=str(now)[:19],
        enabled=enabled,
        ready=provider.ready(),
        heartbeat=frappe.cache.get_value("tjy_patrol_heartbeat") or "",
        rows=[],
        total=0,
        tabs=sorted(a.visible_routes(sites)),
    )
    c.permission(view in out["tabs"], "该岗位没有此巡检页面权限。")
    if view in ("", "live", "cameras", "records", "tasks", "policy", "alarms", "false", "follow"):
        out.update(
            cameras=_cameras(ctx, cfg, enabled, now),
            gateway=bool(video.gateway.config()) if ctx.can["live"] else False,
        )
    if ctx.can["manage"] and view in ("", "test", *a.CONFIG):
        out["usage"] = budget.summary(ctx.co, cfg)
    if view in a.CONFIG:
        c.permission(ctx.can["manage"])
        out["settings"] = a.settings(ctx)
        if view == "usage":
            out["rows"], out["total"] = _usage(ctx, first, last, page)
    elif view in ("records", "test", "tasks", "reports"):
        out["rows"], out["total"] = _tasks(ctx, view, first, last, page, status, camera, kind, search)
    elif view in ("stats", "risk"):
        out["analysis"] = reports.summarize(scope, first, last)
        if not site and ctx.can["manage"] and len({x.co for x in sites.values()}) > 1:
            out["comparison"] = reports.comparison_options(sites)
    else:
        rows = reports.alarm_rows(scope, first, last)
        if view in ("", "live"):
            out["analysis"] = reports.summarize(scope, first, last, rows)
            if ctx.can["images"]:
                out["latest"] = frappe.get_all(
                    a.TASK,
                    filters=dict(ctx.filters, kind=["in", r.CAPTURES], day=["between", [first, last]]),
                    fields=["name", "kind", "state", "occurred_at", "point_label", "note"],
                    order_by="occurred_at desc",
                    limit_page_length=4,
                )
            rows = [x for x in rows if x["status"] != "误报"][:8]
        else:
            if view == "false":
                rows = [x for x in rows if x["status"] == "误报"]
            if view == "follow":
                rows = [x for x in rows if x["status"] not in ("误报", "待确认")]
            rows = [
                x
                for x in rows
                if (not status or x["status"] == status or status == "已逾期" and x["overdue"])
                and (not kind or x["severity"] == kind)
                and (not camera or x["camera"] == camera)
                and search.casefold()
                in " ".join(str(x[k]) for k in ("zone", "label", "kind", "id")).casefold()
            ]
        out["total"] = len(rows)
        out["rows"] = rows[(page - 1) * SIZE : page * SIZE]
    return out


def _task(site, task_id):
    ctx = a.context(site, "images")
    c.permission(
        isinstance(task_id, str)
        and 1 <= len(task_id) <= 140
        and frappe.db.exists(a.TASK, dict(ctx.filters, name=task_id))
    )
    task = frappe.get_doc(a.TASK, task_id)
    c.permission(task.company == ctx.co and task.canteen == site)
    if task.kind in r.TEXT:
        c.permission(ctx.can["manage"])
        if task.kind == r.CROSS:
            c.permission(task.request_user == frappe.session.user)
    if task.kind == "图片测试":
        c.permission(ctx.can["manage"] or task.request_user == frappe.session.user)
    return ctx, task


@frappe.whitelist(methods=["GET"])
def detail(site, task_id):
    ctx, task = _task(site, task_id)
    record = {k: task.get(k) for k in FIELDS.split() if k != "request_user"}
    report = json.loads(task.result)
    report.pop("first_hash", None)
    if task.kind == r.CROSS:
        report["labels"] = reports.validate_comparison(task)
        report.pop("scope", None)
    record.update(
        version=str(task.modified),
        result=report,
        checks=[dict(id=x["id"], title=x["title"], risk=x["risk"]) for x in json.loads(task.rules)],
        frames=[dict(at=m["at"], available=media.available(m)) for m in json.loads(task.media)],
        costs=frappe.get_all(
            a.USAGE,
            filters=dict(task=task.name, company=ctx.co, canteen=ctx.id),
            fields=["state", "tokens_in", "tokens_out", "duration_ms"],
            order_by="creation asc",
        ),
    )
    return record


@frappe.whitelist(methods=["POST"])
def image(site, task_id, index):
    ctx, task = _task(site, task_id)
    items = json.loads(task.media)
    c.require(str(index) in ("0", "1", "2") and int(index) < len(items), "图片不存在。")
    raw = media.read(items[int(index)])
    a.audit(ctx, "调阅巡检图片", task.name, str(index))
    return base64.b64encode(raw).decode("ascii")


@frappe.whitelist(methods=["POST"])
def play(site, items):
    ctx = a.context(site, "live")
    return video._play(items, {ctx.co: dict(sites={site: ctx.title}, video_live=True)})


@frappe.whitelist(methods=["POST"])
def playback(site, log, result):
    ctx = a.context(site, "live")
    c.require(result in ("开始播放", "播放失败"), "请核对播放状态。")
    c.permission(
        isinstance(log, str)
        and frappe.db.exists(
            video.LOG, dict(ctx.filters, name=log, owner=frappe.session.user, event_kind="实时调阅")
        )
    )
    entry = frappe.get_doc(video.LOG, log, for_update=True)
    p = a.valid_point(entry.camera)
    c.permission(
        p.company == ctx.co
        and p.canteen == site
        and entry.expires_at
        and get_datetime(entry.expires_at) > now_datetime()
        and get_datetime(p.modified) <= get_datetime(entry.creation)
    )
    c.require(
        entry.result == "已签发" or (entry.result == "开始播放" and result == "播放失败"), video.STALE
    )
    entry.update(dict(result=result, confirmed_at=now_datetime()))
    entry.save(ignore_permissions=True)
    return True
