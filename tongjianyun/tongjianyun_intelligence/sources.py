"""Small, authorized projections only. Never expose frames, prompts or personal records."""

from datetime import timedelta

import frappe
from frappe.utils import now_datetime

from tongjianyun import flow_tools, native_flow, student_presence as presence
from tongjianyun.canteen_ops import common as c
from tongjianyun.tongjianyun_patrol import (
    access as patrol,
    budget,
    reports,
    rules as pricing,
)
from tongjianyun.tongjianyun_visual import (
    access as visual,
    ledger,
    meter,
    rules as vr,
    sources,
)
from tongjianyun.tongjianyun_school import access as school
from . import rules


def permitted(ctx, dt):
    return "DocType:" + dt not in ctx.school.denied and frappe.has_permission(
        dt, "read"
    )


def attach(ctx):
    if ctx.regional or ctx.get("school"):
        return
    ctx.school = school.context(ctx.co, ctx.id)
    for field, reader in (("visual", visual.scope), ("patrol", patrol.scoped)):
        try:
            x = reader().get(ctx.id)
            ctx[field] = x if x and x.co == ctx.co else None
        except frappe.PermissionError:
            ctx[field] = None


def accessible(ctx):
    """Recheck the source of historical reminders after permission changes."""
    from tongjianyun.canteen_ops import briefing

    attach(ctx)
    topics = briefing.options()
    result = {"director"}
    if ctx.visual and ctx.visual.staff and ctx.visual.meals:
        result.add("vision")
    if ctx.patrol:
        result.add("patrol")
    for code, _, _, topic, _, _ in rules.PROFILES:
        if (
            topic in topics
            and flow_tools.TOPIC_AREAS.get(topic) in ctx.school.areas
            and all(
                "DocType:" + dt not in ctx.school.denied
                for dt in briefing.TOPICS[topic][1]
            )
        ):
            result.add(code)
    return result


def check(ctx, day):
    v = ctx.visual
    if not v:
        return None
    rows = ledger.build(v, day, day, staff=v.staff, meals=v.meals)
    facts = {"待核验": sum(bool(x.get("issue")) for x in rows)}
    result = dict(facts=facts)
    if v.staff:
        facts["教职工待核验"] = sum(
            bool(x.get("issue")) for x in rows if x["scene"] != vr.MEAL
        )
    if not v.meals:
        return result
    meals = [x for x in rows if x["scene"] == vr.MEAL]
    groups = visual.groups(v, day)
    population = all(
        permitted(ctx, dt) for dt in ("Student", presence.LEAVE, presence.BATCH)
    )
    if population and permitted(ctx, presence.ATTENDANCE):
        batches, students = presence.roster([ctx.co], day)
        if students and batches:
            mapping = {k: v[presence.FIELD] for k, v in students.items()}
            records = presence.by_student(presence.attendance(mapping, day, day))
            facts["全校在读"] = len(students)
            facts["扣除整日请假后预计"] = len(students) - len(
                presence.excluded(mapping, day)
            )
            marked = [presence.day_status(r) for r in records.values()]
            if any(x in ("出勤", "缺勤", "请假") for x in marked):
                facts["已记录出勤"] = marked.count("出勤")
                facts["全校已点名"] = sum(x in ("出勤", "缺勤", "请假") for x in marked)
    kitchen = {k[1]: val for k, val in sources.kitchen(v, day, day).items()}
    result["totals"] = rules.compare(meals, kitchen, groups)
    result["rows"] = [
        dict(
            label=x["label"],
            meal=x["meal"],
            expected=x["expected"] if population else None,
            reported=x["reported"],
            detected=x["detected"],
            valid=x["valid"],
            status=x["status"],
            final=x["final"],
        )
        for x in meals
    ]
    facts["有视觉计数班次"] = sum(x["detected"] is not None for x in meals)
    facts["已填报班次"] = sum(x["reported"] is not None for x in meals)
    return result


def patrol_data(ctx, day):
    if ctx.patrol:
        p = reports.summarize({ctx.id: ctx.patrol}, day, day)["summary"]
        return {
            "正式任务": p["planned"],
            "已执行": p["done"],
            "待确认报警": p["pending"],
            "逾期报警": p["late"],
            "任务失败": p["errors"],
            "已闭环": p["closed"],
            "预算暂停": p["held"],
        }


def regional(sites, day):
    return reports.summarize({k: v.patrol for k, v in sites.items()}, day, day)[
        "schools"
    ]


def topic(ctx, code, day):
    if code == "vision":
        return check(ctx, day)
    if code == "patrol":
        p = patrol_data(ctx, day)
        return dict(facts=p) if p else None
    api = rules.BY_ID[code][3]
    result = flow_tools._school(api, day, ctx.co, ctx.id)
    facts = result.get("工作台" if api == "overview" else "统计")
    if facts is not None:
        if code == "funds" and all(
            k in facts for k in ("应付金额", "应付未结", "累计已结")
        ):
            diff = round(facts["应付金额"] - facts["应付未结"] - facts["累计已结"], 2)
            facts["票款勾稽差额"] = diff
            facts["票款差额待复查"] = int(abs(diff) >= 0.01)
        return dict(
            facts=facts, links=result.get("单据", []), period=result.get("期间")
        )


def collect(ctx, day, codes):
    attach(ctx)
    data = {}
    for code in codes:
        try:
            data[code] = topic(ctx, code, day)
        except (
            frappe.PermissionError,
            frappe.ValidationError,
            frappe.DoesNotExistError,
        ):
            data[code] = None
        except Exception as exc:
            frappe.logger("tjy_intelligence").warning(
                "Source %s failed (%s)", code, type(exc).__name__
            )
            data[code] = dict(error=True)
    return data


def metrics(data):
    return {k: row["facts"] for k, row in data.items() if row and "facts" in row}


def stock(ctx, day):
    from tongjianyun.canteen_ops import supply_outlook

    if not all(
        permitted(ctx, dt) for dt in (c.WEEK, "Purchase Order", "Material Request")
    ):
        return []
    try:
        rows = supply_outlook.preview(ctx.id, str(day))["rows"]
    except (frappe.PermissionError, frappe.ValidationError):
        return []
    return [
        {
            k: x.get(k)
            for k in (
                "date",
                "item_name",
                "uom",
                "required",
                "available",
                "expected",
                "requested",
                "shortage",
                "purchase_qty",
                "purchase_uom",
                "review",
            )
        }
        for x in rows
        if x["shortage"] or x["expected"] or x["review"]
    ]


def trace(ctx, day, search):
    """Trace only submitted receipts with visible order and explicit week/canteen links."""
    c.permission(
        all(permitted(ctx, dt) for dt in (c.WEEK, "Purchase Order", "Purchase Receipt"))
    )
    filt = dict(company=ctx.co, custom_tjy_canteen=ctx.id, docstatus=["!=", 2])
    weeks = frappe.get_list(c.WEEK, filters=filt, pluck="name", limit_page_length=0)
    if not weeks:
        return []
    orders = frappe.get_list(
        "Purchase Order",
        filters=dict(company=ctx.co, custom_meal_week=["in", weeks], docstatus=1),
        fields=["name", "supplier", "custom_meal_week"],
        limit_page_length=0,
    )
    orders = {x.name: x for x in orders}
    receipts = frappe.get_list(
        "Purchase Receipt",
        filters=dict(
            company=ctx.co,
            docstatus=1,
            posting_date=["between", [day - timedelta(days=29), day]],
        ),
        fields=["name", "posting_date", "supplier", "is_return"],
        limit_page_length=0,
    )
    found = []
    if receipts and orders:
        visible = {x.name: x for x in receipts}
        lines = frappe.get_all(
            "Purchase Receipt Item",
            filters=dict(
                parent=["in", list(visible)],
                parenttype="Purchase Receipt",
                purchase_order=["in", list(orders)],
            ),
            fields="parent purchase_order purchase_order_item item_code item_name qty uom batch_no".split(),
            order_by="parent desc,idx",
        )
        pairs = {
            x.name: (x.parent, x.item_code)
            for x in frappe.get_all(
                "Purchase Order Item",
                filters=dict(parent=["in", list(orders)], parenttype="Purchase Order"),
                fields=["name", "parent", "item_code"],
            )
        }
        for x in lines:
            doc, po = visible[x.parent], orders[x.purchase_order]
            if po.supplier != doc.supplier or pairs.get(x.purchase_order_item) != (
                po.name,
                x.item_code,
            ):
                continue
            row = dict(
                day=str(doc.posting_date),
                item=x.item_name or x.item_code,
                batch=x.batch_no,
                qty=x.qty,
                uom=x.uom,
                supplier=doc.supplier,
                week=po.custom_meal_week,
                order=po.name,
                receipt=x.parent,
                kind="退库" if doc.is_return else "入库",
            )
            if (
                search.casefold()
                in (
                    " ".join(str(i or "") for i in row.values()) + " " + x.item_code
                ).casefold()
            ):
                found.append(row)
    return sorted(found, key=lambda x: x["day"], reverse=True)


def flow():
    assigned = frappe.get_roles()
    usable = (
        frappe.session.user == "Administrator"
        or native_flow.ROLE in assigned
        and native_flow.audience(assigned) == native_flow.AGENT
    )
    return bool(
        usable
        and frappe.db.exists("Flow Agent", dict(name=native_flow.AGENT, enabled=1))
        and frappe.db.exists("Flow Model", dict(name=native_flow.MODEL, enabled=1))
    )


def services(ctx):
    attach(ctx)
    now = now_datetime()
    result = []

    def add(title, enabled, cfg, totals, link):
        result.append(
            dict(
                title=title,
                enabled=enabled,
                calls=totals["calls"],
                today=pricing.yuan(totals["daily"]),
                month=pricing.yuan(totals["monthly"]),
                hold=pricing.yuan(totals.get("held", totals.get("pending"))),
                unknown=pricing.yuan(totals["unknown"]),
                daily=cfg["daily"],
                monthly=cfg["monthly"],
                link=link,
            )
        )

    if ctx.patrol and ctx.patrol.can["manage"]:
        doc, cfg = patrol.get_policy(ctx.co)
        add(
            "智能巡检 · 全校",
            bool(doc and doc.enabled),
            cfg,
            budget.totals(ctx.co, now),
            "ai-patrol",
        )
    if ctx.visual and ctx.visual.manage:
        _, cfg = visual.policy(ctx.visual)
        add(
            "视觉核验 · 本食堂",
            bool(cfg["meal"] or cfg["staff"]),
            cfg,
            meter.totals(ctx.visual, now),
            "ai-visual",
        )
    return result
