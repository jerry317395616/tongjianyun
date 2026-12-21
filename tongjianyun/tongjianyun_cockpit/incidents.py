"""Serialize transitions with device locks. Recovery never signs off an incident."""

import json
from datetime import timedelta

import frappe
from frappe.utils import get_datetime, now_datetime
from tongjianyun.canteen_ops import common as c
from tongjianyun.tongjianyun_supervision import regional_board as board
from .access import (
    DEVICE,
    ENTRY,
    signal,
    audit,
    context,
    get_scoped,
    encode,
    text,
    match,
)
from .registry import FIELDS

KIND = "设备运行记录"
JOB = "tongjianyun.tongjianyun_cockpit.incidents.check_connections"


def install_job():
    from frappe.core.doctype.scheduled_job_type.scheduled_job_type import (
        insert_single_event,
    )

    insert_single_event("Cron", JOB, "* * * * *")


def record(d, at, state, note, reading="", slot="", person=""):
    data = dict(
        device=d.name,
        category=d.kind,
        observed=str(at),
        event=state,
        note=note,
        reference=reading,
    )
    doc = frappe.get_doc(
        dict(
            doctype=ENTRY,
            company=d.company,
            canteen=d.canteen,
            kind=KIND,
            title=d.title,
            day=at.date(),
            state="待处理" if state in ("离线", "告警") else "已记录",
            payload=encode(data),
            history="[]",
            slot=slot,
            person=person,
        )
    )
    doc.insert(ignore_permissions=True)
    return doc.name


def _offline(d, until, previous):
    if not d.enabled or not d.last_seen or previous.get("offline"):
        return False
    at = get_datetime(d.last_seen) + timedelta(seconds=json.loads(d.payload)["ttl"])
    if until <= at:
        return False
    record(d, at, "离线", f"最后上报 {d.last_seen}")
    previous["offline"] = True
    return True


def check_connections():
    now = now_datetime()
    changed = 0
    for name in frappe.get_all(
        DEVICE,
        filters={"enabled": 1, "last_seen": ["is", "set"]},
        pluck="name",
        order_by="name",
    ):
        d = frappe.get_doc(DEVICE, name, for_update=True)
        last = json.loads(d.last_reading or "{}")
        if _offline(d, now, last):
            frappe.db.set_value(
                DEVICE, name, "last_reading", encode(last), update_modified=False
            )
            changed += 1
    if changed:
        signal()
    return changed


def observed(d, r, when, latest, row):
    last = json.loads(d.last_reading or "{}")
    if latest:
        _offline(d, when, last)
    if r.state == "告警":
        if (
            not latest
            or last.get("state") != "告警"
            or last.get("offline")
            or row.get("alarm")
        ):
            record(d, when, "告警", row["value"], r.name, r.slot, r.person)
    elif latest and (
        not d.last_seen or last.get("offline") or last.get("state") == "告警"
    ):
        record(
            d,
            when,
            "恢复正常" if d.last_seen else "上线",
            row["value"],
            r.name,
            r.slot,
            r.person,
        )


def events(ctx, q, devices):
    allowed = {
        r["id"] for r in devices if r["kind"] != "AI分析盒" or "alarms" in ctx.rights
    }
    rows = []
    if not allowed:
        return []
    for r in board._rows(
        ENTRY, dict(ctx.filters, kind=KIND, day=("between", [q.start, q.end])), FIELDS
    ):
        data = json.loads(r.payload)
        if data["device"] not in allowed:
            continue
        row = dict(
            id=r.name,
            device=data["device"],
            title=r.title,
            kind=data["category"],
            event=data["event"],
            day=str(r.day),
            time=data["observed"],
            state=r.state,
            slot=r.slot,
            person=r.person,
            reference=data["reference"],
            note=data["note"],
            version=str(r.modified),
            actions=json.loads(r.history),
        )
        if match(q, row):
            rows.append(row)
    return sorted(rows, key=lambda r: r["time"], reverse=True)


@frappe.whitelist(methods=["POST"])
def handle(site, key, version, action, note):
    ctx = context(site, "register")
    doc = get_scoped(ctx, ENTRY, key, True)
    c.require(doc.kind == KIND and str(doc.modified) == version, "记录已更新，请刷新")
    data = json.loads(doc.payload)
    from .devices import current

    c.permission(
        any(
            r["id"] == data["device"]
            and (r["kind"] != "AI分析盒" or "alarms" in ctx.rights)
            for r in current(ctx)
        )
    )
    c.require(
        (doc.state, action) in (("待处理", "接单"), ("处理中", "办结")),
        "请按顺序接单和办结",
    )
    actions = json.loads(doc.history)
    actions.append(
        dict(
            at=str(ctx.now),
            by=frappe.session.user,
            action=action,
            note=text(note, 500, True),
        )
    )
    doc.history = encode(actions)
    doc.person = frappe.session.user
    doc.state = "处理中" if action == "接单" else "已办结"
    doc.save(ignore_permissions=True)
    audit(ctx, "设备异常" + action, key, data["event"])
    return doc.state
