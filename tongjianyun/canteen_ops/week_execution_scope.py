"""Confirmed operating dates and evidence for service before online kitchen operations started."""
import json
from datetime import timedelta

import frappe
from frappe.utils import getdate, now

from tongjianyun.canteen_ops import common as c, meal_operations as ops
from tongjianyun.canteen_ops.task_menus import WeekMenus

SERVICE = "Tongjianyun Weekly Meal Service"
SCOPE = "Tongjianyun Week Execution Scope"
STANDALONE_START = "standalone_start"
MUTABLE_STAGES = {"准备中", "周食谱编排中", "待食谱审核", "待库存核对", "采购与备料中", "供餐执行中"}
HISTORY_STAGES = MUTABLE_STAGES | {"待周核验", "供餐已核验", "待全部办结"}


def service_for_menu(week, *, lock=False):
    from tongjianyun.canteen_ops.service_flow import _menu_scope

    if not week.get("week_start") or not week.get("company") or not frappe.db.exists("DocType", SERVICE, cache=True):
        return None
    try:
        canteen, monday = _menu_scope(week)
    except frappe.ValidationError:
        frappe.clear_last_message()
        return None
    return frappe.db.get_value(SERVICE, {"company": week.company, "canteen": canteen, "week_start": monday,
                               "docstatus": ("<", 2)}, ["name", "company", "canteen", "week_start", "amended_from"],
                               as_dict=True, for_update=lock)


def _stored(service, *, lock=False):
    # A revision inherits the original recorded facts until the revision records a change.
    if not service.name or not frappe.db.exists("DocType", SCOPE, cache=True):
        return None
    name = service.name
    seen = set()
    while name and name not in seen:
        seen.add(name)
        entry = frappe.db.get_value(SCOPE, name, ["name", "start_date", "history_json", "modified",
                                   "confirmed_by", "confirmed_at"], as_dict=True, for_update=lock)
        if entry:
            return entry
        name = frappe.db.get_value(SERVICE, name, "amended_from")
    return None


def execution_start(service, *, lock=False):
    entry = _stored(service, lock=lock)
    return getdate(entry.start_date if entry else service.week_start)


def _standalone_start(week):
    snapshot = frappe.parse_json(week.get("population_snapshot") or "{}")
    return getdate(snapshot[STANDALONE_START]) if snapshot.get(STANDALONE_START) else None


def execution_start_for_menu(week, *, lock=False, service=None):
    service = service if service is not None else service_for_menu(week, lock=lock)
    entry = _stored(service, lock=lock) if service else None
    return getdate(entry.start_date) if entry else (_standalone_start(week) or getdate(week.week_start))


def standalone_draft_start(week, serving=None):
    """Propose today's start only for an untouched draft outside the weekly workflow."""
    if week.docstatus or any(week.get(field) for field in (
            "meals", "material_request", "population_snapshot", "amended_from", "review_pending")):
        return None
    today = getdate()
    monday = getdate(week.week_start)
    canteen = week.get("custom_tjy_canteen")
    if not canteen or not monday < today <= monday + timedelta(days=4):
        return None
    if serving is None:
        from tongjianyun.canteen_ops.service_calendar import scheduled_dates

        serving = scheduled_dates(week)
    if not serving or not min(serving) < today <= max(serving):
        return None
    from tongjianyun.canteen_ops.menu_workflow import enabled

    if enabled() or service_for_menu(week):
        return None
    if frappe.db.get_value(c.CANTEEN, canteen, "service_mode") not in ("自主经营", "委托承包"):
        return None
    if frappe.db.exists("Production Plan", {"custom_meal_week": week.name, "docstatus": ("<", 2)}):
        return None
    site_week = frappe._dict(company=week.company, canteen=canteen, week_start=monday)
    recorded, _, _ = _online_days(site_week, week)
    return None if any(day < today for day in recorded) else today


def historical_proof(service):
    entry = _stored(service)
    if not entry:
        return {}
    records = json.loads(entry.history_json or "{}")
    return {"start": str(entry.start_date), "confirmed_by": entry.confirmed_by, "confirmed_at": str(entry.confirmed_at),
            "history": [records[key] for key in sorted(records)]}


def _menu(service, lock=False):
    monday = getdate(service.week_start)
    menu, options = WeekMenus(service.company, [monday], lock=lock).match(service.canteen, monday)
    c.require(menu or not options, "请先在每周膳食任务中确认本食堂对应的周食谱。")
    return menu


def _dates(service, menu):
    monday = getdate(service.week_start)
    if menu and menu.docstatus == 1:
        from tongjianyun.canteen_ops.service_calendar import effective_dates
        return effective_dates(frappe.get_doc(c.WEEK, menu.name))
    from tongjianyun.canteen_ops.term_schedule import term_weeks
    term = frappe.get_doc(c.TERM, service.term_project)
    return {getdate(day) for day in term_weeks(term).get(monday, {}).get("days", [])}


def _online_days(service, menu, *, lock=False):
    start = getdate(service.week_start)
    end = start + timedelta(days=6)
    actual = set()
    closed = set()
    kitchen = set()

    def rows(dt, filters, fields):
        return c.locked_rows(dt, filters, fields) if lock else frappe.get_all(dt, filters=filters, fields=fields)

    if menu:
        days = rows(c.DAY, {"company": service.company, "meal_week": menu.name, "docstatus": ("<", 2)},
                    ["meal_date", "docstatus"])
        kitchen.update(getdate(row.meal_date) for row in days)
        actual.update(kitchen)
        closed.update(getdate(row.meal_date) for row in days if row.docstatus == 1)
    for dt, date_field in ((c.SAMPLE, "meal_date"), (ops.FEEDBACK, "service_date"), (ops.HANDOVER, "service_date"),
                           (ops.DELIVERY, "service_date"), (c.COMPANION, "meal_date")):
        filters = {"company": service.company, "canteen": service.canteen, date_field: ("between", [start, end]),
                   "docstatus": ("<", 2)}
        actual.update(getdate(row.get(date_field)) for row in rows(dt, filters, [date_field]))
    return actual, closed, kitchen


def _proof_files(service, entry=None):
    parents = {service.name}
    if entry:
        parents.add(entry.name)
        parents.update(r.get("source_service", entry.name) for r in json.loads(entry.history_json or "{}").values())
    return frappe.get_all("File", filters={"attached_to_doctype": SERVICE, "attached_to_name": ("in", list(parents)),
                          "is_folder": 0}, fields=["name", "file_name", "attached_to_name", "content_hash", "file_url"],
                          order_by="creation desc")


def historical_pending(service, expected_dates, *, lock=False, week=None):
    entry = _stored(service, lock=lock)
    if not entry:
        start = _standalone_start(week) if week else None
        return {getdate(d) for d in expected_dates if start and getdate(d) < start}
    dates = {getdate(d) for d in expected_dates if getdate(d) < getdate(entry.start_date)}
    if not dates:
        return set()
    if not service.get("company") or not service.get("canteen"):
        service = frappe.get_doc(SERVICE, service.name, for_update=lock)
    menu = _menu(service, lock)
    online, closed, kitchen = _online_days(service, menu, lock=lock)
    valid_files = {f.name: (f.attached_to_name, f.content_hash) for f in _proof_files(service, entry)}
    history = json.loads(entry.history_json or "{}")
    resolved = set(closed)
    for date in dates - kitchen:
        record = history.get(str(date), {})
        if date not in online and record.get("status") == "未供餐" and record.get("reason"):
            resolved.add(date)
        elif record.get("status") == "已供餐" and record.get("reason") and record.get("file") and (
            valid_files.get(record["file"]) == (record.get("source_service", entry.name), record.get("content_hash"))
        ):
            resolved.add(date)
    return dates - resolved


def _can_edit(service, history=False):
    return bool(service.docstatus == 0 and service.workflow_state in (HISTORY_STAGES if history else MUTABLE_STAGES)
                and service.service_mode in ("自主经营", "委托承包") and {"采购经办员", "童健云管理员"} & c.roles()
                and service.has_permission("write"))


def _editable(name, history=False):
    record = c.linked(SERVICE, name)
    c.permission(_can_edit(record, history), "请由本园有周总单办理权限的采购经办员在归档送审前确认。")
    c.lock_company(record.company)
    record = c.linked(SERVICE, name, "write", lock=True)
    c.permission(_can_edit(record, history))
    menu = _menu(record, lock=True)
    if not history:
        c.require(not menu or not menu.kitchen_reconciled, "厨房已周核销，线上执行起始日已固定。")
    return record, menu


def _latest(service, dates, online_dates):
    first = getdate(service.week_start)
    return min(max(first, getdate()), max(dates, default=first), min(online_dates, default=first + timedelta(days=6)))


def _earliest_start(service, menu):
    snapshot = frappe.db.get_value(c.WEEK, menu.name, "population_snapshot") if menu else None
    return _standalone_start({"population_snapshot": snapshot}) or getdate(service.week_start)


@frappe.whitelist()
def get_scope(name):
    service = c.linked(SERVICE, name)
    c.require(service.service_mode in ("自主经营", "委托承包"), "此功能适用于园内厨房供餐。")
    entry = _stored(service)
    menu = _menu(service)
    dates = _dates(service, menu)
    online, closed, kitchen = _online_days(service, menu)
    latest = _latest(service, dates, online)
    earliest = _earliest_start(service, menu) if not entry else getdate(service.week_start)
    start = getdate(entry.start_date) if entry else earliest
    past = sorted(d for d in dates if d < start) if entry else []
    history = json.loads(entry.history_json or "{}") if entry else {}
    files = [f for f in _proof_files(service, entry) if f.content_hash and frappe.has_permission("File", "read", doc=f.name)]
    urls = {f.name: f.file_url for f in files}
    pending = historical_pending(service, past) if past else set()
    results = []
    for day in past:
        record = history.get(str(day), {})
        status = ("已日结" if day in closed else "已有厨房记录，待核对" if day in kitchen
                  else "已有现场记录，待核实" if day in pending and day in online
                  else "历史待补录" if day in pending else record.get("status"))
        results.append({"date": str(day), "status": status, "reason": record.get("reason"),
                        "online": day in kitchen, "has_service_record": day in online, "file_url": urls.get(record.get("file"))})
    return {"confirmed": bool(entry), "start_date": str(start), "week_start": str(service.week_start),
            "earliest_start": str(earliest), "latest_start": str(latest), "suggested_start": str(latest),
            "can_edit": bool(_can_edit(service, history=bool(entry)) and (entry or not menu or not menu.kitchen_reconciled)),
            "days": results, "files": [{"name": f.name, "file_name": f.file_name} for f in files if f.attached_to_name == name],
            "version": str(entry.modified) if entry else None}


def _write(service, start, history, existing):
    fields = {"start_date": start, "history_json": json.dumps(history, ensure_ascii=False, sort_keys=True),
              "confirmed_by": existing.confirmed_by if existing else frappe.session.user,
              "confirmed_at": existing.confirmed_at if existing else now()}
    if existing and existing.name == service.name:
        doc = frappe.get_doc(SCOPE, service.name)
        doc.update(fields)
    else:
        doc = frappe.get_doc({"doctype": SCOPE, "weekly_service": service.name, **fields})
    from tongjianyun.tongjianyun.doctype.tongjianyun_week_execution_scope.tongjianyun_week_execution_scope import changing_scope
    token = changing_scope.set(True)
    try:
        doc.save(ignore_permissions=True)
    finally:
        changing_scope.reset(token)


@frappe.whitelist(methods=["POST"])
def confirm_start(name, start_date):
    service, menu = _editable(name)
    c.require(start_date, "请选择线上执行起始日。")
    start = getdate(start_date)
    entry = _stored(service, lock=True)
    if entry:
        c.require(start == getdate(entry.start_date), "本周已确认线上执行起始日，请刷新查看。")
        return get_scope(name)
    dates = _dates(service, menu)
    online, _, _ = _online_days(service, menu, lock=True)
    latest = _latest(service, dates, online)
    earliest = _earliest_start(service, menu)
    c.require(earliest <= start <= latest,
              f"线上执行起始日须在 {earliest} 至 {latest} 之间，已登记现场业务的日期须纳入线上执行。")
    _write(service, start, {}, None)
    return get_scope(name)


@frappe.whitelist(methods=["POST"])
def confirm_history(name, date, status, reason, version, file=None):
    service, menu = _editable(name, history=True)
    entry = _stored(service, lock=True)
    c.require(entry and str(entry.modified) == str(version), "执行记录已更新，请刷新后再确认。")
    c.require(date and status in ("已供餐", "未供餐") and str(reason or "").strip(), "请选择实际供餐情况并填写核实说明。")
    day = getdate(date)
    c.require(day in _dates(service, menu) and day < getdate(entry.start_date), "请选择执行起始日以前的计划供餐日。")
    online, _, kitchen = _online_days(service, menu, lock=True)
    c.require(day not in kitchen, "当天已有厨房单据，请从该日原记录办理日结。")
    c.require(day not in online or status == "已供餐", "当天已有现场供餐记录，请核实原单据及供餐凭证。")
    content_hash = None
    if status == "已供餐":
        content_hash = frappe.db.get_value("File", {"name": file or "", "attached_to_doctype": SERVICE,
                      "attached_to_name": name, "is_folder": 0}, "content_hash", for_update=True)
        c.require(content_hash, "请先将当天的原始供餐记录上传为本周总单的附件，并选择该凭证。")
        frappe.get_doc("File", file).check_permission("read")
    records = json.loads(entry.history_json or "{}")
    records[str(day)] = {"date": str(day), "status": status, "reason": str(reason).strip(), "file": file if status == "已供餐" else None,
                         "content_hash": content_hash, "source_service": service.name,
                         "reviewed_by": frappe.session.user, "reviewed_at": str(now())}
    _write(service, getdate(entry.start_date), records, entry)
    return get_scope(name)


def flag_changed_file(doc, method=None):
    """A removed, replaced or moved attachment must be visible on a signed week."""
    before = doc.get_doc_before_save() if method == "on_update" else None
    if method == "on_update" and not before:
        return
    bindings = {row.attached_to_name for row in (doc, before)
                if row and row.attached_to_doctype == SERVICE and row.attached_to_name}
    if not bindings or not frappe.db.exists("DocType", SCOPE, cache=True):
        return
    identity = ("attached_to_doctype", "attached_to_name", "content_hash", "is_folder")
    if before and all(before.get(key) == doc.get(key) for key in identity):
        return
    for name in sorted(bindings):
        source = frappe.db.get_value(SERVICE, name, ["company", "canteen", "week_start"], as_dict=True)
        if not source:
            continue
        # Serialise against final signoff. Revisions may still use a file on their original.
        c.lock_company(source.company)
        signed = c.locked_rows(SERVICE, {**source, "docstatus": 1, "workflow_state": "已归档"}, ["name"])
        for week in signed:
            entry = _stored(week, lock=True)
            records = json.loads(entry.history_json or "{}").values() if entry else ()
            for row in records:
                if row.get("file") != doc.name:
                    continue
                if (method == "after_delete" or doc.attached_to_doctype != SERVICE or doc.is_folder
                        or doc.attached_to_name != row.get("source_service")
                        or doc.content_hash != row.get("content_hash")):
                    frappe.db.set_value(SERVICE, week.name, "archive_recheck", 1, update_modified=False)
                    break
