"""Workforce supervision. Authorize schools before reading employment or private file data."""

import base64
from collections import defaultdict
from datetime import datetime, time, timedelta

import frappe
from frappe.utils import getdate, now_datetime

from tongjianyun import business_roles as roles, canteen_staffing as staffing
from tongjianyun.canteen_ops import common as c, credential_opening
from tongjianyun.canteen_ops.common import permission, require
from tongjianyun.tongjianyun_supervision import directory, school_menus

LINK = "Tongjianyun Worker Link"
CHECK = "Tongjianyun Worker Check"
PERIODS = ("晨检", "午检")
HANDLING = ("已暂停上岗", "已安排复核", "已完成处置")
HISTORY = 30
MAX_BYTES = 12 * 1024 * 1024


def _rows(dt, filters, fields):
    return frappe.get_all(dt, filters=filters, fields=fields.split(), limit_page_length=0, order_by="name asc")


def _key(*parts):
    return school_menus._key("workforce", *map(str, parts))


def _scope(company=None, *, edit=False, proof=False):
    role, allowed = directory._actor()
    admin = role in directory.ADMIN
    permission(admin or role in roles.SUPERVISION_ROLES)
    permission(not edit or admin, "监管账号只能查看，不能修改学校记录。")
    rows, _ = directory._records(role, allowed)
    schools = {
        r["company"]: dict(
            id=r["company"], title=r["school_name"], area=r["area_label"], proof="health_proof" in r["rights"]
        )
        for r in rows
        if r["company"] and not r["disabled"] and "workers" in r["rights"]
    }
    permission(schools or admin, "请联系管理员按学校授权工勤人员监管。")
    if company is not None:
        permission(isinstance(company, str) and company in schools)
        permission(not proof or schools[company]["proof"], "未授权查看这所学校的健康证原件。")
        schools = {company: schools[company]}
    return schools, admin


def _mask(value):
    value = str(value or "").strip()
    return "****" + value[-4:] if len(value) > 4 else ("****" if value else "")


def _employed(employee, day):
    return (
        employee.status == "Active"
        and (not employee.date_of_joining or getdate(employee.date_of_joining) <= day)
        and (not employee.relieving_date or getdate(employee.relieving_date) >= day)
    )


def _eligible(employees, sites, links, credentials, training, rules):
    """An HR record needs food-service evidence. Never infer anyone's job from an app role."""
    reasons = defaultdict(set)
    for rows, label in ((credentials, "个人健康证"), (training, "培训记录")):
        for row in rows:
            if (
                row.docstatus == 1
                and row.canteen in sites
                and row.employee in employees
                and (row.company == employees[row.employee].company == sites[row.canteen].company)
            ):
                reasons[row.canteen, row.employee].add(label)
    by_job = defaultdict(list)
    for e in employees.values():
        if e.department and e.designation:
            by_job[e.company, e.department, e.designation].append(e.name)
    for site, assignments in rules.items():
        for rule in assignments:
            for employee in by_job[rule.company, rule.department, rule.designation]:
                reasons[site, employee].add("岗位配置")
    for row in links:
        key = (row.canteen, row.employee)
        if row.disabled:
            reasons.pop(key, None)
        else:
            reasons[key].add("名单登记")
    return {
        key: sorted(source)
        for key, source in reasons.items()
        if key[0] in sites and key[1] in employees and sites[key[0]].company == employees[key[1]].company
    }


def _credential_state(cert, day, threshold):
    if cert.docstatus != 1 or not cert.has_proof or not cert.from_date or not cert.to_date:
        return "待核对"
    if getdate(cert.from_date) > day:
        return "未生效"
    if getdate(cert.to_date) < day:
        return "已过期"
    return "即将到期" if (getdate(cert.to_date) - day).days <= threshold else "有效"


def _current(certs, day, threshold):
    valid = [row for row in certs if credential_opening._valid(row, day)]

    def expires(r):
        return str(r.to_date or ""), str(r.from_date or ""), r.name

    if valid:
        chosen = max(valid, key=expires)
    elif certs:
        expired = [r for r in certs if _credential_state(r, day, threshold) == "已过期"]
        chosen = max(expired or certs, key=expires)
    else:
        return "未登记", None
    return _credential_state(chosen, day, threshold), chosen


def _training_state(records):
    latest = {}
    for row in sorted(records, key=lambda r: (str(r.training_date), str(r.modified), r.name)):
        latest[row.topic] = row.result
    if not latest:
        return "未登记"
    return "已合格" if all(v == "合格" for v in latest.values()) else "待补训"


def _due(windows, period, now):
    noon = datetime.combine(now.date(), time(12))
    start, end = (
        (datetime.combine(now.date(), time()), noon) if period == "晨检" else (noon, noon + timedelta(hours=12))
    )
    return any(max(a, start) < min(b, end) and max(a, start) <= now for a, b in windows)


def _sites(companies):
    if not companies:
        return {}
    return {
        r.name: r
        for r in _rows(c.CANTEEN, {"company": ["in", list(companies)], "disabled": 0}, "name company canteen_name")
    }


def _employees(companies, day):
    fields = "name company employee_name department designation status date_of_joining relieving_date"
    return (
        {
            r.name: r
            for r in _rows("Employee", {"company": ["in", list(companies)], "status": "Active"}, fields)
            if _employed(r, day)
        }
        if companies
        else {}
    )


def _scoped(rows, sites, employees):
    return [
        r
        for r in rows
        if r.canteen in sites
        and r.employee in employees
        and r.company == sites[r.canteen].company == employees[r.employee].company
    ]


def _credentials(filters, sites, employees):
    rows = _rows(
        c.CREDENTIAL,
        {**filters, "subject_kind": "从业人员", "docstatus": ["<", 2]},
        "name company canteen employee credential_type credential_number issuer from_date to_date docstatus evidence",
    )
    rows = [r for r in _scoped(rows, sites, employees) if "健康" in (r.credential_type or "")]
    private = {
        r.name: r.evidence for r in rows if (r.evidence or "").startswith("/private/files/") and r.docstatus == 1
    }
    attachments = {}
    if private:
        for f in _rows(
            "File",
            {
                "attached_to_doctype": c.CREDENTIAL,
                "attached_to_name": ["in", list(private)],
                "is_private": 1,
                "is_folder": 0,
            },
            "name file_url attached_to_name attached_to_field",
        ):
            if private.get(f.attached_to_name) == f.file_url and f.attached_to_field in (None, "", "evidence"):
                attachments[f.attached_to_name] = f.name
    for r in rows:
        r.file_id = attachments.get(r.name)
        r.has_proof = bool(r.file_id)
    return rows


def _rules(companies, sites, day):
    rules = defaultdict(list)
    by_name = defaultdict(list)
    for site in sites.values():
        by_name[site.company, site.canteen_name].append(site.name)
    for r in _rows(
        staffing.RULE,
        {"company": ["in", list(companies)], "docstatus": 1, "start_date": ["<=", day], "end_date": [">=", day]},
        "name company canteen_name department designation start_date end_date day_scope shift_type "
        "shift_location minimum_staff coverage_start coverage_end",
    ):
        matches = by_name[r.company, r.canteen_name]
        if len(matches) == 1:
            rules[matches[0]].append(r)
    return rules


def _thresholds(companies, sites, day):
    values = defaultdict(list)
    for rule in _rows(
        c.POLICY,
        {"company": ["in", list(companies)], "docstatus": 1, "from_date": ["<=", day], "to_date": [">=", day]},
        "canteen company credential_warning_days",
    ):
        if rule.canteen in sites and rule.company == sites[rule.canteen].company:
            values[rule.canteen].append(rule.credential_warning_days)
    return {
        key: int(values[key][0]) if len(values[key]) == 1 and values[key][0] is not None else 30 for key in sites
    }


def _roster_available():
    return all(frappe.db.table_exists(dt) for dt in (staffing.SHIFT, "Shift Type", staffing.ATTENDANCE))


def _schedules(companies, sites, employees, members, rules, now):
    day = now.date()
    windows = defaultdict(list)
    shifts = defaultdict(list)
    analytics = []
    if not _roster_available():
        return windows, shifts, analytics
    by_employee = defaultdict(list)
    for site, employee in members:
        by_employee[employee].append(site)
    for company in companies:
        relevant = [site for site, doc in sites.items() if doc.company == company]
        if not relevant:
            continue
        has_members = any(r.company == company and k in by_employee for k, r in employees.items())
        if not has_members and not any(rules[s] for s in relevant):
            continue
        roster = staffing.Roster(company, day, day + timedelta(days=6), now, weekly_evidence=True)
        # Match submitted shift assignments to the same employees and canteens as the register.
        for d, slots in roster.slots.items():
            roster.slots[d] = [
                x
                for x in slots
                if x.assignment.employee in employees and employees[x.assignment.employee].company == company
            ]
        permitted = defaultdict(set)
        for site in relevant:
            for rule in rules[site]:
                if rule.day_scope == staffing.WEEKDAYS and day.weekday() >= 5:
                    continue
                line = roster.coverage(rule, day).data
                permitted[site].update(line["assignments"])
                analytics.append(
                    dict(
                        company=company,
                        site=site,
                        department=rule.department,
                        job=rule.designation,
                        shift=rule.shift_type,
                        required=line["required"],
                        scheduled=line["scheduled"],
                        present=line["present"],
                        gap=line["plan_gap"],
                        actual_gap=line["actual_gap"],
                        status=line["status"] or "正常",
                    )
                )
        for d, slots in roster.slots.items():
            if not day - timedelta(days=1) <= d <= day + timedelta(days=6):
                continue
            for slot in slots:
                role = slot.assignment
                worker = role.employee
                if role.status != "Active" or slot.window[1] <= datetime.combine(day, time()):
                    continue
                for site in by_employee[worker]:
                    if (
                        len(by_employee[worker]) > 1
                        and role.name not in permitted[site]
                        and not any(
                            r.shift_type == role.shift_type
                            and r.department == (role.department or employees[worker].department)
                            and r.designation == employees[worker].designation
                            and (not r.shift_location or r.shift_location == role.shift_location)
                            for r in rules[site]
                        )
                    ):
                        continue
                    windows[site, worker].append(slot.window)
                    shifts[site, worker].append(
                        dict(
                            day=str(d),
                            title=role.shift_type,
                            conflict=bool(slot.conflict),
                            start=slot.window[0].strftime("%H:%M"),
                            end=slot.window[1].strftime("%H:%M"),
                        )
                    )
    return windows, shifts, analytics


def _group(records):
    groups = defaultdict(list)
    for r in records:
        groups[r.canteen, r.employee].append(r)
    return groups


def _register(companies, now):
    day = now.date()
    sites = _sites(companies)
    employees = _employees(companies, day)
    if not sites:
        return dict(sites={}, employees=employees, links={}, members={}, thresholds={}, analytics=[])
    scope = {"company": ["in", list(companies)], "canteen": ["in", list(sites)]}
    links = _scoped(_rows(LINK, scope, "company canteen employee disabled modified"), sites, employees)
    credentials = _credentials(scope, sites, employees)
    training = _scoped(
        _rows(
            c.TRAINING,
            {**scope, "docstatus": 1, "training_date": ["<=", day]},
            "company canteen employee docstatus name training_date topic result hours modified",
        ),
        sites,
        employees,
    )
    rules = _rules(companies, sites, day)
    members = _eligible(employees, sites, links, credentials, training, rules)
    windows, shifts, analytics = _schedules(companies, sites, employees, members, rules, now)
    checks = _scoped(
        _rows(
            CHECK,
            {**scope, "check_date": ["between", [day - timedelta(days=HISTORY - 1), day]]},
            "company canteen employee check_date period outcome handling modified",
        ),
        sites,
        employees,
    )
    return dict(
        sites=sites,
        employees=employees,
        links={(r.canteen, r.employee): r for r in links},
        members=members,
        thresholds=_thresholds(companies, sites, day),
        analytics=analytics,
        checks=_group(checks),
        training=_group(training),
        credentials=_group(credentials),
        windows=windows,
        shifts=shifts,
    )


def _check_view(r):
    return dict(
        day=str(r.check_date),
        period=r.period,
        outcome=r.outcome,
        handling=r.handling or "",
        version=str(r.modified),
    )


def _summary(reg, pair, now):
    site, employee = pair
    e = reg["employees"][employee]
    day = now.date()
    creds = reg["credentials"][pair]
    state, cert = _current(creds, day, reg["thresholds"][site])
    train = _training_state(reg["training"][pair])
    outcomes = {r.period: r.outcome for r in reg["checks"][pair] if getdate(r.check_date) == day}
    windows = reg["windows"][pair]
    alerts = []
    if state != "有效":
        alerts.append("健康证" + state)
    # A night shift can extend past the expiry date. Midnight is an exclusive end.
    shift_days = {
        max(day, point.date()) for start, end in windows for point in (start, end - timedelta(microseconds=1))
    }
    if any(not any(credential_opening._valid(r, d) for r in creds) for d in shift_days):
        alerts.append("排班日无有效证")
    if train != "已合格":
        alerts.append("培训" + train)
    for period in PERIODS:
        if period not in outcomes:
            due = _due(windows, period, now)
            outcomes[period] = "缺记录" if due else "—"
            if due:
                alerts.append(period + "缺记录")
        if outcomes[period] == "异常":
            alerts.append(period + "异常")
    training = reg["training"][pair]
    return dict(
        company=e.company,
        site=site,
        worker=_key(e.company, employee),
        title=e.employee_name,
        job=e.designation or "",
        dept=e.department or "",
        source=reg["members"][pair],
        state=state,
        expiry=str(cert.to_date or "") if cert else "",
        training=train,
        trained=max((str(r.training_date) for r in training), default=""),
        morning=outcomes["晨检"],
        noon=outcomes["午检"],
        alerts=alerts,
        scheduled=bool(windows),
    )


@frappe.whitelist(methods=["GET"])
def regional_organization(company):
    from tongjianyun.tongjianyun_school.organization import regional
    return regional(company)


@frappe.whitelist(methods=["GET"])
def overview():
    schools, admin = _scope()
    now = now_datetime()
    reg = _register(schools, now)
    sites = [
        dict(id=key, title=s.canteen_name or key, company=s.company, days=reg["thresholds"][key])
        for key, s in reg["sites"].items()
    ]
    return dict(
        schools=list(schools.values()),
        admin=admin,
        sites=sites,
        today=str(now.date()),
        roster_available=_roster_available(),
        employee_access=admin and bool(frappe.has_permission("Employee", "read")),
        policy_access=admin and bool(frappe.has_permission(c.POLICY, "read")),
        people=[_summary(reg, k, now) for k in reg["members"]],
        analysis=reg["analytics"],
    )


def _find(reg, company, site, worker):
    permission(
        isinstance(site, str)
        and isinstance(worker, str)
        and site in reg["sites"]
        and reg["sites"][site].company == company
    )
    employee = next((key for key in reg["employees"] if _key(company, key) == worker), None)
    permission(employee and reg["employees"][employee].company == company)
    return site, employee


def _authorized(company, site, worker, *, edit=False, proof=False):
    permission(isinstance(company, str) and company)
    schools, admin = _scope(company, edit=edit, proof=proof)
    now = now_datetime()
    reg = _register(schools, now)
    pair = _find(reg, company, site, worker)
    permission(pair in reg["members"])
    return reg, pair, now, admin, schools[company]["proof"]


def _cert_view(r, now, days, proof):
    return dict(
        number=_mask(r.credential_number),
        issuer=r.issuer or "",
        kind=r.credential_type,
        start=str(r.from_date or ""),
        end=str(r.to_date or ""),
        state=_credential_state(r, now.date(), days),
        original=_key(r.name, r.file_id) if proof and r.has_proof else "",
    )


@frappe.whitelist(methods=["GET"])
def detail(company, site, worker):
    reg, pair, now, admin, proof = _authorized(company, site, worker)
    e = reg["employees"][pair[1]]
    person = _summary(reg, pair, now)
    employee = frappe.db.get_value(
        "Employee", {"name": e.name, "company": company}, ["cell_number", "employee_number"], as_dict=True
    )
    permission(employee)
    person.update(
        phone=_mask(employee.cell_number),
        number=_mask(employee.employee_number),
        joined=str(e.date_of_joining or ""),
    )
    credentials = sorted(reg["credentials"][pair], key=lambda r: str(r.to_date), reverse=True)
    training = sorted(reg["training"][pair], key=lambda r: str(r.training_date), reverse=True)
    attendance = (
        _rows(
            staffing.ATTENDANCE,
            {
                "company": company,
                "employee": e.name,
                "docstatus": 1,
                "attendance_date": ["between", [now.date() - timedelta(days=HISTORY - 1), now.date()]],
            },
            "attendance_date status shift",
        )
        if frappe.db.table_exists(staffing.ATTENDANCE)
        else []
    )
    link = reg["links"].get(pair)
    return dict(
        person=person,
        admin=admin,
        proof=proof,
        version=str(link.modified) if link else "",
        certificates=[_cert_view(r, now, reg["thresholds"][site], proof) for r in credentials],
        training=[dict(day=str(r.training_date), topic=r.topic, hours=r.hours, result=r.result) for r in training],
        checks=sorted(
            [_check_view(r) for r in reg["checks"][pair]], key=lambda r: (r["day"], r["period"]), reverse=True
        ),
        shifts=sorted(reg["shifts"][pair], key=lambda r: (r["day"], r["start"])),
        attendance=[
            dict(day=str(r.attendance_date), status=r.status, shift=r.shift or "")
            for r in sorted(attendance, key=lambda r: str(r.attendance_date), reverse=True)
        ],
    )


@frappe.whitelist(methods=["GET"])
def candidates(company, site):
    permission(isinstance(company, str) and company)
    schools, _ = _scope(company, edit=True)
    reg = _register(schools, now_datetime())
    permission(isinstance(site, str) and site in reg["sites"])
    result = []
    numbers = {
        e.name: e.employee_number
        for e in _rows("Employee", {"company": company, "status": "Active"}, "name employee_number")
    }
    for key, row in reg["employees"].items():
        if (site, key) in reg["members"]:
            continue
        prior = reg["links"].get((site, key))
        result.append(
            dict(
                worker=_key(company, key),
                title=row.employee_name,
                job=row.designation,
                dept=row.department,
                number=_mask(numbers.get(key)),
                version=str(prior.modified) if prior else "",
            )
        )
    return result


def _store(dt, key, fields, version):
    old = frappe.db.get_value(dt, key, ["name", "modified"], as_dict=True, for_update=True)
    require((str(old.modified) if old else "") == version, "记录已经更新，请刷新后重试。")
    doc = frappe.get_doc(dt, key) if old else frappe.new_doc(dt)
    doc.update(dict(record_key=key, **fields))
    doc.save(ignore_permissions=True)
    return doc


@frappe.whitelist(methods=["POST"])
def membership(data):
    item = directory._object(data)
    directory._locked()
    company, site, worker = (item.get(k) for k in ("company", "site", "worker"))
    permission(isinstance(company, str) and company)
    schools, _ = _scope(company, edit=True)
    reg = _register(schools, now_datetime())
    pair = _find(reg, company, site, worker)
    add = item.get("action") == "add"
    require(item.get("action") in ("add", "remove") and (pair in reg["members"]) != add, "名单已变更，请刷新。")
    if not add:
        require(not reg["windows"][pair], "该人员仍有排班，请先核对今日起 7 天的排班。")
    _store(
        LINK,
        _key(company, *pair),
        dict(company=company, canteen=site, employee=pair[1], disabled=int(not add)),
        item.get("version", ""),
    )
    directory._event("登记工勤人员" if add else "移出工勤名单", worker[:12], site, company)
    return True


def _check_values(data, now):
    period, outcome, handling = (data.get(k, "") for k in ("period", "outcome", "handling"))
    require(period in PERIODS and outcome in ("通过", "异常", "未上岗"), "请选择检查时段及结果。")
    require(data.get("day") == str(now.date()), "仅允许登记当天的检查，请刷新日期。")
    require(
        (outcome == "异常" and handling in HANDLING) or (outcome != "异常" and not handling),
        "请为异常检查选择处置方式。",
    )
    return period, outcome, handling


@frappe.whitelist(methods=["POST"])
def record_check(data):
    item = directory._object(data)
    directory._locked()
    company, site, worker = (item.get(k) for k in ("company", "site", "worker"))
    _, pair, now, _, _ = _authorized(company, site, worker, edit=True)
    period, outcome, handling = _check_values(item, now)
    key = _key(company, *pair, now.date(), period)
    _store(
        CHECK,
        key,
        dict(
            company=company,
            canteen=site,
            employee=pair[1],
            check_date=now.date(),
            period=period,
            outcome=outcome,
            handling=handling,
        ),
        item.get("version", ""),
    )
    directory._event("登记" + period, worker[:12], site + " · " + str(now.date()), company)
    return True


def _mime(content):
    require(isinstance(content, bytes) and 0 < len(content) <= MAX_BYTES, "原件不可用或超过 12 MB。")
    for signature, kind in (
        (b"%PDF-", "application/pdf"),
        (b"\xff\xd8\xff", "image/jpeg"),
        (b"\x89PNG\r\n\x1a\n", "image/png"),
    ):
        if content.startswith(signature):
            return kind
    if content.startswith(b"RIFF") and content[8:12] == b"WEBP":
        return "image/webp"
    frappe.throw("原件仅支持 PDF、JPEG、PNG 或 WebP。")


@frappe.whitelist(methods=["POST"])
def original(company, site, worker, token):
    reg, pair, _, _, _ = _authorized(company, site, worker, proof=True)
    cert = next(
        (
            r
            for r in reg["credentials"][pair]
            if r.docstatus == 1 and r.has_proof and _key(r.name, r.file_id) == token
        ),
        None,
    )
    permission(cert)
    attachment = frappe.get_doc("File", cert.file_id)
    permission(
        attachment.is_private
        and not attachment.is_folder
        and attachment.attached_to_doctype == c.CREDENTIAL
        and attachment.attached_to_name == cert.name
        and attachment.attached_to_field in ("", None, "evidence")
        and attachment.file_url == cert.evidence
        and attachment.file_url.startswith("/private/files/")
    )
    require((attachment.file_size or 0) <= MAX_BYTES, "原件超过 12 MB。")
    content = attachment.get_content()
    mime = _mime(content)
    directory._event("查看健康证原件", worker[:12], site, company)
    return dict(mime=mime, content=base64.b64encode(content).decode("ascii"))
