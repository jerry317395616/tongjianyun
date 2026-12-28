"""Today’s menu, kitchen, classroom and school panels over existing source records."""

import json
from datetime import timedelta

import frappe
from frappe.utils import getdate

from tongjianyun import meal_kitchen, meal_rollcall
from tongjianyun.canteen_ops import (
    common as c,
    class_desk,
    home,
    kitchen_day_board as kitchen,
    meal_operations as ops,
)
from tongjianyun.canteen_ops.task_menus import WeekMenus
from tongjianyun.tongjianyun_cockpit.access import text
from tongjianyun.tongjianyun_school import organization
from . import access as a, reviews, stock

SLOTS = ("早餐", "早点", "午餐", "午点", "晚餐")


def _week(ctx):
    monday = ctx.day - timedelta(days=ctx.day.weekday())
    week = WeekMenus(ctx.co, [monday]).match(ctx.id, monday)[0]
    if not week or not frappe.has_permission(c.WEEK, "read", doc=week.name):
        return None
    return c.linked(c.WEEK, week.name)


def menu(ctx):
    monday = ctx.day - timedelta(days=ctx.day.weekday())
    day = str(ctx.day)
    if class_desk.enabled() and "classes" in ctx.features:
        groups = class_desk.classes(ctx.site, ctx.day)
        if not groups or not _can(ctx, ops.FEEDBACK, "create"):
            return dict(rows=[], note="当日无可查看的任教班级或餐次。")
        menu = []
        for slot in SLOTS:
            try:
                dishes = ops.class_dishes(ctx.co, ctx.id, groups[0], day, slot)
            except frappe.ValidationError:
                frappe.clear_last_message()
                dishes = []
            if dishes:
                menu.append(
                    dict(title=slot, detail="、".join(dishes), state="本班食谱")
                )
        return dict(rows=menu, note="按任教班级查看当日已确定的菜品。")
    external = ctx.site.service_mode == "园外供餐"
    if external:
        c.permission(reviews.accessible(ctx, ops.PUBLIC))
    loader = home._external if external else home._internal
    days, source, note, closed = loader(ctx.site, monday, [day], str(ctx.today))
    rows = [
        dict(
            title=row["slot"],
            detail=row.get("menu") or "暂无菜品",
            state=row.get("status"),
            info=" · ".join(
                f"{title} {row[key]} 人"
                for title, key in (("计划", "planned"), ("实际", "actual"))
                if row.get(key) is not None
            ),
        )
        for row in days[day]
    ]
    return dict(
        rows=rows,
        note=note or ("当日已日结" if day in closed else ""),
        source=(source or {}).get("name", ""),
        links=[
            key
            for key in (
                "nutrition",
                "publication",
                "kitchen",
                "sample",
                "visit",
                "mealphoto",
                "classes",
            )
            if key in ctx.features or key in ctx.actions
        ],
    )


def _meal_row(item, menu):
    actual = item.actual_headcount if item.actual_confirmed else None
    stopped = bool(menu.get("suspended"))
    state = "待确认停供" if stopped else "待填报"
    if actual is not None:
        state = "已确认停供" if actual == 0 else "已确认"
    return dict(
        title=item.meal_type,
        planned=item.planned_headcount,
        suspended=stopped,
        stop_reason=(menu.get("reason") or "").strip() if stopped else "",
        actual=actual,
        state=state,
        reason=item.reason or "",
        detail=("计划停供" if stopped else f"计划 {item.planned_headcount} 人")
        + (f" · 实际 {actual} 人" if actual is not None else ""),
    )


def kitchen_panel(ctx):
    week = _week(ctx)
    if not week or week.docstatus != 1:
        return dict(rows=[], note="当日暂无已提交的周食谱，请先核对供餐周和食堂。")
    rows = frappe.get_list(
        c.DAY,
        filters=dict(
            company=ctx.co, meal_week=week.name, meal_date=ctx.day, docstatus=["<", 2]
        ),
        fields=["name"],
        limit_page_length=2,
    )
    result = dict(
        week=week.name,
        rows=[],
        notes=[],
        links=[
            x
            for x in ("issue", "dispatch", "sample", "mealphoto", "classes", "fix")
            if x in ctx.actions or x in ctx.features
        ],
    )
    if not rows:
        result.update(
            start=bool(
                ctx.day <= ctx.today
                and week.kitchen_warehouse
                and frappe.has_permission(c.DAY, "create")
                and (ctx.admin or a.r.KITCHEN in ctx.roles or a.r.STOCK in ctx.roles)
            ),
            note="当日尚未建立供餐记录。",
            rows=menu(ctx)["rows"] if "today_menu" in ctx.features else [],
        )
        return result
    c.require(len(rows) == 1, "当日供餐记录重复，请先在原单核对。")
    doc = c.linked(c.DAY, rows[0].name)
    detail = kitchen.detail(doc.name)
    c.permission(detail["canteen"] == ctx.id and doc.company == ctx.co)
    for item in doc.meals:
        result["rows"].append(_meal_row(item, detail["menus"].get(item.meal_type, {})))
    result.update(
        key=doc.name,
        version=detail["modified"],
        can_write=ctx.day <= ctx.today and bool(detail["can_write"]),
        can_close=ctx.day <= ctx.today and bool(detail["can_close"]),
        closed=doc.docstatus == 1,
        notes=detail["blockers"] if not doc.docstatus else [],
        note="已日结归档"
        if doc.docstatus
        else "只登记已核实的餐次。计划停供须单独确认，未确认的餐次保持空白。",
    )
    return result


def change_kitchen(ctx, d):
    c.require(ctx.day <= ctx.today, "不能提前登记实供。")
    panel = kitchen_panel(ctx)
    op = d.get("op")
    if op == "start":
        c.permission(panel.get("start") and panel["week"] == d.get("week"))
        out = meal_kitchen.get_kitchen_day(panel["week"], str(ctx.day))
        return dict(id=out["name"], type=c.DAY, state="已打开当日供餐记录")
    c.permission(
        op in ("counts", "close") and panel.get("key") and panel["key"] == d.get("key")
    )
    c.require(panel["version"] == d.get("version"), "供餐单已更新，请重新核对。")
    c.permission(panel["can_write"] if op == "counts" else panel["can_close"])
    entry = dict(name=panel["key"], modified=panel["version"])
    if op == "counts":
        values = d.get("meals")
        c.require(
            isinstance(values, list) and 1 <= len(values) <= 5, "请确认至少一个餐次。"
        )
        entry["meals"] = []
        for item in values:
            c.require(
                isinstance(item, dict)
                and item.get("slot") in SLOTS
                and type(item.get("actual")) is int
                and 0 <= item["actual"] <= 100000,
                "请核对餐次并填写实际人数。",
            )
            entry["meals"].append(
                dict(
                    slot=item["slot"],
                    actual=item["actual"],
                    reason=text(item.get("reason", ""), 200),
                )
            )
    kitchen.update_days(json.dumps([entry]), op)
    return dict(
        id=entry["name"],
        type=c.DAY,
        state="所选餐次已确认" if op == "counts" else "日结已完成",
    )


def _can(ctx, dt, mode):
    return "DocType:" + dt not in ctx.denied and frappe.has_permission(dt, mode)


def _classes(ctx):
    if a.r.TEACHER in ctx.roles and not ctx.admin:
        return class_desk.classes(ctx.site, ctx.day)
    return [
        r.name
        for r in frappe.get_list(
            "Student Batch Name",
            filters=dict(company=ctx.co, disabled=0),
            fields="name start_date end_date".split(),
            limit_page_length=0,
            order_by="name asc",
        )
        if (not r.start_date or getdate(r.start_date) <= ctx.day)
        and (not r.end_date or getdate(r.end_date) >= ctx.day)
    ]


def _scope_class(ctx, group):
    groups = _classes(ctx)
    c.permission(group and group in groups, "请核对当日任教班级。")
    return group


def classes(ctx, group="", slot=""):
    groups = _classes(ctx)
    c.permission(not group or group in groups, "请重新选择当日任教班级。")
    if not groups:
        return dict(rows=[], groups=[], note="本日没有已授权的有效班级。")
    group = group or groups[0]
    slot = slot or "午餐"
    c.require(slot in SLOTS, "请确认餐次。")
    data = dict(
        groups=groups,
        group=group,
        slot=slot,
        rows=[],
        dishes=[],
        handover=[],
        roster=None,
        notes=[],
    )
    if _can(ctx, "Student", "read"):
        try:
            if group in meal_rollcall.roster(str(ctx.day), company=ctx.co):
                data["roster"] = meal_rollcall.roster(str(ctx.day), group, ctx.co)
        except frappe.PermissionError:
            frappe.clear_last_message()
    if ctx.school_only:
        data["notes"].append("本校尚未配置食堂，可先办理点名和请假。")
        return data
    if (
        ctx.day <= ctx.today
        and _can(ctx, ops.HANDOVER, "create")
        and _can(ctx, ops.HANDOVER, "submit")
        and _can(ctx, ops.DIET, "read")
    ):
        for row in ops.diet_list(ctx.co, ctx.id, group, str(ctx.day)):
            if frappe.db.exists(
                ops.HANDOVER,
                dict(
                    ctx.filters,
                    arrangement=row.name,
                    service_date=ctx.day,
                    meal_type=slot,
                    docstatus=["<", 2],
                ),
            ):
                continue
            data["handover"].append(
                dict(key=row.name, student=row.student, alternate=row.alternative)
            )
    if reviews.accessible(ctx, ops.FEEDBACK):
        filters = dict(
            ctx.filters, service_date=ctx.day, student_group=group, docstatus=["<", 2]
        )
        for r in reviews._list(
            ops.FEEDBACK, filters, "name meal_type attendance docstatus modified"
        ):
            data["rows"].append(
                dict(
                    key=r.name,
                    title=r.meal_type,
                    state="已提交" if r.docstatus else "草稿",
                    detail=f"实际就餐 {r.attendance} 人",
                )
            )
            if slot == r.meal_type:
                doc = c.linked(ops.FEEDBACK, r.name)
                data["feedback"] = dict(
                    key=r.name,
                    version=str(r.modified),
                    attendance=r.attendance,
                    remarks=doc.remarks,
                    writable=not r.docstatus and doc.has_permission("write"),
                    observations={
                        o.dish: dict(
                            acceptance=o.acceptance,
                            reason=o.reason,
                            served=o.served_g if o.weighed else None,
                            plate=o.plate_g if o.weighed else None,
                        )
                        for o in doc.observations
                    },
                )
    if (
        ctx.day <= ctx.today
        and _can(ctx, ops.FEEDBACK, "create")
        and not any(r["title"] == slot and r["state"] == "已提交" for r in data["rows"])
    ):
        try:
            data["dishes"] = ops.class_dishes(ctx.co, ctx.id, group, str(ctx.day), slot)
        except frappe.ValidationError:
            frappe.clear_last_message()
            data["notes"].append("本餐暂无可反馈的已确认食谱。")
        data["can_submit"] = _can(ctx, ops.FEEDBACK, "submit")
    return data


def change_classes(ctx, d):
    group = _scope_class(ctx, text(d.get("group"), 140, True))
    op = d.get("op")
    if op == "rollcall":
        entries = d.get("entries")
        c.require(
            isinstance(entries, dict) and 0 < len(entries) <= 500,
            "请选择需要点名的学生。",
        )
        n = meal_rollcall.record(str(ctx.day), group, json.dumps(entries), ctx.co)
        return dict(type="Student Batch Name", id=group, state=f"已登记 {n} 人")
    c.permission(not ctx.school_only)
    slot = text(d.get("slot"), 12, True)
    c.require(ctx.day <= ctx.today and slot in SLOTS, "请核对供餐日期和餐次。")
    base = dict(ctx.filters, student_group=group, meal_type=slot, service_date=ctx.day)
    if op == "handover":
        c.permission(
            _can(ctx, ops.HANDOVER, "submit")
            and _can(ctx, ops.DIET, "read")
            and _can(ctx, ops.HANDOVER, "create")
        )
        row = next(
            (
                i
                for i in ops.diet_list(ctx.co, ctx.id, group, str(ctx.day))
                if i.name == d.get("key")
            ),
            None,
        )
        c.permission(
            row and row.alternative == d.get("alternate"), "安排已更新，请重新确认。"
        )
        doc = frappe.get_doc(
            dict(
                doctype=ops.HANDOVER,
                **base,
                arrangement=row.name,
                student=row.student,
                alternate=row.alternative,
                received_by=ctx.actor,
            )
        )
        doc.insert()
        doc.submit()
        return dict(id=doc.name, type=ops.HANDOVER, state="已确认特殊餐交接")
    c.permission(op in ("draft", "submit") and _can(ctx, ops.FEEDBACK, "create"))
    if d.get("key"):
        doc = a.checked(ctx, ops.FEEDBACK, d["key"], True)
        doc.check_permission("write")
        c.require(
            doc.student_group == group
            and doc.meal_type == slot
            and getdate(doc.service_date) == ctx.day
            and not doc.docstatus
            and str(doc.modified) == d.get("version"),
            "班级反馈已更新，请重新核对。",
        )
    else:
        doc = frappe.get_doc(dict(doctype=ops.FEEDBACK, **base))
    n = d.get("attendance")
    values = d.get("observations")
    c.require(
        type(n) is int
        and 0 <= n <= 10000
        and isinstance(values, list)
        and len(values) <= 80,
        "请填写实际就餐人数并核对菜品。",
    )
    doc.attendance = n
    doc.remarks = text(d.get("remarks", ""), 500)
    doc.set("observations", [])
    for item in values:
        c.require(
            isinstance(item, dict)
            and item.get("acceptance") in ("未观察", "受欢迎", "一般", "剩得多"),
            "请选择观察结果。",
        )
        weighed = item.get("served") is not None or item.get("plate") is not None
        if weighed:
            c.require(
                all(
                    type(item.get(k)) in (float, int) and 0 <= item[k] <= 1000000
                    for k in ("served", "plate")
                ),
                "请同时填写供出和剩余重量。",
            )
        doc.append(
            "observations",
            dict(
                dish=text(item.get("dish"), 140, True),
                acceptance=item["acceptance"],
                reason=text(item.get("reason", ""), 200),
                weighed=int(weighed),
                served_g=item.get("served"),
                plate_g=item.get("plate"),
            ),
        )
    doc.save() if d.get("key") else doc.insert()
    if op == "submit":
        doc.submit()
    return dict(
        id=doc.name,
        type=ops.FEEDBACK,
        state="进餐反馈已提交" if op == "submit" else "进餐反馈已保存草稿",
    )


def staff(ctx):
    data = organization.overview(ctx.co)
    depts = {d["id"]: d["title"] for d in data["departments"] if not d["disabled"]}
    rows = [
        dict(
            title=r["name"],
            open_key=r["id"] if data["rights"].transfer else "",
            state="已关联账号" if r["linked"] else "未关联账号",
            detail=" · ".join(
                x for x in (depts.get(r["dept"], r["dept"]), r["job"]) if x
            ),
        )
        for r in data["employees"]
        if r["status"] == "Active"
    ]
    return dict(
        rows=rows,
        metrics={"部门": len(depts), "在职人员": len(rows)}
        if data["rights"].staff
        else {"部门": len(depts)},
        note="本校组织与在职人员"
        if data["rights"].staff
        else "可查看部门，人员资料未开放。",
        departments=list(depts.values()),
        hire=bool(data["rights"].hire),
    )


def office(ctx):
    from tongjianyun.tongjianyun_school import api as school_api

    info = school_api.dashboard(ctx.co, "" if ctx.school_only else ctx.id, str(ctx.day))
    rows = [
        dict(
            title=r["title"],
            detail=r["detail"],
            state=r["waiting_for"] or "待处理",
            target="classes"
            if r["group"] == "school" and "classes" in ctx.features
            else "",
        )
        for r in info["todos"] + info["waiting"]
        if r["group"] in ("school", "setup", "office", "people")
        and "DocType:" + str(r["action"].get("doctype")) not in ctx.denied
    ]
    return dict(
        rows=rows,
        links=[x for x in ("classes", "staff", "reviews") if x in ctx.features],
        note="本校教务、人事与开园准备事项。",
    )


def funds(ctx):
    from . import office

    rows = office.pending(ctx)
    for k, day, qty in (
        ("statement", "to_date", "net_total"),
        ("voucher", "posting_date", "amount"),
    ):
        dt = reviews.TYPES[k]
        if not reviews.accessible(ctx, dt):
            continue
        filters = dict(ctx.filters, docstatus=["<", 2])
        filters[day] = ["between", [ctx.day - timedelta(days=29), ctx.day]]
        extra = "supplier currency" if k == "statement" else "operation"
        for r in reviews._list(dt, filters, f"name docstatus {day} {qty} {extra}"):
            rows.append(
                dict(
                    title=r.supplier if k == "statement" else r.operation,
                    open_key="bill/" + r.name if k == "statement" else "",
                    group=reviews.CATEGORIES[k],
                    key=r.name,
                    detail=f"{r[day]} · {r.name}",
                    amount=r[qty],
                    info=f"{r.get('currency') or ctx.currency} {r[qty]}",
                    state="已复核" if r.docstatus else "待核对",
                )
            )
    return dict(
        rows=rows,
        note="待建对账单按当前可结算收货量列出。已有对账和财务申请按账期截止日或拟入账日显示近 30 日记录。复核请进入审批中心。",
        metrics={
            "对账单": sum(x["group"] == "供应商对账" for x in rows),
            "财务申请": sum(x["group"] == "财务申请" for x in rows),
            "待建对账": sum(x["group"] == "待建对账单" for x in rows),
            "待核对": sum(x["state"] == "待核对" for x in rows),
        },
        links=["reviews"] if "reviews" in ctx.features else [],
    )


def supply(ctx):
    from . import rfqs

    rows = rfqs.queue(ctx)
    period = ["between", [ctx.day - timedelta(days=29), ctx.day + timedelta(days=7)]]
    if reviews.accessible(ctx, c.DELIVERY):
        for r in reviews._list(
            c.DELIVERY,
            dict(ctx.filters, docstatus=["<", 2], expected_on=period),
            "name progress supplier purchase_order expected_on progress_note",
        ):
            rows.append(
                dict(
                    title=r.supplier,
                    state=r.progress or "待接单",
                    group="配送批次",
                    detail=f"{r.name} · 预计 {r.expected_on}",
                    info=" · ".join(
                        x for x in (r.purchase_order, r.progress_note) if x
                    ),
                    target="accept" if "accept" in ctx.actions else "",
                )
            )
    if "orders" in ctx.actions:
        for r in stock.orders(ctx, start=ctx.day - timedelta(days=29)):
            rows.append(
                dict(
                    title=r["title"],
                    state=r["state"],
                    group="采购订单",
                    detail=f"{r['id']} · {r['fields']['金额']}",
                    info="预计到货 " + r["fields"]["预计到货"],
                    target="orders",
                    day=r["fields"]["下单日期"],
                    target_id=r["id"],
                )
            )
    if reviews.accessible(ctx, "Request for Quotation") and "request" in ctx.actions:
        from tongjianyun.canteen_ops import inquiry_board as ib
        from . import sourcing

        compare = sourcing.can_compare(ctx)

        if reviews.accessible(ctx, a.MR):
            for row in reviews._list(
                "Request for Quotation",
                dict(company=ctx.co, docstatus=["<", 2], transaction_date=period),
                "name transaction_date subject docstatus",
            ):
                try:
                    rfq, info = ib.inquiry(row.name)
                except (
                    frappe.PermissionError,
                    frappe.ValidationError,
                    frappe.DoesNotExistError,
                ):
                    frappe.clear_last_message()
                    continue
                if info.canteen == ctx.id:
                    rows.append(
                        dict(
                            title=row.subject or row.name,
                            group="食材询价",
                            inquiry=row.name if compare else "",
                            state="已选定"
                            if rfq.get(ib.AWARD)
                            else "已截止"
                            if rfq.get(ib.CLOSED)
                            else "收集报价"
                            if row.docstatus
                            else "草稿",
                            detail=f"{row.transaction_date} · {row.name}",
                            info=f"{len(rfq.items)} 行 · {len(rfq.suppliers)} 家供应商",
                        )
                    )
    return dict(
        rows=rows,
        note="列出分配给我的待询价需求、近 30 日的采购单及未来 7 日的配送。点击询价可查看比价与转单进度。",
        links=[
            x
            for x in ("request", "reviews", "orders", "accept", "forecast")
            if x in ctx.actions or x in ctx.features
        ],
    )
