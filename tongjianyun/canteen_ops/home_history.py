"""Recent personal milestones from the source documents' version history."""

import json
from datetime import timedelta

import frappe
from frappe.utils import cint, getdate

from tongjianyun.canteen_ops import common as c, home_tasks, meal_operations as ops


HISTORY_DAYS = 7
WEEKLY = "Tongjianyun Weekly Meal Service"
DIRECT = {
    WEEKLY: "复核供餐归档",
    c.TERM: "提交学期膳食项目",
    c.TASK: "办结每周膳食任务",
    c.POLICY: "提交采购与结算规则",
    c.CREDENTIAL: "提交资质记录",
    c.TRAINING: "提交培训记录",
    c.DISPATCH: "下发食堂采购申请",
    c.PRICE: "复核采购价格",
    c.DELIVERY: "提交供应商配送",
    c.RECEIVING: "复核到货验收",
    c.SAMPLE: "提交食品留样",
    c.COMPANION: "提交陪餐评价",
    c.STATEMENT: "复核供应商对账单",
    c.VOUCHER: "复核会计凭证申请",
    c.FINDING: "复核整改结果",
    ops.PUBLIC: "发布食谱公示",
    ops.DELIVERY: "确认到园成品交接",
    ops.SAFETY: "提交食品安全检查",
    ops.FEEDBACK: "提交班级进餐反馈",
    ops.HANDOVER: "确认特殊餐交接",
    ops.DIET: "提交特殊膳食安排",
}
LINKED = {
    c.WEEK: "审核周食谱",
    c.DAY: "完成厨房日结",
    "Material Request": "审核食材采购申请",
    "Purchase Order": "审核采购订单",
    "Stock Entry": "提交厨房库存单据",
}
SUBMISSIONS = DIRECT | LINKED
WEEKLY_MILESTONES = {
    "周食谱编排中": "确认本周园内供餐安排",
    "待供餐方食谱公示": "确认本周园外供餐安排",
    "待食谱审核": "送审本周食谱",
    "待库存核对": "审核本周供餐食谱",
    "待周核验": "送交本周供餐核验",
    "供餐已核验": "核验本周供餐",
    "待归档复核": "送交归档复核",
}


def _object(value):
    try:
        parsed = json.loads(value or "{}")
    except (TypeError, ValueError):
        return {}
    return parsed if isinstance(parsed, dict) else {}


def _milestones(doc, event, user):
    if doc.docstatus == 2:
        return []
    changes = {
        change[0]: (change[1], change[2])
        for change in _object(event.data).get("changed") or ()
        if isinstance(change, list) and len(change) == 3 and isinstance(change[0], str)
    }
    titles = []
    previous, current = changes.get("docstatus", (None, None))
    if cint(previous) == 0 and cint(current) == 1 and doc.docstatus == 1:
        titles.append(SUBMISSIONS[doc.doctype])
    if doc.doctype == WEEKLY:
        before, after = changes.get("workflow_state", (None, None))
        title = WEEKLY_MILESTONES.get(after)
        if title and before != after and not (after == "周食谱编排中" and before != "准备中"):
            titles.append(title)
    if doc.doctype == "Purchase Order" and changes.get("custom_meal_quote_snapshot"):
        snapshot = _object(doc.get("custom_meal_quote_snapshot"))
        _, saved = changes["custom_meal_quote_snapshot"]
        if snapshot.get("confirmed") is True and snapshot.get("confirmed_by") == user and snapshot == _object(saved):
            titles.append("确认采购报价")
    if doc.doctype == c.WEEK:
        previous, current = changes.get("kitchen_reconciled", (None, None))
        if not cint(previous) and cint(current) and doc.get("kitchen_reconciled"):
            titles.append("完成厨房周核销")
    if doc.doctype == c.FINDING:
        before, after = changes.get("progress", (None, None))
        if before == "待复核" and after == doc.get("progress") == "已销项":
            titles.append("复核整改结果")
    return titles


def _source_site(doc, sites, weeks, requests):
    if doc.doctype in DIRECT:
        site = sites.get(doc.get("canteen"))
    elif doc.doctype == c.WEEK:
        site = weeks.get(doc.name)
    elif doc.doctype == "Material Request":
        site = requests.get(doc.name)
    else:
        site = weeks.get(doc.get("meal_week") or doc.get("custom_meal_week"))
    return site if site and site.company == doc.get("company") else None


def recent(sites, weeks_by_site, today):
    """Return milestones only when the current user can still access the source."""
    user = frappe.session.user
    sources = {
        week.name: sites[site]
        for site, weeks in weeks_by_site.items()
        for week in weeks
    }
    requests = {
        week.material_request: sites[site]
        for site, weeks in weeks_by_site.items()
        for week in weeks if week.material_request
    }
    types = [
        doctype for doctype in SUBMISSIONS
        if frappe.db.exists("DocType", doctype, cache=True) and frappe.has_permission(doctype, "read")
    ]
    if not types:
        return []
    events = frappe.get_all(
        "Version",
        filters={"owner": user, "creation": (">=", getdate(today) - timedelta(days=HISTORY_DAYS - 1)),
                 "ref_doctype": ("in", types)},
        fields=["ref_doctype", "docname", "data", "creation"],
        order_by="creation desc, name desc",
    )
    documents, finished = {}, {}
    for event in events:
        key = (event.ref_doctype, event.docname)
        if key not in documents:
            doc = frappe.get_doc(*key) if frappe.db.exists(*key) else None
            site = _source_site(doc, sites, sources, requests) if doc else None
            documents[key] = (doc, site) if site and frappe.has_permission(doc=doc, ptype="read") else (None, None)
        doc, site = documents[key]
        if not doc:
            continue
        for title in _milestones(doc, event, user):
            finished.setdefault((*key, title), {
                "title": title, "at": str(event.creation), "detail": site.canteen_name if len(sites) > 1 else "",
                "action": home_tasks.form(*key, "查看"),
            })
    return list(finished.values())
