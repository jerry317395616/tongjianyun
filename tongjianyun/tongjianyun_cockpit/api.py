"""One query surface for display, drill-down and permission-checked exports."""

import csv
import io
from datetime import timedelta
import frappe
from frappe.utils import getdate, today
from tongjianyun.canteen_ops import common as c
from tongjianyun.tongjianyun_supervision import (
    directory,
    ledger_sources,
    regional_board as board,
)
from . import business, devices, registry
from .access import (
    GROUPS,
    JOBS,
    MODES,
    NOTICES,
    LEDGERS,
    ENV,
    DEVICES,
    ZONES,
    scope,
    context,
    query,
    match,
    text,
    window,
    signal,
)


def changed(doc, method=None):
    if not (frappe.flags.in_install or frappe.flags.in_migrate):
        signal()


@frappe.whitelist()
def options():
    sites = scope()
    return dict(
        sites=[
            dict(id=s.id, title=s.title, company=s.co, rights=sorted(s.rights))
            for s in sites.values()
        ],
        today=today(),
        groups=GROUPS,
        jobs=JOBS,
        modes=MODES,
        notices=NOTICES,
        ledgers=LEDGERS,
        env=ENV,
        devices=DEVICES,
        zones=ZONES,
        standards=business.references(),
    )


def _samples(ctx, q):
    result = []
    for r in board._rows(
        c.SAMPLE,
        dict(ctx.filters, docstatus=1, meal_date=("between", [q.start, q.end])),
        "name meal_date meal_type dish external_dish weight sampled_at operator storage_location disposed_at modified_by",
    ):
        result.append(
            dict(
                day=str(r.meal_date),
                time=str(r.sampled_at),
                kind="食品留样",
                slot=r.meal_type,
                title=r.dish or r.external_dish,
                id=r.name,
                weight=r.weight,
                unit=r.storage_location,
                person=r.operator,
                destroyed=r.disposed_at,
                destroyer=r.modified_by if r.disposed_at else "",
                state="已处置" if r.disposed_at else "留样中",
                note=f"{r.weight} g · {r.storage_location or ''}",
            )
        )
    return result


def _companions(ctx, q):
    return (
        [
            dict(
                day=str(r.meal_date),
                time=str(r.attended_at),
                kind="食堂陪餐",
                slot=r.meal_type,
                person=r.companion,
                title=r.evaluation,
                id=r.name,
                note=r.evaluation,
            )
            for r in board._rows(
                c.COMPANION,
                dict(ctx.filters, docstatus=1, meal_date=("between", [q.start, q.end])),
                "name meal_date meal_type attended_at companion evaluation",
            )
        ]
        if "companion" in ctx.rights
        else []
    )


def _sources(ctx, q):
    sites = business.kitchens(ctx)
    school = business.schools(ctx, sites)
    school[ctx.co]["rights"] = ctx.rights.intersection(
        {
            "workers",
            "orders",
            "receipts",
            "companion",
            "alarms",
            "ledger_export",
            "order_export",
            "receipt_export",
        }
    )
    return ledger_sources.collect(q, school, sites, getdate())


def records(ctx, q, export=False):
    c.permission("ledgers" in ctx.rights)
    full = frappe._dict(q, start=min(q.start, q.end - timedelta(days=4)))
    native, notes = _sources(ctx, full)
    rows = []
    signed = {
        r.name: r.signed_by
        for r in board._rows(
            ledger_sources.CHECK,
            dict(
                ctx.filters,
                docstatus=1,
                service_date=("between", [full.start, full.end]),
            ),
            "name signed_by",
        )
    }
    signed.update(
        {
            r.name: r.reporter
            for r in board._rows(
                ledger_sources.school.DT,
                dict(ctx.filters, service_date=("between", [full.start, full.end])),
                "name reporter",
            )
        }
    )
    for r in native:
        if (
            r["kind"] in ("食品留样", "陪餐登记")
            or not r["filled"]
            or (export and r["right"] and not r["exportable"])
        ):
            continue
        rows.append(
            dict(
                id=r["number"],
                day=r["date"],
                kind=r["kind"],
                title=r["summary"],
                slot=r["slot"],
                person=signed.get(r["number"], ""),
                note=" · ".join(k + " " + str(v) for k, v in r["fields"]),
                state="、".join(r["flags"]) or "已填",
            )
        )
    rows.extend(_samples(ctx, full))
    if not export or ctx.local or "manage" in ctx.rights:
        rows.extend(_companions(ctx, full))
    rows.extend(devices.history(ctx, full.start, full.end))
    rows.extend(
        registry.entries(
            ctx, LEDGERS, day=("between", [full.start, full.end]), state="在用"
        )
    )
    if not ctx.rights.intersection({"ledger_media", "register"}):
        for row in rows:
            row["image"] = False
    if "complaints" in ctx.rights and (not export or "complaint_export" in ctx.rights):
        rows.extend(
            dict(
                day=str(r.received_on)[:10],
                id=r.name,
                kind="投诉处理",
                title=r.category,
                state=r.stage,
            )
            for r in board._rows(
                "Tongjianyun Complaint",
                dict(ctx.filters, received_on=("between", [full.start, full.end])),
                "name category stage received_on",
            )
        )
    for r in rows:
        if r["kind"] == "食品留样" and not r.get("time"):
            r["time"] = r.get("unit")
        if r.get("grams"):
            r["weight"] = r["grams"]
        if r["kind"] == "反食品浪费登记":
            r["note"] = f"供餐 {r['amount']} kg · 剩余 {r['waste']} kg · {r['note']}"
    rows.sort(key=lambda r: (r["day"], r.get("time") or ""), reverse=True)
    kinds = list(dict.fromkeys(LEDGERS + [r["kind"] for r in rows]))
    return dict(
        rows=[
            r for r in rows if str(q.start) <= r["day"] <= str(q.end) and match(q, r)
        ],
        notes=notes,
        kinds=kinds,
        counts=[
            sum(
                str(q.end - timedelta(days=i - 1)) <= r["day"] <= str(q.end)
                for r in rows
            )
            for i in (5, 3, 1)
        ],
    )


def checks(ctx, end):
    if "ledgers" not in ctx.rights:
        return []
    month = end.replace(day=1)
    q = frappe._dict(start=window(month)[0], end=end, site=ctx.id)
    data, _ = _sources(ctx, q)
    due = {
        getdate(r["date"])
        for r in data
        if r["kind"] == "日管控" and r["required"] and getdate(r["date"]) >= month
    }
    result = []
    for period, key in (
        ("日管控", lambda d: d),
        ("周排查", lambda d: window(d)[0]),
        ("月调度", lambda d: d.replace(day=1)),
    ):
        required = {key(d) for d in due}
        found = {
            key(getdate(r["date"])) for r in data if r["kind"] == period and r["filled"]
        }
        result.append(
            dict(
                kind=period,
                done=len(required & found),
                due=len(required),
                rate=round(100 * len(required & found) / len(required))
                if required
                else None,
            )
        )
    return result


def _data(ctx, q, view):
    if view == "teams":
        rows = registry.entries(ctx, GROUPS, state="在用")
        if "register" not in ctx.rights:
            for r in rows:
                r.pop("history")
                r.pop("phone")
        return dict(rows=rows)
    if view == "notices":
        rows = (
            registry.entries(ctx, NOTICES)
            if "register" in ctx.rights
            else registry.public_rows(ctx.id)
        )
        waste = (
            registry.entries(
                ctx, ["反食品浪费登记"], state="在用", day=("between", [q.start, q.end])
            )
            if "ledgers" in ctx.rights
            else []
        )
        supplied = sum(float(r["amount"]) for r in waste)
        left = sum(float(r["waste"]) for r in waste)
        return dict(
            rows=rows,
            waste=round(left, 2) if waste else None,
            ratio=round(left * 100 / supplied, 2) if supplied else None,
            companions=_companions(ctx, q),
        )
    if view == "records":
        return records(ctx, q)
    if view == "trace":
        c.permission(ctx.rights & {"vendors", "orders", "receipts"})
        return dict(
            **business.trace(ctx, q),
            vendors=list(business.suppliers(ctx).values()),
            weights=[
                r
                for r in devices.history(ctx, q.start, q.end, ["智能电子秤"])
                if r["kg"]
            ],
        )
    if view == "meals":
        c.permission("meal_cost" in ctx.rights)
        return business.menus(ctx, q)
    if view == "alerts":
        c.permission(ctx.rights & {"video", "alarms"})
        return dict(**devices.monitoring(ctx, q), devices=devices.current(ctx))
    if view == "environment":
        return dict(
            devices=devices.current(ctx),
            rows=[
                r
                for r in devices.history(ctx, q.start, q.end, ENV)
                if r["kind"] in ENV and match(q, r)
            ],
        )
    c.require(view in ("home", "devices"), "未知栏目")
    models = registry.entries(ctx, ["场景模型"], state="在用")
    result = dict(
        devices=devices.current(ctx),
        model=max(models, key=lambda r: r["version"])["id"] if models else None,
        **devices.monitoring(ctx, q),
    )
    if view == "devices":
        return result
    result.update(business.money(ctx, q))
    result["trace"] = business.trace(ctx, q, True)
    result["menus"] = (
        business.menus(ctx, q, True) if "meal_cost" in ctx.rights else None
    )
    result["checks"] = checks(ctx, q.end)
    result["samples"] = []
    if "ledgers" in ctx.rights:
        result["samples"] = [
            r
            for r in _samples(ctx, q)
            + [
                s
                for s in devices.history(ctx, q.start, q.end, ["智能留样柜"])
                if s["grams"]
            ]
            if not q.slot or r["slot"] == q.slot
        ]
    return result


@frappe.whitelist()
def dashboard(site, view="home", filters=None):
    ctx = context(site)
    q = query(ctx, filters)
    data = _data(ctx, q, text(view))
    return dict(
        **data,
        checked=str(ctx.now)[:19],
        currency=ctx.currency,
        rights=sorted(ctx.rights),
    )


@frappe.whitelist(methods=["POST"])
def export(site, filters=None):
    ctx = context(site, "ledger_export")
    rows = records(ctx, query(ctx, filters), True)["rows"]
    b = io.StringIO()
    w = csv.writer(b, quoting=csv.QUOTE_ALL)
    w.writerow(
        "学校 食堂 来源编号 日期 时间 类别 标题 单位 餐次 人员 重量 销毁时间 销毁人 状态 详情".split()
    )

    def safe(v):
        v = str(v if v is not None else "")
        return "'" + v if v.lstrip().startswith(("=", "+", "-", "@")) else v

    for r in rows:
        w.writerow(
            [
                safe(v)
                for v in [
                    ctx.co,
                    ctx.title,
                    *[
                        r.get(k)
                        for k in "id day time kind title unit slot person weight destroyed destroyer state note".split()
                    ],
                ]
            ]
        )
    directory._event("驾驶舱导出台账", ctx.id, str(len(rows)) + " 条", ctx.co)
    return b.getvalue()
