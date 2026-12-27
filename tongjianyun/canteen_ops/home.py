"""Read model for the native meal workspace. Opening it never creates business documents."""
from collections import defaultdict
from datetime import timedelta

import frappe
from frappe.utils import getdate

from tongjianyun import meal_kitchen
from tongjianyun.meal_adjustments import get_effective_meals
from tongjianyun import meal_ledger
from tongjianyun.business_admin import allowed_companies, is_business_admin
from tongjianyun.canteen_ops import common, credential_opening, home_history, home_opening, home_tasks
from tongjianyun.canteen_ops.meal_operations import PUBLIC, DELIVERY as HANDOVER
from tongjianyun.canteen_ops.task_menus import WeekMenus


def _list(dt, filters, fields, order="name asc"):
    if not frappe.has_permission(dt, "read"):
        return []
    return frappe.get_list(dt, filters=filters, fields=fields, order_by=order, limit_page_length=0)


def _form(dt, name, label):
    return dict(kind="form", doctype=dt, name=name, label=label)


def _blank(slot):
    return dict(slot=slot, menu="", planned=None, actual=None, status="未编排", action=None)


def _internal(site, monday, dates, today):
    days = {d: [] for d in dates}
    closed = set()
    if not frappe.has_permission(common.WEEK, "read"):
        return days, None, "当前账号没有周食谱查看权限。", closed
    match, options = WeekMenus(site.company, [monday]).match(site.name, monday)
    if not match or not frappe.has_permission(common.WEEK, "read", doc=match.name):
        return days, None, "本周暂无可查看的食谱。" if not options else "本周暂无已确定且可查看的食谱。", closed
    week = frappe.get_doc(common.WEEK, match.name)
    menu_action = _form(common.WEEK, week.name, "打开周食谱")
    plans = defaultdict(dict)
    for plan in get_effective_meals(week) if week.docstatus else week.meals:
        plans[str(plan.meal_date)][plan.meal_type] = plan
    tokens = defaultdict(list)
    for token in _list(common.DAY, {"company": site.company, "meal_week": week.name, "docstatus": ["<", 2]},
                       ["name", "company", "meal_date", "docstatus"]):
        tokens[str(token.meal_date)].append(token)
    proof = meal_ledger._week_proof(week) if week.docstatus else None
    may_create = (week.docstatus == 1 and week.kitchen_warehouse and frappe.has_permission(common.DAY, "create")
                  and bool(common.roles() & {"Stock User", "Stock Manager", "System Manager", "厨房经办员", "童健云管理员"}))
    for date in dates:
        if not plans[date]:
            continue
        multiple = len(tokens[date]) > 1
        token = tokens[date][0] if len(tokens[date]) == 1 else None
        ctx = meal_ledger._day_context(week, date, token, plans[date], proof)
        if ctx.status == meal_ledger.CLOSED_DAY:
            closed.add(date)
        writable = bool(ctx.day and not ctx.day.docstatus and frappe.has_permission(ptype="write", doc=ctx.day))
        for entry in meal_ledger._meals(week, ctx):
            plan = plans[date].get(entry["slot"])
            if not plan:
                days[date].append(_blank(entry["slot"]))
                continue
            stopped = bool(plan.get("service_suspended"))
            action = _form(common.WEEK, week.name, "看食谱")
            status = "已编排" if plan.menu else "待编排"
            if stopped:
                status = "已停供"
                action = dict(kind="reason", label="查看原因", reason=entry["reason"] or "食谱已标记整餐停供。")
            elif multiple or ctx.status == meal_ledger.UNVERIFIED_DAY:
                status = "待核对"
                if ctx.day:
                    action = _form(common.DAY, ctx.day.name, "查看记录")
            elif ctx.day:
                status = entry["actual_status"]
                action = _form(common.DAY, ctx.day.name, "确认供餐" if writable and entry["actual"] is None else "查看")
            elif week.docstatus and date <= today and plan.menu and may_create:
                status = "待确认"
                action = dict(kind="kitchen", label="开始登记", week=week.name, date=date)
            days[date].append(dict(slot=entry["slot"], menu=entry["reason"] if stopped else entry["menu"],
                                   planned=entry["planned"], actual=entry["actual"], status=status, action=action,
                                   stop_confirmation=(home_tasks.form(common.DAY,ctx.day.name,"确认停供",view="meals",slot=entry["slot"])
                                                      if stopped and writable and not multiple and entry["actual"] is None else None)))
    return days, menu_action, "", closed


def _external(site, monday, dates, today):
    days = {d: [] for d in dates}
    scope = {"company": site.company, "canteen": site.name}
    pubs = _list(PUBLIC, {**scope, "week_start": monday, "docstatus": 1, "meal_week": ["is", "not set"]}, ["name"])
    if len(pubs) != 1 or not frappe.has_permission(PUBLIC, "read", doc=pubs[0].name):
        return days, None, "本周暂无可查看的园外供餐公示菜单。", set()
    pub = frappe.get_doc(PUBLIC, pubs[0].name)
    receipts = defaultdict(list)
    for row in _list(HANDOVER, {**scope, "publication": pub.name, "docstatus": 1},
                     ["name", "service_date", "meal_type", "result", "portions"]):
        receipts[str(row.service_date), row.meal_type].append(row)
    menus = defaultdict(list)
    for row in pub.meals:
        menus[str(row.service_date), row.meal_type].append(row.menu)
    menu_action = _form(PUBLIC, pub.name, "打开公示菜单")
    for (date, slot), dishes in menus.items():
        if date not in days:
            continue
        batches = receipts[date, slot]
        accepted = [r for r in batches if r.result == "接收"]
        action = menu_action
        if len(batches) == 1:
            action = _form(HANDOVER, batches[0].name, "查看交接")
        elif batches:
            action = dict(kind="handovers", label="查看交接", publication=pub.name, date=date, slot=slot)
        elif date <= today and frappe.has_permission(HANDOVER, "create"):
            action = dict(kind="handover", label="登记交接", publication=pub.name, date=date, slot=slot)
        status = "部分拒收" if accepted and len(batches) != len(accepted) else "已接收" if accepted else "已拒收" if batches else "待交接"
        days[date].append(dict(slot=slot, menu="、".join(filter(None, dishes)), planned=None,
                               actual=sum(r.portions or 0 for r in accepted) if batches else None,
                               status=status, action=action))
    for rows in days.values():
        rows.sort(key=lambda r: meal_kitchen.SLOTS.index(r["slot"]) if r["slot"] in meal_kitchen.SLOTS else 99)
    return days, menu_action, "", set()


def _day_status(rows, date, today, weekend):
    if not rows:
        return "暂无安排" if weekend else "未编排"
    states = {row["status"] for row in rows}
    if states == {"已停供"}:
        return "已停供"
    live = states - {"已停供"}
    if live <= {"已确认", "已确认零供餐", "已接收"}:
        return "已确认"
    if live & {"已拒收", "部分拒收", "待核对"}:
        return "待核对"
    if live <= {"待编排", "未编排"}:
        return "待编排"
    return "供餐中" if date == today else "待确认" if date < today else "已编排"


def personal_work(site, today, meals, *, weeks=None, certificates=None, opening_project=None):
    q = home_tasks.WorkQueue(today)
    scope = {"company": site.company, "canteen": site.name}
    if weeks is None:
        weeks = home_tasks.scoped_weeks(site)
    home_opening.term_project_tasks(q, site, opening_project)
    credential_opening.renewal_tasks(q, site, certificates)
    home_tasks.purchasing_setup_tasks(q, site)
    home_tasks.buying_tasks(q, site, weeks)
    home_tasks.expiring_stock(q, site)
    home_tasks.stock_tasks(q, site, weeks)
    home_tasks.receipt_tasks(q, site)
    home_tasks.sample_disposals(q, site)
    home_tasks.kitchen_tasks(q, site, weeks)
    home_tasks.weekly_kitchen_tasks(q, weeks)
    split_terms = set(frappe.get_all(common.TERM, filters={**scope, "docstatus":1,"separate_week_tasks":1}, pluck="name"))
    tasks = _list(common.TASK, {**scope,"docstatus":0,"assigned_to":q.user},
                  ["name","company","task_kind","week_start","due_date","term_project","management_task","meal_week"])
    split_menus = set(frappe.get_all(common.TASK, filters={**scope,"docstatus":["<",2],"term_project":["in",list(split_terms)],
        "task_kind":"编排周食谱","meal_week":["is","set"]}, pluck="meal_week")) if split_terms else set()
    menus = {w.name:w for w in weeks}
    for week in weeks:
        if week.name in split_menus:
            continue
        if week.docstatus or not frappe.has_permission(common.WEEK, "read", doc=week.name):
            continue
        own = q.user == week.owner
        if week.stock_reviewed and (own or frappe.has_permission(common.WEEK, "submit", doc=week.name)):
            q.add((common.WEEK,week.name), "审核周食谱", _form(common.WEEK,week.name,"查看进度" if own else "审核食谱"),
                  waiting=own, waiting_for="等食谱审核", detail=f"{week.week_start} 起 · 周食谱待复核",
                  date=week.week_start, priority=15)
        elif own and frappe.has_permission(common.WEEK, "write", doc=week.name):
            q.add((common.WEEK,week.name), "继续编排周食谱", _form(common.WEEK,week.name,"编排食谱"),
                  detail=f"{week.week_start} 起 · 食谱草稿", date=week.week_start)
    for r in _list(common.FINDING, {**scope, "docstatus": ["<", 2], "progress": ["in", ["待整改", "待复核"]]},
                   ["name", "finding_title", "progress", "assigned_to", "due_date"]):
        review = r.progress == "待复核"
        own = r.assigned_to == q.user
        allowed = (q.roles & {"园务负责人", "童健云管理员", "System Manager"}) if review else (own or "System Manager" in q.roles)
        if frappe.has_permission(common.FINDING,"write",doc=r.name) and (allowed or review and own):
            wait = bool(review and own)
            q.add((common.FINDING,r.name),r.finding_title,_form(common.FINDING,r.name,"查看进度" if wait else "去复查" if review else "去整改"),
                  detail=r.progress, date=r.due_date, deadline=True, waiting=wait, waiting_for="等园务复核", priority=16)
    for r in tasks:
        menu = menus.get(r.meal_week)
        split = r.term_project in split_terms
        if split and menu and not menu.docstatus and menu.review_pending and r.task_kind in ("准备采购", "食谱审核"):
            if not frappe.has_permission(common.WEEK, "read", doc=menu.name):
                continue
            ready = bool(menu.stock_reviewed and menu.requirement_weight_basis == "采购毛重")
            if r.task_kind == "准备采购":
                if not ready:
                    q.add((common.TASK, r.name), "周食谱采购需求核对", _form(common.TASK, r.name, "核对采购"),
                          date=r.due_date, detail=f"{r.week_start} 起 · 核对库存及采购毛重", group="stock", priority=14)
            else:
                proof = frappe.parse_json(frappe.db.get_value(common.WEEK, menu.name, "procurement_snapshot")) or {}
                reviewed = (proof.get("menu_review") or {}).get("by") == q.user
                waiting = reviewed and not ready
                title = "确认发布周食谱" if ready and reviewed else "等待采购核对" if waiting else "审核本周食谱"
                q.add((common.TASK, r.name), title, _form(common.WEEK, menu.name, "查看进度" if waiting else "去办理"),
                      waiting=waiting, waiting_for="等采购核对", detail=f"{r.week_start} 起", date=r.due_date, priority=15)
            continue
        if split and r.task_kind in ("编排周食谱", "食谱审核"):
            if menu and menu.docstatus == 1:
                continue
            if menu and not frappe.has_permission(common.WEEK, "read", doc=menu.name):
                continue
            pending = bool(menu and menu.review_pending)
            if r.task_kind == "食谱审核" and not pending:
                continue
            if r.task_kind == "编排周食谱" and getdate(r.due_date) > getdate(today) + timedelta(days=7) and not menu:
                continue
            label = ("审核本周食谱" if r.task_kind == "食谱审核" else "等待食谱审核" if pending else
                     "修改退回的食谱" if menu and menu.review_return_note else "继续编排周食谱" if menu else "编排本周食谱")
            start = getdate(r.week_start)
            label = label.replace("本周", "") + f" · {start.month}月{start.day}日起"
            q.add((common.TASK,r.name),label,_form(common.TASK,r.name,"查看进度" if pending and r.task_kind == "编排周食谱" else "去办理"),
                  waiting=pending and r.task_kind == "编排周食谱", waiting_for="等食谱审核",
                  group="history" if start + timedelta(days=6) < getdate(today) and not menu else "schedule",
                  date=r.due_date, deadline=True, detail=f"计划完成 {r.due_date} · " +
                  ("审核后交采购核对" if r.task_kind == "食谱审核" else "编排后交园务负责人审核"), priority=15)
            continue
        if getdate(r.due_date) > getdate(today) or (split and r.task_kind in ("准备采购","逐餐供餐与日结","周核销") and not (menu and menu.docstatus == 1)):
            continue
        if split:
            if r.task_kind in ("供餐方菜单公示","到园成品交接"):
                from tongjianyun.canteen_ops.outside_meals import evidence
                pub, expected, accepted = evidence(site.company,site.name,r.week_start)
                if (r.task_kind == "供餐方菜单公示" and pub) or (r.task_kind == "到园成品交接" and (not pub or (expected and expected <= accepted))):
                    continue
            elif r.task_kind == "准备采购" and frappe.has_permission(common.WEEK, "read", doc=menu.name):
                from tongjianyun.canteen_ops.weekly_task_form import _procurement
                purchase = _procurement(r, frappe.get_doc(common.WEEK,menu.name))
                if purchase.get("complete") or purchase["status"] == "待采购审核":
                    continue
                if purchase.get("request"):
                    q.add(("purchase-followup", purchase["request"]), purchase["status"],
                          _form("Material Request", purchase["request"], "查看进度"), group="buying",
                          date=r.due_date, deadline=True, detail=purchase.get("next_step") or "核对申请明细")
                    continue
            elif r.task_kind == "周核销" and menu:
                if menu.kitchen_reconciled or ("kitchen-week", menu.name) in q.rows:
                    continue
        if frappe.has_permission(common.TASK,"write",doc=r.name) and not (r.management_task and
                frappe.db.get_value("Task",r.management_task,"status") in ("Completed","Cancelled")):
            q.add((common.TASK,r.name),r.task_kind,_form(common.TASK,r.name,"去办理"),date=r.due_date,
                  detail=r.name,deadline=True)
    if frappe.has_permission(common.RECEIVING,"create"):
        fields = ["name", "supplier", "expected_on"]
        shipment_scope = {**scope, "docstatus": 1}
        arrived = _list(common.DELIVERY, {**shipment_scope, "progress": "到货"}, fields)
        due = _list(common.DELIVERY, {**shipment_scope, "progress": "配送", "expected_on": ["<=", today]}, fields)
        batches = arrived + due
        existing = home_tasks.deliveries_with_receipts(site, [d.name for d in batches], ("<", 2))
        for d in batches:
            if d.name not in existing:
                in_transit = d in due
                q.add((common.DELIVERY,d.name),"等待配送到货" if in_transit else "食材已到货，待现场验收",
                      dict(kind="receive", delivery=d.name, label="实到后验收" if in_transit else "扫码验收"),
                      waiting=in_transit and getdate(d.expected_on) >= getdate(today),
                      waiting_for="等供应商送达" if in_transit else "",
                      date=d.expected_on, detail=f"{d.supplier} · {d.name}", group="stock", priority=9)
    prep_checked = False
    planned_hold = None
    for m in meals:
        action = m.get("action") or {}
        if (action.get("kind") == "kitchen" and action.get("date") == today and m.get("planned")
                and not prep_checked and home_tasks.can_start_prep(q)):
            prep_checked = True
            week = next((w for w in weeks if w.name == action["week"]), None)
            hold = week and meal_kitchen.planned_stock_hold(site.company, week.kitchen_warehouse, today)
            planned_hold = hold
            if hold and hold["day_name"]:
                home_tasks.order_task(q, None, hold)
            elif hold:
                q.add(("prep", action["week"], today), "核对厨房执行顺序", home_tasks.form(common.WEEK, action["week"], "查看计划"),
                      detail=hold["message"], date=today, priority=2, alert=True)
            else:
                q.add(("prep", action["week"], today), "核对今日厨房备料",
                      dict(action, view="prep", label="领用备料"), date=today, priority=16,
                      detail="按当天食谱核对领用数量，生成草稿后由库存主管审核。")
        target = m.get("stop_confirmation") or action
        hold = (planned_hold if target.get("kind") == "kitchen" else
                q.kitchen_holds.get(target.get("name")) if target.get("doctype") == common.DAY else None)
        if hold and (m.get("stop_confirmation") or action.get("label") in ("确认供餐", "开始登记")):
            prior = hold.get("day_name")
            link = home_tasks.form(common.DAY, prior, "核对前一日", view="close") if prior else None
            title = m["slot"] + ("停供确认" if m.get("stop_confirmation") else "供餐登记")
            q.add(("meal", today, m["slot"]), title, link, blocked=True, waiting_for="前置未完成",
                  detail=hold["message"], date=today, priority=25)
            continue
        if m.get("stop_confirmation"):
            q.add(("meal",today,m["slot"]), "确认"+m["slot"]+"停供",m["stop_confirmation"],
                  detail=m["menu"],date=today,priority=24)
            continue
        a = m["action"]
        if a and a["label"] in ("确认供餐","开始登记","登记交接"):
            external = a["kind"] == "handover"
            # A supervisor with incidental write access sees review work first.
            a = dict(a,slot=m["slot"],view="meals",label="登记交接" if external else "登记供餐")
            q.add(("meal",today,m["slot"]),m["slot"]+"到园交接" if external else "登记"+m["slot"]+"供餐人数",a,
                  detail=(m["menu"] if external else f'{m["slot"]} · 计划供餐 {m["planned"]} 人 · 开餐后按实登记'),
                  date=today,priority=17 + meal_kitchen.SLOTS.index(m["slot"]) / 10)
    from tongjianyun.canteen_ops.service_flow import signoff_tasks
    signoff_tasks(q, site)
    home_tasks.settlement_tasks(q,site)
    home_tasks.personal_drafts(q,site)
    from tongjianyun.canteen_ops.week_preparation import preparation_tasks
    preparation_tasks(q, site, weeks)
    from tongjianyun.tongjianyun_intelligence.records import reminders
    reminders(q, site)
    return q.result()


@frappe.whitelist(methods=["GET"])
def system_health():
    from tongjianyun.canteen_ops.system_status import snapshot
    return snapshot()


@frappe.whitelist(methods=["GET"])
def dashboard(service_date=None, company=None, canteen=None, queue_scope="canteen"):
    common.require(queue_scope in ("all", "canteen"), "请选择有效的待办范围。")
    today = str(getdate())
    selected = getdate(service_date or today)
    monday = selected - timedelta(days=selected.weekday())
    dates = [str(monday + timedelta(days=i)) for i in range(7)]
    from tongjianyun.canteen_ops import class_desk

    if class_desk.enabled():
        return class_desk.dashboard(company, canteen, selected, today, dates)
    site_filters = {"disabled": 0}
    admin = is_business_admin()
    if admin:
        site_filters["company"] = ["in", sorted(allowed_companies())]
    sites = _list(common.CANTEEN, site_filters, ["name", "canteen_name", "company", "service_mode", "service_supplier", credential_opening.REQUIREMENTS],
                  "company asc, canteen_name asc, name asc")
    companies = list(dict.fromkeys(row.company for row in sites))
    opening_allowed = admin and not common.allowed_values(common.CANTEEN)
    from tongjianyun.business_roles import OFFICE, ACADEMIC
    office = not sites and common.roles().intersection((OFFICE, ACADEMIC))
    if office:
        companies = sorted(allowed_companies())
    if opening_allowed:
        companies = [r.name for r in _list("Company", {"name": site_filters["company"]}, ["name"])]
    elif frappe.session.user == "Administrator":
        companies = [r.name for r in _list("Company", {}, ["name"])]
    default = frappe.defaults.get_user_default("Company")
    if company:
        common.permission(company in companies)
    if canteen:
        common.permission(any(s.name == canteen and (not company or s.company == company) for s in sites))
    site = next((s for s in sites if s.name == canteen), None)
    company = company or (site.company if site else default if default in companies else next(iter(companies), None))
    site = site or next((s for s in sites if s.company == company), None)
    result = dict(sites=sites, companies=companies, queue_scope=queue_scope, today=today, date=str(selected), company=company, canteen=None,
                  rows=[], todos=[], waiting=[], completed=[], history_days=home_history.HISTORY_DAYS,
                  roles=home_tasks.role_labels(common.roles()), days=[], menu=None, note="当前账号暂无可查看的食堂。")
    from tongjianyun.canteen_ops.system_status import can_view
    result["can_monitor"] = can_view()
    result["can_review_roles"] = bool(company and (admin or result["can_monitor"]))
    from tongjianyun.business_roles import ADMIN
    result["can_manage_accounts"] = bool(company and (
        result["can_monitor"] or (opening_allowed and ADMIN in common.roles()
        and not any(common.allowed_values(dt) for dt in ("Warehouse", "Student Batch Name")))))
    if result["can_manage_accounts"]:
        from tongjianyun.tongjianyun_integrations import provisioning
        task = provisioning.reminder(company)
        if task:
            result["todos"].append(task)
    certificates = credential_opening.snapshot(site, today)
    if opening_allowed and company and frappe.has_permission(common.CANTEEN, "create"):
        result["opening"] = home_opening.checklist(company, site, today, certificates=certificates)
    elif certificates:
        result["opening"] = credential_opening.steps(site, certificates)
    if admin and company:
        result["coverage"] = home_opening.role_coverage(company, site)
        result["can_inspect"] = opening_allowed
    if not site:
        if office and company:
            links = [("Asset", "资产档案"), ("Asset Movement", "资产调拨"), ("Asset Repair", "资产维修"),
                     ("Student", "学生档案"), ("Student Batch Name", "班级管理"), ("Course", "课程"),
                     ("Admission Register", "招生登记"), ("Student Applicant", "招生申请")]
            result["office_links"] = [dict(kind="list", doctype=dt, label=label,
                                           filters={} if dt == "Student" else {"company": company})
                                      for dt, label in links if frappe.db.exists("DocType", dt)
                                      and frappe.has_permission(dt, "read")]
        return result
    common.linked(common.CANTEEN, site.name)
    external = site.service_mode == "园外供餐"
    load = _external if external else _internal
    days, menu, note, closed = load(site, monday, dates, today)
    rows = days[str(selected)]
    from tongjianyun.canteen_ops import briefing, flow_assistant

    if flow_assistant._staff():
        from tongjianyun.canteen_ops.operations_center import dashboard_tabs
        result["topics"] = briefing.options()
        result["controls"] = dashboard_tabs(site)
        if external:
            result["topics"].pop("forecast", None)
    result.update(canteen=site.name, external=external, rows=rows, menu=menu, note=note,
        days=[dict(date=date, status="已日结" if date in closed else _day_status(days[date], date, today, i>=5))
        for i,date in enumerate(dates)])
    current_date = getdate(today)
    monday_today = current_date - timedelta(days=current_date.weekday())
    queues = {"todos": [], "waiting": []}
    work_sites = sites if queue_scope == "all" else [site]
    weeks_by_site = {}
    for scope in work_sites:
        if scope.name == site.name and today in days:
            current = days[today]
        else:
            current_loader = _external if scope.service_mode == "园外供餐" else _internal
            current = current_loader(scope, monday_today, [today], today)[0][today]
        weeks_by_site[scope.name] = home_tasks.scoped_weeks(scope)
        scoped_certificates = certificates if scope.name == site.name else credential_opening.snapshot(scope, today)
        opening_project = result.get("opening", {}).get("menu") if scope.name == site.name else None
        work = personal_work(scope, today, current, weeks=weeks_by_site[scope.name], certificates=scoped_certificates,
                             opening_project=opening_project)
        for bucket, entries in queues.items():
            for row in work[bucket]:
                row["canteen"] = scope.name
                row["action"].update(company=scope.company, canteen=scope.name)
                if queue_scope == "all" and len(sites) > 1:
                    row["detail"] = " · ".join(filter(None, [scope.canteen_name, row["detail"]]))
                entries.append(row)
    if admin:
        from tongjianyun.canteen_ops.home_education import work_for_school

        by_company = defaultdict(list)
        for scope in work_sites:
            if scope.service_mode != "园外供餐":
                by_company[scope.company].append(scope)
        for school, school_sites in by_company.items():
            queues["todos"].extend(work_for_school(school, school_sites, today))
    queues["todos"].extend(result["todos"])
    for bucket, entries in queues.items():
        result[bucket] = sorted(entries, key=lambda row: home_tasks.task_order(row,today))
    result["completed"] = home_history.recent({scope.name: scope for scope in work_sites}, weeks_by_site, today)
    return result
