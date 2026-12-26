"""Triage current exceptions using the native rectification record and independent review."""
from collections import Counter

import frappe
from frappe.utils import getdate

from tongjianyun import business_roles as roles
from tongjianyun.canteen_ops import common as c, home_tasks, operations_center as oc, reports, safety

CATEGORIES = {
    "stock": "库存", "delivery": "采购与验收", "buy": "采购与验收", "population": "供餐",
    "menu": "供餐", "execution": "供餐", "nutrition": "食品安全", "diet": "食品安全",
    "shifts": "人员与证照", "health": "人员与证照",
}


def _may_assign():
    return bool((c.roles() & {*roles.ADMIN_ROLES, roles.SAFETY, "System Manager"})
                and frappe.has_permission(c.FINDING, "create") and frappe.has_permission(c.FINDING, "read"))


def _candidates(site):
    if not _may_assign():
        return []
    return _school_writers(site)


def _school_writers(site):
    users = frappe.get_all("User Permission", filters={
        "allow": "Company", "for_value": site.company, "apply_to_all_doctypes": 1}, pluck="user")
    if not users:
        return []
    allowed = []
    for r in frappe.get_all("User", filters={"name": ["in", users], "enabled": 1, "user_type": "System User"},
                            fields=["name", "full_name"], order_by="full_name asc"):
        if r.name in ("Administrator", "Guest"):
            continue
        limits = c.allowed_values(c.CANTEEN, r.name)
        assigned = c.roles(r.name)
        if roles.SUPPLIER in assigned or (limits and site.name not in limits):
            continue
        duties = [role for role in roles.SCHOOL_ROLES if role in assigned]
        if duties and frappe.has_permission(c.FINDING, "write", user=r.name):
            allowed.append(dict(value=r.name, label=(r.full_name or r.name) + " · " + " / ".join(duties)))
    return allowed


def _context(site, day):
    return reports.Context(dict(company=site.company, canteen=site.name,
                                from_date=str(day - 29 * oc.DAY), to_date=str(day)))


def _detected(site, day, ctx, cards=None):
    rows = {}
    for problem in reports.data_quality(ctx)[1]:
        src, dt = problem.get("source"), problem["source_type"]
        if not src or problem.get("finding"):
            continue
        key = problem["finding_key"]
        rows[key] = dict(key=key, category=problem["category"], title=problem["rule"],
                         state="待跟进", note=problem["fact"], date=str(problem["date"]),
                         role=oc.DUTIES.get(problem["category"], roles.DIRECTOR),
                         action=home_tasks.form(dt, src, "核对来源"), source=src, source_type=dt)
    if cards is None:
        cards = oc.checks(site, day)
    for card in cards:
        if card["state"] not in (oc.BLOCKED, oc.REVIEW):
            continue
        category = CATEGORIES.get(card["key"])
        if category is None:
            # Keep the card in readiness. Never guess who may see or assign its evidence.
            frappe.logger("tongjianyun").warning(
                "Unmapped readiness check %r on %s for %s", card["key"], day, site.name
            )
            continue
        if not ctx.can_audit(category):
            continue
        key = safety.finding_key("供餐准备", site.name, f'{day}-{card["key"]}')
        rows[key] = dict(key=key, category=category, title=card["title"], state=card["state"],
                         note=card["note"], date=str(day), role=card["role"], source=site.name,
                         source_type=c.CANTEEN, action=card["action"] or oc._component("readiness", day, "核对准备"))
    if oc.can_analyze():
        from tongjianyun.canteen_ops import settlement_preview

        alert = settlement_preview.cost_alert(site, day)
        if alert:
            key = safety.finding_key("每餐成本", site.name, day.strftime("%Y-%m"))
            rows[key] = dict(key=key, category="财务", title="月均每餐成本超出预算", state=oc.BLOCKED,
                             note=f'{alert["actual"]} / 预算 {alert["limit"]} {alert["currency"]}',
                             date=str(day), role=roles.FINANCE, source=site.name, source_type=c.CANTEEN,
                             action=oc._component("director", day, "核对成本"))
    return rows


def _can_view(ctx, row):
    return row.assigned_to == frappe.session.user or ctx.can_audit(row.category)


def _tracked(site, ctx, detected):
    conditions = dict(company=site.company, canteen=site.name, docstatus=["<", 2])
    fields = ("name", "finding_key", "finding_title", "category", "progress", "assigned_to",
              "due_date", "creation", "modified")
    today = getdate()
    for row in home_tasks.visible(c.FINDING, conditions, fields):
        # Even an archived finding must not resurface as a new assignment.
        detected.pop(row.finding_key, None)
        if not _can_view(ctx, row):
            continue
        if row.progress == "已销项" and getdate(row.modified or row.creation) < today - 90 * oc.DAY:
            continue
        overdue = row.progress != "已销项" and row.due_date and getdate(row.due_date) < today
        yield dict(key=row.finding_key or row.name, category=row.category, title=row.finding_title,
                   state=row.progress, role=oc.DUTIES.get(row.category, roles.DIRECTOR),
                   note=row.name, date=str(getdate(row.creation)), assignee=row.assigned_to,
                   due=str(row.due_date or ""), overdue=bool(overdue), finding=row.name,
                   action=home_tasks.form(c.FINDING, row.name, "办理整改" if row.progress == "待整改" else
                                          "查看记录" if row.progress == "已销项" else "核对复核"))


def _issue_rows(site, day, cards=None):
    ctx = _context(site, day)
    detected = _detected(site, day, ctx, cards)
    # Exhaust the iterator first. It removes tracked (including closed) keys from detected.
    tracked = list(_tracked(site, ctx, detected))
    return tracked, detected


@frappe.whitelist(methods=["GET", "POST"])
def snapshot(canteen, date=None):
    """Return the readiness checklist and the current user's open issue count."""
    site = oc.scope(canteen)
    day = oc.period_date(date or getdate() + oc.DAY)
    cards = oc.checks(site, day)
    priority = (oc.BLOCKED, oc.REVIEW, oc.LATER, oc.READY, oc.SKIP)
    rows = sorted(cards, key=lambda card: priority.index(card["state"]))
    active = None
    before = len(frappe.local.message_log or [])
    try:
        tracked, detected = _issue_rows(site, day, cards)
        active = len(detected) + sum(row["state"] != "已销项" for row in tracked)
    except (frappe.ValidationError, frappe.PermissionError, frappe.DoesNotExistError):
        # A problem in the optional reports must not hide an authorized checklist.
        if frappe.local.message_log:
            del frappe.local.message_log[before:]
    return dict(date=str(day), rows=rows, counts=oc.summarize(rows), active_issues=active)


@frappe.whitelist(methods=["GET", "POST"])
def issues(canteen, date=None):
    site = oc.scope(canteen)
    day = oc.period_date(date)
    tracked, detected = _issue_rows(site, day)
    candidates = _candidates(site) if detected else []
    for r in detected.values():
        source_type = r.pop("source_type")
        r["assignable"] = bool(candidates and source_type in safety.FINDING_SOURCES)
        r.pop("source")
    rows = sorted([*tracked, *detected.values()], key=lambda r: (
        r["state"] == "已销项", not r.get("overdue"), r["state"] not in ("需处理", "待复核"), r.get("due") or r["date"]))
    repeat = Counter(r["title"] for r in rows)
    return dict(date=str(day), today=str(getdate()), rows=rows, candidates=candidates,
                recurring=[dict(title=k, count=n) for k, n in repeat.most_common(5) if n > 1])


@frappe.whitelist(methods=["POST"])
def assign(canteen, date, key, assigned_to, due_date):
    site = oc.scope(canteen)
    c.permission(_may_assign())
    c.require(isinstance(key, str) and len(key) == 64, "请从异常中心选择需要跟进的事项。")
    c.require(due_date and getdate(due_date) >= getdate(), "整改期限须为今天或以后的日期。")
    day = oc.period_date(date)
    c.lock_company(site.company)
    ctx = _context(site, day)
    existing = frappe.db.get_value(c.FINDING, dict(company=site.company, canteen=site.name, finding_key=key),
                                   "name", for_update=True)
    if existing:
        c.permission(_can_view(ctx, c.linked(c.FINDING, existing, lock=True)))
        return dict(name=existing, created=False)
    c.permission(any(r["value"] == assigned_to for r in _candidates(site)), "请选择本园有整改权限的在岗人员。")
    row = _detected(site, day, ctx).get(key)
    c.require(row and row["source_type"] in safety.FINDING_SOURCES, "原事项已经变化，请刷新异常中心后核对。")
    # A finding can be handled by an assignee without finance access.
    note = "请由财务人员核对原始依据。" if row["category"] == "财务" else row["note"]
    doc = frappe.get_doc(dict(doctype=c.FINDING, company=site.company, canteen=site.name, finding_key=key,
                              due_date=getdate(due_date), assigned_to=assigned_to, finding_title=row["title"],
                              category=row["category"], description=f'{row["date"]} · {note}',
                              source_type=row["source_type"], source=row["source"]))
    doc.flags.generated_finding = True
    doc.insert()
    c.permission(frappe.has_permission(c.FINDING, "write", doc=doc, user=assigned_to),
                 "此用户无法办理该食堂整改，请重新选择。")
    return dict(name=doc.name, created=True)
