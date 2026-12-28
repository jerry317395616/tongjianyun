"""On-site evidence and safety checks. Validate against the original domain records."""

from datetime import time, datetime
import frappe
from frappe.utils import getdate
from tongjianyun.canteen_ops import common as c, safety, meal_operations as ops
from tongjianyun.tongjianyun_cockpit.access import text
from tongjianyun.tongjianyun_school import registers
from tongjianyun.tongjianyun_supervision import (
    school_ledgers as ledgers,
    companion_calendar as cal,
    food_scope,
    food_proposals as proposals,
)
from . import access as a, journal as j


def register(ctx, k, d):
    args = (ctx.co, ctx.id, k)
    if d.get("op") in ("审核通过", "退回", "提交"):
        key = registers.change(
            *args, d.get("key"), d.get("version"), d["op"], d.get("note", "")
        )
    else:
        if k == "loss":
            c.permission(d["fields"].get("库房") in ctx.loss_stores)
        key = registers.save(*args, str(ctx.day), d["fields"], image=d.get("photo", ""))
        if k == "loss":
            registers.change(
                *args,
                key,
                str(frappe.db.get_value(a.school.ENTRY, key, "modified")),
                "提交",
            )
    return dict(type=a.school.ENTRY, id=key, state="已办理")


def ledger(ctx, k, d):
    old = ledgers.dashboard(ctx.id, str(ctx.day))["rows"].get(k, {})
    c.require(
        old.get("version", "") == d.get("version", ""), "台账有更新，请核对后继续"
    )
    c.require(len(d.get("entry", [])) == len(ledgers.FORMS[k]), "请补全操作明细")
    entries = list(old.get("entries", []))
    entries.append(d["entry"])
    issue = "；".join(
        filter(None, [old.get("exception"), text(d.get("exception", ""), 200)])
    )
    key = ledgers.save(
        ctx.id,
        str(ctx.day),
        k,
        dict(entries=entries, exception=issue),
        d.get("version", ""),
        d.get("photo", ""),
    )
    return dict(type=ledgers.DT, id=key, state="登记完成")


def sources(ctx):
    meals = []
    if frappe.has_permission(c.DAY, "read") and "DocType:" + c.DAY not in ctx.denied:
        for key in frappe.get_list(
            c.DAY,
            filters=dict(company=ctx.co, meal_date=ctx.day, docstatus=["<", 2]),
            pluck="name",
            limit_page_length=0,
        ):
            day = frappe.get_doc(c.DAY, key)
            week = frappe.get_doc(c.WEEK, day.meal_week)
            if (
                week.docstatus != 1
                or week.company != ctx.co
                or not week.has_permission("read")
            ):
                continue
            if safety.canteen_for_week(week).name != ctx.id:
                continue
            for row in day.meals:
                if row.actual_confirmed and row.actual_headcount:
                    dishes = safety.dishes_for_meal(day.name, row.meal_type)
                    meals.append(
                        dict(
                            day=key,
                            slot=row.meal_type,
                            dishes={x["bom"]: x["label"] for x in dishes},
                        )
                    )
    if (
        frappe.has_permission(ops.DELIVERY, "read")
        and "DocType:" + ops.DELIVERY not in ctx.denied
    ):
        for key in frappe.get_list(
            ops.DELIVERY,
            filters=dict(ctx.filters, docstatus=1, result="接收", service_date=ctx.day),
            pluck="name",
            limit_page_length=0,
        ):
            doc = frappe.get_doc(ops.DELIVERY, key)
            meals.append(
                dict(
                    external=key,
                    slot=doc.meal_type,
                    dishes={n: n for n in ops.meal_dishes(doc) if n},
                )
            )
    return meals


def visits(ctx):
    if "Page:meal-companion-booking" in ctx.denied:
        return {}
    options = {}
    for row in frappe.get_all(
        cal.BOOKING,
        filters=dict(
            ctx.filters, meal_date=ctx.day, stage=["in", ["已签到", "已评价"]]
        ),
        fields="name identity meal_type checked_at".split(),
    ):
        if row.checked_at:
            options[row.name] = (
                f"{row.identity} · {row.meal_type} · {str(row.checked_at)[11:16]} 签到 · {row.name[-5:]}"
            )
    return options


def _bind(row, doc, photo):
    c.permission(
        doc.doctype == c.COMPANION
        and doc.docstatus == 1
        and not doc.photo
        and row.applicant == doc.companion
        and row.canteen == doc.canteen
        and row.company == doc.company
        and row.meal_type == doc.meal_type
        and getdate(row.meal_date) == getdate(doc.meal_date)
    )
    doc.db_set("photo", j.attach(doc, photo))


def finish_visit(row, doc):
    if not frappe.db.table_exists(a.DT):
        return
    key = frappe.db.get_value(
        a.DT,
        dict(
            company=row.company,
            canteen=row.canteen,
            kind="visit",
            record_type=cal.BOOKING,
            reference=row.name,
        ),
        "name",
    )
    if not key:
        return
    url = frappe.db.get_value(
        "File",
        dict(attached_to_doctype=a.DT, attached_to_name=key, is_private=1),
        "file_url",
    )
    if url:
        _bind(row, doc, j.photo(frappe.get_doc(a.DT, key), url))


def visit_photo(ctx, d):
    key = text(d["booking"], 140, True)
    c.permission(key in visits(ctx))
    row = a.checked(ctx, cal.BOOKING, key, True)
    c.require(row.stage in ("已签到", "已评价") and row.checked_at, "请先办理签到")
    c.require(
        not frappe.db.exists(
            a.DT,
            dict(ctx.filters, kind="visit", record_type=cal.BOOKING, reference=key),
        ),
        "已登记陪餐照片",
    )
    if row.companion_record:
        doc = a.checked(ctx, c.COMPANION, row.companion_record, True)
        _bind(row, doc, d["photo"])
        return dict(type=c.COMPANION, id=doc.name, state="已关联陪餐记录")
    return dict(type=cal.BOOKING, id=key, state="照片已登记，待本人评价生成陪餐记录")


def capture(ctx, k, d):
    if k == "visit" and d.get("booking"):
        return visit_photo(ctx, d)
    dt = c.SAMPLE if k == "sample" else c.COMPANION
    if d.get("op") == "dispose":
        c.permission(k == "sample")
        doc = a.checked(ctx, dt, d.get("key"), True)
        safety.dispose_sample(doc.name, text(d.get("note"), 200, True))
        return dict(type=dt, id=doc.name, state="已处置")
    match = next(
        (
            v
            for v in sources(ctx)
            if v["slot"] == d.get("slot")
            and (v.get("day") or v.get("external")) == d.get("source")
        ),
        None,
    )
    c.require(match, "请选择已确认实供的餐次")
    try:
        when = datetime.combine(
            ctx.day, time.fromisoformat(text(d.get("time"), 5, True))
        )
    except ValueError:
        frappe.throw("请填写现场时间")
    doc = frappe.new_doc(dt)
    doc.update(
        dict(
            **ctx.filters,
            meal_type=match["slot"],
            meal_day=match.get("day"),
            external_handover=match.get("external"),
            meal_date=ctx.day,
        )
    )
    if k == "sample":
        dish = text(d.get("dish"), 140, True)
        c.require(dish in match["dishes"], "菜品须属于本次供餐")
        doc.update(
            dict(
                weight=float(j.qty(d.get("weight"))),
                sampled_at=when,
                storage_location=text(d.get("place"), 140, True),
            )
        )
        doc.set("dish" if doc.meal_day else "external_dish", dish)
    else:
        c.require(d.get("attested") == 1, "请本人确认实际到场")
        doc.update(
            dict(
                attended_at=when,
                attested=1,
                evaluation=d.get("evaluation"),
                feedback=text(d.get("feedback"), 500, True),
            )
        )
    doc.insert()
    doc.photo = j.attach(doc, d.get("photo"))
    doc.submit()
    return dict(type=dt, id=doc.name, state="已提交")


def training(ctx, k, d):
    key = text(d.get("worker"), 140, True)
    c.permission(key in registers.options(ctx, "checks")["worker"])
    doc = frappe.get_doc(
        dict(
            doctype=c.TRAINING,
            **ctx.filters,
            training_date=ctx.day,
            employee=key,
            trainer=text(d.get("trainer"), 100, True),
            topic=text(d.get("topic"), 140, True),
            result=d.get("result"),
            hours=float(j.qty(d.get("hours"))),
        )
    )
    doc.insert()
    doc.evidence = j.attach(doc, d.get("photo"))
    doc.submit()
    return dict(type=c.TRAINING, id=doc.name, state="已登记")


def assignees(ctx):
    users = set(
        frappe.get_all(
            "User Permission",
            filters={"allow": "Company", "for_value": ctx.co},
            pluck="user",
        )
    )
    return (
        {
            u.name: u.full_name or u.name
            for u in frappe.get_all(
                "User",
                filters=dict(
                    enabled=1, user_type="System User", name=["in", list(users)]
                ),
                fields=["name", "full_name"],
            )
            if set(frappe.get_roles(u.name)).intersection(a.STAFF + (a.r.DIRECTOR,))
            and (
                not c.allowed_values(c.CANTEEN, u.name)
                or ctx.id in c.allowed_values(c.CANTEEN, u.name)
            )
        }
        if users
        else {}
    )


def control(ctx, k, d):
    period = a.CONTROLS[k]
    summary = text(d.get("note", ""), 1500)
    if d.get("place"):
        a.require_feature(ctx, "places")
        place = ctx.policy.get("places", {}).get(text(d.get("place"), 40, True))
        c.permission(k == "daily" and place, "检查点已失效，请重新扫码。")
        summary = text(f"检查点 · {place}\n{summary}", 1500, True)
    doc = frappe.new_doc(ops.SAFETY)
    doc.update(
        dict(
            **ctx.filters,
            period=period,
            service_date=ctx.day,
            summary=summary,
        )
    )
    entries = d.get("checks", {})
    for item in ops.CHECKS[period]:
        result = entries.get(item, {})
        doc.append(
            "checks",
            dict(
                control=item,
                result=result.get("result"),
                observation=text(result.get("note", ""), 300),
            ),
        )
    if any(r.result == "异常" for r in doc.checks):
        c.require(d.get("worker") in assignees(ctx), "请指定本校整改责任人")
        doc.assigned_to = d["worker"]
        doc.due_date = getdate(text(d.get("due"), 10, True))
        c.require(doc.due_date >= ctx.today, "请核对整改期限")
    doc.insert()
    if d.get("photo"):
        j.attach(doc, d["photo"])
    doc.submit()
    return dict(type=ops.SAFETY, id=doc.name, state="已上报")


def fix(ctx, k, d):
    doc = a.checked(ctx, c.FINDING, d.get("key"), True)
    doc.check_permission("write")
    c.require(str(doc.modified) == d.get("version"), "整改记录已变化")
    action = d.get("op")
    note = text(d.get("note"), 500, True)
    c.require(action in ("提交整改", "通过", "退回"), "请选择整改操作")
    if action == "提交整改":
        c.permission(doc.assigned_to == ctx.actor and doc.progress == "待整改")
        doc.rectification = note
        doc.evidence = j.attach(doc, d.get("photo"))
        doc.save()
    else:
        c.permission(ctx.manager or a.r.SAFETY in ctx.roles)
    safety.advance_finding(doc.name, action, note)
    return dict(type=c.FINDING, id=doc.name, state="已办理")


def review(ctx, k, d):
    food_scope.eligible(food_scope.scope()[0], ctx.co)
    key = text(d.get("key"), 140, True)
    proposals.decide(
        dict(
            company=ctx.co,
            id=key,
            version=d["version"],
            action=d.get("op"),
            note=d.get("note", ""),
            source=d.get("source", ""),
            values=d.get("values", {}),
        )
    )
    return dict(type=food_scope.REQUEST, id=key, state="已办理")
