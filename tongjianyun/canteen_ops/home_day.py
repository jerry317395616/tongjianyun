"""One day in the home calendar, using the same authorized meal rows as the weekly view."""
import frappe
from frappe.utils import getdate

from tongjianyun.canteen_ops import (
    common as c, home_tasks, meal_operations as ops, operations_center as oc, supply_outlook,
)


def _check(key, title, state, note, action=None):
    return dict(key=key, title=title, state=state, note=note, action=action)


def _records(dt, key, title, filters, future):
    rows = home_tasks.visible(dt, filters, ("docstatus",))
    submitted = sum(r.docstatus == 1 for r in rows)
    drafts = len(rows) - submitted
    state = "待提交" if drafts else "已登记" if submitted else "未到时间" if future else "未见记录"
    note = f"已提交 {submitted} 份，草稿 {drafts} 份。" if rows else "未见该日可读记录，请核对适用范围。"
    if key == "samples" and rows:
        note += "请按实际供餐逐道核对。"
    return _check(key, title, state, note, oc._list(dt, "查看" + title, filters))


def _handover(scope, day, rows, menu, future):
    filters = dict(scope, service_date=day, docstatus=["<", 2])
    if menu:
        filters["publication"] = menu["name"]
    records = home_tasks.visible(ops.DELIVERY, filters, ("docstatus", "result"))
    rejected = sum(r.docstatus == 1 and r.result == "拒收" for r in records)
    accepted = sum(r.docstatus == 1 and r.result == "接收" for r in records)
    drafts = sum(r.docstatus == 0 for r in records)
    pending = sum(r["status"] == "待交接" for r in rows)
    state = "需处理" if rejected else "待提交" if drafts else "未到时间" if future else (
        "待交接" if pending else "已接收" if accepted else "未见记录")
    note = f"已接收 {accepted} 批，拒收 {rejected} 批，草稿 {drafts} 份。"
    if pending:
        note += f"菜单中 {pending} 餐未见已提交交接。"
    if not rows:
        note += "未见当日可核对的公示餐次。"
    return _check("handover", "成品交接", state, note, oc._list(ops.DELIVERY, "核对交接", filters))


def _kitchen(site, day, rows, menu, closed, future):
    if not menu:
        return []
    readable = frappe.has_permission(c.DAY, "read")
    filters = dict(company=site.company, meal_week=menu["name"], meal_date=day, docstatus=["<", 2])
    days = home_tasks.visible(c.DAY, filters, ("name", "docstatus")) if readable else []
    active = [r for r in rows if r["status"] not in ("已停供", "未安排", "无供餐", "未编排")]
    if not days and not active:
        return []
    if len(days) > 1:
        return [_check("close", "厨房日结", "需处理", "同日有多份执行单，请先核对来源。",
                       oc._list(c.DAY, "核对执行单", filters))]
    record = days[0] if days else None
    if record and not frappe.has_permission(c.DAY, "read", doc=record.name):
        return []
    checks = []
    if record and frappe.has_permission("Stock Entry", "read"):
        issue_filters = dict(company=site.company, custom_meal_kitchen_day=record.name,
                             custom_meal_action="领用", docstatus=["<", 2])
        issues = home_tasks.visible("Stock Entry", issue_filters, ("docstatus",))
        posted = sum(r.docstatus == 1 for r in issues)
        state = "待提交" if len(issues) > posted else "已登记" if posted else "未见记录"
        note = f"领用已提交 {posted} 单，草稿 {len(issues) - posted} 单。请结合厨房结存核对备料。"
        checks.append(_check("stock", "领料备料", state, note,
                             home_tasks.form(c.DAY, record.name, "查看领料", view="prep")))
    elif active and not closed and supply_outlook.is_allowed():
        checks.append(_check("stock", "食材备料", "待核对", f"当日有 {len(active)} 个供餐餐次，请核对库存、已领用量与到货计划。",
                             oc._component("forecast", day, "核对备料") if day >= str(getdate()) else menu))
    elif active and readable and not record:
        action = next((r["action"] for r in active if (r.get("action") or {}).get("kind") == "kitchen"), None)
        checks.append(_check("stock", "食材备料", "待核对", "请核对食谱和厨房执行单，按实际数量领用。",
                             dict(action, view="prep", label="开始备料") if action else menu))
    if not readable:
        return checks
    if record:
        state = "已日结" if closed else "待核对" if record.docstatus else "未到时间" if future else "待日结"
        confirmed = sum(r.get("actual") is not None for r in rows)
        note = f"可见 {len(rows)} 个餐次，已确认 {confirmed} 餐。"
        if record.docstatus and not closed:
            note = "执行单已提交，日结依据仍待核对。"
        checks.append(_check("close", "厨房日结", state, note,
                             home_tasks.form(c.DAY, record.name, "查看日结", view="close")))
    else:
        checks.append(_check("close", "厨房日结", "未到时间" if future else "未见记录",
                             "未见当日可读执行单，请先核对供餐安排。", menu))
    return checks


@frappe.whitelist(methods=["GET", "POST"])
def details(canteen, date):
    site = oc.scope(canteen)
    selected = oc.period_date(date)
    day, future = str(selected), selected > getdate()
    external = site.service_mode == "园外供餐"
    scope = dict(company=site.company, canteen=site.name)
    if frappe.has_permission(ops.PUBLIC if external else c.WEEK, "read"):
        rows, menu, note, closed = oc._overview(site, selected)
    else:
        rows, menu, note, closed = [], None, "当前岗位无菜单查看权限。", False
    if external:
        if frappe.has_permission(ops.DELIVERY, "read"):
            checks = [_handover(scope, day, rows, menu, future)]
        else:
            checks = []
            # An unreadable handover cannot be interpreted as missing.
            rows = [dict(row, status="交接待核", actual=None, action=menu) for row in rows]
    else:
        checks = _kitchen(site, day, rows, menu, closed, future)
    for dt, key, title, date_field in ((c.SAMPLE, "samples", "食品留样", "meal_date"),
                                       (ops.SAFETY, "safety", "食品安全检查", "service_date")):
        if frappe.has_permission(dt, "read"):
            filters = {**scope, date_field: day, "docstatus": ["<", 2]}
            checks.append(_records(dt, key, title, filters, future))
    if frappe.has_permission(c.FINDING, "read"):
        filters = dict(scope, due_date=day, docstatus=["<", 2], progress=["in", ["待整改", "待复核"]])
        findings = home_tasks.visible(c.FINDING, filters, ("progress",))
        if findings:
            review = sum(r.progress == "待复核" for r in findings)
            checks.append(_check("findings", "到期整改", "需处理",
                                 f"所选日到期的记录中，当前 {len(findings) - review} 项待整改，{review} 项待复核。",
                                 oc._list(c.FINDING, "查看整改", filters)))
    return dict(date=day, rows=rows, menu=menu, note=note, external=external, checks=checks)
