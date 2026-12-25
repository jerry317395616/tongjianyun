"""Monthly service records and meal-level evidence for the native kitchen day."""

import re
from calendar import monthrange
from collections import defaultdict
from datetime import date

import frappe
from frappe.model import get_permitted_fields
from frappe.utils import getdate

from tongjianyun import meal_kitchen as kitchen
from tongjianyun.canteen_ops.common import (
    CANTEEN,
    DAY,
    FINDING,
    SAMPLE,
    WEEK,
    decimal,
    linked,
    permission,
    records,
    require,
)
from tongjianyun.canteen_ops.desk_labels import lookup_labels

FEEDBACK = "Tongjianyun Meal Class Feedback"
MEAL_FIELDS = ["meal_type", "planned_headcount", "actual_headcount", "actual_confirmed", "reason"]
DAY_FIELDS = [
    "name",
    "company",
    "meal_week",
    "meal_date",
    "status",
    "docstatus",
    "modified",
    "prepared_by",
    "kitchen_warehouse",
]
FIND_FIELDS = [
    "name",
    "source",
    "finding_title",
    "description",
    "progress",
    "due_date",
    "assigned_to",
    "rectification",
]


def children(doctype, parenttype, parentfield, names, fields):
    grouped = defaultdict(list)
    for start in range(0, len(names), 300):
        for row in frappe.get_all(
            doctype,
            filters={
                "parenttype": parenttype,
                "parentfield": parentfield,
                "parent": ["in", names[start : start + 300]],
            },
            fields=["parent", *fields],
            order_by="parent, idx",
        ):
            grouped[row.parent].append(row)
    return grouped


def available(doctype, filters, fields):
    return records(doctype, filters, fields) if frappe.has_permission(doctype, "read") else []


def meal_feedback(weeks, first, last, include_drafts=False):
    grouped = defaultdict(list)
    if not weeks:
        return grouped
    parents = available(
        FEEDBACK,
        {
            "meal_week": ["in", list(weeks)],
            "service_date": ["between", [first, last]],
            "docstatus": ["<", 2] if include_drafts else 1,
        },
        ["name", "meal_week", "service_date", "meal_type", "docstatus", "student_group", "attendance"],
    )
    lines = children(
        "Tongjianyun Meal Dish Feedback",
        FEEDBACK,
        "observations",
        [p.name for p in parents],
        ["dish", "acceptance", "weighed", "served_g", "plate_g"],
    )
    for p in parents:
        p.observations = lines[p.name]
        grouped[(p.meal_week, str(p.service_date), p.meal_type)].append(p)
    return grouped


def weighed(feedback):
    items = [line for p in feedback if p.docstatus == 1 for line in p.observations if line.weighed]
    return {
        "count": len(items),
        "served": sum(x.served_g or 0 for x in items),
        "left": sum(x.plate_g or 0 for x in items),
    }


def attendance_matches(meal, counts):
    """Confirm roster-based leave without clearing unrelated incidents."""
    if not counts or not counts["leave"] or counts["expected"] <= 0:
        return False
    if not (meal.planned_headcount == counts["enrolled"]
            and meal.actual_headcount == counts["expected"] == counts["present"]
            and counts["enrolled"] - counts["leave"] == counts["present"]):
        return False
    # The roster is authoritative. Only neutral attendance notes may be suppressed.
    # Keep contradictory counts and any additional incident text visible.
    text = re.sub(r"^【[^】]{0,12}(?:演练|测试)[^】]{0,8}】", "", (meal.reason or "").strip()).strip(" 。.")
    for part in re.split(r"[，,、。；;]\s*", text):
        part = re.sub(r"\s+", "", part)
        if part in ("", "按当日点名实供", "按点名实供", "与点名一致", "请假", "整日请假"):
            continue
        match = re.fullmatch(r"(整日请假|请假|点名实到|点名|实到|实供|出勤)(\d{1,8})人", part)
        if not match or int(match[2]) != counts["leave" if match[1].endswith("请假") else "present"]:
            return False
    return True


def meal_state(meals, findings, docstatus, counts=None):
    confirmed = [m for m in meals if m.actual_confirmed]
    adjusted = [m for m in confirmed if m.actual_headcount != m.planned_headcount]
    matched = [m for m in adjusted if attendance_matches(m, counts)]
    for m in meals:
        m.attendance_matched = m in matched
    archived = docstatus == 1
    stage = (
        "已结算"
        if archived
        else "待复核"
        if meals and len(confirmed) == len(meals)
        else "填写中"
        if confirmed
        else "待填写"
    )
    issues = [f"{m.meal_type}：{m.reason or '实供与计划不符'}" for m in adjusted if m not in matched] + [
        f.finding_title for f in findings
    ]
    if issues:
        service = "存在异常"
    elif not confirmed:
        service = "待供餐"
    elif len(confirmed) < len(meals):
        service = "供餐中"
    elif any(m.actual_headcount for m in confirmed):
        service = "正常供餐"
    else:
        service = "已停供"
    return dict(
        stage=stage,
        service=service,
        issues=issues,
        attendance_note=f"请假 {counts['leave']} 人，{len(matched)} 餐与点名一致" if matched else "",
        planned=sum(m.planned_headcount or 0 for m in meals),
        actual=sum(m.actual_headcount or 0 for m in confirmed) if confirmed else None,
        confirmed=len(confirmed),
    )


def month_limits(value):
    value = str(value or getdate().strftime("%Y-%m"))
    require(re.fullmatch(r"\d{4}-(0[1-9]|1[0-2])", value), "请选择有效月份。")
    first = date.fromisoformat(value + "-01")
    return first, first.replace(day=monthrange(first.year, first.month)[1])


@frappe.whitelist()
def board(month=None, filters=None):
    permission(frappe.has_permission(DAY, "read"))
    first, last = month_limits(month)
    native = frappe.parse_json(filters) if filters else []
    fields = set(get_permitted_fields(DAY)) | {"name", "modified", "creation", "docstatus", "owner"}
    require(
        isinstance(native, list)
        and all(isinstance(f, list) and len(f) in (4, 5) and f[0] == DAY and f[1] in fields for f in native),
        "请选择供餐记录的筛选条件。",
    )
    data = records(
        DAY,
        [[DAY, "meal_date", "between", [first, last]], [DAY, "docstatus", "<", 2], *[f[:4] for f in native]],
        DAY_FIELDS,
        order_by="meal_date desc, name desc",
    )
    names = [r.name for r in data]
    weeks = {r.meal_week for r in data}
    menus = (
        {
            w.name: w
            for w in available(WEEK, {"name": ["in", list(weeks)]}, ["name", "custom_tjy_canteen", "title"])
        }
        if weeks
        else {}
    )
    meals = children("Meal Kitchen Meal", DAY, "meals", names, MEAL_FIELDS)
    findings = defaultdict(list)
    if names:
        for f in available(
            FINDING, {"source_type": DAY, "source": ["in", names], "docstatus": ["<", 2]}, FIND_FIELDS
        ):
            findings[f.source].append(f)
    reviews = meal_feedback(weeks, first, last)
    sites = lookup_labels({CANTEEN: [w.custom_tjy_canteen for w in menus.values() if w.custom_tjy_canteen]})
    from tongjianyun.student_presence import kitchen_population
    populations = {}
    for r in data:
        w = menus.get(r.meal_week) or frappe._dict()
        r.canteen = w.custom_tjy_canteen
        r.site = sites.get(CANTEEN, {}).get(r.canteen) or r.canteen or r.company
        r.meals = meals[r.name]
        r.findings = findings[r.name]
        key = (r.company, getdate(r.meal_date))
        needs_check = any(m.actual_confirmed and m.actual_headcount != m.planned_headcount for m in r.meals)
        if key not in populations and (needs_check or (not r.docstatus and key[1] == getdate())):
            populations[key] = kitchen_population(*key)
        counts = populations.get(key)
        if counts and counts["present"] == counts["expected"] > 0:
            for meal in r.meals:
                if not meal.actual_confirmed and meal.planned_headcount == counts["enrolled"]:
                    meal.rollcall = counts["present"]
        r.update(meal_state(r.meals, r.findings, r.docstatus, counts))
        r.modified = str(r.modified)
        for m in r.meals:
            m.weigh = weighed(reviews[(r.meal_week, str(r.meal_date), m.meal_type)])
    return dict(
        rows=data,
        month=first.strftime("%Y-%m"),
        today=str(getdate()),
        exportable=frappe.has_permission(DAY, "export"),
        create=frappe.has_permission(DAY, "create"),
        write=frappe.has_permission(DAY, "write"),
        submit=frappe.has_permission(DAY, "submit"),
        finding_access=frappe.has_permission(FINDING, "read"),
        feedback_access=frappe.has_permission(FEEDBACK, "read"),
    )


def canteen_for(week):
    if week.get("custom_tjy_canteen"):
        return week.custom_tjy_canteen
    from tongjianyun.canteen_ops.task_menus import WeekMenus

    monday = getdate(week.week_start)
    index = WeekMenus(week.company, [monday])
    owners = [
        site.name
        for site in index.sites
        if (match := index.match(site.name, monday)[0]) and match.name == week.name
    ]
    return owners[0] if len(owners) == 1 else None


@frappe.whitelist()
def detail(name):
    day = linked(DAY, name)
    require(day.docstatus < 2, "该供餐记录已取消。")
    access = frappe.has_permission(WEEK, "read", doc=day.meal_week)
    week = linked(WEEK, day.meal_week) if access else None
    site = canteen_for(week) if week else None
    ledger = kitchen.get_kitchen_ledger(name, include_menu=True) if week and week.docstatus == 1 else {}
    samples = available(
        SAMPLE,
        {"meal_day": name, "docstatus": ["<", 2]},
        [
            "name",
            "meal_type",
            "dish",
            "sampled_at",
            "weight",
            "storage_location",
            "photo",
            "operator",
            "docstatus",
        ],
    )
    reviews = meal_feedback([day.meal_week], day.meal_date, day.meal_date, True)
    findings = available(FINDING, {"source_type": DAY, "source": name, "docstatus": ["<", 2]}, FIND_FIELDS)
    labels = lookup_labels({CANTEEN: [site] if site else [], "User": [x.operator for x in samples]})
    for s in samples:
        s.person = labels.get("User", {}).get(s.operator, s.operator)
    writable = not day.docstatus and day.has_permission("write") and bool(week and week.docstatus == 1)
    reviewer = (
        not day.docstatus
        and day.has_permission("submit")
        and kitchen._has_stock_role(day.company, manager=True)
        and day.owner != frappe.session.user
    )
    return dict(
        modified=str(day.modified),
        name=name,
        can_write=writable and not ledger.get("service_hold"),
        service_hold=ledger.get("service_hold"),
        can_close=bool(
            reviewer and ledger.get("can_close") and ledger.get("carry_reviewer") != frappe.session.user
        ),
        blockers=ledger.get("blockers", []),
        ledger_available=bool(ledger),
        evidence=ledger.get("evidence", {}),
        canteen=site,
        site=labels.get(CANTEEN, {}).get(site) or site or day.company,
        menus=ledger.get("menus", {}),
        samples=samples,
        reviews={slot: reviews[(day.meal_week, str(day.meal_date), slot)] for slot in kitchen.SLOTS},
        findings=findings,
        notes=day.notes,
        approved_at=day.approved_at,
        approved_by=day.approved_by,
        create_finding=bool(site and frappe.has_permission(FINDING, "create")),
        sample_access=frappe.has_permission(SAMPLE, "read"),
        create_sample=bool(site and frappe.has_permission(SAMPLE, "create")),
        create_feedback=bool(site and frappe.has_permission(FEEDBACK, "create")),
    )


@frappe.whitelist(methods=["POST"])
def count_holds(names):
    """Check the entire selection before a clerk starts filling in a batch."""
    names = frappe.parse_json(names)
    require(isinstance(names, list) and 0 < len(names) <= 100
            and all(isinstance(n, str) and n for n in names), "请先选择 1 至 100 条供餐记录。")
    days = records(DAY, {"name": ["in", names]}, ["name", "company", "meal_week", "meal_date",
                   "kitchen_warehouse", "docstatus"], order_by="meal_date asc, name asc")
    permission(len(days) == len(names))
    holds = []
    for day in days:
        require(not day.docstatus, "仅未日结记录可办理。")
        permission(frappe.has_permission(DAY, "write", doc=day.name)
                   and frappe.has_permission(WEEK, "read", doc=day.meal_week))
        hold = kitchen.execution_hold(day)
        if hold:
            holds.append(dict(name=day.name, date=str(day.meal_date), reason=hold["message"]))
    return holds


@frappe.whitelist(methods=["POST"])
def update_days(changes, action):
    rows = frappe.parse_json(changes)
    require(
        action in ("counts", "close")
        and isinstance(rows, list)
        and 0 < len(rows) <= 100
        and all(isinstance(x, dict) and isinstance(x.get("name"), str) and x.get("modified") for x in rows),
        "请选择 1 至 100 条供餐记录。",
    )
    edits = {x["name"]: x for x in rows}
    require(len(edits) == len(rows), "请勿重复选择供餐记录。")
    headers = records(
        DAY,
        {"name": ["in", list(edits)]},
        ["name", "company", "meal_week", "meal_date"],
        order_by="company asc,meal_week asc,meal_date asc,name asc",
    )
    permission(len(headers) == len(edits))
    for h in headers:
        day = kitchen._day(h.name, lock=True, week_name=h.meal_week)
        day.check_permission("submit" if action == "close" else "write")
        require(day.docstatus == 0, "仅未日结记录可办理。")
        entry = edits[h.name]
        require(
            str(day.modified) == entry["modified"],
            "供餐记录已变化，请刷新后重新核对。",
            frappe.TimestampMismatchError,
        )
        if action == "close":
            day.submit()
            continue
        kitchen._check_execution_order(day)
        meals = {m.meal_type: m for m in day.meals}
        incoming = entry.get("meals")
        require(
            isinstance(incoming, list)
            and 0 < len(incoming) <= len(meals)
            and all(isinstance(e, dict) and e.get("slot") in meals for e in incoming)
            and len({e["slot"] for e in incoming}) == len(incoming),
            "请核对本日所选餐次。",
        )
        for e in incoming:
            require(
                e.get("actual") not in (None, "") and not isinstance(e["actual"], bool),
                "请明确填写实际人数。",
            )
            n = decimal(e["actual"])
            require(n >= 0 and n == n.to_integral_value(), "实际人数须为非负整数。")
            m = meals[e["slot"]]
            m.actual_headcount = int(n)
            m.actual_confirmed = 1
            m.reason = str(e.get("reason") or "").strip()
        day.save()
    return len(headers)


@frappe.whitelist(methods=["POST"])
def log_finding(name, slot, title, description, assigned_to, due_date, request_id):
    from tongjianyun.canteen_ops.safety import finding_key

    permission(frappe.has_permission(FINDING, "create"))
    day = kitchen._day(name, lock=True)
    require(day.docstatus < 2 and slot in kitchen.SLOTS, "请选择有效供餐记录及餐次。")
    site = canteen_for(linked(WEEK, day.meal_week))
    require(site, "请先确认周食谱所属食堂。")
    require(
        isinstance(request_id, str) and re.fullmatch(r"[A-Za-z0-9-]{12,64}", request_id),
        "请重新打开异常登记。",
    )
    key = finding_key("供餐现场登记", name, frappe.session.user + request_id)
    existing = frappe.db.get_value(FINDING, {"source_type": DAY, "source": name, "finding_key": key}, "name")
    if existing:
        return linked(FINDING, existing).name
    require(
        isinstance(title, str) and title.strip() and isinstance(description, str) and description.strip(),
        "请填写异常情况和事实说明。",
    )
    require(
        assigned_to and frappe.db.exists("User", {"name": assigned_to, "enabled": 1}),
        "请选择有效的整改责任人。",
    )
    require(due_date, "请选择整改期限。")
    return (
        frappe.get_doc(
            dict(
                doctype=FINDING,
                company=day.company,
                canteen=site,
                category="供餐",
                progress="待整改",
                source_type=DAY,
                source=name,
                finding_key=key,
                finding_title=slot + " · " + title.strip(),
                description=description.strip(),
                assigned_to=assigned_to,
                due_date=getdate(due_date),
            )
        )
        .insert()
        .name
    )
