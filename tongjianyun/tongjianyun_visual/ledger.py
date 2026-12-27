"""Derive verifications on read. Decisions annotate an exact evidence version, never the source."""

from collections import defaultdict
from datetime import timedelta
import json

import frappe
from frappe.utils import get_datetime, getdate, now_datetime

from tongjianyun.canteen_ops import term_schedule
from . import access as a, rules as r, sources as src

PASS = "通行"
NOTE = "提交说明"
REOPEN = "重新核实"
SKIP = "排除记录"
TRACK = "确认通行"
MANUAL = "确认人数"
ATTEND = "确认考勤"
NONE = "无法判断"
FINAL = (SKIP, TRACK, MANUAL, ATTEND, NONE)
STAFF_RESULTS = ("正常", "迟到", "早退", "迟到且早退", "请假", "休息", "未在岗", "其他")
E_FIELDS = "name camera scene batch meal employee direction captured day state result revision modified"
D_FIELDS = "name subject scene day employee batch meal input_version decision detail actor creation"


def _select(ctx, dt, first, last, scenes, fields, order, groups):
    out = []
    for kind in scenes:
        filters = dict(**ctx.filters, day=["between", [first, last]], scene=kind)
        if kind == r.MEAL:
            if not ctx.meals or not groups:
                continue
            filters["batch"] = ["in", list(groups)]
        elif not ctx.staff:
            continue
        out += frappe.get_all(dt, filters=filters, fields=fields.split(), order_by=order)
    return out


def decisions(ctx, first, last, groups, staff=True, meals=True):
    scenes = ([PASS, r.STAFF] if staff else []) + ([r.MEAL] if meals else [])
    out = defaultdict(list)
    for d in _select(
        ctx,
        a.DECISION,
        first,
        last,
        scenes,
        D_FIELDS,
        "creation desc,name desc",
        groups,
    ):
        d.data = json.loads(d.detail)
        out[d.subject].append(d)
    return out


def events(ctx, first, last, groups, staff=True, meals=True):
    scenes = ([r.STAFF] if staff else []) + ([r.MEAL] if meals else [])
    for row in _select(ctx, a.EVENT, first, last, scenes, E_FIELDS, "captured,name", groups):
        row.day = getdate(row.day)
        row.captured = get_datetime(row.captured)
        row.data = json.loads(row.result or "{}")
        yield row


def _apply(row, fingerprint, log):
    row["base"] = row["status"]
    row["version"] = a.key(row["id"], fingerprint, row["base"])
    row["stamp"] = a.key(row["version"], log[0].name if log else "")
    row.update(verified=False, action="", final=None, changed=False)
    if not log:
        return
    d = log[0]
    if d.input_version != row["version"]:
        row.update(changed=True, status=r.RETRY, issue=True)
        return
    if d.decision not in FINAL:
        row.update(
            status="待复核" if d.decision == NOTE else REOPEN,
            issue=True,
            action=d.decision,
        )
        return
    row.update(
        verified=d.decision != NONE,
        issue=False,
        status="已排除" if d.decision == SKIP else "核实无果" if d.decision == NONE else r.VALID,
        action=d.decision,
        final=d.data.get("value"),
    )


def review_log(log, ctx):
    return [
        dict(
            at=d.creation,
            action=d.decision,
            actor=d.actor
            if ctx.manage or ctx.review_meals
            else ("本人" if d.actor == ctx.user else "核验人员"),
            note=d.data.get("note", ""),
            value=d.data.get("value"),
            title=d.data.get("title"),
        )
        for d in log
    ]


def _staff(ctx, cfg, doc, first, last, now, log, items, detail):
    people = a.employees(ctx)
    start = first - timedelta(days=1)
    through = min(last + timedelta(days=1), now.date())
    shifts = src.staff_inputs(ctx, cfg, people, start, through)
    roster = cfg["roster"]

    def allowed(emp, day):
        grant = roster.get(emp)
        return bool(
            emp in people
            and grant
            and str(day) <= grant["until"]
            and str(day) >= grant["at"][:10]
            and src.employed(people[emp], day)
        )

    def title(emp):
        return people[emp].employee_name if emp in people else ("历史人员" if emp else "未识别")

    def own(emp):
        return bool(emp in people and people[emp].user_id == ctx.user)

    def window(emp, d):
        return (shifts.get((emp, d)) or {}).get("window")

    out = []
    attendance = defaultdict(list)
    seen = {}
    names = {k: p.point_label for k, p in a.points(ctx).items()} if items else {}
    for e in items:
        if e.scene != r.STAFF:
            continue
        id_ = a.key(ctx.co, ctx.id, PASS, e.name)
        emp = e.employee
        usable = (
            e.state == r.READY
            and bool(emp)
            and e.data.get("quality") == "清晰"
            and e.data.get("score", 0) >= cfg["min_score"]
        )
        method = e.data.get("method")
        manual = method in ("动态码", "本人签到")
        who = emp if usable else None
        status = "未可靠匹配"
        if manual:
            status = method + "待核实"
        elif usable:
            status = "候选通行"
        elif e.state != r.READY:
            status = e.state
        elif e.data.get("score"):
            status = "评分偏低"
        row = dict(
            id=id_,
            scene=PASS,
            day=e.day,
            captured=e.captured,
            label=title(emp if manual else who),
            employee=(emp if manual else who) or "",
            original=emp if manual else who,
            manual=manual,
            camera=("手机 · " + method) if manual else names.get(e.camera, "历史点位"),
            direction=e.direction,
            quality=e.data.get("quality") or "—",
            score=e.data.get("score"),
            status=status,
            issue=not usable,
            can_review=not own(emp),
            source=e.name,
        )
        _apply(
            row,
            [e.name, e.state, emp, e.direction, e.captured, e.data, cfg["min_score"]],
            log[id_],
        )
        if row["action"] == TRACK:
            who = row["final"]["employee"]
            row.update(label=title(who), employee=who, can_review=not own(who) and not own(emp))
        elif row["action"] or row["changed"]:
            who = None
        if who:
            when = r.staff_day(
                e.captured,
                e.direction,
                window(who, e.day - timedelta(days=1)),
                window(who, e.day),
            )
            previous = seen.get(who)
            repeat = bool(
                previous
                and e.direction == previous[0]
                and (e.captured - previous[1]).total_seconds() < cfg["debounce"]
            )
            row.update(repeat=repeat, work_day=when)
            if repeat:
                if not row["action"]:
                    row["status"] = "重复通行"
            else:
                attendance[who, when].append(row)
                seen[who] = e.direction, e.captured
        if detail == id_:
            row.update(
                history=review_log(log[id_], ctx),
                reason=e.data.get("note", ""),
                choices=[
                    dict(id=k, label=title(k))
                    for k in people
                    if not own(k)
                    and ((k == emp and src.employed(people[k], e.day)) if manual else allowed(k, e.day))
                ],
            )
        if first <= e.day <= last:
            out.append(row)
    active = json.loads(doc.approval or "{}") if doc else {}
    old = {(d.employee, getdate(d.day)) for records in log.values() for d in records if d.scene == r.STAFF}
    for day in src.days(first, last):
        for emp, p in people.items():
            info = shifts.get((emp, day))
            if not info:
                continue
            id_ = a.key(ctx.co, ctx.id, r.STAFF, emp, day)
            passes = attendance[emp, day]
            live = bool(
                cfg["staff"]
                and active.get("until", "") >= str(day)
                and active.get("at", "")[:10] <= str(day)
                and allowed(emp, day)
            )
            if not live and not passes and (emp, day) not in old and not allowed(emp, day):
                continue
            marks = [(i["captured"], i["direction"]) for i in passes]
            state = r.attendance(info.window, marks, info.leave, now, cfg["grace"], info.conflict)
            if info.partial:
                state.update(status="半天假待核", issue=True)
            if not live and not marks and not info.leave:
                state.update(status="采集未启用", issue=False)
            row = dict(
                id=id_,
                scene=r.STAFF,
                employee=emp,
                day=day,
                label=title(emp),
                duty=p.designation or "",
                shift=info.label,
                window=info.window,
                marks=len(passes),
                manual=any(item.get("manual") for item in passes),
                can_review=not own(emp),
                **state,
            )
            _apply(
                row,
                [
                    info.label,
                    info.window,
                    info.fingerprint,
                    info.leave,
                    info.partial,
                    cfg["grace"],
                    [(x["id"], x["stamp"]) for x in passes],
                ],
                log[id_],
            )
            if detail == id_:
                row.update(history=review_log(log[id_], ctx), evidence=passes)
            out.append(row)
    return out


def _meals(ctx, cfg, doc, groups, first, last, now, log, items, detail):
    approved = json.loads(doc.approval or "{}") if doc else {}
    reports = src.feedback(ctx, groups, first, last)
    slots = defaultdict(list)
    for e in items:
        if e.scene == r.MEAL and first <= e.day <= last and e.meal in r.SLOTS:
            slots[e.day, e.batch, e.meal].append(e)
    keys = set(slots) | set(reports)
    keys.update(
        (getdate(d.day), d.batch, d.meal)
        for line in log.values()
        for d in line
        if d.scene == r.MEAL and first <= getdate(d.day) <= last and d.meal in r.SLOTS
    )
    mapped = defaultdict(list)
    active = set()
    if cfg["meal"]:
        valid = a.points(ctx)
        for name, plan in cfg["cameras"].items():
            if plan["enabled"] and plan["scene"] == r.MEAL and plan["batch"] in groups and name in valid:
                mapped[plan["batch"]].append(name)
        for d in src.days(first, last):
            if (
                not mapped
                or d.isoweekday() not in cfg["service_days"]
                or approved.get("until", "") < str(d)
                or approved.get("at", "")[:10] > str(d)
                or term_schedule.off_service_day(ctx.site, d)
            ):
                continue
            in_term = a.groups(ctx, d)
            for slot, t in cfg["times"].items():
                if t["enabled"] and src.window(d, t)[1] > get_datetime(approved["at"]):
                    active.update((d, group, slot) for group in mapped if group in in_term)
        keys |= active
    if not keys:
        return []
    expected = src.forecasts(groups, first, last)
    names = {p: row.point_label for p, row in a.points(ctx).items()} if detail and ctx.manage else {}
    out = []
    for key in sorted(keys, key=lambda k: (k[0], r.SLOTS.index(k[2]), k[1])):
        day, batch, slot = key
        id_ = a.key(ctx.co, ctx.id, r.MEAL, day, batch, slot)
        t = cfg["times"][slot]
        start, end = src.window(day, t)
        data = reports[key]
        reported = int(data[0].attendance) if len(data) == 1 and data[0].attendance is not None else None
        samples = []
        label_map = {}
        for e in slots[key]:
            label_map.setdefault(e.camera, len(label_map) + 1)
            count = e.data.get("count")
            samples.append(
                dict(
                    camera=e.camera,
                    at=e.captured,
                    count=count,
                    usable=e.state == r.READY and e.data.get("quality") == "清晰" and type(count) is int,
                    quality=e.data.get("quality") if e.state == r.READY else e.state,
                    source=e.name,
                )
            )
        state = r.meal_state(samples, cfg, reported, conflict=len(data) > 1)
        scheduled = key in active
        if len(data) <= 1 and state["detected"] is None:
            if not scheduled and not samples:
                state.update(status="未安排核验" if cfg["meal"] else "采集未启用", issue=False)
            elif scheduled and not samples and now < start:
                state.update(status="等待餐次", issue=False)
            elif scheduled and now < end and state["status"] in ("样本不足", "暂无影像"):
                state.update(status="采样中", issue=False)
        row = dict(
            id=id_,
            scene=r.MEAL,
            day=day,
            batch=batch,
            meal=slot,
            label=groups[batch],
            reported=reported,
            expected=expected.get((day, batch), 0),
            shots=len(samples),
            valid=sum(s["usable"] for s in samples),
            can_review=ctx.review_meals and (now >= start or bool(samples) or reported is not None),
            can_request=scheduled and start <= now < end,
            can_note=bool(samples or data or scheduled and now >= start),
            **state,
        )
        _apply(
            row,
            [
                [[e.name, e.state, e.data, e.camera, e.captured] for e in slots[key]],
                [[d.name, d.attendance, d.modified] for d in data],
                cfg["samples"],
                cfg["spread"],
            ],
            log[id_],
        )
        if detail == id_:
            for s in samples:
                point = s.pop("camera")
                s["label"] = names.get(point, f"点位 {label_map[point]}")
            row.update(
                history=review_log(log[id_], ctx),
                evidence=samples,
                start=start,
                end=end,
                feedback=[
                    d.name for d in data if frappe.has_permission(src.ops.FEEDBACK, "read", doc=d.name)
                ],
                waiting=len(mapped[batch]),
                can_view=ctx.manage or ctx.review_meals,
            )
        out.append(row)
    return out


def build(ctx, first, last, *, staff=True, meals=True, detail="", locked=False):
    """Also read the adjacent day for exit events belonging to an overnight shift."""
    now = now_datetime()
    staff = staff and ctx.staff
    meals = meals and ctx.meals
    doc, cfg = a.policy(ctx, locked)
    groups = a.groups(ctx) if meals else {}
    begin = first - timedelta(days=1) if staff else first
    end = min(now.date(), last + timedelta(days=1)) if staff else last
    log = decisions(ctx, begin, end, groups, staff, meals)
    items = list(events(ctx, begin, end, groups, staff, meals))
    rows = []
    if staff:
        rows += _staff(ctx, cfg, doc, first, last, now, log, items, detail)
    if meals:
        rows += _meals(ctx, cfg, doc, groups, first, last, now, log, items, detail)
    return rows


def lookup(ctx, scene, day, subject, locked=False):
    a.c.permission((scene == r.MEAL and ctx.meals) or (scene in (r.STAFF, PASS) and ctx.staff))
    rows = build(
        ctx,
        day,
        day,
        staff=scene != r.MEAL,
        meals=scene == r.MEAL,
        detail=subject,
        locked=locked,
    )
    for row in rows:
        if row["scene"] == scene and row["id"] == subject:
            return row
    a.c.permission(False, "这条记录已变化，或不在您当前的核验范围。")
