"""Meal purchase requests, with fulfilment traced to individual request lines."""
from collections import Counter, defaultdict

import frappe
from frappe.model import get_permitted_fields
from frappe.utils import cint, escape_html, flt, getdate, strip_html

from tongjianyun import meal_purchasing
from tongjianyun.canteen_ops import common, purchasing, request_progress
from tongjianyun.canteen_ops.common import CANTEEN, DELIVERY, RECEIVING, WEEK, linked, permission, require
from tongjianyun.canteen_ops.delivery_board import _children
from tongjianyun.canteen_ops.purchase_order_board import visible

MR = "Material Request"
PO = "Purchase Order"
REVIEW = "custom_tjy_request_review"
FIELDS = [*request_progress.REQUEST_FIELDS, "creation", "modified", "custom_meal_adjustment"]
EPS = 1e-8


def install():
    from frappe.custom.doctype.custom_field.custom_field import create_custom_fields
    if not frappe.get_meta(MR).has_field(REVIEW):
        create_custom_fields({MR: [dict(fieldname=REVIEW, label="膳食申请审核状态", fieldtype="Data",
                                        read_only=1, hidden=1, no_copy=1, module="Tongjianyun",
                                        insert_after="custom_meal_adjustment")]}, update=False)


def by_name(dt, names, fields):
    return {r.name: r for r in visible(dt, {"name": ["in", list(names)]}, fields)} if names else {}


def stage(row, ordered, touched, done, count):
    if row.docstatus == 2:
        return "已取消"
    if row.custom_meal_superseded_by:
        return "已替代"
    if row.status == "Stopped":
        return "已停止"
    if row.docstatus == 0:
        return row.get(REVIEW) or "待审核"
    if count and done == count:
        return "已完成"
    if touched:
        return "部分到货"
    return "已下单" if ordered else "已通过"


def fulfilment(names):
    order_lines = request_progress._children("Purchase Order Item", "material_request", names,
        ["name", "parent", "material_request", "material_request_item", "qty", "received_qty", "conversion_factor"],
        parenttype=PO, docstatus=1)
    orders = by_name(PO, {x.parent for x in order_lines}, ["name", "company", "docstatus"])
    order_lines = [x for x in order_lines if x.parent in orders and orders[x.parent].docstatus == 1]
    batches = visible(DELIVERY, {"purchase_order": ["in", list(orders)], "docstatus": ["<", 2]},
                      ["name", "purchase_order", "progress", "resolved_issue_key"]) if orders else []
    batches = {b.name: b for b in batches}
    manifests = _children(DELIVERY, batches, ["name", "order_item", "quantity"])
    receipts = visible(RECEIVING, {"delivery": ["in", list(batches)], "docstatus": 1},
                       ["name", "delivery", "purchase_receipt"]) if batches else []
    checks = _children(RECEIVING, [r.name for r in receipts], ["delivery_item", "accepted_qty", "rejected_qty"])
    checked = {c.delivery_item: c for group in checks.values() for c in group}
    receipt_by_batch = {r.delivery: r for r in receipts}
    stock_docs = by_name("Purchase Receipt", {r.purchase_receipt for r in receipts if r.purchase_receipt},
                         ["name", "docstatus"])
    shipped = defaultdict(list)
    for batch, rows in manifests.items():
        for line in rows:
            shipped[line.order_item].append((batches[batch], line))
    received, arrived = Counter(), Counter()
    issues, docs = defaultdict(set), defaultdict(lambda: defaultdict(set))
    for item in order_lines:
        key, req = item.material_request_item, item.material_request
        factor = flt(item.conversion_factor) or 1
        docs[req][PO].add(item.parent)
        onsite = 0
        for batch, line in shipped[item.name]:
            if batch.purchase_order != item.parent:
                continue
            docs[req][DELIVERY].add(batch.name)
            if batch.progress == "拒接" and not batch.resolved_issue_key:
                issues[req].add("供应商拒接")
            receipt = receipt_by_batch.get(batch.name)
            if receipt:
                docs[req][RECEIVING].add(receipt.name)
                stock = stock_docs.get(receipt.purchase_receipt)
                if stock and stock.docstatus == 1:
                    docs[req]["Purchase Receipt"].add(stock.name)
            if receipt and line.name in checked:
                check = checked[line.name]
                actual = flt(check.accepted_qty) + flt(check.rejected_qty)
                if (actual + EPS < flt(line.quantity) or flt(check.rejected_qty)) and not purchasing.line_received(item):
                    issues[req].add("验收异常")
                onsite += actual
            elif batch.progress == "到货":
                onsite += flt(line.quantity)
        received[key] += flt(item.received_qty) * factor
        arrived[key] += max(onsite, flt(item.received_qty)) * factor
    return received, arrived, issues, docs


def project(rows, detailed=False):
    names = [r.name for r in rows]
    lines = _children(MR, names, ["name", "production_plan", "item_code", "item_name", "qty", "uom",
                                  "rate", "amount", "stock_qty", "ordered_qty", "received_qty", "schedule_date",
                                  "warehouse", "conversion_factor"])
    plans = request_progress._parents("Production Plan", {l.production_plan for group in lines.values()
                                      for l in group if l.production_plan}, ["name", "custom_meal_week", "company"])
    weeks = by_name(WEEK, {p.custom_meal_week for p in plans.values() if p.custom_meal_week},
                    ["name", "custom_tjy_canteen", "company", "title", "notes"])
    from tongjianyun.tongjianyun_mobile.stock import verified_request_sites
    mobile = verified_request_sites({
        r.name: frappe._dict({**r, "doctype": MR, "material_request_type": "Purchase", "items": lines[r.name]})
        for r in rows if not r.custom_meal_adjustment and not r.custom_meal_superseded_by
        and lines[r.name] and not any(l.production_plan for l in lines[r.name])
    })
    sites = {w.custom_tjy_canteen for w in weeks.values() if w.custom_tjy_canteen}
    canteens = by_name(CANTEEN, sites | set(mobile.values()),
                       ["name", "canteen_name", "company"])
    received, arrived, exceptions, docs = fulfilment(names)
    applicants = {owner: frappe.utils.get_fullname(owner) for owner in {r.owner for r in rows}}
    today = getdate()
    for r in rows:
        items = lines[r.name]
        sources = {plans[l.production_plan].custom_meal_week for l in items if l.production_plan in plans
                   and plans[l.production_plan].company == r.company and plans[l.production_plan].custom_meal_week}
        onsite = r.name in mobile
        if onsite:
            week = None
            site = canteens.get(mobile[r.name])
            if not site or site.company != r.company:
                continue
        else:
            if len(sources) != 1:
                continue
            week = weeks.get(next(iter(sources)))
            site = canteens.get(week.custom_tjy_canteen) if week and week.company == r.company else None
        r.canteen = site.name if site and site.company == r.company else None
        r.canteen_title = site.canteen_name if r.canteen else None
        r.source = "现场申购" if onsite else "单餐变更" if r.custom_meal_adjustment else "食谱计划"
        r.applicant = applicants[r.owner]
        r.currency = frappe.get_cached_value("Company", r.company, "default_currency")
        r.total = len(items)
        r.food_count = len({l.item_code for l in items if l.item_code})
        r.pending_rows = len(request_progress._outstanding_rows(items))
        r.estimate = sum(flt(l.amount) or flt(l.rate) * flt(l.qty) for l in items) if items and all(
            flt(l.rate) > 0 for l in items) else None
        qty_received = {l.name: max(received[l.name], flt(l.received_qty)) for l in items}
        qty_arrived = {l.name: max(arrived[l.name], qty_received[l.name]) for l in items}
        r.done = sum(flt(l.stock_qty) > 0 and qty_arrived[l.name] + EPS >= flt(l.stock_qty) for l in items)
        stocked = sum(flt(l.stock_qty) > 0 and qty_received[l.name] + EPS >= flt(l.stock_qty) for l in items)
        ordered = any(flt(l.ordered_qty) > 0 for l in items) or bool(docs[r.name][PO])
        r.stage = stage(r, ordered, any(x > 0 for x in qty_arrived.values()), stocked, r.total)
        issues = exceptions[r.name]
        if r.stage in {"待审核", "已通过", "已下单", "部分到货"} and any(
                l.schedule_date and getdate(l.schedule_date) < today and qty_arrived[l.name] + EPS < flt(l.stock_qty)
                for l in items):
            issues.add("需求逾期" if not ordered else "到货逾期")
        r.issues = sorted(issues)
        r.ingredients = [l.item_name or l.item_code for l in items]
        r.reviewable = bool(not onsite and r.stage == "待审核" and r.owner != frappe.session.user and
                            meal_purchasing._can_review(r.company) and frappe.has_permission(MR, "submit", doc=r.name))
        if detailed:
            r.week = week.name if week and week.company == r.company else None
            if r.custom_meal_adjustment:
                source = by_name("Meal Plan Adjustment", {r.custom_meal_adjustment}, ["name", "reason"]).get(r.custom_meal_adjustment)
                r.source_note = source.reason if source else None
            elif week:
                r.source_note = week.notes
            elif onsite:
                r.source_note = ("请由其他有权限的审核员在本页或移动作业中复核。" if not r.docstatus else "") + (
                    "已复核，请由采购员核对已有订单及库存，再决定是否另行采购。不会自动下单。"
                    if r.stage == "已通过" else "现场申购独立于周食谱采购下发流程。")
            r.lines = [dict(title=l.item_name or l.item_code, unit=l.uom, qty=l.qty, rate=l.rate,
                            amount=flt(l.amount) or flt(l.rate) * flt(l.qty)) for l in items]
            r.documents = {dt: sorted(ids) for dt, ids in docs[r.name].items() if ids}
            r.phase = 4 if r.stage == "已完成" else 3 if r.documents.get(DELIVERY) or r.done else (
                2 if ordered else 1 if r.docstatus == 1 else 0)
        yield r


@frappe.whitelist()
def board(filters=None, search="", canteen=None, applicant=None, source=None, start=None, end=None,
          stage=None, issues_only=0, offset=0, limit=20):
    filters = frappe.parse_json(filters) if filters else []
    allowed = set(get_permitted_fields(MR)) | {"name", "creation", "modified", "owner", "docstatus"}
    require(isinstance(filters, list) and all(isinstance(f, list) and len(f) == 4 and f[0] == MR
            and f[1] in allowed for f in filters), "请使用采购申请筛选条件。")
    scope = [*filters, [MR, "material_request_type", "=", "Purchase"]]
    require(not (start and end) or getdate(start) <= getdate(end), "结束日期不能早于开始日期。")
    if applicant:
        require(isinstance(applicant, str), "请选择申请人。")
        scope.append([MR, "owner", "=", applicant])
    if source in ("单餐变更", "食谱计划"):
        scope.append([MR, "custom_meal_adjustment", "is", "set" if source == "单餐变更" else "not set"])
    for op, value in [(">=", start), ("<=", end)]:
        if value:
            scope.append([MR, "schedule_date", op, getdate(value)])
    offset, limit = max(0, cint(offset)), cint(limit) if cint(limit) in (10, 20, 50, 100) else 20
    search = (search or "").strip().casefold()
    rows, counts, sites, people = [], Counter(), {}, {}
    total = cursor = 0
    while True:
        page = frappe.get_list(MR, filters=scope, fields=FIELDS, order_by="creation desc, name desc",
                               limit_start=cursor, limit_page_length=100)
        if not page:
            break
        for r in project(page):
            ingredients = r.pop("ingredients")
            site = r.canteen or r.company
            sites[site] = r.company + (" / " + r.canteen_title if r.canteen_title else "")
            people[r.owner] = r.applicant
            if canteen and site != canteen or applicant and r.owner != applicant or source and source != r.source:
                continue
            if search and not any(search in str(x or "").casefold() for x in [r.name, r.title, *ingredients]):
                continue
            if cint(issues_only) and not r.issues:
                continue
            tags = {"全部", r.stage}
            if r.stage == "已通过":
                tags.add("待转采购订单")
            if r.stage in {"已下单", "部分到货"}:
                tags.add("采购执行中")
            if r.issues:
                tags.add("异常待处理")
            counts.update(tags)
            if stage and stage not in tags:
                continue
            if offset <= total < offset + limit:
                rows.append(r)
            total += 1
        if len(page) < 100:
            break
        cursor += len(page)
    # Resolve the next step only for the displayed page. Keep the existing tabs and exports stable.
    active = [row for row in rows if row.pending_rows and row.stage in ("已通过", "已下单", "部分到货")]
    follow_up = {p["name"]: p for p in request_progress._progress(active)}
    for row in active:
        current = follow_up.get(row.name)
        if current and current["group"] == "active":
            row.next_stage = current["stage"]
            row.pending_rows = current["pending_rows"]
    return dict(rows=rows, total=total, counts=counts, canteens=sites, applicants=people,
                export=frappe.has_permission(MR, "export"), create=frappe.has_permission(MR, "create"))


def _dispatch_target(doc, week):
    """Resolve the same canteen, source and policy used by Dispatch.validate."""
    permission(frappe.has_permission(common.DISPATCH, "create") and frappe.has_permission(common.DISPATCH, "submit"),
               "请由有采购下发创建和提交权限的审核员办理。")
    common.submitted(week)
    source = week
    if doc.custom_meal_adjustment:
        source = common.submitted(linked(purchasing.ADJUSTMENT, doc.custom_meal_adjustment))
        require(source.meal_week == week.name, "单餐变更与周食谱不一致，请重新核对。")
    require(source.material_request == doc.name, "来源单据关联的采购申请已变更，请刷新后重新核对。")
    site = common.canteen_for_week(week)
    policy = common.active_policy(site.name, getdate())
    user = policy.purchase_assignee
    require(user and frappe.db.get_value("User", user, "enabled"),
            "采购受理人未设置或已停用，请核对「地方采购与财务流程」。")
    return user


def _approve_and_dispatch(doc, week, expected_assignee):
    # A single POST owns both submissions and the recipient's ToDo. Let failures
    # propagate to Frappe so the native request and its stock changes roll back.
    common.lock_company(doc.company)
    user = _dispatch_target(doc, week)
    require(user == expected_assignee, "采购受理人已变更，请刷新申请并重新确认。")
    doc.submit()
    result = purchasing.prepare_dispatch(week.name, doc.custom_meal_adjustment)
    require(result.get("dispatch"), "未生成采购下发单，审核未生效。请重新核对申请。")
    dispatch = linked(common.DISPATCH, result["dispatch"], lock=True)
    require(dispatch.material_request == doc.name and dispatch.docstatus == 0,
            "采购下发单已变更，请刷新后重新核对。")
    dispatch.submit()
    require(dispatch.assigned_to == user, "采购受理人已变更，请刷新申请并重新确认。")
    doc.add_comment("Workflow", "采购下发｜" + escape_html(
        f"{dispatch.name} · 已下发给{frappe.utils.get_fullname(user)}（{user}）"))


def _headcount_notes(doc, row):
    """Show planning discrepancies as reference only. Never revise the order here."""
    if not row.week or not frappe.has_permission(WEEK, "read", doc=row.week):
        return []
    from tongjianyun.meal_adjustments import _effective_meals_from_doc
    from tongjianyun.student_presence import kitchen_population

    week = frappe.get_doc(WEEK, row.week)
    if week.company != doc.company or week.docstatus != 1:
        return []
    plan_days = {item.production_plan for item in doc.items if item.production_plan}
    by_date = {}
    for m in _effective_meals_from_doc(week):
        if not m.service_suspended and m.production_plan in plan_days:
            by_date.setdefault(getdate(m.meal_date), set()).add(m.planned_headcount)
    notes = []
    for day, planned in sorted(by_date.items()):
        count = kitchen_population(doc.company, day)
        if not count or not count["leave"] or planned != {count["enrolled"]}:
            continue
        notes.append(f"{day}　计划 {count['enrolled']} 人，整日请假 {count['leave']} 人，应到 {count['expected']} 人")
    return notes


@frappe.whitelist()
def detail(name, form_view=0):
    doc = linked(MR, name)
    r = next(project([frappe._dict({k: doc.get(k) for k in FIELDS})], detailed=True), None)
    if cint(form_view) and (not r or doc.material_request_type != "Purchase"):
        return None
    require(r and doc.material_request_type == "Purchase", "请选择膳食采购申请。")
    r.pop("ingredients")
    r.progress = request_progress.detail(name) if r.week else None
    if not cint(form_view):
        r.attendance_notes = _headcount_notes(doc, r)
    if r.source == "现场申购" and not cint(form_view):
        r.can_review_mobile = bool(_mobile_review_job(doc, r.canteen))
    if r.reviewable:
        try:
            require(r.week, "请由有来源周食谱读取权限的审核员办理。")
            week = linked(WEEK, r.week)
            r.dispatch_to = _dispatch_target(doc, week)
            r.dispatch_label = f"{frappe.utils.get_fullname(r.dispatch_to)}（{r.dispatch_to}）"
        except (frappe.ValidationError, frappe.PermissionError, frappe.DoesNotExistError) as exc:
            # A configuration problem must not prevent reading or returning a request.
            frappe.clear_last_message()
            r.dispatch_error = strip_html(str(exc))
    if cint(form_view):
        if not r.progress:
            return None
        # The form already has the request lines. Only supplement visible meal plans.
        r.pop("lines")
        plans = by_name("Production Plan", {i.production_plan for i in doc.items if i.production_plan},
                        ["name", "company", "custom_meal_type"])
        r.meals = {p.name: p.custom_meal_type for p in plans.values() if p.company == doc.company}
    r.can_withdraw = bool(r.week) and r.stage == "待审核" and doc.owner == frappe.session.user and doc.has_permission("write")
    r.can_send = bool(r.week) and r.stage in {"已驳回", "已撤回"} and doc.owner == frappe.session.user and doc.has_permission("write")
    r.history = [dict(label="创建申请", actor=r.applicant, at=doc.creation, note="")]
    for c in frappe.get_all("Comment", filters={"reference_doctype": MR, "reference_name": name,
            "comment_type": ["in", ["Workflow", "Submitted", "Cancelled"]]}, fields=["content", "comment_type",
            "owner", "creation"], order_by="creation asc, name asc"):
        text = strip_html(c.content or "")
        label, sep, note = text.partition("｜")
        r.history.append(dict(label={"Submitted": "审核通过", "Cancelled": "取消申请"}.get(c.comment_type, label),
                              actor=frappe.utils.get_fullname(c.owner), at=c.creation, note=note if sep else ""))
    if doc.docstatus == 1 and not any(h["label"] == "审核通过" for h in r.history):
        approval = None
        if r.source == "现场申购":
            from tongjianyun.tongjianyun_mobile import access as mobile
            approval = frappe.db.get_value(mobile.DT, dict(company=r.company, canteen=r.canteen,
                record_type=MR, reference=name, kind="request", actor=["!=", r.owner]),
                ["actor", "creation"], as_dict=True, order_by="creation asc")
        r.history.append(dict(label="审核通过",
            actor=frappe.utils.get_fullname(approval.actor) if approval else "",
            at=approval.creation if approval else None,
            note="现场申购复核通过" if approval else "原申请已提交，未记录审核人和审核时间。"))
    links = (r.progress or {}).get("links", {})
    if links.get("dispatch"):
        r.documents[common.DISPATCH] = [links["dispatch"]]
    draft = links.get("order")
    if draft and draft not in r.documents.get(PO, []):
        r.documents.setdefault(PO, []).append(draft)
    def first_date(dt):
        if not r.documents.get(dt):
            return None
        return min((v.creation for v in by_name(dt, r.documents[dt], ["name", "creation"]).values()), default=None)
    approval = next((h["at"] for h in r.history if h["label"] == "审核通过" and h["at"]), None)
    # Use only recorded events. A prepared batch has no dispatch timestamp yet.
    stock_dates = by_name("Purchase Receipt", r.documents.get("Purchase Receipt", []), ["name", "posting_date"])
    stocked = max((v.posting_date for v in stock_dates.values()), default=None) if r.stage == "已完成" else None
    r.times = [doc.creation, approval, first_date(PO), None, stocked]
    return r


def _mobile_review_job(doc, canteen):
    from tongjianyun.tongjianyun_mobile import access as mobile

    if doc.docstatus or doc.owner == frappe.session.user or not frappe.has_permission(MR, "submit", doc=doc):
        return None
    if canteen not in mobile.schools().get(doc.company, {}):
        return None
    ctx = mobile.context(doc.company, canteen)
    if "request" not in ctx.actions:
        return None
    return frappe.db.get_value(mobile.DT, dict(company=doc.company, canteen=canteen, actor=doc.owner,
        record_type=MR, reference=doc.name, kind="request"), "name", order_by="creation asc, name asc")


@frappe.whitelist(methods=["POST"])
def review_mobile(name, modified):
    """Use the same versioned approval and audit trail as the mobile workbench."""
    from tongjianyun.tongjianyun_mobile import access as mobile, api

    doc = linked(MR, name)
    require(doc.material_request_type == "Purchase" and str(doc.modified) == modified, "申请已变化，请刷新后核对。")
    row = next(project([frappe._dict({k: doc.get(k) for k in FIELDS})]), None)
    permission(row and row.source == "现场申购")
    job = _mobile_review_job(doc, row.canteen)
    permission(job, "请由有移动申购复核权限的其他人员办理。")
    result = api.submit(dict(company=doc.company, canteen=row.canteen, day=str(getdate()),
        kind="request", op="复核提交", job=job, user=mobile.scoped_user(), version=modified,
        uid=mobile.digest("desk-review", name, modified)))
    return dict(name=result["id"], state=result["state"])


@frappe.whitelist(methods=["POST"])
def review(name, decision, reason=None, modified=None, expected_assignee=None):
    require(decision in ("approve", "return", "withdraw", "send"), "请选择有效的审核动作。")
    doc = linked(MR, name, lock=True)
    if modified is not None:
        require(str(doc.modified) == modified, "采购申请已更新，请刷新后重新核对。")
    require(doc.material_request_type == "Purchase" and doc.docstatus == 0 and not doc.custom_meal_superseded_by,
            "当前采购申请已处理，请刷新。")
    week, _ = meal_purchasing._request_scope(doc)
    require(week and week.company == doc.company, "请选择膳食采购申请。")
    state = doc.get(REVIEW) or "待审核"
    if decision in ("approve", "return"):
        doc.check_permission("submit")
        meal_purchasing._manager(doc.company)
        permission(doc.owner != frappe.session.user, "须由另一位采购审核人办理。")
        require(state == "待审核", "当前申请未在待审核队列。")
        if decision == "approve":
            _approve_and_dispatch(doc, week, expected_assignee)
            return doc.name
        reason = (reason or "").strip()
        require(0 < len(reason) <= 500, "请填写驳回原因（最多 500 字）。")
        value, event = "已驳回", "审核驳回｜" + escape_html(reason)
    else:
        doc.check_permission("write")
        permission(doc.owner == frappe.session.user, "仅申请人可以撤回或重新送审。")
        if decision == "withdraw":
            require(state == "待审核", "仅待审核的申请可撤回。")
            value, event = "已撤回", "撤回申请"
        else:
            require(state in ("已驳回", "已撤回"), "申请已送审。")
            value, event = "", "重新送审"
    doc.db_set(REVIEW, value)
    doc.add_comment("Workflow", event)
    return doc.name
