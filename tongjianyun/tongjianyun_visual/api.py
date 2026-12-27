"""Read models for the independent AI visual desk."""

import json
from datetime import timedelta

import frappe
from frappe.utils import now_datetime, getdate

from . import access as a, rules as r, ledger as l, reports, sources as src, reviews


def _period(first, last):
    today = getdate()
    start = reviews.date_in_scope(first or str(today))
    end = reviews.date_in_scope(last or str(start))
    a.c.require(0 <= (end - start).days <= 30, "请选择不超过 31 天的日期区间。")
    return start, end


def _history(ctx, first, last):
    groups = a.groups(ctx)
    logs = l.decisions(ctx, first, last, groups)
    out = []
    for subject, entries in logs.items():
        for d, event in zip(entries, l.review_log(entries, ctx)):
            out.append(
                dict(
                    id=subject,
                    scene=d.scene,
                    day=d.day,
                    meal=d.meal,
                    batch=d.batch,
                    employee=d.employee,
                    label=event["title"] or groups.get(d.batch, "—"),
                    **event,
                )
            )
    return sorted(out, key=lambda row: row["at"], reverse=True)


def _sort(row):
    return (
        row["day"].toordinal(),
        row["issue"],
        str(row.get("captured") or ""),
        r.SLOTS.index(row["meal"]) if row.get("meal") in r.SLOTS else -1,
    )


def _dashboard(ctx, cfg, doc):
    from tongjianyun.tongjianyun_patrol.provider import ready

    now = now_datetime()
    grant = json.loads(doc.approval or "{}") if doc else {}
    enabled = grant.get("until", "") >= str(now.date())
    flags = dict(staff=ctx.staff and enabled and cfg["staff"], meals=ctx.meals and enabled and cfg["meal"])
    if not ctx.manage:
        return flags
    live = {
        row.camera: row
        for row in frappe.get_all(
            a.CHANNEL, filters=ctx.filters, fields=["camera", "heartbeat", "health", "last_shot"]
        )
    }
    cams = a.points(ctx)
    active = [k for k, v in cfg["cameras"].items() if v["enabled"]]
    online = sum(
        1
        for k in active
        if k in live
        and live[k].heartbeat
        and k in cams
        and (now - live[k].heartbeat).total_seconds() <= 120
        and live[k].health == "在线"
    )
    flags.update(
        points=len(cams),
        linked=len(active),
        online=online,
        provider=ready(),
        expiry=grant.get("until"),
        people=len(a.employees(ctx)),
        authorized=sum(i["until"] >= str(now.date()) for i in cfg["roster"].values()),
        last=max((v.last_shot for v in live.values() if v.last_shot), default=None),
    )
    return flags


def _recent(ctx, before):
    """Only offer dates with visible sources. Never leak other classes or synthetic checks."""
    floor = getdate() - timedelta(days=365)
    if before <= floor:
        return None
    dates = ["between", [floor, before - timedelta(days=1)]]
    visible = []

    def add(dt, field, **filters):
        match = frappe.db.get_value(
            dt, {**ctx.filters, **filters, field: dates}, field, order_by=f"{field} desc"
        )
        if match:
            visible.append(getdate(match))

    if ctx.staff:
        add(a.EVENT, "day", scene=r.STAFF)
    groups = a.groups(ctx)
    if groups:
        batches = ["in", list(groups)]
        add(a.EVENT, "day", scene=r.MEAL, batch=batches)
        add(src.ops.FEEDBACK, "service_date", docstatus=1, student_group=batches, meal_type=["in", r.SLOTS])
    return max(visible, default=None)


def _records(ctx, tab, first, last):
    rows = l.build(ctx, first, last, staff=tab not in a.MEALS, meals=tab not in a.STAFF)
    if tab in a.DASH:
        rows.sort(key=_sort, reverse=True)
    elif first < last and tab in ("staff", "meals", "gaps", "staff-issues"):
        rows.sort(key=lambda row: row["day"], reverse=True)
    staff = [row for row in rows if row["scene"] == r.STAFF]
    passes = [row for row in rows if row["scene"] == l.PASS]
    meals = [row for row in rows if row["scene"] == r.MEAL]
    pending = [row for row in rows if row["issue"]]
    comparable = [row for row in meals if row["difference"] is not None]
    sums = dict(
        staff=len(staff),
        seen=sum(bool(x["arrival"]) for x in staff),
        complete=sum(bool(x["arrival"] and x["departure"]) for x in staff),
        entries=len(passes),
        staff_pending=sum(x["issue"] for x in staff + passes),
        pending=len(pending),
        reviewed=sum(x["verified"] for x in rows),
        classes=len({x["batch"] for x in meals}),
        meals=len(meals),
        checked=sum(x["detected"] is not None for x in meals),
        matched=sum(x["difference"] == 0 for x in comparable),
        different=sum(x["difference"] != 0 for x in comparable),
        meals_pending=sum(x["issue"] for x in meals),
        reported=sum(x["reported"] is not None for x in meals),
        shots=sum(x["shots"] for x in meals),
    )
    if tab in ("month", "staff-stats"):
        results = reports.staff_groups(staff, tab)
    elif tab in ("classes", "meal-stats", "slots"):
        results = reports.meal_groups(meals, tab, src.kitchen(ctx, first, last) if tab == "slots" else None)
    elif tab == "accuracy":
        results = reports.accuracy(staff, passes, meals, ctx.staff, ctx.meals)
    else:
        results = {
            "": pending,
            "pending": pending,
            "staff": staff,
            "events": list(reversed(passes)),
            "staff-issues": [x for x in pending if x["scene"] != r.MEAL],
            "meals": meals,
            "gaps": [x for x in meals if x["difference"] not in (None, 0) or x["issue"]],
        }[tab]
    if tab == "events":
        issues = {(x.get("employee"), x["day"]) for x in staff if x["issue"]}
        for row in passes:
            row["attendance_issue"] = (row.get("employee"), row.get("work_day")) in issues
    result = dict(rows=results, summary=sums)
    if not tab:
        doc, cfg = a.policy(ctx)
        result.update(
            health=_dashboard(ctx, cfg, doc),
            recent=None if rows else _recent(ctx, first),
            latest=rows[:6],
            meals=reports.meal_groups(meals, "slots", src.kitchen(ctx, first, last)),
        )
    return result


@frappe.whitelist(methods=["POST"])
def view(site="", tab="", first="", last=""):
    scoped = a.scope()
    a.c.permission(scoped, "当前账号没有可核验的学校、食堂或班级。")
    a.c.permission(isinstance(site, str) and isinstance(tab, str))
    if not site:
        site = next((s for s, scope in scoped.items() if tab in scope.tabs), "")
    ctx = a.context(site, tab, scoped)
    first, last = _period(first, last)
    if tab == "storage":
        from .media import storage

        payload = dict(storage=storage(ctx))
    elif tab in a.TERMINALS:
        from .terminal import board

        payload = dict(terminal=board(ctx, tab, first, last))
    elif tab in a.SETTINGS:
        payload = dict(settings=a.settings(ctx))
    elif tab == "history":
        payload = dict(rows=_history(ctx, first, last))
    elif tab == "usage":
        from .meter import usage

        payload = usage(ctx, first, last)
    else:
        payload = _records(ctx, "events" if tab in a.MEDIA else tab, first, last)
        if tab == "events" or tab in a.MEDIA:
            from .media import annotate

            annotate(ctx, payload["rows"], first, last)
            if tab in a.MEDIA:
                payload["rows"] = [
                    row
                    for row in payload["rows"]
                    if row.get("media")
                    and (
                        tab == "photos"
                        or (tab == "videos" and "video" in row["media"])
                        or (
                            tab == "exceptions"
                            and (
                                row["issue"]
                                or row.get("repeat")
                                or row["action"] in (l.NONE, l.SKIP, l.REOPEN)
                                or row.get("attendance_issue")
                            )
                        )
                    )
                ]
    return dict(
        site=ctx.id,
        co=ctx.co,
        tab=tab,
        tabs=sorted(ctx.tabs),
        first=first,
        last=last,
        sites=[dict(id=s.id, label=s.title, company=s.co, tabs=sorted(s.tabs)) for s in scoped.values()],
        now=now_datetime(),
        capabilities=dict(staff=ctx.staff, meals=ctx.meals, manage=ctx.manage, review=ctx.review_meals),
        **payload,
    )
