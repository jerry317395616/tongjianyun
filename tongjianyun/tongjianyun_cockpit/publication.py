"""Prepare redacted suggestions from existing business facts. Never auto-publish."""

from collections import defaultdict
import hashlib
from types import SimpleNamespace

import frappe
from frappe.utils import getdate
from tongjianyun.canteen_ops import common as c
from tongjianyun.tongjianyun_supervision import regional_board as board, school_ledgers
from . import registry, devices
from .access import encode, text


def waste_rows(ctx, q):
    if "ledgers" not in ctx.rights:
        return []
    rows = registry.entries(
        ctx, ["反食品浪费登记"], state="在用", day=("between", [q.start, q.end])
    )
    rows = [
        dict(
            id=r["id"],
            day=r["day"],
            slot=r.get("slot") or "",
            amount=float(r["amount"]),
            waste=float(r["waste"]),
            state="人工登记",
            person=r["person"],
        )
        for r in rows
    ]
    covered = {(r["day"], r["slot"]) for r in rows}
    readings = defaultdict(dict)
    # A reference represents one weighing batch. Corrections replace its previous reading.
    for r in devices.history(ctx, q.start, q.end, ["智能电子秤"]):
        if r["purpose"] not in ("供餐", "剩余"):
            continue
        day, slot = r["day"], r["slot"]
        if (day, slot) in covered or (day, "") in covered:
            continue
        readings[day, slot, r["reference"]].setdefault(r["purpose"], r)
    for (day, slot, key), pair in readings.items():
        given = pair.get("供餐", {}).get("kg")
        left = pair.get("剩余", {}).get("kg")
        complete = given and left is not None and left <= given
        rows.append(
            dict(
                id=key,
                day=day,
                slot=slot,
                amount=given,
                waste=left,
                state="电子秤" if complete else "待核对",
                person="、".join(
                    sorted({r["person"] for r in pair.values() if r.get("person")})
                ),
            )
        )
    for r in rows:
        r.update(
            kind="反食品浪费",
            title=r["slot"] or "全日",
            ratio=round(100 * r["waste"] / r["amount"], 2)
            if r["state"] != "待核对"
            else None,
        )
    return [r for r in rows if not q.slot or q.slot == r["slot"]]


def summary(rows):
    valid = [r for r in rows if r["ratio"] is not None]
    gross = sum(r["amount"] for r in valid)
    left = sum(r["waste"] for r in valid)
    return dict(
        waste=round(left, 3) if gross else None,
        supplied=round(gross, 3) if gross else None,
        ratio=round(left * 100 / gross, 2) if gross else None,
        pending=len(rows) - len(valid),
        weighings=rows,
    )


def suggestions(ctx, q, waste):
    if "register" not in ctx.rights:
        return []
    result = []

    def add(kind, key, day, title, note, until="", slot=""):
        v = dict(
            kind=kind,
            source=key,
            day=str(day),
            title=title,
            note=note,
            end=str(until or ""),
            slot=slot,
        )
        v["stamp"] = hashlib.sha256(encode(v).encode()).hexdigest()
        result.append(v)

    period = ("between", [q.start, q.end])
    if "workers" in ctx.rights:
        for r in board._rows(
            c.CREDENTIAL,
            dict(
                ctx.filters,
                docstatus=1,
                subject_kind=("in", ["食堂", "从业人员"]),
                from_date=("<=", getdate()),
                to_date=(">=", getdate()),
            ),
            "name credential_type subject_kind from_date to_date",
        ):
            kind = (
                next(
                    (
                        k
                        for k in ("营业执照", "食品经营许可证")
                        if k in r.credential_type
                    ),
                    None,
                )
                if r.subject_kind == "食堂"
                else "健康合格证明"
                if "健康" in r.credential_type
                else None
            )
            if kind:
                add(
                    kind,
                    r.name,
                    r.from_date,
                    kind,
                    f"有效期 {r.from_date} 至 {r.to_date}",
                    r.to_date,
                )
    if "companion" in ctx.rights:
        companions = board._rows(
            c.COMPANION,
            dict(ctx.filters, docstatus=1, meal_date=period),
            "name companion meal_date attended_at meal_type",
        )
        users = {r.companion for r in companions if r.companion}
        staff = (
            {
                r.user_id: r
                for r in board._rows(
                    "Employee",
                    dict(company=ctx.co, user_id=board._inside(users), status="Active"),
                    "user_id designation employee_name",
                )
            }
            if users and frappe.db.exists("DocType", "Employee")
            else {}
        )
        for r in companions:
            e = staff.get(r.companion)
            role = e.designation if e and e.designation else "陪餐人员"
            display = (
                e.employee_name[:1] + "老师" if e and e.employee_name else "已登记"
            )
            add(
                "陪餐公示",
                r.name,
                r.meal_date,
                f"{r.meal_type}陪餐",
                f"{str(r.attended_at)[:16]} · {role} · {display}",
                slot=r.meal_type,
            )
    if "ledgers" in ctx.rights:
        for r in board._rows(
            school_ledgers.DT,
            dict(ctx.filters, kind="食品添加剂使用", service_date=period),
            "name details service_date",
        ):
            for i, row in enumerate(frappe.parse_json(r.details).get("entries", [])):
                at, name, batch, dish, qty, _ = row
                add(
                    "食品添加剂使用",
                    f"{r.name}/{i + 1}",
                    r.service_date,
                    dish + " · " + name,
                    f"{at} 使用 {qty} 克，批号 {batch}",
                )
        for r in waste:
            if r["ratio"] is not None:
                add(
                    "反食品浪费",
                    r["id"],
                    r["day"],
                    r["title"] + "剩余统计",
                    f"供餐 {r['amount']:g} kg，剩余 {r['waste']:g} kg，剩余率 {r['ratio']:g}%",
                    slot=r["slot"],
                )
    return result


def verify(ctx, kind, data, day):
    day = getdate(day)
    q = SimpleNamespace(start=day, end=day, slot="")
    key = text(data.get("source"), 180, True)
    rows = suggestions(ctx, q, waste_rows(ctx, q) if kind == "反食品浪费" else [])
    link = next(
        (
            r
            for r in rows
            if r["kind"] == kind
            and r["source"] == key
            and r["stamp"] == data.get("stamp")
            and r["day"] == str(day)
        ),
        None,
    )
    c.require(link, "来源已变化、已失效或无权访问，请重新选择公示来源")
    return {k: link[k] for k in ("source", "stamp", "end")}
