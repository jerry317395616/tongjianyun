"""Canteen opening milestones and renewal tasks derived from scoped operating records."""

from collections import defaultdict
from datetime import timedelta

import frappe
from frappe.utils import cint, getdate, now_datetime

from tongjianyun.business_roles import ADMIN_ROLES, HEALTH, SAFETY
from tongjianyun.canteen_ops import common

RECORD = "Tongjianyun Canteen Opening Record"
CANTEEN_ITEM = "登记食堂证照"
HEALTH_ITEM = "核对从业人员健康证"
ITEMS = {"食堂": CANTEEN_ITEM, "从业人员": HEALTH_ITEM}
REQUIREMENTS = "opening_credential_types"


def tracked_role():
    return bool(common.roles() & {*ADMIN_ROLES, HEALTH, SAFETY, "System Manager"})


def visible_at(site):
    return bool(site and tracked_role() and frappe.has_permission(common.CREDENTIAL, "read")
                and frappe.has_permission(common.CANTEEN, "read", doc=site.name))


def _opening_records(site, item=None):
    filters = {"company": site.company, "canteen": site.name}
    if item:
        filters["item"] = item
    return {r.item: r for r in frappe.get_all(RECORD, filters=filters, fields=["item", "completed_at", "detail"])}


def _requirements(site):
    return tuple(dict.fromkeys(
        line.strip() for line in (site.get(REQUIREMENTS) or "").splitlines() if line.strip()
    ))


def _roster(site, today):
    from tongjianyun import canteen_staffing as staff

    if not frappe.db.exists("DocType", staff.SHIFT):
        return False, {}
    end = today + timedelta(days=6)
    rules = frappe.get_all(staff.RULE, filters={
        "company": site.company, "canteen_name": site.canteen_name, "docstatus": 1,
        "start_date": ("<=", end), "end_date": (">=", today),
    }, fields=["name", "start_date", "end_date", "day_scope", "shift_type", "shift_location",
               "designation", "department", "coverage_start", "coverage_end", "minimum_staff"])
    if not rules:
        return False, {}

    roster = staff.Roster(site.company, today, end, now_datetime(), weekly_evidence=True)
    assignments = {slot.assignment.name: slot.assignment.employee for slots in roster.slots.values() for slot in slots}
    employees, unresolved = set(), False
    for rule in rules:
        days = [day for day in staff._between(max(today, getdate(rule.start_date)), min(end, getdate(rule.end_date)))
                if rule.day_scope != staff.WEEKDAYS or day.weekday() < 5]
        confirmed = set()
        for day in days:
            line = roster.coverage(rule, day)
            matched = line.data["assignments"]
            if line.data["plan_gap"] is None:
                unresolved |= bool(matched)
            else:
                confirmed.update(assignments[name] for name in matched)
        unresolved |= bool(days and not confirmed)
        employees.update(confirmed)
    names = frappe.get_all("Employee", filters={"company": site.company, "name": ("in", sorted(employees))},
                           fields=["name", "employee_name"], order_by="employee_name asc, name asc") if employees else []
    return bool(names and not unresolved), {row.name: row.employee_name or row.name for row in names}


def _documents(site, item=None, *, viewer=False):
    filters = {"company": site.company, "canteen": site.name, "docstatus": ("<", 2),
               "subject_kind": item or ("in", list(ITEMS))}
    query = frappe.get_list if viewer else frappe.get_all
    rows = query(common.CREDENTIAL, filters=filters, fields=[
        "name", "subject_kind", "credential_type", "employee", "from_date", "to_date", "docstatus", "evidence",
    ], limit_page_length=0, order_by="modified desc, name asc")
    rows = [row for row in rows if row.subject_kind == "食堂" or (row.employee and "健康" in (row.credential_type or ""))]
    locations = {row.name: row.evidence for row in rows if str(row.evidence or "").startswith("/private/files/")}
    files = frappe.get_all("File", filters={
        "attached_to_doctype": common.CREDENTIAL, "attached_to_name": ("in", list(locations)), "is_private": 1,
    }, fields=["attached_to_name", "file_url"]) if locations else []
    attached = {f.attached_to_name for f in files if locations.get(f.attached_to_name) == f.file_url}
    for row in rows:
        row.has_proof = row.name in attached
    return rows


def _valid(row, today):
    return bool(row.docstatus == 1 and row.has_proof and row.from_date and row.to_date
                and getdate(row.from_date) <= today <= getdate(row.to_date))


def snapshot(site, today):
    if not visible_at(site):
        return None
    return frappe._dict(today=getdate(today), requirements=_requirements(site), records=_opening_records(site),
                        rows=_documents(site, viewer=True), roster=_roster(site, getdate(today)))


def _missing_types(required, rows, today):
    valid = {(row.credential_type or "").strip() for row in rows if _valid(row, today)}
    return [name for name in required if name not in valid] if required else ([] if valid else [""])


def _missing_people(roster, rows, today):
    valid = {row.employee for row in rows if _valid(row, today)}
    return [employee for employee in roster if employee not in valid]


def _form(name, label="查看"):
    return dict(kind="form", doctype=common.CREDENTIAL, name=name, label=label)


def _list(site, kind):
    return dict(kind="list", doctype=common.CREDENTIAL, label="查看证照",
                filters={"company": site.company, "canteen": site.name, "subject_kind": kind})


def _action(site, kind, rows, *, credential_type=None, employee=None, label="登记证照"):
    drafts = [row for row in rows if row.docstatus == 0]
    if drafts:
        draft = drafts[0]
        review = draft.has_proof and frappe.has_permission(common.CREDENTIAL, "submit", doc=draft.name)
        edit = frappe.has_permission(common.CREDENTIAL, "write", doc=draft.name)
        status = "待复核提交" if draft.has_proof else "已有草稿"
        action = _form(draft.name, "复核提交" if review else "继续填写" if edit and not draft.has_proof else "查看草稿")
        return action, "等有权限人员提交" if draft.has_proof and not review else "" if edit or review else "等补录证照", status
    if not frappe.has_permission(common.CREDENTIAL, "create"):
        return _list(site, kind), "等证照登记", "待登记"
    defaults = {"company": site.company, "canteen": site.name, "subject_kind": kind}
    if credential_type:
        defaults["credential_type"] = credential_type
    if employee:
        defaults.update(employee=employee, credential_type="从业人员健康证")
    return dict(kind="opening-new", doctype=common.CREDENTIAL, label=label, defaults=defaults), "", "待登记"


def _staffing_action(site):
    from tongjianyun.canteen_staffing import RULE

    if frappe.has_permission(RULE, "read"):
        return dict(kind="list", doctype=RULE, label="查看岗位配置",
                    filters={"company": site.company, "canteen_name": site.canteen_name})


def steps(site, state=None):
    from tongjianyun.canteen_ops.home_opening import _step

    if not site:
        return {"canteen_credentials": _step(CANTEEN_ITEM, "待建食堂", "建立食堂档案后登记本食堂适用证照。", waiting_for="等食堂建档"),
                "worker_health": _step(HEALTH_ITEM, "待建食堂", "建立食堂档案后按本食堂岗位和排班核对。", waiting_for="等食堂建档")}
    if not state:
        return {}
    today = state.today
    confirmed, roster = state.roster
    scoped_employees = common.allowed_values("Employee")
    result = {}
    for key, kind in (("canteen_credentials", "食堂"), ("worker_health", "从业人员")):
        title = ITEMS[kind]
        archive = state.records.get(title)
        rows = [row for row in state.rows if row.subject_kind == kind]
        missing = _missing_types(state.requirements, rows, today) if kind == "食堂" else _missing_people(roster, rows, today)
        if archive:
            result[key] = dict(_step(title, "首次核对已完成", archive.detail, _list(site, kind), True),
                               at=str(archive.completed_at))
            continue
        if kind == "从业人员" and not confirmed:
            detail = "请确认本食堂岗位和近 7 天的已提交排班。"
            if roster:
                detail += f"已识别 {len(roster)} 人，另有岗位排班待确认。"
            result[key] = _step(title, "待确认从业人员名单", detail, _staffing_action(site), waiting_for="等确认人员名单")
            continue
        if not missing:
            detail = "适用证照均已提交且在有效期内。" if kind == "食堂" else f"已核对 {len(roster)} / {len(roster)} 人。"
            result[key] = _step(title, "首次核对已完成", detail, _list(site, kind), True)
            continue
        if kind == "食堂":
            target = missing[0]
            subset = [r for r in rows if not target or (r.credential_type or "").strip() == target]
            action, waiting, status = _action(site, kind, subset, credential_type=target)
            detail = f"待核对 {len(missing)} 项证照。{('缺少 ' + '、'.join(missing)) if target else '请登记一份有效的食堂证照。'}"
            result[key] = _step(title, status, detail, action, waiting_for=waiting)
        else:
            visible = [name for name in missing if not scoped_employees or name in scoped_employees]
            detail = f"已核对 {len(roster) - len(missing)} / {len(roster)} 人。"
            if not visible:
                result[key] = _step(title, "待补健康证", detail, waiting_for="等有权限人员办理")
                continue
            employee = visible[0]
            subset = [r for r in rows if r.employee == employee]
            action, waiting, status = _action(site, kind, subset, employee=employee, label="登记健康证")
            details = [["待补人员", "、".join(roster[name] for name in visible)]]
            result[key] = dict(_step(title, status, detail + f"待补 {len(missing)} 人。", action, waiting_for=waiting),
                               context={"rows": details})
    return result


def _remember(site, kind, today, detail, rows):
    if frappe.db.exists(RECORD, {"canteen": site.name, "item": ITEMS[kind]}):
        return
    frappe.get_doc({
        "doctype": RECORD, "company": site.company, "canteen": site.name, "item": ITEMS[kind],
        "completed_at": now_datetime(), "detail": detail,
        "credential_references": "\n".join(sorted(row.name for row in rows if _valid(row, today))),
    }).insert(ignore_permissions=True, ignore_if_duplicate=True)


def record_opening(site, today=None, kind=None):
    if site.disabled:
        return
    today = getdate(today)
    archives = _opening_records(site, ITEMS.get(kind))
    for category in ([kind] if kind in ITEMS else ITEMS):
        if ITEMS[category] in archives:
            continue
        rows = _documents(site, category)
        if not any(_valid(row, today) for row in rows):
            continue
        if category == "食堂":
            if not _missing_types(_requirements(site), rows, today):
                _remember(site, category, today, "首次适用食堂证照已核对。", rows)
        else:
            confirmed, staff = _roster(site, today)
            if confirmed and not _missing_people(staff, rows, today):
                _remember(site, category, today, f"首次已核对 {len(staff)} / {len(staff)} 人。",
                          [row for row in rows if row.employee in staff])


def record_all_openings():
    for site in frappe.get_all(common.CANTEEN, filters={"disabled": 0},
                               fields=["name", "company", "canteen_name", "disabled", REQUIREMENTS]):
        record_opening(site)


def credential_submitted(doc, method=None):
    if doc.subject_kind in ITEMS:
        record_opening(frappe.get_doc(common.CANTEEN, doc.canteen), kind=doc.subject_kind)


def roster_changed(doc, method=None):
    if doc.doctype == "Shift Assignment" and doc.status != "Active":
        return
    filters = {"company": doc.company, "disabled": 0}
    if doc.doctype == "Tongjianyun Canteen Staffing Rule":
        filters["canteen_name"] = doc.canteen_name
    for site in frappe.get_all(common.CANTEEN, filters=filters,
                              fields=["name", "company", "canteen_name", "disabled", REQUIREMENTS]):
        record_opening(site, kind="从业人员")


def _renewal(q, site, kind, rows, today, threshold, *, credential_type=None, employee=None, person=None):
    submitted = [r for r in rows if r.docstatus == 1 and r.has_proof and r.from_date and r.to_date]
    valid = max((r for r in submitted if _valid(r, today)), key=lambda r: getdate(r.to_date), default=None)
    latest = valid or max((r for r in submitted if getdate(r.to_date) < today),
                          key=lambda r: getdate(r.to_date), default=None)
    future = min((r for r in submitted if getdate(r.from_date) > today),
                 key=lambda r: getdate(r.from_date), default=None)
    deadline = getdate(latest.to_date) if latest else None
    if valid and (deadline > threshold or (future and getdate(future.from_date) <= deadline + timedelta(days=1)
                                            and getdate(future.to_date) > deadline)):
        return
    identity = employee or credential_type or kind
    detail = person or credential_type or "食堂适用证照"
    if deadline:
        detail += f" · 有效期至 {deadline}"
    noun = "健康证" if employee else "食堂证照"
    defaults = dict(credential_type=credential_type, employee=employee, label="登记续证" if latest else "补登记")
    if future and not valid:
        action, waiting = _form(future.name, "查看待生效证照"), "等新证生效"
        title = noun + "待生效"
    elif future:
        action, waiting = _form(future.name, "核对续证衔接"), ""
        title = "核对" + noun + "续证衔接"
    else:
        action, waiting, _ = _action(site, kind, rows, **defaults)
        title = ("更换已到期" if deadline and deadline < today else "续办即将到期" if valid else "补充") + noun
    q.add(("credential-renewal", kind, identity), title, action, detail=detail,
          date=deadline, deadline=bool(deadline), waiting=bool(waiting), waiting_for=waiting,
          group="safety", priority=14)


def renewal_tasks(q, site, state):
    if not state or not state.records:
        return
    today = state.today
    policy = common.active_policy(site.name, today, required=False)
    threshold = today + timedelta(days=cint(policy.credential_warning_days) if policy else 30)
    if CANTEEN_ITEM in state.records:
        grouped = defaultdict(list)
        for row in state.rows:
            if row.subject_kind == "食堂":
                grouped[(row.credential_type or "").strip()].append(row)
        for kind in state.requirements or tuple(grouped) or ("",):
            _renewal(q, site, "食堂", grouped[kind], today, threshold, credential_type=kind)
    if HEALTH_ITEM in state.records:
        _, roster = state.roster
        allowed_employees = common.allowed_values("Employee")
        grouped = defaultdict(list)
        for row in state.rows:
            if row.subject_kind == "从业人员":
                grouped[row.employee].append(row)
        for employee, person in roster.items():
            if not allowed_employees or employee in allowed_employees:
                _renewal(q, site, "从业人员", grouped[employee], today, threshold, employee=employee, person=person)


def canteen_updated(doc, method=None):
    if not doc.is_new() and doc.has_value_changed(REQUIREMENTS):
        record_opening(doc, kind="食堂")
