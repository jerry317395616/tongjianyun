"""Immutable manual decisions with both evidence and decision optimistic concurrency checks."""

from datetime import datetime, timedelta

import frappe
from frappe.utils import now_datetime, getdate

from . import access as a, ledger as l, rules as r


def confirmed_times(day, value, now):
    choice = value.get("result")
    r.check(choice in l.STAFF_RESULTS, "请选择人工核实结果。")
    stamps = []
    for field in ("arrival", "departure"):
        when = value.get(field)
        if not when:
            stamps.append(None)
            continue
        r.check(isinstance(when, str) and len(when) == 16 and when[10] == "T", "请填写完整日期和时间。")
        date = r.day_value(when[:10])
        stamp = datetime.combine(date, datetime.strptime(r.clock(when[11:]), "%H:%M").time())
        r.check(day <= date <= day + timedelta(days=1) and stamp <= now, "请核实通行日期，不能填写未来时间。")
        stamps.append(stamp)
    arrival, departure = stamps
    r.check(not arrival or arrival.date() == day, "入岗记录应在当天。")
    r.check(
        not departure or arrival and departure > arrival and departure - arrival <= timedelta(hours=24),
        "离岗应在入岗后 24 小时内。",
    )
    if choice in ("休息", "请假", "未在岗"):
        r.check(not any(stamps), "请假、休息、未在岗无需填写通行时间。")
    elif choice != "其他":
        r.check(all(stamps), "请核对入岗和离岗时间。")
    return dict(result=choice, arrival=arrival, departure=departure)


def validate(ctx, row, action, data):
    scene = row["scene"]
    emp = row.get("employee", "")
    if action == l.NOTE:
        a.c.permission(scene == r.MEAL and row.get("can_note") and row["action"] not in l.FINAL)
        return emp, None
    a.c.permission(row["can_review"], "无权核实本条记录，个人考勤请由其他负责人复核。")
    if action == l.REOPEN:
        a.c.require(row["action"] in l.FINAL, "本条记录尚未办结。")
        return emp, None
    a.c.require(row["action"] not in l.FINAL, "如需修改，请先重新核实。")
    if action == l.NONE:
        return emp, None
    if scene == r.MEAL and action == l.MANUAL:
        value = a.guard(r.integer, data.get("count"), 0, 200, "就餐人数")
        return "", value
    if scene == l.PASS:
        if action == l.SKIP:
            return emp, None
        if action == l.TRACK:
            emp = data.get("employee")
            a.c.permission(
                isinstance(emp, str) and any(c["id"] == emp for c in row["choices"]),
                "只能选择当日有效、已授权的本校其他员工。",
            )
            return emp, dict(employee=emp)
    if scene == r.STAFF and action == l.ATTEND:
        return emp, a.guard(confirmed_times, row["day"], data, now_datetime())
    a.c.permission(False, "当前核验项目不支持此操作。")


def write(ctx, row, action, note, data):
    emp, value = validate(ctx, row, action, data)
    payload = dict(value=value, note=a.guard(r.text, note, 200), title=row["label"], base=row["base"])
    if action == l.TRACK:
        payload["title"] = next(i["label"] for i in row["choices"] if i["id"] == emp)
    if row["scene"] == r.MEAL:
        payload.update(reported=row["reported"], detected=row["detected"])
    doc = frappe.get_doc(
        dict(
            doctype=a.DECISION,
            **ctx.filters,
            scene=row["scene"],
            day=row["day"],
            employee=emp or "",
            batch=row.get("batch", ""),
            meal=row.get("meal", ""),
            decision=action,
            actor=ctx.user,
            subject=row["id"],
            input_version=row["version"],
            detail=a.encode(payload),
        )
    )
    doc.insert(ignore_permissions=True)
    if row["scene"] == l.PASS and action == l.TRACK and emp != row.get("original"):
        from .media import TABLE

        # Authorization for the original candidate cannot be reassigned.
        frappe.db.delete(TABLE, dict(**ctx.filters, event_id=row["source"]))
    a.audit(ctx, action, doc.name, f"{row['day']} · {row['scene']} · {row['id'][:12]}")
    a.signal()
    return dict(action=action, record=doc.name)


def date_in_scope(day):
    date = a.guard(r.day_value, day)
    a.c.require(0 <= (getdate() - date).days <= 365, "可核验最近一年内的记录。")
    return date


@frappe.whitelist(methods=["POST"])
def review(site, scene, day, subject, stamp, action, note, data=None):
    a.directory._locked()
    ctx = a.context(site)
    row = l.lookup(ctx, scene, date_in_scope(day), subject, True)
    a.c.require(row["stamp"] == stamp, r.STALE)
    return write(ctx, row, action, note, a.parse(data or {}))


@frappe.whitelist(methods=["POST"])
def detail(site, scene, day, subject):
    ctx = a.context(site)
    row = l.lookup(ctx, scene, date_in_scope(day), subject)
    if scene == l.PASS and ctx.manage:
        from .media import annotate

        annotate(ctx, [row], row["day"], row["day"])
    if scene == r.MEAL and row["can_view"]:
        ids = [s["source"] for s in row["evidence"]]
        if ids:
            _, cfg = a.policy(ctx)
            if cfg["keep"] and row["day"] >= getdate() - timedelta(days=cfg["keep"]):
                frames = {
                    e.name: e.evidence
                    for e in frappe.get_all(
                        a.EVENT,
                        filters=dict(
                            **ctx.filters,
                            scene=r.MEAL,
                            batch=row["batch"],
                            meal=row["meal"],
                            day=row["day"],
                            name=["in", ids],
                            captured=[">", now_datetime() - timedelta(days=cfg["keep"])],
                        ),
                        fields=["name", "evidence"],
                        order_by="captured desc",
                        limit_page_length=12,
                    )
                }
                for s in row["evidence"]:
                    s["diagram"] = frames.get(s["source"])
                if any(frames.values()):
                    a.audit(ctx, "查看轮廓图", subject, f"{day} · {row['meal']}")
    return row


@frappe.whitelist(methods=["POST"])
def resample(site, day, subject, stamp):
    from .capture import request

    a.directory._locked()
    ctx = a.context(site, "meals")
    date = date_in_scope(day)
    row = l.lookup(ctx, r.MEAL, date, subject, True)
    a.c.require(row["stamp"] == stamp, r.STALE)
    a.c.require(date == getdate() and row["can_request"], "仅可在本餐核验时段内补采。")
    return request(ctx, row)
