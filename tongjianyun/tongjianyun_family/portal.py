"""Authenticated mobile views. Never return the original records, storage paths or staff links."""

from datetime import timedelta
from decimal import Decimal
import json
import frappe
from frappe.rate_limiter import rate_limit
from frappe.utils import getdate
from tongjianyun.canteen_ops import common as c, family_menu, meal_operations as ops
from tongjianyun.tongjianyun_supervision import (
    directory,
    regional_complaints as complaints,
    video_gateway,
)
from tongjianyun.tongjianyun_cockpit.access import text
from . import access as a, sources, publishing


@frappe.whitelist(methods=["GET"])
def options():
    sites = a.family_sites()
    return dict(
        today=str(getdate()),
        sites=[
            dict(site=k, school=v.company, label=v.canteen_name or k)
            for k, v in sites.items()
        ],
    )


def week_menu(ctx, d):
    monday = d - timedelta(days=d.weekday())
    for r in frappe.get_all(
        ops.PUBLIC,
        filters=dict(ctx.filters, week_start=monday, docstatus=1),
        fields=["public_key"],
        order_by="creation desc",
    ):
        doc = family_menu._find_publication(r.public_key)
        if (
            doc
            and doc.company == ctx.co
            and doc.canteen == ctx.id
            and getdate(doc.week_start) == monday
        ):
            rows = json.loads(doc.public_menu or "[]")
            return dict(
                week=str(monday),
                link="/meal_family?key=" + doc.public_key,
                meals=[
                    dict(
                        date=v["date"],
                        slot=v["slot"],
                        title=v["menu"],
                        stopped=bool(v.get("stopped")),
                    )
                    for v in rows
                    if monday <= getdate(v["date"]) <= monday + timedelta(days=6)
                ],
            )
    return None


def _published(ctx, d):
    docs = frappe.get_all(
        a.DT,
        filters=dict(
            ctx.filters,
            stage="已发布",
            day=("<=", d),
            until=(">=", d),
            kind=("not in", ["committee", "child"]),
        ),
        fields="name kind company canteen stage audience subject day until payload modified".split(),
        order_by="modified desc",
    )
    selected = {}
    for doc in docs:
        if not a.visible(ctx, doc, d):
            continue
        if doc.kind in ("live", "env") and d != ctx.today:
            continue
        k = (doc.kind, doc.subject or "", doc.name if doc.kind == "notice" else "")
        if k not in selected or doc.audience == "家委会":
            selected[k] = doc
    return list(selected.values())


def _window(ctx, doc, data):
    now = ctx.now.strftime("%H:%M")
    return (
        getdate(doc.day) <= ctx.today <= getdate(doc.until)
        and data["form"]["opens"] <= now < data["form"]["closes"]
    )


def _refs(rows):
    return list(dict.fromkeys(r.get("ref") for r in rows if r.get("ref")))


def _media(data):
    refs = _refs(data["rows"])
    return [
        dict(
            index=i,
            label=m["label"],
            video=m["mime"].startswith("video/"),
            group=refs.index(m["ref"]) if m.get("ref") else None,
        )
        for i, m in enumerate(data["media"])
    ]


def _compare(row, benchmarks):
    result = {}
    for kind, title in (("guide", "教育局指导价"), ("market", "市场参考价")):
        candidates = [
            d
            for d in benchmarks[kind]
            if all(
                d.get(k) == row.get(k) and row.get(k)
                for k in ("code", "unit", "currency")
            )
        ]
        if len(candidates) != 1:
            continue
        ref = candidates[0]
        price = Decimal(ref["rate"])
        if price <= 0:
            continue
        diff = (Decimal(row["rate"]) / price - 1) * 100 if row.get("rate") else None
        result[title] = f"{price} {row['currency']}/{row['unit']} · {ref['meta']}" + (
            f" · 采购价差 {diff:+.1f}%" if diff is not None else ""
        )
    return result


def _project(ctx, doc, data, bench):
    rows = data["rows"]
    if doc.kind == "env":
        rows = sources.environment(ctx)
    refs = _refs(rows)
    projected = []
    for row in rows:
        fields = dict(row["fields"])
        if doc.kind in ("buy", "receipt"):
            fields.update(_compare(row, bench))
            fields["单据编号"] = row["ref"]
        if doc.kind == "live":
            fields["开放时段"] = data["form"]["opens"] + " 至 " + data["form"]["closes"]
        projected.append(
            dict(
                title=row["title"],
                meta=row["meta"],
                fields=fields,
                group=refs.index(row["ref"]) if row.get("ref") else None,
            )
        )
    return dict(
        key=doc.name,
        kind=doc.kind,
        label=a.TYPES[doc.kind][0],
        start=str(doc.day),
        end=str(doc.until),
        updated=str(doc.modified)[:16],
        rows=projected,
        media=_media(data),
        playable=bool(
            doc.kind == "live" and _window(ctx, doc, data) and video_gateway.config()
        ),
    )


@frappe.whitelist(methods=["POST"])
def feed(site, day):
    ctx = a.family(site)
    d = a.day(day)
    menu = week_menu(ctx, d)
    items = []
    bench = dict(guide=[], market=[])
    for doc in _published(ctx, d):
        data = json.loads(doc.payload)
        if doc.kind == "guide":
            # Respect revocation, changed recipients, or a superseding bulletin.
            current = sources.prices(ctx, d, d)
            data["rows"] = [v for v in data["rows"] if v in current]
            if not data["rows"]:
                continue
        if doc.kind in bench:
            bench[doc.kind].extend(data["rows"])
        if doc.kind == "nutrition" and not menu:
            continue
        items.append((doc, data))
    result = [_project(ctx, doc, data, bench) for doc, data in items]
    directory._event("家长查阅公示", ctx.id, str(d), ctx.co)
    return dict(
        date=str(d),
        member=ctx.member,
        menu=menu,
        items=result,
        updated=str(ctx.now)[:19],
    )


@frappe.whitelist(methods=["POST"])
def mine(site):
    ctx = a.family(site)
    children = {
        k: dict(name=v.student_name, batch=v.batch_name, meals=[])
        for k, v in ctx.children.items()
    }
    for doc in frappe.get_all(
        a.DT,
        filters=dict(
            ctx.filters,
            stage="已发布",
            kind="child",
            subject=["in", list(children)],
            day=("<=", ctx.today),
            until=(">=", ctx.today),
        ),
        fields="company canteen kind stage day until subject audience payload".split(),
    ):
        if not a.visible(ctx, doc, ctx.today):
            continue
        item = json.loads(doc.payload)["rows"][0]
        children[doc.subject]["meals"].append(
            dict(
                title=item["title"],
                fields=item["fields"],
                start=str(doc.day),
                end=str(doc.until),
            )
        )
    cases = frappe.get_all(
        complaints.DT,
        filters=dict(ctx.filters, owner=ctx.user, channel="线上"),
        fields=["received_on", "stage", "category", "reply"],
        order_by="creation desc",
        limit_page_length=30,
    )
    directory._event("家长查看本人子女", site, "营养餐", ctx.co)
    return dict(
        children=list(children.values()),
        cases=[
            dict(
                day=str(r.received_on),
                status=r.stage,
                category=r.category,
                reply=r.reply if r.stage == "已办结" else "",
            )
            for r in cases
        ],
    )


@frappe.whitelist(methods=["POST"])
@rate_limit(limit=8, seconds=600)
def complain(site, category, content):
    ctx = a.family(site)
    c.require(category in complaints.CATEGORIES, "请核对类别")
    complaints._create(
        ctx.co,
        ctx.id,
        "线上",
        category,
        text(content, 1500, True),
        ctx.today,
        ctx.today + timedelta(days=complaints.DAYS),
    )
    return "已提交到校方投诉办理，处理进度可在「我的」查看。"


@frappe.whitelist(methods=["POST"])
@rate_limit(limit=100, seconds=60)
def media(site, day, key, index):
    ctx = a.family(site)
    doc = a.get(ctx, key)
    c.permission(a.visible(ctx, doc, a.day(day)) and doc.kind in publishing.MEDIA)
    return publishing.load_media(doc, index)


def _active(site, key):
    ctx = a.family(site)
    doc = a.get(ctx, key)
    c.permission(doc.kind == "live" and a.visible(ctx, doc, ctx.today))
    data = json.loads(doc.payload)
    point = sources.points(ctx).get(doc.subject)
    c.permission(
        point
        and str(point.modified) == data["rows"][0]["revision"]
        and _window(ctx, doc, data),
        "当前不在开放时段或点位已调整",
    )
    return ctx, doc, data, point


@frappe.whitelist(methods=["POST"])
def still_open(site, key):
    _active(site, key)
    return bool(video_gateway.config())


@frappe.whitelist(methods=["POST"])
@rate_limit(limit=12, seconds=60)
def watch(site, key):
    ctx, doc, data, point = _active(site, key)
    cfg = video_gateway.config()
    c.require(cfg, "学校尚未接入监控平台")
    stream = video_gateway.open_streams({point.name: point}, cfg).get(point.name)
    c.require(stream, "当前无可用画面")
    from datetime import datetime

    close = datetime.combine(
        ctx.today, datetime.strptime(data["form"]["closes"], "%H:%M").time()
    )
    c.require(
        (close - ctx.now).total_seconds() >= stream["ttl"],
        "本次开放即将结束，请下次观看",
    )
    trace = frappe.generate_hash(length=9)
    directory._event("家长查看监控", doc.name, "临时播放 " + trace, ctx.co)
    return dict(**stream, watermark="校内授权 · " + trace + " · " + str(ctx.now)[:16])
