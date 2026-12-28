"""Private task, policy and review log. No direct desk grants; mutations use scoped locks."""

import json

import frappe
from frappe.utils import getdate, get_datetime, now_datetime
from tongjianyun import business_roles as roles
from tongjianyun.canteen_ops import common as c
from tongjianyun.tongjianyun_patrol.access import encode, key
from tongjianyun.tongjianyun_school import access as school
from tongjianyun.tongjianyun_supervision import menu_access
from . import rules, sources
from .access import DT, PAGE

BOOKS = {"knowledge": "知识", "experience": "经验", "feedback": "改进建议"}


def clean(s, n=120):
    c.require(
        isinstance(s, str) and 0 < len(s.strip()) <= n, "请完整填写，注意字数限制。"
    )
    return s.strip()


def lock(ctx):
    c.permission(
        frappe.db.get_value(
            c.CANTEEN,
            dict(name=ctx.id, company=ctx.co, disabled=0),
            "name",
            for_update=True,
        )
    )


def add(ctx, kind, label, payload, *, day=None, state="已记录", unique=None):
    return frappe.get_doc(
        dict(
            doctype=DT,
            **ctx.filters,
            kind=kind,
            label=label,
            state=state,
            day=day or getdate(),
            actor=frappe.session.user,
            payload=encode(payload),
            record_key=key(
                ctx.co, ctx.id, kind, unique or frappe.generate_hash(length=24)
            ),
        )
    ).insert(ignore_permissions=True)


def policy(ctx, locked=False):
    name = frappe.db.get_value(
        DT, dict(**ctx.filters, kind="policy"), "name", for_update=locked
    )
    obj = frappe.get_doc(DT, name, for_update=locked) if name else None
    return (
        (json.loads(obj.payload) if obj else dict(rules.DEFAULT)),
        (str(obj.modified) if obj else ""),
        obj,
    )


def configure(ctx, revision, value):
    lock(ctx)
    old, version, obj = policy(ctx, True)
    c.require(version == revision, "设置已更改，请刷新后重试。")
    c.require(
        isinstance(value, dict)
        and set(value) == set(rules.DEFAULT)
        and type(value["enabled"]) is bool
        and type(value["limit"]) is int
        and 1 <= value["limit"] <= 999
        and type(value["hour"]) is int
        and 0 <= value["hour"] <= 23,
        "请核对启用状态、时刻和阈值。",
    )
    for k, choices in (("disabled", rules.BY_ID), ("triggers", rules.SIGNALS)):
        c.require(
            isinstance(value[k], list)
            and len(value[k]) <= len(choices)
            and all(isinstance(x, str) and x in choices for x in value[k]),
            "岗位或规则已变更。",
        )
        value[k] = sorted(set(value[k]))
    if not obj:
        add(ctx, "policy", "本食堂运行设置", value, unique="settings")
    else:
        obj.actor, obj.payload = frappe.session.user, encode(value)
        obj.save(ignore_permissions=True)
    add(ctx, "audit", "调整运行设置", dict(before=old, after=value))


def fetch(ctx, kinds, state=None, limit=100):
    filters = dict(**ctx.filters, kind=["in", list(kinds)])
    if state:
        filters["state"] = state
    return frappe.get_all(
        DT,
        filters=filters,
        fields="name label kind actor day state creation modified payload".split(),
        limit_page_length=limit,
        order_by="creation desc,name desc",
    )


def run(ctx, day, codes=None, scheduled=False):
    cfg, version, obj = policy(ctx)
    if scheduled and (
        not cfg["enabled"] or not obj or obj.actor != frappe.session.user
    ):
        return
    run_id = key(ctx.co, ctx.id, "run", str(day)) if scheduled else None
    if run_id and frappe.db.exists(DT, dict(record_key=run_id)):
        return
    codes = codes if codes is not None else list(rules.BY_ID)
    codes = [k for k in codes if k not in cfg["disabled"]]
    c.require(bool(codes), "所选助手已停用。")
    data = sources.collect(ctx, day, codes)
    numeric = sources.metrics(data)
    found = rules.findings(numeric, cfg)
    lock(ctx)
    c.require(policy(ctx, True)[1] == version, "运行设置已更新，请重试。")
    if run_id and frappe.db.get_value(
        DT, dict(record_key=run_id), "name", for_update=True
    ):
        return
    created = 0
    for x in found:
        unique = [str(day), x["code"], x["label"]]
        if not frappe.db.get_value(
            DT,
            dict(record_key=key(ctx.co, ctx.id, "task", unique)),
            "name",
            for_update=True,
        ):
            add(ctx, "task", x["label"], x, day=day, state="待跟进", unique=unique)
            created += 1
    label = "定时简报" if scheduled else "手动检查"
    info = dict(
        snapshot=numeric,
        codes=codes,
        available=list(numeric),
        missing=[k for k in codes if k not in numeric],
        hits=len(found),
        created=created,
    )
    add(
        ctx,
        "run",
        label,
        info,
        day=day,
        state="部分缺数" if info["missing"] else "已完成",
        unique=str(day) if scheduled else None,
    )
    return dict(**info, results=data)


def submit(ctx, kind, label, content):
    c.require(isinstance(kind, str) and kind in BOOKS, "请选择记录类别。")
    doc = add(ctx, kind, clean(label), dict(text=clean(content, 1800)), state="待复核")
    add(ctx, "audit", "提交" + BOOKS[kind], dict(reference=doc.name))


def get_record(ctx, name):
    c.permission(
        isinstance(name, str)
        and frappe.db.get_value(
            DT, dict(**ctx.filters, name=name), "name", for_update=True
        )
    )
    return frappe.get_doc(DT, name, for_update=True)


def review(ctx, name, state, reason):
    doc = get_record(ctx, name)
    if doc.kind == "task":
        if not ctx.get("staff_follow"):
            sources.attach(ctx)
            c.permission(json.loads(doc.payload)["code"] in sources.accessible(ctx))
        c.require(doc.state == "待跟进" and state == "已跟进", "任务状态已更新。")
    else:
        c.permission(doc.kind in BOOKS and doc.actor != frappe.session.user)
        c.require(
            (doc.state == "待复核" and state in ("已采纳", "已退回"))
            or (doc.state == "已采纳" and state == "已归档"),
            "请核对当前复核状态。",
        )
    payload = json.loads(doc.payload)
    payload.update(reviewer=frappe.session.user, reason=clean(reason, 300))
    doc.payload, doc.state = encode(payload), state
    doc.save(ignore_permissions=True)
    add(
        ctx,
        "audit",
        state + " · " + ("任务" if doc.kind == "task" else BOOKS[doc.kind]),
        dict(reference=name, reason=payload["reason"]),
    )


def sample_reminder_status(company, canteen, tasks):
    """Project pending snapshots against visible, still due samples without writing review history."""
    matches = [
        row for row in tasks
        if row.kind == "task" and row.state == "待跟进"
        and row.label == "当前到期待处置" and row.payload.get("code") == "safety"
    ]
    if not matches:
        return {}
    if not frappe.has_permission(c.SAMPLE, "read"):
        return {x.name: "无权核对" for x in matches}
    now = now_datetime()
    due = frappe.get_list(
        c.SAMPLE,
        filters=dict(company=company, canteen=canteen, docstatus=1,
                     disposed_at=["is", "not set"], dispose_after=["<=", now]),
        fields=["creation", "dispose_after"], limit_page_length=0,
    )
    # A newly entered or newly due sample must not revive an older reminder.
    earliest = min(
        (max(get_datetime(s.creation), get_datetime(s.dispose_after)) for s in due),
        default=None,
    )
    status = {}
    current = None
    for row in sorted(matches, key=lambda r: get_datetime(r.creation), reverse=True):
        if earliest is None or earliest > get_datetime(row.creation):
            status[row.name] = "原提醒已解除"
        elif current:
            status[row.name] = "已有更新提醒"
        else:
            current = row.name
    return status


def personal(site):
    """Workbench reminders never include managers' totals, notes or student information."""
    if not frappe.db.table_exists(DT):
        return []
    assigned, admin = school.identity()
    if (
        not assigned
        or admin
        or site.company in menu_access.restrictions()[0].get("Page:" + PAGE, ())
    ):
        return []
    ctx = frappe._dict(filters=dict(company=site.company, canteen=site.name))
    rows = fetch(ctx, ["task"], "待跟进", 0)
    if not rows:
        return []
    local = school.context(site.company, site.name)
    from tongjianyun.canteen_ops import briefing
    from tongjianyun.flow_tools import TOPIC_AREAS
    from tongjianyun.tongjianyun_patrol import access as patrol
    from tongjianyun.tongjianyun_visual import access as visual

    def allowed(topic):
        try:
            if topic == "patrol":
                return site.name in patrol.scoped()
            if topic == "vision":
                # School-level discrepancies are never delegated to a single class.
                v = visual.scope().get(site.name)
                return bool(v and v.meals and not v.allowed)
            return (
                TOPIC_AREAS.get(topic) in local.areas
                and topic in briefing.options()
                and not any(
                    "DocType:" + dt in local.denied for dt in briefing.TOPICS[topic][1]
                )
            )
        except frappe.PermissionError:
            return False

    candidates = []
    for x in rows:
        x.payload = json.loads(x.payload)
        code = x.payload["code"]
        profile = rules.BY_ID[code]
        if getattr(roles, profile[1]) in assigned and allowed(profile[3]):
            candidates.append(x)
    inactive = sample_reminder_status(site.company, site.name, candidates)
    return [
        dict(name=x.name, title=rules.BY_ID[x.payload["code"]][2] + " · " + x.label, day=str(x.day))
        for x in candidates if x.name not in inactive
    ]


def reminders(queue, site):
    try:
        for x in personal(site):
            queue.add(
                ("ai", x["name"]),
                x["title"],
                dict(
                    kind="intelligence",
                    name=x["name"],
                    canteen=site.name,
                    label="登记跟进",
                ),
                date=x["day"],
                detail="智能提醒 · 请在原业务核对后登记，不改变原单。",
            )
    except frappe.PermissionError:
        return
