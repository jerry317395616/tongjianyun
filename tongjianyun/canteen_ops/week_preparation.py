"""Actionable meal preparation after a week is approved. No documents are created on read."""

from datetime import timedelta

import frappe
from frappe.utils import flt, getdate

from tongjianyun import meal_kitchen, meal_procurement
from tongjianyun.business_admin import ROLE as BUSINESS_ADMIN, can_manage
from tongjianyun.canteen_ops import common, family_menu, request_progress
from tongjianyun.canteen_ops.home_tasks import form
from tongjianyun.canteen_ops.meal_operations import PUBLIC
from tongjianyun.canteen_ops.service_flow import _menu_scope

MR = "Material Request"
RFQ = "Request for Quotation"


def _counts(rows, today):
    needed = [r for r in rows if r.get("status") == "purchase" and flt(r.get("purchase_qty")) > 0]
    eligible = [r for r in needed if getdate(r["meal_date"]) >= today]
    return dict(items=len({r["item_code"] for r in eligible}), lines=len(eligible),
                quotes=len({r["item_code"] for r in eligible if r.get("price_status") == "unquoted"}),
                expired=len(needed) - len(eligible))


def _card(key, label, owner, status, action=None, done=False):
    return dict(key=key, label=label, owner=owner, status=status, action=action, done=done)


def _buyer(company):
    roles = set(frappe.get_roles())
    return bool(roles & {"System Manager", "Purchase Manager", "采购经办员"} or
                ({BUSINESS_ADMIN, "童健云管理员"} & roles and can_manage(company))) and frappe.has_permission(MR, "create")


def _purchase(week, today, live):
    request = _card("purchase", "采购申请", "采购经办人", "待核对需求")
    inquiry = _card("inquiry", "食材询价", "采购经办人", "待申请审核并下发")
    if week.material_request:
        request.update(status="已关联采购申请")
        if not frappe.has_permission(MR, "read", doc=week.material_request):
            inquiry.update(status="由采购经办人跟进")
            return [request, inquiry]
        state = request_progress.detail(week.material_request)
        if not state or state["company"] != week.company:
            return [request, inquiry]
        closed = state["group"] == "closed"
        submitted = state["docstatus"] == 1 and not closed
        request.update(status="已审核" if submitted else state["stage"], done=submitted,
                       action=form(MR, week.material_request, "查看采购申请"))
        if closed:
            inquiry.update(status="请先核对申请状态")
        elif submitted:
            links = state["links"]
            inquiry.update(status=state["stage"], done=state["step"] >= 4 or state["group"] == "done")
            if state["action"] == "make_inquiry" and links["dispatch"]:
                assigned = frappe.db.get_value(common.DISPATCH, links["dispatch"], "assigned_to")
                if not assigned or assigned == frappe.session.user:
                    inquiry["action"] = dict(kind="inquiry", label="发起询价", dispatch=links["dispatch"],
                                             request=week.material_request)
            elif links["inquiry"]:
                inquiry["action"] = form(RFQ, links["inquiry"], "查看询价")
            elif state["action"] == "prepare_dispatch":
                inquiry.update(owner="采购审核员", action=form(MR, week.material_request, "办理采购下发"))
            elif state["action"] == "dispatch":
                inquiry.update(owner="采购审核员", action=form(common.DISPATCH, links["dispatch"], "确认采购下发"))
        return [request, inquiry]

    can_buy = _buyer(week.company)
    snapshot = frappe.parse_json(week.procurement_snapshot) or {}
    rows = snapshot.get("rows")
    if live and can_buy:
        try:
            preview = meal_procurement.get_procurement_preview(week.name)
        except (frappe.PermissionError, frappe.ValidationError, frappe.DoesNotExistError):
            frappe.clear_last_message()
            request.update(status="请核对采购需求和资料权限")
            return [request, inquiry]
        if preview["blockers"]:
            request.update(status=f'{len(preview["blockers"])} 项需处理',
                           action=dict(kind="preview", label="查看采购需求"))
            return [request, inquiry]
        rows = preview["rows"]
    if rows is None:
        return [request, inquiry]
    count = _counts(rows, today)
    if not count["lines"]:
        if count["expired"]:
            request.update(status="需用日期已过")
            inquiry.update(status="无后续采购需求")
        else:
            request.update(status="无需采购", done=True)
            inquiry.update(status="无需询价", done=True)
        return [request, inquiry]
    request.update(status=f'{count["items"]} 种食材 · {count["lines"]} 行需求')
    if can_buy:
        request["action"] = dict(kind="preview", label="生成采购申请")
    if count["quotes"]:
        inquiry.update(status=f'{count["quotes"]} 种待询价 · 待申请下发')
    else:
        inquiry.update(status="暂无缺价食材")
    return [request, inquiry]


def _publication(site, week):
    row = frappe.db.get_value(PUBLIC, dict(company=site.company, canteen=site.name,
                              week_start=week.week_start, docstatus=["<", 2]), ["name", "docstatus"], as_dict=True)
    if row and row.docstatus == 1:
        action = form(PUBLIC, row.name, "查看公示") if frappe.has_permission(PUBLIC, "read", doc=row.name) else None
        return _card("public", "家长食谱公示", "保健与食品安全员", "已发布", action, True)
    action = family_menu.pending_publication(site, week.week_start, week.name)
    if action and action["kind"] == "new":
        action["label"] = "发布食谱公示"
    return _card("public", "家长食谱公示", "保健与食品安全员", "草稿待发布" if row else "尚未公示", action)


def _warehouse(site, week):
    card = _card("warehouse", "厨房仓库", "库存主管", "尚未配置")
    if week.kitchen_warehouse:
        card.update(status=week.kitchen_warehouse, done=True)
    elif frappe.db.exists(common.DAY, {"meal_week": week.name}) or frappe.db.exists(
            "Stock Entry", {"custom_meal_week": week.name}):
        card["status"] = "已有厨房执行记录，请核对"
    elif meal_kitchen._has_stock_role(week.company, manager=True):
        default = site.get("kitchen_warehouse")
        if default and (default == week.raw_material_warehouse or not frappe.has_permission("Warehouse", "read", doc=default)):
            default = None
        card["action"] = dict(kind="warehouse", label="配置厨房仓库", default=default)
    return card


@frappe.whitelist(methods=["GET"])
def get_preparation(name):
    week = common.linked(common.WEEK, name)
    common.require(week.docstatus == 1, "请先完成周食谱审核。")
    canteen, _ = _menu_scope(week)
    site = common.linked(common.CANTEEN, canteen)
    common.require(site.company == week.company, "食堂与周食谱所属园所不一致。")
    if site.service_mode == "园外供餐":
        return []
    return [*_purchase(week, getdate(), live=True), _publication(site, week), _warehouse(site, week)]


def preparation_tasks(queue, site, weeks):
    """Use approved demand snapshots on the home page; recheck live supply in the preview."""
    if site.service_mode == "园外供餐" or not frappe.has_permission(common.WEEK, "read"):
        return
    today = getdate(queue.today)
    active = {w.name: w for w in weeks if w.docstatus == 1 and not w.kitchen_reconciled
              and getdate(w.week_start) + timedelta(days=4) >= today}
    if not active:
        return
    tasks = frappe.get_all(common.TASK, filters={"company": site.company, "canteen": site.name,
        "meal_week": ["in", list(active)], "docstatus": ["<", 2]}, fields=["name", "task_kind", "assigned_to",
        "meal_week", "due_date"])
    assigned = {(t.meal_week, t.task_kind): t for t in tasks}

    for name, week in active.items():
        def mine(kind):
            task = assigned.get((name, kind))
            return not task or not task.assigned_to or task.assigned_to == queue.user

        if not frappe.has_permission(common.WEEK, "read", doc=name):
            continue
        date = week.week_start
        if mine("编排周食谱") and frappe.has_permission(PUBLIC, "read"):
            pub = _publication(site, week)
            if not pub["done"] and pub["action"]:
                queue.add(("week-publication", name), "办理本周食谱公示", pub["action"],
                          detail=f"{date} 起 · 核对后发布给家长", date=date, priority=13)
        if mine("周核销") and not week.kitchen_warehouse and meal_kitchen._has_stock_role(week.company, manager=True):
            if _warehouse(site, week)["action"]:
                queue.add(("week-warehouse", name), "配置厨房仓库",
                          form(common.WEEK, name, "配置仓库", view="preparation", item="warehouse"),
                          detail=f"{date} 起 · 首次厨房执行前确认", date=date, priority=17, group="stock")
        if week.material_request:
            if not frappe.has_permission(MR, "read", doc=week.material_request):
                continue
            inquiry = _purchase(week, today, live=False)[1]
            action = inquiry["action"]
            if action and action["kind"] == "inquiry":
                key = (common.DISPATCH, action["dispatch"])
                queue.rows.pop(key, None)
                queue.add(key, "发起食材询价", form(common.WEEK, name, "发起询价", view="preparation", item="inquiry"),
                          detail=f"{date} 起 · 申请已下发", date=date, group="buying", priority=14)
            elif action and action["doctype"] == MR and mine("食谱审核"):
                queue.add(("week-dispatch", name), "下发食堂采购", action, date=date, group="buying", priority=14,
                          detail=f"{date} 起 · {week.material_request}")
            continue
        if not mine("准备采购") or not _buyer(week.company):
            continue
        week.procurement_snapshot = frappe.db.get_value(common.WEEK, name, "procurement_snapshot")
        card = _purchase(week, today, live=False)[0]
        task = assigned.get((name, "准备采购"))
        key = (common.TASK, task.name) if task else ("week-request", name)
        if card["action"]:
            queue.rows.pop(key, None)
            queue.add(key, "生成食材采购申请", form(common.WEEK, name, "核对需求", view="preparation", item="purchase"),
                      date=task.due_date if task else date, deadline=True, priority=13, group="buying",
                      detail=f'{date} 起 · {card["status"]}')
