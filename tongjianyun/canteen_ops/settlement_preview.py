"""Month selection over the native reconciliation queue and evidence-based meal cost alerts."""
import hashlib
import json
from datetime import timedelta
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP

import frappe
from frappe.utils import get_first_day, get_last_day, getdate

from tongjianyun import business_roles as roles
from tongjianyun.business_admin import allowed_companies
from tongjianyun.canteen_ops import common as c, finance, home_tasks, reconciliation_tasks, reports, service_flow
from tongjianyun.canteen_ops.service_calendar import effective_dates, online_dates

CHANGED = "对账周期、收货明细或可对账余额已变化，请刷新后重新核对。"


def _finance_user():
    user = frappe.session.user
    if user in ("Guest", "Administrator"):
        return user == "Administrator"
    assigned = c.roles()
    return (roles.SUPPLIER not in assigned and bool(assigned.intersection((*roles.ADMIN_ROLES, roles.FINANCE)))
            and bool(frappe.db.exists("User", dict(name=user, enabled=1, user_type="System User"))))


def is_allowed():
    return (_finance_user() and frappe.has_permission(c.STATEMENT, "create")
            and all(frappe.has_permission(dt, "read") for dt in (c.CANTEEN, c.STATEMENT, c.RECEIVING, finance.RECEIPT)))


def _site(canteen):
    site = service_flow.site_for_user(canteen)
    if frappe.session.user != "Administrator":
        sites = c.allowed_values(c.CANTEEN)
        c.permission(site.company in allowed_companies() and (not sites or site.name in sites))
    return site


def _scope(canteen, date):
    c.permission(is_allowed())
    site = _site(canteen)
    day = getdate(date or getdate())
    c.require(day and 1 < day.year < 9999, "请选择有效的对账月份。")
    return site, get_first_day(day), get_last_day(day)


def _groups(site, start, end, *, lock=False):
    # Use today's real queue, then select whole periods. Supplying month-end
    # as the queue date would silently truncate a weekly cycle across months.
    for group in reconciliation_tasks.open_groups(site, getdate(), lock=lock):
        if not group.lines or getdate(group.end) < start or getdate(group.start) > end:
            continue
        receipts = {r["purchase_receipt"] for r in group.lines}
        if not all(frappe.has_permission(finance.RECEIPT, "read", doc=name) for name in receipts):
            continue
        reason = ""
        if not group.policy:
            reason = "验收日期缺少有效的对账规则，请先核对生效期间。"
        elif not frappe.has_permission("Supplier", "read", doc=group.supplier):
            reason = "请由有权查阅该供应商的财务人员办理。"
        basis = [frappe.session.user, site.company, site.name, start, group.supplier, group.currency,
                 group.policy, group.start, group.end, sorted(group.lines, key=lambda row: row["receipt_item"])]
        digest = hashlib.sha256(json.dumps(basis, sort_keys=True, default=str, allow_nan=False).encode()).hexdigest()
        lines = [{key: row[key] for key in ("item_name", "quantity", "uom", "purchase_receipt", "disputed")}
                 for row in group.lines]
        yield group, dict(supplier=group.supplier, currency=group.currency, start=str(group.start), end=str(group.end),
                          lines=lines, fingerprint=digest, can_create=not reason, reason=reason)


@frappe.whitelist(methods=["GET", "POST"])
def preview(canteen, date=None):
    site, start, end = _scope(canteen, date)
    groups = [view for _, view in _groups(site, start, end)]
    lines = [line for group in groups for line in group["lines"]]
    facts = {
        "待对账供应商数": len({group["supplier"] for group in groups}),
        "待对账组数": len(groups),
        "可生成对账草稿组数": sum(group["can_create"] for group in groups),
        "跨月对账组数": sum(group["start"][:7] != group["end"][:7] for group in groups),
        "待对账收货单数": len({line["purchase_receipt"] for line in lines}),
        "待对账明细行数": len(lines),
        "其中暂缓明细行数": sum(bool(line["disputed"]) for line in lines),
    }
    return dict(start=str(start), end=str(end), groups=groups, facts=facts, notes=[
        "按供应商、币种和生效的对账周期分组。跨月周期完整保留，可能同时出现在相邻月份，请勿跨月累加。",
        "可对账量已扣除退货、草稿占用和已确认数量。暂缓行保留原争议，需另行核对。",
        "确认后仅生成所选组的一份对账草稿。供应商确认、审核、开票及付款须另行办理。",
    ])


def _lines(rows):
    return sorted((r.get("purchase_receipt"), r.get("receipt_item"), r.get("item_code"),
                   c.decimal(r.get("quantity")), bool(r.get("disputed")), r.get("reason") or "") for r in rows)


@frappe.whitelist(methods=["POST"])
def create_draft(canteen, date, fingerprint):
    site, start, end = _scope(canteen, date)
    c.require(isinstance(fingerprint, str) and len(fingerprint) == 64, CHANGED)
    c.lock_company(site.company)
    for group, view in _groups(site, start, end, lock=True):
        if view["fingerprint"] != fingerprint:
            continue
        c.require(view["can_create"], view["reason"])
        source = group.lines[0]
        name = reconciliation_tasks.start_statement(source["purchase_receipt"], source["receipt_item"])
        # The native action re-resolves the receipt's canteen and current queue.
        # Roll back the POST if that second resolution changed the selected scope.
        doc = c.linked(c.STATEMENT, name, lock=True)
        c.require(doc.docstatus == 0 and doc.company == site.company and doc.canteen == site.name
                  and doc.supplier == group.supplier and doc.currency == group.currency and doc.policy == group.policy
                  and getdate(doc.from_date) == getdate(group.start) and getdate(doc.to_date) == getdate(group.end)
                  and _lines(doc.items) == _lines(group.lines), CHANGED)
        return dict(doctype=c.STATEMENT, name=doc.name, created=True)
    frappe.throw(CHANGED)


def _cost(rows, expected, currency, limit):
    """Use total verified consumption / total diners. A missing day invalidates the month."""
    if not expected or len(rows) != len(expected):
        return None
    seen = set()
    cost = persons = c.ZERO
    for row in rows:
        if row.get("stage") != "已日结" or not row.get("date") or row.get("currency") != currency:
            return None
        day = getdate(row["date"])
        if day in seen or day not in expected:
            return None
        seen.add(day)
        try:
            used = Decimal(str(row.get("used_value")))
            count = Decimal(str(row.get("actual")))
        except InvalidOperation:
            return None
        if not used.is_finite() or not count.is_finite() or used <= 0 or count <= 0 or count != count.to_integral_value():
            return None
        cost += used
        persons += count
    actual = (cost / persons).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    if actual > limit:
        return dict(limit=float(limit), actual=float(actual), currency=currency)
    return None


def cost_alert(site, day):
    """Optional site config: tjy_meal_cost_budgets[company][canteen]["YYYY-MM"] = {limit, currency}."""
    config = frappe.conf.get("tjy_meal_cost_budgets")
    if not config or not day:
        return None
    month = getdate(day)
    for key in (site.company, site.name, month.strftime("%Y-%m")):
        config = config.get(key) if isinstance(config, dict) else None
    if not isinstance(config, dict) or not config.get("currency"):
        return None
    try:
        limit = Decimal(str(config.get("limit")))
    except InvalidOperation:
        return None
    if not limit.is_finite() or limit <= 0 or not _finance_user():
        return None
    if not all(frappe.has_permission(dt, "read") for dt in (c.CANTEEN, c.WEEK, c.DAY, "Stock Ledger Entry")):
        return None
    currency = frappe.db.get_value("Company", site.company, "default_currency")
    if config["currency"] != currency:
        return None
    start, end = get_first_day(month), min(get_last_day(month), getdate())
    if end < start:
        return None
    try:
        current = _site(site.name)
        if current.company != site.company or current.service_mode == "园外供餐":
            return None
        expected = set()
        for row in home_tasks.scoped_weeks(current):
            monday = getdate(row.week_start)
            if row.docstatus != 1 or monday > end or monday + timedelta(days=6) < start:
                continue
            week = c.linked(c.WEEK, row.name)
            planned = {d for d in online_dates(week, effective_dates(week)) if start <= d <= end}
            if expected.intersection(planned):
                return None
            expected.update(planned)
        if not expected:
            return None
        ctx = reports.Context(dict(company=site.company, canteen=site.name, from_date=start, to_date=end))
        return _cost(reports.operations_report(ctx)[1], expected, currency, limit)
    except (frappe.PermissionError, frappe.DoesNotExistError, frappe.ValidationError):
        frappe.clear_last_message()
        return None
