"""Read-only school supervision. Do not return raw Education docs, contacts or leave reasons in lists."""

from collections import Counter, defaultdict
from datetime import date, timedelta

import frappe
from frappe.utils import cint, getdate

from tongjianyun import business_roles as roles, student_presence as p
from tongjianyun.canteen_ops.common import permission, require
from tongjianyun.canteen_ops.meal_operations import FEEDBACK
from tongjianyun.tongjianyun_supervision import directory, school_menus
from tongjianyun.tongjianyun_supervision.menu_access import STUDENT_ROUTES

PAGE_SIZE = 25
HISTORY = 30


def _scope(view, company=None):
    permission(isinstance(view, str) and view in STUDENT_ROUTES)
    role, allowed = directory._actor()
    permission(role in directory.ADMIN or role in roles.SUPERVISION_ROLES)
    schools, _ = directory._records(role, allowed)
    visible = [s for s in schools if s["company"] and not s["disabled"]]
    tabs = [
        k
        for k, v in STUDENT_ROUTES.items()
        if role in directory.ADMIN or any(v in s["rights"] for s in visible)
    ]
    permission(view in tabs, "未授权本项学生监管，请联系管理员核对学校范围。")
    allowed = {s["company"]: s for s in visible if STUDENT_ROUTES[view] in s["rights"]}
    if company:
        permission(isinstance(company, str) and company in allowed)
    return allowed, tabs


def _day(value):
    if not value:
        return getdate()
    try:
        selected = date.fromisoformat(value)
    except (TypeError, ValueError):
        frappe.throw("请指定有效日期。")
    require(1900 <= selected.year <= 2100, "请指定有效日期。")
    return selected


def _key(company, batch, student):
    return school_menus._key("student", company, batch, student)


def _ticket(key, row):
    return school_menus._key("leave", key, row.name)


def _identity(s, batch):
    return dict(
        key=_key(batch.company, batch.name, s.name),
        name=s.student_name or "姓名待补",
        number="****" + s.name[-4:] if len(s.name) > 4 else "****",
        company=batch.company,
        batch=batch.name,
    )


def _leave_info(row, key, rights):
    return dict(
        start=str(row.from_date),
        end=str(row.to_date),
        kind="课次请假" if row.course else "整日请假",
        effect="按出勤处理" if cint(row.mark_as_present) else ("扣减备餐" if p.deducts(row) else "不扣整日"),
        token=_ticket(key, row) if "leave_reason" in rights else "",
    )


def _meals(batches, day):
    result = defaultdict(list)
    if not batches:
        return result
    scope = {
        "docstatus": 1,
        "company": ["in", list({b.company for b in batches.values()})],
        "student_group": ["in", list(batches)],
        "service_date": day,
    }
    for r in p.rows(FEEDBACK, scope, "company student_group meal_type attendance"):
        batch = batches.get(r.student_group)
        if batch and batch.company == r.company and r.attendance is not None:
            result[batch.name].append(dict(slot=r.meal_type, count=cint(r.attendance)))
    return result


def _counts(rows, can_leave, can_attend):
    counts = Counter(r["status"] for r in rows)
    n = len(rows)
    full = sum(r["off"] for r in rows) if can_leave else None
    present = counts["出勤"] if can_attend else None
    absent = counts["缺勤"] if can_attend else None
    unknown = n - present - absent - counts["请假"] if can_attend else None
    return dict(
        total=n,
        leave=full,
        present=present,
        absent=absent,
        unmarked=unknown,
        attendance_leave=counts["请假"] if can_attend else None,
        expected=n - full if can_leave and n else None,
        attendance_rate=round(100 * present / n, 1) if n and can_attend and not unknown else None,
        leave_rate=round(100 * full / n, 1) if n and can_leave else None,
    )


def _analysis(batch, stats, feedback):
    meals = Counter()
    for r in feedback:
        meals[r["slot"]] += r["count"]
    warnings = []
    if stats["unmarked"]:
        warnings.append("点名未齐")
    if stats["expected"] is not None and stats["leave"] and any(v > stats["expected"] for v in meals.values()):
        warnings.append("供餐超过扣假后人数")
    if (
        stats["present"] is not None
        and not stats["unmarked"]
        and any(v != stats["present"] for v in meals.values())
    ):
        warnings.append("供餐与出勤不符")
    if (
        stats["leave"] is not None
        and stats["attendance_leave"] is not None
        and stats["leave"] != stats["attendance_leave"]
    ):
        warnings.append("请假与点名待核对")
    return dict(company=batch.company, batch=batch.name, **stats, meals=dict(meals), warnings=warnings)


def _school_info(s):
    return dict(id=s["company"], title=s["school_name"], area=s["area_label"])


def _collect(schools, batches, students, day):
    def can(group, action):
        return action in schools[batches[group].company]["rights"]

    roster = {k: s[p.FIELD] for k, s in students.items()}
    registered = {k: v for k, v in roster.items() if can(v, "leaves")}
    marked = {k: v for k, v in roster.items() if can(v, "attendance")}
    leaves = p.by_student(p.leaves(registered, day, day))
    attendance = p.by_student(p.attendance(marked, day, day))
    meals = _meals({k: b for k, b in batches.items() if can(k, "attendance")}, day)
    grouped = defaultdict(list)
    for key, s in students.items():
        group = roster[key]
        row = _identity(s, batches[group])
        row.update(
            status=p.day_status(attendance[key]) if can(group, "attendance") else "",
            off=any(p.deducts(r) for r in leaves[key]) if can(group, "leaves") else None,
            leaves=[_leave_info(r, row["key"], schools[row["company"]]["rights"]) for r in leaves[key]],
            courses=sum(bool(r.course) for r in attendance[key]),
        )
        grouped[group].append(row)
    analyses = []
    for k, batch in batches.items():
        stats = _counts(grouped[k], can(k, "leaves"), can(k, "attendance"))
        analyses.append(_analysis(batch, stats, meals[k]))
    return grouped, analyses


@frappe.whitelist(methods=["GET"])
def overview(view="", day=None, company="", batch="", query="", status="", page=1):
    schools, tabs = _scope(view, company)
    selected = _day(day)
    require(
        all(isinstance(v, str) for v in (company, batch, query, status)) and len(query) <= 100, "筛选条件无效。"
    )
    chosen = {k: s for k, s in schools.items() if not company or company == k}
    batches, students = p.roster(chosen, selected)
    options = [dict(id=k, title=b.batch_name or k, company=b.company) for k, b in batches.items()]
    if batch:
        permission(batch in batches)
        batches = {batch: batches[batch]}
        students = {k: s for k, s in students.items() if s[p.FIELD] == batch}
    grouped, analyses = _collect(chosen, batches, students, selected)
    people = [r for group in grouped.values() for r in group]
    covered = {b.company for b in batches.values()} or set(chosen)

    def all_can(action):
        return bool(covered) and all(action in chosen[k]["rights"] for k in covered)

    stats = _counts(people, all_can("leaves"), all_can("attendance"))
    if view == "analysis":
        data = analyses
    elif view == "leaves":
        data = [dict(r, record=entry) for r in people for entry in r["leaves"]]
    else:
        data = people
    search = query.strip().casefold()

    def matches(r):
        if search and not any(
            search in (v or "").casefold()
            for v in (
                r.get("name"),
                r.get("number"),
                chosen[r["company"]]["school_name"],
                batches[r["batch"]].batch_name,
            )
        ):
            return False
        if not status:
            return True
        if view == "analysis":
            return status == "预警" and bool(r["warnings"])
        if view == "leaves":
            return status in (r["record"]["kind"], r["record"]["effect"])
        if status == "整日请假":
            return r["off"] is True
        return r["status"] == status

    data = sorted(
        (r for r in data if matches(r)),
        key=lambda r: (r["company"], r["batch"], r.get("name", ""), r.get("key", "")),
    )
    page = max(1, min(cint(page), (len(data) + PAGE_SIZE - 1) // PAGE_SIZE))
    items = []
    for entry in data[(page - 1) * PAGE_SIZE : page * PAGE_SIZE]:
        # Never include off-page records, reason tokens or unrequested document fields.
        items.append({k: v for k, v in entry.items() if k not in ("leaves", "record")})
        if view == "leaves":
            items[-1].update({k: v for k, v in entry["record"].items() if k != "token"})
    return dict(
        day=str(selected),
        today=str(getdate()),
        tabs=tabs,
        schools=[_school_info(s) for s in schools.values()],
        batches=options,
        stats=stats,
        rows=items,
        total=len(data),
        page=page,
        size=PAGE_SIZE,
        view=view,
    )


def _authorized(view, day, company, batch, key):
    permission(view != "analysis" and all(isinstance(x, str) and x for x in (company, batch, key)))
    schools, _ = _scope(view, company)
    selected = _day(day)
    groups, students = p.roster([company], selected, batch)
    permission(batch in groups and groups[batch].company == company)
    student = next(
        (s for s in students.values() if s[p.FIELD] == batch and _key(company, batch, s.name) == key), None
    )
    permission(student)
    first = max(
        selected - timedelta(days=HISTORY - 1),
        getdate(student.joining_date or "1900-01-01"),
        getdate(groups[batch].start_date or "1900-01-01"),
    )
    return schools[company]["rights"], groups[batch], student, first, selected


@frappe.whitelist(methods=["GET"])
def detail(view, day, company, batch, key):
    rights, b, s, first, selected = _authorized(view, day, company, batch, key)
    person = _identity(s, b)
    one = {s.name: batch}
    if "students" in rights:
        person.update(joined=str(s.joining_date or ""), enrollment="在册")
    leaves = None
    if "leaves" in rights:
        leaves = [_leave_info(r, key, rights) for r in p.leaves(one, first, selected)]
        leaves.sort(key=lambda r: r["start"], reverse=True)
    attendance = feedback = None
    if "attendance" in rights:
        attendance = [
            dict(day=str(r.date), status=p.LABELS.get(r.status, "待核对"), course=bool(r.course))
            for r in p.attendance(one, first, selected)
        ]
        attendance.sort(key=lambda r: r["day"], reverse=True)
        feedback = _meals({batch: b}, selected)[batch]
    return dict(
        person=person,
        first=str(first),
        day=str(selected),
        attendance=attendance,
        leaves=leaves,
        feedback=feedback,
    )


@frappe.whitelist(methods=["POST"])
def reason(view, day, company, batch, key, token):
    rights, b, s, first, selected = _authorized(view, day, company, batch, key)
    permission("leaves" in rights and "leave_reason" in rights, "未获本校请假事由查看权限。")
    record = next((r for r in p.leaves({s.name: b.name}, first, selected) if _ticket(key, r) == token), None)
    permission(record)
    value = frappe.db.get_value(
        p.LEAVE, {"name": record.name, "student": s.name, "docstatus": 1}, ["name", "reason"], as_dict=True
    )
    permission(value)
    directory._event("查看学生请假事由", key[:12], "请假单 " + token[:12], company)
    return {"text": value.reason or "未填写"}
