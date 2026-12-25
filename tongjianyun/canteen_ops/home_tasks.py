"""Personal work queue for the meal workspace. Discovery is read-only; forms enforce transitions."""

import frappe
from tongjianyun.role_controls import needs_independent_receipt
from frappe.utils import flt, getdate, get_datetime

from tongjianyun import meal_kitchen
from tongjianyun.business_admin import can_manage
from tongjianyun.canteen_ops import common
from tongjianyun.canteen_ops.meal_operations import (
    DELIVERY as HANDOVER,
    FEEDBACK,
    OPINION,
    SAFETY,
    HANDOVER as DIET_HANDOVER,
)
from tongjianyun.canteen_ops.task_menus import resolve


def visible(dt, filters, fields=("name",)):
    if not frappe.has_permission(dt, "read"):
        return []
    return frappe.get_list(dt, filters=filters, fields=list(fields), limit_page_length=0, order_by="name")


def form(dt, name, label, **location):
    return dict(kind="form", doctype=dt, name=name, label=label, **location)


def role_labels(roles):
    if frappe.session.user == "Administrator":
        return ["系统管理员"]
    from tongjianyun.business_roles import APP_ROLES

    configured = [role for role in APP_ROLES if role in roles]
    if configured:
        return configured
    legacy_labels = (
        ("Purchase Manager", "采购审批"),
        ("Purchase User", "采购经办"),
        ("Stock Manager", "库存主管"),
        ("Stock User", "厨房经办"),
        ("Accounts Manager", "财务审核"),
        ("Accounts User", "财务经办"),
        ("Manufacturing User", "生产经办"),
        ("System Manager", "系统管理员"),
    )
    return [label for role, label in legacy_labels if role in roles]



def scoped_weeks(site):
    # Resolve ownership internally even for buyers without access to the recipe document.
    # Never use the user's filtered list of canteens to disambiguate legacy warehouses.
    sites = frappe.get_all(
        common.CANTEEN,
        filters={"company": site.company, "disabled": 0},
        fields=["name", "raw_warehouse", "kitchen_warehouse"],
    )
    weeks = frappe.get_all(
        common.WEEK,
        filters={"company": site.company, "docstatus": ("<", 2)},
        fields=[
            "name",
            "company",
            "custom_tjy_canteen",
            "raw_material_warehouse",
            "kitchen_warehouse",
            "week_start",
            "stock_reviewed",
            "requirement_weight_basis",
            "kitchen_reconciled",
            "review_pending",
            "review_return_note",
            "docstatus",
            "owner",
            "material_request",
        ],
    )
    legacy = [w.name for w in weeks if not w.custom_tjy_canteen]
    choices = {}
    if legacy:
        for task in frappe.get_all(
            common.TASK,
            filters={"company": site.company, "meal_week": ("in", legacy), "docstatus": ("<", 2)},
            fields=["meal_week", "canteen", "docstatus", "menu_confirmed"],
        ):
            choices.setdefault(task.meal_week, []).append(task)
    return [
        w
        for w in weeks
        if w.custom_tjy_canteen == site.name
        or (not w.custom_tjy_canteen and resolve(site.name, sites, [w], choices.get(w.name, []))[0])
    ]


def task_order(row, today):
    overdue = row["deadline"] and row["date"] and row["date"] < today
    return (0 if row["priority"] <= 3 else 1 if overdue else 2, row["priority"], row["date"], row["title"])


class WorkQueue:
    def __init__(self, today):
        self.today = today
        self.user = frappe.session.user
        self.roles = common.roles()
        self.rows = {}
        self.kitchen_holds = {}

    def add(
        self,
        key,
        title,
        action,
        *,
        detail="",
        group="kitchen",
        date=None,
        waiting=False,
        waiting_for="",
        context=None,
        priority=30,
        deadline=False,
        alert=False,
        blocked=False,
    ):
        dt = (action or {}).get("doctype")
        if dt in (common.SAMPLE, common.FINDING, common.COMPANION, SAFETY, DIET_HANDOVER, OPINION):
            group = "safety"
        elif dt in (common.WEEK, "Tongjianyun Meal Publication") and group == "kitchen":
            group = "schedule"
        elif dt == FEEDBACK:
            group = "school"
        elif dt == common.TERM:
            group = "setup"
        elif dt in (common.STATEMENT, common.VOUCHER):
            group = "accounts"
        row = dict(
            alert=bool(alert or group == "safety"),
            title=title,
            action=action,
            date=str(date or ""),
            detail=detail,
            group=group,
            waiting=bool(waiting or blocked),
            blocked=bool(blocked),
            waiting_for=waiting_for if waiting or blocked else "",
            context=context,
            priority=priority,
            deadline=deadline,
        )
        self.rows.setdefault(key, row)

    def result(self):
        rows = sorted(self.rows.values(), key=lambda row: task_order(row, self.today))
        return dict(
            todos=[r for r in rows if not r["waiting"]],
            waiting=[r for r in rows if r["waiting"]],
            roles=role_labels(self.roles),
        )


def purchasing_setup_tasks(q, site):
    scope = {"company": site.company, "canteen": site.name, "docstatus": 0}
    for dt, filters, fields in (
        (common.POLICY, {}, ["policy_name", "from_date", "to_date"]),
        (common.DISPATCH, {}, ["material_request", "needed_by"]),
    ):
        can_submit = frappe.has_permission(dt, "submit")
        if not can_submit:
            filters["owner"] = q.user
        drafts = visible(dt, {**scope, **filters}, ["name", "owner", *fields])
        for row in drafts:
            review = can_submit and frappe.has_permission(dt, "submit", doc=row.name)
            if not review and row.owner != q.user:
                continue
            if dt == common.POLICY:
                title = "审核食堂采购与结算规则" if review else "食堂采购规则待审核"
                label = "审核规则" if review else "查看规则"
                date = row.from_date
                detail = f"{row.policy_name} · {date} 至 {row.to_date}"
            else:
                title = "审核采购申请下发单" if review else "采购申请待审核下发"
                label = "审核下发" if review else "查看下发单"
                date = row.needed_by
                detail = f"采购申请 {row.material_request} · 提交后交给采购经办人"
            q.add((dt, row.name), title, form(dt, row.name, label), group="buying",
                  waiting=not review, waiting_for="等采购审核", detail=detail, date=date, priority=12)


def _waiting_for_buyer(lines, dispatches, user):
    """Follow the assignment for this delivery date. Leave unassigned work with the existing handlers."""
    requests = {item.material_request for item, _ in lines}
    owners = {d.material_request: d.assigned_to for d in dispatches if d.material_request in requests}
    if not requests or not requests.issubset(owners) or not all(owners.values()) or user in owners.values():
        return False
    return all(frappe.get_cached_value("User", buyer, "enabled")
               and frappe.has_permission(common.DELIVERY, "create", user=buyer)
               for buyer in set(owners.values()))


def mobile_request_tasks(q, site):
    """Include standalone on-site requests even if there is no published menu."""
    from tongjianyun.canteen_ops import request_board as board
    from tongjianyun.tongjianyun_mobile import access as mobile
    from tongjianyun.tongjianyun_mobile.stock import verified_request_sites

    rows = visible(board.MR, dict(company=site.company, material_request_type="Purchase", docstatus=0,
                                   custom_meal_superseded_by=("is", "not set")))
    if not rows or not frappe.db.table_exists(mobile.DT):
        return
    refs = frappe.get_all(mobile.DT, filters=dict(company=site.company, canteen=site.name,
        kind="request", record_type=board.MR, reference=["in", [r.name for r in rows]]), pluck="reference")
    drafts = {name: frappe.get_doc(board.MR, name) for name in set(refs)}
    for name, location in verified_request_sites(drafts).items():
        doc = drafts[name]
        if location != site.name or not doc.has_permission("read"):
            continue
        own = doc.owner == q.user
        if not own and not board._mobile_review_job(doc, location):
            continue
        q.add((board.MR, name), "现场申购待复核" if own else "复核现场申购",
              dict(kind="list", doctype=board.MR, open_request=name, label="查看申请" if own else "复核申购"),
              group="buying", waiting=own, waiting_for="等其他审核员复核", date=doc.schedule_date,
              priority=10, detail=f"{name} · {len(doc.items)} 行食材 · 独立于周食谱采购")


def buying_tasks(q, site, weeks):
    mobile_request_tasks(q, site)
    names = [w.name for w in weeks if w.docstatus == 1]
    if not names:
        return
    managers = bool(q.roles & {"System Manager", "Purchase Manager"}) or can_manage(site.company)
    buyers = managers or "采购经办员" in q.roles
    mr = "Material Request"
    po = "Purchase Order"
    if frappe.has_permission(mr, "read"):
        candidates = visible(
            mr,
            {
                "company": site.company,
                "docstatus": 0,
                "material_request_type": "Purchase",
                "custom_meal_superseded_by": ("is", "not set"),
                "custom_tjy_request_review": ("is", "not set"),
            },
            ["name", "owner", "schedule_date"],
        )
        sources = {w.material_request for w in weeks if w.docstatus == 1 and w.material_request}
        if candidates:
            plans = frappe.get_all(
                "Production Plan",
                filters={"custom_meal_week": ("in", names), "company": site.company},
                pluck="name",
            )
            if plans:
                sources.update(
                    frappe.get_all(
                        "Material Request Item",
                        filters={
                            "parenttype": mr,
                            "parent": ("in", [r.name for r in candidates]),
                            "production_plan": ("in", plans),
                        },
                        pluck="parent",
                    )
                )
        for row in candidates:
            own = row.owner == q.user
            if (
                row.name not in sources
                or not (own or managers)
                or not frappe.has_permission(mr, "read" if own else "submit", doc=row.name)
            ):
                continue
            doc = frappe.get_doc(mr, row.name)
            items = [
                (i.item_name or i.item_code, f"{flt(i.qty):g} {frappe._(i.uom or '')}") for i in doc.items
            ]
            q.add(
                (mr, row.name),
                "食材采购申请待审核" if own else "审核并下发食材采购申请",
                form(mr, row.name, "查看申请" if own else "审核并下发"),
                group="buying",
                waiting=own,
                waiting_for="等采购审核",
                date=row.schedule_date,
                priority=10,
                detail=f"{row.name} · {len(items)} 行采购明细",
                context={"title": "申请明细预览", "rows": items[:4]},
            )
    from tongjianyun.canteen_ops import purchasing

    dispatches = visible(common.DISPATCH, {"canteen": site.name, "company": site.company, "docstatus": 1},
                         ["material_request", "assigned_to"])
    requests = {row.material_request for row in dispatches if row.material_request}
    assigned_requests = {row.material_request for row in dispatches if row.assigned_to == q.user}
    inquiries = purchasing.request_quotations(site.company, requests)
    for row in inquiries:
        if row.docstatus:
            continue
        can_submit = frappe.has_permission(purchasing.RFQ, "submit", doc=row.name)
        if can_submit or row.owner == q.user:
            q.add(
                (purchasing.RFQ, row.name), "审核食材询价单" if can_submit else "食材询价待审核",
                form(purchasing.RFQ, row.name, "审核询价单" if can_submit else "查看询价单"),
                group="buying", waiting=not can_submit, waiting_for="等询价审核", date=row.transaction_date, priority=11,
                detail=f"{row.name} · 核对采购明细和询价供应商",
            )
    submitted_inquiries = [row.name for row in inquiries if row.docstatus == 1]
    if submitted_inquiries and frappe.has_permission(purchasing.QUOTE, "submit"):
        parents = purchasing.native_parents("Supplier Quotation Item", "request_for_quotation", submitted_inquiries,
                                            purchasing.QUOTE)
        from tongjianyun.canteen_ops.quotation_review import returned
        back = returned(parents)
        for row in visible(purchasing.QUOTE, {"company": site.company, "docstatus": 0, "name": ("in", parents)},
                           ["name", "supplier", "transaction_date"]) if parents else []:
            if frappe.has_permission(purchasing.QUOTE, "submit", doc=row.name):
                q.add(
                    (purchasing.QUOTE, row.name), "等待供应商重报" if row.name in back else "核对供应商食材报价",
                    form(purchasing.QUOTE, row.name, "查看退回意见" if row.name in back else "审核供应商报价"),
                    waiting=row.name in back, waiting_for="等供应商重新报送",
                    group="buying", date=row.transaction_date, priority=11, detail=f"{row.supplier} · {row.name}",
                )
    if not common.restricted_supplier() and frappe.has_permission(common.DELIVERY, "create"):
        from frappe.utils import now_datetime
        from tongjianyun.canteen_ops import supplier_progress
        rule = supplier_progress.policy(site.name)
        now = now_datetime()
        # Include the first shipment as well as subsequent delivery dates.
        batches = visible(common.DELIVERY, {"company": site.company, "canteen": site.name, "docstatus": ("<", 2)},
                          ["name", "purchase_order", "progress", "docstatus", "expected_on", "creation",
                           "resolved_issue_key"])
        shipped = {b.purchase_order for b in batches if b.docstatus == 1}
        pending = {}
        for b in batches:
            if not b.docstatus and b.progress != "拒接":
                pending.setdefault(b.purchase_order, {})[b.name] = b
        refused = {b.purchase_order for b in batches if b.progress == "拒接" and not b.resolved_issue_key
                   and frappe.has_permission(common.DELIVERY, "read", doc=b.name)}
        orders = visible(po, {"company": site.company, "custom_meal_week": ("in", names), "docstatus": 1,
                              "per_received": ("<", 100), "status": ("not in", list(purchasing.FINAL_ORDER_STATES))},
                         ["name", "supplier", "schedule_date", "owner"])
        for row in orders:
            if not buyers and row.owner != q.user and not assigned_requests:
                continue
            if not frappe.has_permission(po, "read", doc=row.name):
                continue
            doc = frappe.get_doc(po, row.name)
            if not managers and row.owner != q.user and not any(i.material_request in assigned_requests for i in doc.items):
                continue
            if purchasing.order_site(doc, strict=False) != site.name:
                continue
            drafts = pending.get(row.name, {})
            current, remaining = purchasing.dispatch_balance(
                list(purchasing.remaining_delivery_items(doc)), row.schedule_date, drafts
            )
            batch = drafts.get(current)
            if batch:
                if not frappe.has_permission(common.DELIVERY, "read", doc=batch.name):
                    continue
                late = supplier_progress.delayed(batch, supplier_progress.deadlines(batch, rule), now)
                status = supplier_progress.handoff(batch.progress)
                waiting_for = "等供应商接单" if batch.progress == "待接单" else "等供应商备货发货"
                q.add((common.DELIVERY, batch.name), late or waiting_for, form(common.DELIVERY, batch.name, "查看批次"),
                      group="buying", date=batch.expected_on, deadline=True, priority=8 if late else 14,
                      alert=bool(late), waiting=not late, waiting_for=waiting_for,
                      detail=f"{batch.name} · {status['label'] if status else batch.progress} · 预计 {batch.expected_on} 到货")
                continue
            if remaining:
                expected, lines = purchasing.next_delivery(remaining, row.schedule_date)
                waiting = _waiting_for_buyer(lines, dispatches, q.user)
                title = "安排下一批配送" if row.name in shipped else "安排首批配送"
                if drafts and row.name in shipped:
                    title = "安排缺口补送"
                if row.name in refused:
                    title = "重新安排配送"
                title = ("等待采购员" if waiting else "") + title
                q.add((po, row.name), ("供应商拒接，" if row.name in refused else "") + title,
                      form(po, row.name, "查看订单" if waiting else "安排配送"), group="buying",
                      waiting=waiting, waiting_for="等采购员安排配送", date=expected, deadline=True, priority=10,
                      alert=row.name in refused,
                      detail=f"{row.name} · {row.supplier} · {expected} 需送 {len(lines)} 行，共余 {len(remaining)} 行",
                      context={"title": "本批待配送明细", "rows": [
                          (item.item_name or item.item_code, f"{qty.normalize():f} {frappe._(item.uom or '')}")
                          for item, qty in lines[:4]
                      ]})
    for row in visible(
        po,
        {"company": site.company, "custom_meal_week": ("in", names), "docstatus": 0},
        ["name", "owner", "supplier", "schedule_date"],
    ):
        if not buyers and row.owner != q.user and not assigned_requests:
            continue
        doc = frappe.get_doc(po, row.name)
        if not frappe.has_permission(ptype="read", doc=doc):
            continue
        confirmed = (frappe.parse_json(doc.custom_meal_quote_snapshot or "{}") or {}).get(
            "confirmed"
        ) is True
        quoted = doc.items and all(i.supplier_quotation for i in doc.items)
        own = doc.owner == q.user
        sources = {line.material_request for line in doc.items}
        assigned = bool(sources and sources <= assigned_requests)
        if not buyers and not own and not (confirmed and assigned):
            continue
        if confirmed and sources and sources <= requests:
            step = purchasing.pending_price_review(doc, site.name)
            if step:
                prepare = not step["draft_exists"] and step.get("can_create") and (assigned or own or managers)
                approve = step.get("can_submit")
                if prepare or approve or own or assigned:
                    action = (form(common.PRICE, step["draft"], "审核价格") if approve else
                              form(po, row.name, "填写价格复核" if prepare else "查看进度"))
                    q.add((po, row.name), "审核采购价格" if approve else "填写采购价格复核" if prepare else "等待采购价格复核",
                          action, group="buying", waiting=not (prepare or approve), waiting_for="等采购价格复核", date=row.schedule_date,
                          priority=12, detail=f"{row.name} · {step['reason']}")
                continue
        if confirmed:
            label, title = "审核订单", "审核采购订单"
            waiting_for = "等采购审核"
            actionable = managers and frappe.has_permission(ptype="submit", doc=doc)
        elif quoted:
            label, title = "核对报价", "等待采购主管确认报价" if own else "确认供应商报价"
            waiting_for = "等报价确认"
            actionable = managers and not own and frappe.has_permission(ptype="write", doc=doc)
        else:
            from tongjianyun.meal_order_quotation import status as invitation_status

            invitation = invitation_status(doc.name)
            received = bool(invitation.get("source_quotes")) or any(
                quote.usable for quote in invitation.get("quotes", [])
            )
            if not own and not (managers and received):
                continue
            can_read_quotes = received or not invitation.get("needs_buyer")
            awaiting = invitation.get("submitted") and not invitation.get("outdated") and not received
            title = "等待供应商报价" if awaiting else "应用供应商报价" if received else "跟进采购订单报价"
            if own and not can_read_quotes:
                title = "待采购主管跟进报价"
            label = "应用供应商报价" if received else "办理报价"
            waiting_for = "等供应商" if awaiting else "等采购跟进"
            actionable = not awaiting and buyers and can_read_quotes and frappe.has_permission(ptype="write", doc=doc)
        if actionable or own:
            q.add(
                (po, row.name),
                title,
                form(po, row.name, label if actionable else "查看进度"),
                group="buying",
                waiting=not actionable,
                waiting_for=waiting_for,
                date=row.schedule_date,
                priority=12,
                detail=f"{doc.supplier_name or row.supplier} · {row.name}",
                context={
                    "title": "订单明细预览",
                    "rows": [
                        (i.item_name or i.item_code, f"{flt(i.qty):g} {frappe._(i.uom or '')}")
                        for i in doc.items[:4]
                    ],
                },
            )


def order_task(q, day, hold):
    date = getdate(hold["date"])
    target = hold["day_name"] or day.name
    if day and hold["previous"] and str(day.meal_date) == str(q.today):
        q.kitchen_holds[day.name] = hold
    q.add(
        ("close-order", target), f"核对{date.month}月{date.day}日厨房日结" if hold["previous"] else "核对后续厨房流水",
        form(common.DAY, target, "核对日结" if hold["previous"] else "查看流水", view="close" if hold["previous"] else "ledger"),
        group="stock", detail=hold["message"], date=date, deadline=True, priority=2, alert=True,
    )


def expiring_stock(q, site):
    from tongjianyun.canteen_ops import reports

    report = "Tongjianyun Canteen Inventory Batches"
    if not frappe.has_permission("Report", "read", doc=report) or not frappe.get_doc("Report", report).is_permitted():
        return
    filters = dict(company=site.company, canteen=site.name, expires_on=str(q.today))
    try:
        rows = reports.run("Canteen Inventory Batches", filters)[1]
    except frappe.PermissionError:
        return
    if rows:
        q.add(
            ("expires", site.name), f"今日到期库存 · {len(rows)} 条批次明细",
            dict(kind="report", report=report, filters=filters, label="核对批次"),
            group="stock", date=q.today, priority=3, alert=True,
            detail="按仓库核对批号、实存和去向。账面数量不代表实盘可用数量。",
        )


def stock_tasks(q, site, weeks):
    names = [w.name for w in weeks if w.docstatus == 1]
    if not names:
        return
    dt = "Stock Entry"
    drafts = visible(
        dt,
        {
            "company": site.company,
            "docstatus": 0,
            "custom_meal_week": ("in", names),
            "custom_meal_action": ("in", ["领用", "耗用"]),
            "custom_meal_kitchen_day": ("is", "set"),
        },
        [
            "name",
            "owner",
            "custom_meal_action",
            "custom_meal_kitchen_day",
            "custom_meal_week",
            "posting_date",
        ],
    )
    for r in drafts:
        own = r.owner == q.user
        if not own and not q.roles.intersection(meal_kitchen.MANAGER_ROLES):
            continue
        day = r.custom_meal_kitchen_day
        if (
            not frappe.has_permission(common.WEEK, "read", doc=r.custom_meal_week)
            or not frappe.has_permission(common.DAY, "read", doc=day)
            or not frappe.has_permission(dt, "read" if own else "submit", doc=r.name)
        ):
            continue
        origin = frappe.db.get_value(
            common.DAY, day, ["name", "docstatus", "company", "meal_week", "meal_date", "kitchen_warehouse"], as_dict=True,
        )
        if (
            not origin
            or origin.docstatus
            or (origin.company, origin.meal_week) != (site.company, r.custom_meal_week)
        ):
            continue
        issue = r.custom_meal_action == "领用"
        if origin.kitchen_warehouse:
            hold = meal_kitchen.execution_hold(origin, advance_prep=getdate(r.posting_date) < getdate(origin.meal_date))
            if hold:
                order_task(q, origin, hold)
                q.add((dt, r.name), "厨房" + r.custom_meal_action + "暂缓复核",
                      form(common.DAY, day, "查看办理条件", view="prep" if issue else "ledger"),
                      detail=f"{r.name} · {hold['message']}", date=origin.meal_date,
                      group="stock", blocked=True, waiting_for="前置未完成", priority=15)
                continue
        action = form(
            common.DAY,
            day,
            "查看进度" if own else "核对调拨" if issue else "核对耗用",
            view="prep" if issue else "ledger",
            entry=r.name,
            operation=r.custom_meal_action,
        )
        q.add(
            (dt, r.name),
            "审核厨房领用" if issue else "审核食材耗用",
            action,
            detail=r.name,
            group="stock",
            waiting=own,
            waiting_for="等库存主管",
            priority=14,
            date=r.posting_date,
            context={
                "title": "库存单据",
                "rows": [
                    ("业务", r.custom_meal_action),
                    ("业务日期", str(r.posting_date)),
                    ("单号", r.name),
                ],
            },
        )


def receipt_tasks(q, site):
    dt = common.RECEIVING
    for r in visible(
        dt,
        {"company": site.company, "canteen": site.name, "docstatus": 0},
        ["name", "inspector", "supplier", "delivery", "arrived_at"],
    ):
        own = r.inspector == q.user
        doc = frappe.get_doc(dt, r.name)
        if not frappe.has_permission(ptype="read", doc=doc):
            continue
        writable = frappe.has_permission(ptype="write", doc=doc)
        reviewer = frappe.has_permission(ptype="submit", doc=doc)
        if not own and not reviewer and not writable:
            continue
        if getdate(r.arrived_at) > getdate(q.today):
            continue
        doc.onload()
        inspection = (doc.get_onload() or {}).get("inspection", {})
        policy = inspection.get("policy") or {}
        pending = issues = unchecked = 0
        for i in doc.items:
            accepted, rejected, expected = flt(i.accepted_qty), flt(i.rejected_qty), flt(i.expected_qty)
            reason = (i.reason or "").strip()
            registered = (
                min(accepted, rejected) >= 0
                and accepted + rejected <= expected + 1e-9
                and (abs(accepted - expected) < 1e-9 or reason not in ("", "待现场核对"))
            )
            pending += not registered
            details = inspection["by_line"].get(i.delivery_item, {})
            issues += bool(
                i.delivery_note_exception
                or details.get("issues")
                or (
                    "issues" not in details
                    and i.evidence_status not in (None, "", "已核对", "票证齐全，待人工核实")
                )
            )
            covered = (
                doc.verified_delivery_note in (details.get("notes_covering_all_rules") or [])
                and not i.delivery_note_exception
            )
            if accepted > 0 and not i.evidence_verified and not covered:
                unchecked += 1
        ready = (
            bool(doc.items)
            and not pending
            and not issues
            and not unchecked
            and bool(policy)
            and (not policy.get("require_photo") or doc.photo)
            and (not policy.get("require_location") or doc.position)
        )
        independent = needs_independent_receipt(policy.get("require_dual_review")) and own
        wait = bool(ready and own and (independent or not reviewer))
        if not (
            wait
            or ready
            and reviewer
            and not independent
            or not ready
            and writable
            and (own or not r.inspector)
        ):
            continue
        label = "查看验收" if wait else "复核入库" if ready else "继续验收"
        q.add(
            (dt, r.name),
            "复核到货验收" if ready else "核对到货验收",
            form(dt, r.name, label),
            detail=f"{r.delivery} · {r.supplier} · {len(doc.items)} 行配送明细",
            group="stock",
            waiting=wait,
            waiting_for="等库存主管",
            priority=8,
            date=get_datetime(r.arrived_at).date(),
            context={
                "title": "本次验收",
                "rows": [
                    ("验收单", r.name),
                    ("配送明细", f"{len(doc.items)} 行"),
                    ("待填数量", f"{pending} 行"),
                    ("票证异常", f"{issues} 行"),
                ],
            },
        )


def can_start_prep(q):
    return (bool(q.roles & {"Stock User", "厨房经办员"}) and not q.roles.intersection(meal_kitchen.MANAGER_ROLES)
            and frappe.has_permission("Stock Entry", "create"))


def sample_disposals(q, site):
    """Keep expired, undisposed samples visible even when their service week is closed."""
    if not frappe.has_permission(common.SAMPLE, "write"):
        return
    from frappe.utils import now_datetime

    now = now_datetime()
    rows = visible(common.SAMPLE, {
        "company": site.company, "canteen": site.name, "docstatus": 1,
        "disposed_at": ("is", "not set"), "dispose_after": ("<=", now),
    }, ("name", "meal_date", "meal_type", "dispose_after"))
    for row in rows:
        if not row.dispose_after or get_datetime(row.dispose_after) > now:
            continue
        if not frappe.has_permission(common.SAMPLE, "write", doc=row.name):
            continue
        due = get_datetime(row.dispose_after)
        q.add((common.SAMPLE, row.name), f"{row.meal_date} {row.meal_type}留样待处置",
              form(common.SAMPLE, row.name, "核对处置"), group="safety", priority=8,
              date=due.date(), deadline=True, detail=f"{row.name} · {due:%m-%d %H:%M} 到期，核对后登记处置说明")


def kitchen_tasks(q, site, weeks):
    from tongjianyun.canteen_ops.safety import sample_scope_dishes

    names = [w.name for w in weeks if w.docstatus == 1]
    if not names:
        return
    kitchen_role = bool(q.roles.intersection({"Stock User", "厨房经办员", *meal_kitchen.MANAGER_ROLES}))
    can_sample = frappe.has_permission(common.SAMPLE, "create")
    if not kitchen_role and not can_sample:
        return
    days = visible(
        common.DAY,
        {"meal_week": ("in", names), "company": site.company, "meal_date": ("<=", q.today) if kitchen_role else q.today, "docstatus": 0},
    )
    for r in days:
        day = frappe.get_doc(common.DAY, r.name)
        if not frappe.has_permission(ptype="read", doc=day) or not frappe.has_permission(
            common.WEEK, "read", doc=day.meal_week
        ):
            continue
        is_today = getdate(day.meal_date) == getdate(q.today)
        if is_today and can_sample:
            week = frappe.get_doc(common.WEEK, day.meal_week)
            existing = frappe.get_all(
                common.SAMPLE,
                filters={"meal_day": day.name, "docstatus": ("<", 2)},
                fields=["meal_type", "dish"],
            )
            for m in day.meals:
                if not m.actual_confirmed or not m.actual_headcount:
                    continue
                needed = sample_scope_dishes(day, week, m.meal_type) - {
                    x.dish for x in existing if x.meal_type == m.meal_type
                }
                if (
                    needed
                    and frappe.has_permission("BOM", "read")
                    and frappe.has_permission("Production Plan", "read")
                ):
                    q.add(
                        ("sample", day.name, m.meal_type),
                        m.meal_type + "成品留样",
                        dict(kind="sample", label="去留样", day=day.name, slot=m.meal_type),
                        detail=f"{len(needed)} 道成品待登记",
                        date=q.today,
                        priority=18,
                    )
        if not kitchen_role:
            continue
        writable = frappe.has_permission(ptype="write", doc=day)
        # A day opened by another clerk still belongs in the kitchen team's queue.
        # Keep supervisors available for independent review.
        can_record = writable and (
            day.owner == q.user or (
                q.roles.intersection({"Stock User", "厨房经办员"})
                and not q.roles.intersection(meal_kitchen.MANAGER_ROLES)
            )
        )
        pending_meal = next((m for m in day.meals if not m.actual_confirmed), None)
        if pending_meal:
            if is_today and getattr(day, "kitchen_warehouse", None):
                hold = meal_kitchen.execution_hold(day)
                if hold:
                    order_task(q, day, hold)
                    continue
            if (is_today and day.items and can_record and can_start_prep(q)
                    and not frappe.db.exists("Stock Entry", {"custom_meal_kitchen_day": day.name, "docstatus": ("<", 2)})):
                q.add(("prep", day.name), "核对今日厨房备料", form(common.DAY, day.name, "领用备料", view="prep"),
                      detail=f"{day.name} · 核对当日领用数量", date=day.meal_date, priority=16)
            if not is_today and can_record:
                q.add(
                    ("meals", day.name), "补齐实际供餐人数",
                    form(common.DAY, day.name, "登记餐次", view="meals", slot=pending_meal.meal_type),
                    detail=day.name, date=day.meal_date, deadline=True, priority=16,
                )
            continue
        try:
            ledger = meal_kitchen.get_kitchen_ledger(day.name)
        except frappe.PermissionError:
            continue
        except frappe.ValidationError:
            if writable:
                q.add(
                    ("ledger", day.name),
                    "核对厨房库存流水",
                    form(common.DAY, day.name, "查看流水", view="ledger"),
                    detail=day.name,
                    date=day.meal_date, deadline=True,
                    priority=16,
                )
            continue
        if ledger.get("stock_hold"):
            order_task(q, day, ledger["stock_hold"])
            continue
        evidence = ledger.get("evidence") or {}
        if evidence.get("blockers"):
            can_fix = can_sample and evidence.get("missing") and evidence.get("required")
            q.add(("evidence", day.name), "核对日结留样与整改",
                  form(common.DAY, day.name, "查看日结清单", view="close"),
                  group="safety", detail=" ".join(evidence["blockers"]),
                  date=day.meal_date, deadline=True, waiting=not can_fix,
                  waiting_for="等待厨房或食安员", priority=18)
        step = ledger["pending_stock_step"]
        if step and can_record and frappe.has_permission("Stock Entry", "create"):
            issue = step == "领用"
            q.add(
                ("stock-step", day.name), "核对厨房领用" if issue else "登记食材实际耗用",
                form(common.DAY, day.name, "核对领用" if issue else "登记耗用", view="prep" if issue else "ledger", operation=step),
                detail=f"{day.name} · 五餐人数已确认", date=day.meal_date, deadline=True, priority=17,
            )
        if (
            not step and not ledger["has_drafts"] and ledger["carry_required"]
            and not ledger["carry_confirmation_current"]
            and can_record
        ):
            q.add(
                ("count", day.name),
                "清点厨房余料",
                form(common.DAY, day.name, "去盘点", view="ledger"),
                detail=day.name,
                date=day.meal_date, deadline=True,
                priority=19,
            )
        hold = ledger["day_close_workflow"]
        if ledger["can_close"] or hold:
            own = q.user in (day.owner, ledger["carry_reviewer"])
            if own or (q.roles.intersection(meal_kitchen.MANAGER_ROLES) and frappe.has_permission(ptype="submit", doc=day)):
                q.add(
                    ("close", day.name),
                    "日结等待周流程" if hold else "复核厨房日结",
                    form(common.DAY, day.name, "查看进度" if own or hold else "复核日结", view="close"),
                    detail=f"{day.name} · {hold['message']}" if hold else day.name,
                    waiting=bool(own or hold),
                    waiting_for="等供餐流程处理" if hold else "等库存主管",
                    date=day.meal_date, deadline=True,
                    priority=20,
                )


def weekly_kitchen_tasks(q, weeks):
    from tongjianyun.canteen_ops.service_calendar import confirmed_suspension_dates, effective_dates

    if not q.roles.intersection(meal_kitchen.MANAGER_ROLES):
        return
    today = getdate(q.today)
    candidates = [week.name for week in weeks if week.docstatus == 1 and not week.kitchen_reconciled
                  and getdate(week.week_start) <= today]
    eligible = visible(common.WEEK, {"name": ("in", candidates)}) if candidates else []
    if not eligible:
        return
    closed = {}
    for day in visible(common.DAY, {"meal_week": ("in", [row.name for row in eligible]), "docstatus": 1},
                       ["meal_week", "meal_date"]):
        closed.setdefault(day.meal_week, set()).add(getdate(day.meal_date))
    for row in eligible:
        week = frappe.get_doc(common.WEEK, row.name)
        dates = effective_dates(week)
        if dates:
            if max(dates) > today or not dates.issubset(closed.get(row.name, set())):
                continue
            progress = f"{len(dates)} 个供餐日已日结"
        else:
            stopped = confirmed_suspension_dates(week)
            if not stopped or max(stopped) > today:
                continue
            progress = "本周各餐均已确认停供"
        q.add(("kitchen-week", row.name), "复核厨房周核销", form(common.WEEK, row.name, "打开周食谱"),
              date=week.week_start, priority=18,
              detail=f"{week.week_start} 起 · {progress} · 从「厨房执行」核对并办理周核销")


def portal_gaps(inquiries):
    from tongjianyun.canteen_ops.quote_channels import gaps
    return gaps(inquiries)


def dispatch_followups(q, site, assigned):
    """Use the same stage as the purchase request. Never send buyers back to a finished step."""
    from frappe.utils import get_datetime, now_datetime
    from tongjianyun.canteen_ops import inquiry_board as ib, request_progress as rp

    names = [r.reference_name for r in assigned if r.reference_type == common.DISPATCH and r.reference_name]
    if not names:
        return
    dispatches = visible(common.DISPATCH, {
        "company": site.company, "canteen": site.name, "name": ("in", names),
        "docstatus": 1, "assigned_to": q.user,
    }, ["name", "material_request"])
    refs = {d.material_request: d.name for d in dispatches}
    if not refs:
        return
    requests = visible(rp.MR, {
        "name": ("in", list(refs)), "company": site.company, "docstatus": 1,
        "material_request_type": "Purchase", "per_ordered": ("<", 100), "status": ("!=", "Stopped"),
        "custom_meal_superseded_by": ("is", "not set"),
    }, rp.REQUEST_FIELDS)
    stages = rp._progress(requests)
    linked = [p["links"]["inquiry"] for p in stages if p["links"]["inquiry"]]
    rfqs = {d.name: d for d in visible(rp.RFQ, {"name": ("in", linked), "company": site.company},
                                      ["name", ib.CUTOFF, ib.CLOSED, ib.AWARD])} if linked else {}
    gaps = portal_gaps(rfqs)
    for stage in stages:
        if stage["group"] != "active":
            continue
        request = stage["name"]
        q.rows.pop(("purchase-followup", request), None)
        links, action = stage["links"], stage["action"]
        rfq = rfqs.get(links["inquiry"])
        due = stage["schedule_date"]
        waiting, target = not action, stage["role"]
        next_step, alert = stage["next_step"], False
        title = stage["next_step"] if action else stage["stage"]
        detail = f'{request} · {stage["pending_rows"]} 行待下单'
        route = form(rp.MR, request, "办理采购" if action else "查看进度")
        if stage["stage"] == "等待供应商报价" and rfq:
            cutoff = rfq.get(ib.CUTOFF)
            closed = rfq.get(ib.CLOSED) or rfq.get(ib.AWARD)
            overdue = cutoff and get_datetime(cutoff) < now_datetime()
            waiting = not (closed or overdue or (due and str(due) <= q.today))
            target = "等供应商报价"
            title = ("核对询价结果" if closed else "报价已截止，跟进询价" if overdue else
                     "等待供应商报价" if waiting else "需用日期已到，跟进报价")
            if cutoff:
                due = min(getdate(cutoff), getdate(due)) if due else getdate(cutoff)
                detail += f" · 报价截止 {str(cutoff)[:16]}"
            if gaps.get(rfq.name) and not closed:
                detail += f" · {gaps[rfq.name]} 家缺少门户或可发送的邮件邀请，请核对报价渠道"
                alert = True
                next_step = "核对供应商门户和邀请邮箱，或与供应商确认线下报价渠道"
                if waiting:
                    title, waiting = "核对供应商报价渠道", False
            if not waiting:
                target = "采购经办员"
                if not alert:
                    next_step = "核对已收报价及截止时间，决定评审或重新询价"
                alert = alert or not closed
            route = form(rp.RFQ, rfq.name, "跟进报价")
        elif action in ("inquiry", "review_inquiry") and rfq:
            route = form(rp.RFQ, rfq.name, "查看询价")
        elif action == "review_quote" and links["quote"]:
            route = form(rp.QUOTE, links["quote"], "审核报价")
        elif action == "draft_order" and links["order"]:
            route = form(rp.PO, links["order"], "查看订单")
        elif not action and (rp.PO, links["order"]) in q.rows:
            continue
        key = (route["doctype"], route["name"])
        q.add(key, title, route, group="buying", date=due, deadline=bool(due), priority=15,
              waiting=waiting, waiting_for=target, detail=detail, alert=alert,
              context={"rows": [("办理环节", stage["stage"]), ("下一步", next_step),
                                ("负责岗位", target or stage["role"])]})


def personal_drafts(q, site):
    from tongjianyun.canteen_ops.navigation import GROUPS

    names = {dt: label for _, _, rows in GROUPS for kind, dt, label, _ in rows if kind == "DocType"}
    # Dispatch is opened from a purchase request and has no standalone sidebar entry.
    names[common.DISPATCH] = "采购申请下发"
    # Open documents owned by the operator, and explicit native assignments in this canteen.
    scoped = {
        dt for dt in names if frappe.get_meta(dt).has_field("canteen") and frappe.has_permission(dt, "read")
    }
    assigned = (
        visible(
            "ToDo",
            {"allocated_to": q.user, "status": "Open", "reference_type": ("in", list(scoped))},
            ["reference_type", "reference_name", "date"],
        )
        if scoped
        else []
    )
    dispatch_followups(q, site, assigned)
    for r in assigned:
        if not r.reference_name or r.reference_type in (common.FINDING, common.TASK, common.RECEIVING):
            continue
        doc = (
            frappe.get_doc(r.reference_type, r.reference_name)
            if frappe.db.exists(r.reference_type, r.reference_name)
            else None
        )
        if not doc or doc.canteen != site.name or not frappe.has_permission(ptype="read", doc=doc):
            continue
        if doc.doctype == common.DISPATCH and doc.docstatus:
            continue
        if not doc.docstatus and frappe.has_permission(ptype="write", doc=doc):
            q.add(
                (doc.doctype, doc.name),
                "办理" + names[doc.doctype],
                form(doc.doctype, doc.name, "去办理"),
                date=r.date,
                deadline=bool(r.date),
                detail=doc.name,
                priority=20,
            )
    if OPINION in scoped and frappe.has_permission(OPINION, "submit"):
        for opinion in visible(OPINION, {"company": site.company, "canteen": site.name, "docstatus": 0},
                               ["name", "service_date", "category", "complaint_id"]):
            if frappe.has_permission(OPINION, "write", doc=opinion.name) and frappe.has_permission(OPINION, "submit", doc=opinion.name):
                q.add((OPINION, opinion.name), "办理家长投诉" if opinion.complaint_id else "答复家长膳食意见", form(OPINION, opinion.name, "办理答复"),
                      date=opinion.service_date, detail=f"{opinion.service_date} · {opinion.category} · {opinion.name}", priority=16)
    for dt in (FEEDBACK, SAFETY, DIET_HANDOVER, HANDOVER, common.COMPANION, common.SAMPLE):
        if dt not in scoped:
            continue
        for r in visible(dt, {"canteen": site.name, "owner": q.user, "docstatus": 0}, ["name", "creation"]):
            if frappe.has_permission(dt, "write", doc=r.name):
                q.add(
                    (dt, r.name),
                    "继续填写" + names[dt],
                    form(dt, r.name, "继续填写"),
                    detail=r.name,
                    date=getdate(r.creation),
                    priority=35,
                )


def deliveries_with_receipts(site, delivery_names, docstatus):
    if not delivery_names:
        return set()
    # The caller has already scoped the delivery list to the user's visible batches.
    return set(frappe.get_all(
        common.RECEIVING,
        filters={"company": site.company, "canteen": site.name, "delivery": ("in", delivery_names), "docstatus": docstatus},
        pluck="delivery",
    ))


def settlement_tasks(q, site):
    from tongjianyun.canteen_ops.reconciliation_tasks import add_to_queue, invoice_tasks

    add_to_queue(q, site)
    invoice_tasks(q, site)
    supplier = common.restricted_supplier()
    scope = {"company": site.company, "canteen": site.name, "docstatus": 0}
    if supplier:
        batches = visible(common.DELIVERY, {**scope, "docstatus": ("<", 2),
                          "progress": ("in", ["待接单", "已接单", "备货", "分拣", "配送", "到货"])},
                          ["name", "progress", "expected_on", "docstatus"])
        arrived = [r.name for r in batches if r.progress == "到货" and r.docstatus == 1]
        received = deliveries_with_receipts(site, arrived, 1)
        for row in batches:
            waiting = row.progress == "到货"
            if row.name in received or not frappe.has_permission(common.DELIVERY, "read" if waiting else "write", doc=row.name):
                continue
            if (row.docstatus == 1) != (row.progress in ("配送", "到货")):
                continue
            title, label = {
                "待接单": ("核对配送批次并接单", "查看批次"),
                "已接单": ("登记食材备货", "查看批次"),
                "备货": ("登记食材分拣", "查看批次"),
                "分拣": ("核对批号并发货", "查看批次"),
                "到货": ("等待食堂验收", "查看进度"),
                "配送": ("报告配送到货", "打开配送批次"),
            }.get(row.progress, ("办理供应商配送", "查看配送"))
            q.add(
                (common.DELIVERY, row.name), title, form(common.DELIVERY, row.name, label),
                detail=f"{row.name} · {row.progress}", group="stock", date=row.expected_on, waiting=waiting,
                waiting_for="等现场验收",
            )
    for dt, title in ((common.STATEMENT, "供应商对账单"), (common.VOUCHER, "会计凭证申请")):
        for row in visible(dt, scope):
            doc = frappe.get_doc(dt, row.name)
            if not frappe.has_permission(ptype="read", doc=doc):
                continue
            own = doc.owner == q.user
            if supplier:
                if dt == common.STATEMENT and frappe.has_permission(ptype="write", doc=doc):
                    confirmed = doc.supplier_confirmed_at or (doc.supplier_statement_no and doc.supplier_response)
                    waiting = bool(confirmed) or all(r.disputed for r in doc.items)
                    title = "等待园方财务复核" if confirmed else "等待园方核实争议" if waiting else "确认供应商对账单"
                    q.add(
                        (dt, doc.name),
                        title,
                        form(dt, doc.name, "查看进度" if waiting else "核对明细"),
                        waiting=waiting,
                        waiting_for="等园方财务复核" if confirmed else "等园方核实争议",
                        group="buying",
                        detail=doc.name,
                    )
                continue
            reviewer = (
                frappe.db.get_value(common.POLICY, doc.policy, "finance_reviewer") if doc.policy else None
            )
            ready = (
                (doc.supplier_confirmed_at or doc.supplier_statement_no and doc.supplier_response) and any(not r.disputed for r in doc.items)
                if dt == common.STATEMENT
                else doc.evidence
            )
            approve = ready and doc.owner != q.user and (not reviewer or reviewer == q.user) and frappe.has_permission(ptype="submit", doc=doc)
            disputes = dt == common.STATEMENT and any(r.disputed for r in doc.items)
            awaiting_supplier = dt == common.STATEMENT and not ready and not disputes
            wait = own and (ready and not approve or awaiting_supplier)
            if approve or wait or own and frappe.has_permission(ptype="write", doc=doc):
                label = "查看进度" if wait else "去复核" if approve else "继续办理"
                q.add(
                    (dt, doc.name),
                    ("等待供应商确认" if awaiting_supplier else "核对争议明细" if disputes and not ready
                     else ("复核" if approve or wait else "办理") + title),
                    form(dt, doc.name, label),
                    group="buying",
                    waiting=wait,
                    waiting_for="等供应商确认" if awaiting_supplier else "等财务复核",
                    detail=doc.name,
                    priority=22,
                )
