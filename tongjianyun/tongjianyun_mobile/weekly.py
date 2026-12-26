"""Phone views of source-backed weekly planning and public information."""

from datetime import timedelta

import frappe
from frappe.utils import getdate

from tongjianyun import meal_planning, preschool_nutrition, weekly_menu_checks
from tongjianyun.canteen_ops import (
    common as c,
    meal_operations as ops,
    publication_board as public,
    service_flow,
    weekly_obligations,
)
from . import access as a, service


def monday(ctx):
    return ctx.day - timedelta(days=ctx.day.weekday())


def _value(n):
    return "待核对" if n is None else f"{n:,.2f}".rstrip("0").rstrip(".")


def nutrition(ctx):
    week = service._week(ctx)
    if not week or week.docstatus == 2:
        return dict(rows=[], note="所选周没有可查看的食谱。", links=["today_menu"])
    c.permission(week.company == ctx.co and week.custom_tjy_canteen == ctx.id)
    if week.docstatus and not meal_planning._json(week.population_snapshot).get(
        preschool_nutrition.SNAPSHOT
    ):
        return dict(
            rows=[],
            note="这份审核记录缺少营养标准快照，无法还原历史结果。",
            links=["today_menu"],
        )
    report = weekly_menu_checks.diagnostics(week.name)
    if week.docstatus and not report.get("frozen"):
        return dict(
            rows=[], note="原审核记录缺少配方快照，请核对原食谱。", links=["today_menu"]
        )
    compliance = report["compliance"]
    base = compliance["week"]
    rows = []
    for day in report["days"]:
        if str(day["date"]) != str(ctx.day):
            continue
        for metric in day["metrics"]:
            if not metric["total"]:
                continue
            complete = (
                metric["value"] is not None and metric["covered"] == metric["total"]
            )
            rows.append(
                dict(
                    group="当日人均",
                    title=metric["label"],
                    detail=f"{_value(metric['value'])} {metric['unit']}"
                    if complete
                    else "资料待补",
                    state=("含估算" if metric.get("estimated") else "已核算")
                    if complete
                    else "待核对",
                )
            )
    if not rows:
        rows.append(
            dict(
                group="当日人均",
                title="所选日期暂无已编排餐次",
                detail="切换供餐日期，或查看本周指标。",
            )
        )
    averages = compliance.get("averages")
    for metric in (
        averages if averages is not None else compliance.get("comparisons", [])
    ):
        title = metric["label"]
        if averages is None:
            title = f"{metric['date']} · {metric['scope']} · {title}"
        limits = " · ".join(
            t + _value(metric[k])
            for k, t in [("min", "参考下限 "), ("max", "参考上限 ")]
            if metric.get(k) is not None
        )
        rows.append(
            dict(
                group="本周指标",
                title=title,
                state=metric["status"],
                detail=f"{_value(metric.get('value'))} {metric.get('unit') or ''}"
                + (" · 含估算" if metric.get("estimated") else ""),
                info=limits,
            )
        )
    rate = base["rate"]
    return dict(
        rows=rows,
        links=["today_menu", "publication"],
        metrics={
            "周达标率": "待核对" if rate is None else _value(rate) + "%",
            "周已核对": f"{base['checked']} / {base['expected']}",
            "食材品种": report["ingredient_count"],
        },
        note=" · ".join(
            x
            for x in [
                str(week.week_start) + " 起",
                "审核快照" if report.get("frozen") else "当前配方",
                "按人均计划供给量展示",
                "周指标按供餐日平均" if averages is not None else "",
                report.get("standard_notice"),
            ]
            if x
        ),
    )


def _publication(ctx):
    start = monday(ctx)
    existing = frappe.db.get_value(
        ops.PUBLIC, dict(ctx.filters, week_start=start, docstatus=["<", 2]), "name"
    )
    if existing:
        c.permission(frappe.has_permission(ops.PUBLIC, "read", doc=existing))
        doc = public.detail(name=existing)
    else:
        if ctx.site.service_mode == "园外供餐":
            return None
        week = service._week(ctx)
        if not week or week.docstatus != 1:
            return None
        c.permission(week.company == ctx.co and week.custom_tjy_canteen == ctx.id)
        if not frappe.has_permission(ops.PUBLIC, "create"):
            return None
        doc = public.detail(meal_week=week.name)
    c.permission(
        doc["company"] == ctx.co
        and doc["canteen"] == ctx.id
        and doc["start"] == str(start)
    )
    return doc


def publication(ctx):
    doc = _publication(ctx)
    if not doc:
        return dict(
            rows=[],
            note="暂无可办理的本周公示。请核对食谱审核状态和公示权限。",
            links=["today_menu", "reviews"],
        )
    view = {
        k: doc[k]
        for k in (
            "name",
            "meal_week",
            "start",
            "editable",
            "state",
            "version",
            "can_publish",
            "meals",
            "operator",
            "origins",
            "additives",
            "extras",
            "change_notice",
        )
    }
    view["stamp"] = a.digest(
        doc["name"], doc["version"], doc["digest"], doc["editable"], doc["can_publish"]
    )
    return view


def change_publication(ctx, d):
    op = d.get("op")
    c.permission(op in ("save", "publish"))
    doc = _publication(ctx)
    c.permission(doc and doc["editable"])
    token = a.digest(
        doc["name"], doc["version"], doc["digest"], doc["editable"], doc["can_publish"]
    )
    c.require(d.get("stamp") == token, "公示内容或权限已变化，请重新预览。")
    if op == "publish":
        c.permission(doc["can_publish"])
        c.require(d.get("confirmed") is True, "请确认已核对对家长公开的内容。")
    info = d.get("info")
    c.require(
        isinstance(info, dict)
        and set(info) == {"operator_name", "origins", "additives"},
        "请填写公示信息。",
    )
    name = public.save(
        info,
        doc["digest"],
        name=doc["name"],
        meal_week=doc["meal_week"] or "",
        version=doc["version"],
        publish=int(op == "publish"),
    )
    return dict(
        id=name,
        type=ops.PUBLIC,
        state="已公示" if op == "publish" else "已保存公示草稿",
    )


def closure(ctx):
    names = frappe.get_list(
        service_flow.SERVICE,
        filters=dict(ctx.filters, week_start=monday(ctx), docstatus=["<", 2]),
        pluck="name",
        limit_page_length=2,
    )
    if len(names) != 1:
        return dict(
            rows=[], note="请确认当前食堂及供餐周的有效任务。", links=["progress"]
        )
    record = c.linked(service_flow.SERVICE, names[0])
    c.permission(
        record.company == ctx.co
        and record.canteen == ctx.id
        and getdate(record.week_start) == monday(ctx)
    )
    checklist = weekly_obligations.checklist(name=record.name)
    rows = []
    routes = {
        "procure": "supply",
        "receive": "accept",
        "billing": "funds",
        "payment": "funds",
        "journal": "funds",
        "issues": "fix",
        "roster": "staff",
        "training": "training",
        "credential": "warnings",
        "kitchen": "kitchen",
        "companion": "visit",
        "feedback": "classes",
        "diet": "classes",
        "sample": "sample",
        "menu": "today_menu",
        "public": "publication",
        "safety": "daily",
    }
    for r in checklist["rows"]:
        target = routes.get(r["key"])
        rows.append(
            dict(
                group=r["status"],
                title=r["rule"],
                state=str(r["missing"]) + " 项待办" if r["missing"] else r["status"],
                detail=r["role"],
                info=" · ".join(str(x) for x in r["detail"]),
                target=target
                if r["missing"] and target in {**ctx.features, **ctx.actions}
                else "",
            )
        )
    rows.sort(key=lambda row: row["group"] != "待办理")
    return dict(
        rows=rows,
        links=["progress", "kitchen", "funds", "reviews"],
        note=f"{monday(ctx)} 起 · {record.workflow_state}"
        + (" · 归档依据已变化，请重新核验。" if checklist["changed"] else ""),
        metrics={
            label: sum(r["group"] == label for r in rows)
            for label in ("待办理", "已核实", "不适用")
        },
    )
