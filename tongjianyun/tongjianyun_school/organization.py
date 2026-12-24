"""Company-scoped organization workbench using native Department, Employee and Attendance."""

import json
import re
from collections import Counter

import frappe
from frappe.utils import getdate, today
from frappe.utils.nestedset import get_root_of

from tongjianyun import business_roles as roles
from tongjianyun.canteen_ops import common as c
from tongjianyun.canteen_ops.common import permission, require
from tongjianyun.tongjianyun_integrations import directory as dd
from tongjianyun.tongjianyun_supervision import menu_access
from . import access

ENTRY = "Tjy School Org Entry"
DEFAULTS = {
    "Accounts": "财务部",
    "Customer Service": "客户服务部",
    "Dispatch": "配送部",
    "Human Resources": "人事部",
    "Legal": "法务部",
    "Management": "管理部",
    "Marketing": "市场部",
    "Operations": "运营部",
    "Production": "生产部",
    "Purchase": "采购部",
    "Quality Management": "质量管理部",
    "Research & Development": "研发部",
    "Sales": "销售部",
}
PRESENT = {
    "Present": "出勤",
    "Absent": "缺勤",
    "Half Day": "半天",
    "On Leave": "请假",
    "Work From Home": "居家办公",
}


def capabilities(company, jobs, admin, denied):
    supervisor = admin or bool(jobs.intersection((roles.DIRECTOR, roles.OFFICE)))
    restricted = not admin and (
        c.allowed_values("Department") or c.allowed_values("Employee")
    )

    def allowed(dt, action="read"):
        return "DocType:" + dt not in denied and (
            admin or bool(frappe.has_permission(dt, action))
        )

    view = allowed("Department")
    manage = view and supervisor and not restricted and allowed("Department", "write")
    staff = view and supervisor and not restricted and allowed("Employee")
    jobs_visible = staff and allowed("Designation")
    attendance = staff and allowed("Attendance")
    return dict(
        view=view,
        manage=manage,
        create=manage and allowed("Department", "create"),
        staff=staff,
        transfer=staff and allowed("Employee", "write"),
        hire=staff and allowed("Employee", "create"),
        jobs=jobs_visible,
        positions=jobs_visible
        and allowed("Designation", "create")
        and allowed("Designation", "write"),
        attendance=attendance,
        mark=attendance
        and allowed("Attendance", "create")
        and allowed("Attendance", "submit"),
        integration=manage
        and admin
        and "Page:integration-center" not in denied
        and company in dd.access.scope()[1],
    )


def _context(company, write=False):
    permission(
        isinstance(company, str) and company and company in access.schools(),
        "无权访问该学校。",
    )
    jobs, admin = access.identity()
    denied = {k for k, v in menu_access.restrictions()[0].items() if company in v}
    caps = frappe._dict(capabilities(company, jobs, admin, denied))
    permission(caps.view, "当前岗位未开放组织管理权限。")
    if write:
        c.lock_company(company)
    return caps


def _rows(dt, filters, fields, **kwargs):
    return frappe.get_all(
        dt, filters=filters, fields=fields.split(), limit_page_length=0, **kwargs
    )


def _departments(company, broad=True):
    read = frappe.get_all if broad else frappe.get_list
    records = read(
        "Department",
        filters={"company": company},
        fields=[
            "name",
            "department_name",
            "parent_department",
            "is_group",
            "disabled",
            "modified",
        ],
        order_by="lft",
        limit_page_length=0,
    )
    return {r.name: r for r in records}


def _display(row):
    return DEFAULTS.get(row.department_name, row.department_name)


def _tree(rows):
    return [
        dict(
            id=k,
            title=_display(d),
            parent=d.parent_department if d.parent_department in rows else "",
            disabled=bool(d.disabled),
            group=bool(d.is_group),
            version=str(d.modified),
        )
        for k, d in rows.items()
    ]


def _record(company, kind, **fields):
    return frappe.get_doc(
        dict(doctype=ENTRY, company=company, kind=kind, **fields)
    ).insert(ignore_permissions=True)


def _log(company, title, detail, dept=None, employee=None):
    _record(
        company,
        "event",
        title=title,
        detail=detail,
        department=dept or None,
        employee=employee or None,
    )


def _label(value, limit=100):
    require(
        isinstance(value, str)
        and 0 < len(value.strip()) <= limit
        and not re.search(r"[\x00-\x1f<>]", value),
        "请核对名称或说明。",
    )
    return value.strip()


def _active(company, key):
    require(
        isinstance(key, str)
        and key
        and frappe.db.exists(
            "Employee", dict(company=company, name=key, status="Active")
        ),
        "请选择本校在职员工。",
    )
    return key


def _version(row, value):
    require(row and str(row.modified) == value, "资料已更新，请刷新后重试。")


def _positions(company):
    return {
        row.designation: row
        for row in _rows(
            ENTRY,
            dict(company=company, kind="job"),
            "name title designation disabled modified",
        )
    }


def _source(company, lock=False):
    row = frappe.db.get_value(
        dd.LINK,
        {"company": company},
        [
            "name",
            "revision",
            "app_key",
            "active_run",
            "synced_at",
            "root_id",
            "snapshot",
            "department_links",
        ],
        as_dict=True,
        for_update=lock,
    )
    if not row or not row.app_key:
        return None, {}, {}
    snap = json.loads(row.snapshot or "{}")
    units = {str(d["id"]): d for d in snap.get("departments", [])}
    return row, units, json.loads(row.department_links or "{}")


def _comparison(company, deps):
    row, units, links = _source(company)
    suggestions = []
    if row:
        for key, d in units.items():
            if key == row.root_id:
                continue
            target = links.get(key)
            parent = "" if d["parent"] == row.root_id else links.get(d["parent"])
            same = [
                k
                for k, r in deps.items()
                if not r.disabled
                and _display(r) == d["name"]
                and k not in links.values()
            ]
            state = "待确认" if len(same) == 1 else "待选择"
            if target:
                local = deps.get(target)
                state = (
                    "已关联"
                    if local
                    and not local.disabled
                    and _display(local) == d["name"]
                    and (
                        local.parent_department
                        if local.parent_department in deps
                        else ""
                    )
                    == parent
                    else "差异待核对"
                )
            suggestions.append(
                dict(
                    id=key,
                    title=d["name"],
                    parentTitle=units.get(d["parent"], {}).get("name", ""),
                    parent=parent,
                    local=target,
                    suggestion=same[0] if len(same) == 1 else "",
                    state=state,
                )
            )
        for key, target in links.items():
            if key not in units:
                suggestions.append(
                    dict(id=key, title="原部门本次未返回", local=target, state="需复核")
                )
    return dict(
        rows=suggestions,
        revision=row.revision if row else "",
        synced=str(row.synced_at)[:19] if row and row.synced_at else "",
    )


@frappe.whitelist(methods=["GET"])
def overview(company):
    caps = _context(company)
    deps = _departments(company, caps.manage or caps.staff)
    result = dict(
        company=company,
        rights=caps,
        departments=_tree(deps),
        employees=[],
        jobs=[],
        leads={},
        today=today(),
    )
    if caps.integration:
        result["ding"] = _comparison(company, deps)
    if not caps.staff:
        return result
    fields = "name employee_name department status date_of_joining relieving_date modified user_id"
    if caps.jobs:
        fields += " designation"
        result["jobs"] = [
            dict(
                id=k, title=j.title, disabled=bool(j.disabled), version=str(j.modified)
            )
            for k, j in _positions(company).items()
        ]
    result["genders"] = frappe.get_all("Gender", pluck="name", limit_page_length=0)
    result["employees"] = [
        dict(
            id=r.name,
            name=r.employee_name,
            dept=r.department or "",
            job=r.get("designation") or "",
            joined=str(r.date_of_joining or ""),
            left=str(r.relieving_date or ""),
            status=r.status,
            linked=bool(r.user_id),
            version=str(r.modified),
        )
        for r in _rows(
            "Employee", dict(company=company), fields, order_by="employee_name, name"
        )
    ]
    result["leads"] = {
        r.department: r.employee
        for r in _rows(ENTRY, dict(company=company, kind="lead"), "department employee")
        if r.employee
    }
    return result


def _check_parent(rows, key, parent):
    visited = {key}
    while parent:
        require(
            parent in rows and parent not in visited,
            "上级部门必须属于本校，且不能是本部门或其下级。",
        )
        target = rows[parent]
        require(not target.disabled and target.is_group, "请选择启用的上级部门组。")
        visited.add(parent)
        parent = target.parent_department if target.parent_department in rows else ""


def _save(company, rows, key, title, parent, group, version):
    title = _label(title)
    require(
        isinstance(key, str) and isinstance(parent, str) and isinstance(group, bool),
        "请检查部门信息。",
    )
    _check_parent(rows, key, parent)
    require(
        not any(
            k != key
            and title.casefold()
            in {_display(r).casefold(), r.department_name.casefold()}
            for k, r in rows.items()
        ),
        "本校已存在同名部门，请检查停用部门或选择关联。",
    )
    if key:
        _version(rows.get(key), version)
        require(not rows[key].disabled, "请先启用该部门。")
        doc = frappe.get_doc("Department", key)
        _version(doc, version)
        require(
            group or not any(r.parent_department == key for r in rows.values()),
            "有下级部门，不能改为普通部门。",
        )
        if title != _display(rows[key]):
            doc.department_name = title
    else:
        doc = frappe.get_doc(
            dict(doctype="Department", company=company, department_name=title)
        )
    doc.parent_department = parent or get_root_of("Department")
    doc.is_group = int(group)
    doc.save(ignore_permissions=True)
    original = _display(rows[key]) if key else ""
    dest = _display(rows[parent]) if parent else company
    _log(
        company,
        "编辑部门" if key else "新增部门",
        f"{original + ' → ' if original else ''}{title} · 上级 {dest}",
        doc.name,
    )
    return doc.name


def _lead(company, department, employee):
    if employee:
        _active(company, employee)
    existing = frappe.db.get_value(
        ENTRY, dict(company=company, kind="lead", department=department), "name"
    )
    if existing:
        frappe.db.set_value(ENTRY, existing, "employee", employee or None)
    elif employee:
        _record(company, "lead", department=department, employee=employee)


@frappe.whitelist(methods=["POST"])
def save_department(company, data):
    caps = _context(company, True)
    p = _input(data)
    permission(caps.manage if p.get("id") else caps.create)
    key = _save(
        company,
        _departments(company),
        p.get("id", ""),
        p.get("title"),
        p.get("parent", ""),
        p.get("group", False),
        p.get("version"),
    )
    if "lead" in p:
        permission(caps.staff)
        _lead(company, key, p["lead"])
    return key


@frappe.whitelist(methods=["POST"])
def toggle_department(company, key, version):
    permission(_context(company, True).manage)
    rows = _departments(company)
    require(isinstance(key, str) and key in rows, "部门不属于当前学校。")
    doc = frappe.get_doc("Department", key)
    _version(doc, version)
    if doc.disabled:
        _check_parent(
            rows, key, doc.parent_department if doc.parent_department in rows else ""
        )
    else:
        require(
            not any(
                r.parent_department == key and not r.disabled for r in rows.values()
            ),
            "请先调整启用中的下级部门。",
        )
        require(
            not frappe.db.exists(
                "Employee", dict(company=company, department=key, status=["!=", "Left"])
            ),
            "请先调出部门人员。",
        )
        require(
            key not in _source(company, True)[2].values(), "请先解除该部门的钉钉关联。"
        )
        _lead(company, key, None)
    doc.disabled = int(not doc.disabled)
    doc.save(ignore_permissions=True)
    _log(company, "停用部门" if doc.disabled else "启用部门", _display(rows[key]), key)
    return key


def _input(data):
    data = frappe.parse_json(data)
    require(isinstance(data, dict), "请核对表单内容。")
    return data


@frappe.whitelist(methods=["POST"])
def associate(company, data):
    caps = _context(company, True)
    permission(caps.integration)
    p = _input(data)
    row, units, links = _source(company, True)
    require(
        row and not row.active_run and row.revision == p.get("revision"),
        "同步中或通讯录已变化，请刷新后确认。",
    )
    key, action = p.get("id"), p.get("action")
    require(isinstance(key, str) and key != row.root_id, "根部门只代表本校，不能关联。")
    deps = _departments(company)
    if action == "unlink":
        require(key in links, "关联已变化。")
        target = links.pop(key)
    else:
        require(
            action in ("link", "create") and key in units and key not in links,
            "请核对选中的钉钉部门。",
        )
        if action == "create":
            parent = units[key]["parent"]
            require(
                parent == row.root_id or links.get(parent), "请先关联钉钉上级部门。"
            )
            target = _save(
                company, deps, "", units[key]["name"], links.get(parent, ""), True, None
            )
        else:
            target = p.get("target")
            require(
                isinstance(target, str)
                and target in deps
                and not deps[target].disabled,
                "请选择本校启用部门。",
            )
        require(target not in links.values(), "已关联其他钉钉部门。")
        links[key] = target
    dd._write(row, department_links=dd._json(links))
    _log(
        company,
        "解除钉钉关联" if action == "unlink" else "确认钉钉关联",
        units.get(key, {}).get("name", "原部门"),
        target if target in deps or action == "create" else None,
    )
    return target


@frappe.whitelist(methods=["POST"])
def position(company, data):
    caps = _context(company, True)
    permission(caps.positions)
    p = _input(data)
    jobs = _positions(company)
    key = p.get("id", "")
    require(isinstance(key, str), "请核对岗位。")
    if key:
        row = jobs.get(key)
        _version(row, p.get("version"))
        if not row.disabled:
            require(
                not frappe.db.exists(
                    "Employee",
                    {"company": company, "designation": key, "status": ["!=", "Left"]},
                ),
                "请先调整在岗人员的岗位。",
            )
        frappe.db.set_value(ENTRY, row.name, "disabled", int(not row.disabled))
        _log(company, "启用岗位" if row.disabled else "停用岗位", row.title)
    else:
        title = _label(p.get("title"), 72)
        require(
            not any(x.title.casefold() == title.casefold() for x in jobs.values()),
            "本校已有该岗位。",
        )
        key = frappe.db.get_value("Designation", {"designation_name": title}, "name")
        if key:
            require(
                not frappe.db.exists(
                    ENTRY,
                    {
                        "kind": "job",
                        "designation": key,
                        "company": ["!=", company],
                        "title": ["!=", title],
                    },
                ),
                "该岗位已由其他学校单独使用。",
            )
        else:
            name = title + " · " + frappe.db.get_value("Company", company, "abbr")
            require(
                not frappe.db.exists("Designation", name),
                "同名职务已存在，请核对名称。",
            )
            key = (
                frappe.get_doc(dict(doctype="Designation", designation_name=name))
                .insert(ignore_permissions=True)
                .name
            )
        _record(company, "job", title=title, designation=key)
        _log(company, "新增岗位", title)
    return key


def _target(company, dept, job, caps):
    require(
        isinstance(dept, str)
        and frappe.db.exists(
            "Department", dict(company=company, name=dept, disabled=0)
        ),
        "请选择本校启用的部门。",
    )
    if job:
        permission(caps.jobs)
        jobs = _positions(company)
        require(
            isinstance(job, str) and job in jobs and not jobs[job].disabled,
            "请选择本校启用的岗位。",
        )


def _day(value):
    require(
        isinstance(value, str)
        and re.fullmatch(r"\d{4}-\d\d-\d\d", value)
        and value <= today(),
        "请选择不晚于今天的日期。",
    )
    return getdate(value)


def _employee(company, p):
    key = _active(company, p.get("id"))
    record = frappe.db.get_value(
        "Employee",
        dict(company=company, name=key, status="Active"),
        ["name", "modified"],
        as_dict=True,
        for_update=True,
    )
    _version(record, p.get("version"))
    return frappe.get_doc("Employee", key)


def _work_history(employee, fields, date):
    """One native assignment per day, and one audit event per change."""
    from frappe.utils import add_days

    def state():
        return dict(
            branch=employee.branch,
            department=employee.department,
            designation=employee.designation,
        )

    if not employee.internal_work_history:
        employee.append(
            "internal_work_history", dict(from_date=employee.date_of_joining, **state())
        )
    prior = employee.internal_work_history[-1]
    require(
        prior.from_date and getdate(prior.from_date) <= date and not prior.to_date,
        "工作经历存在未来或已结束的任职记录，请先核对。",
    )
    employee.update(fields)
    if getdate(prior.from_date) == date:
        prior.update(state())
    else:
        prior.to_date = add_days(date, -1)
        employee.append("internal_work_history", dict(from_date=date, **state()))


@frappe.whitelist(methods=["POST"])
def staffing(company, data):
    caps = _context(company, True)
    permission(caps.staff)
    p = _input(data)
    op = p.get("action")
    dept, job = p.get("dept", ""), p.get("job", "")
    if op == "hire":
        permission(caps.hire)
        _target(company, dept, job, caps)
        gender = p.get("gender")
        require(
            isinstance(gender, str) and frappe.db.exists("Gender", gender),
            "请选择性别。",
        )
        birth, joined = _day(p.get("birth")), _day(p.get("joined"))
        require(birth < joined, "出生日期需早于入职日期。")
        name = _label(p.get("name"), 60)
        require(
            not frappe.db.exists(
                "Employee",
                dict(
                    company=company,
                    employee_name=name,
                    date_of_birth=birth,
                    status="Active",
                ),
            ),
            "本园已有同名且同生日的在职档案，请先核对。",
        )
        doc = frappe.new_doc("Employee")
        doc.update(
            dict(
                company=company,
                first_name=name,
                gender=gender,
                date_of_birth=birth,
                date_of_joining=joined,
                department=dept,
                designation=job or None,
                status="Active",
                user_id="",
                create_user_permission=0,
                create_user_automatically=0,
            )
        )
        doc.insert(ignore_permissions=True)
        _log(company, "员工入职", name, dept, doc.name)
        return doc.name
    permission(caps.transfer)
    employee = _employee(company, p)
    if op == "transfer":
        _target(company, dept, job, caps)
        require(
            dept != employee.department or (job and job != employee.designation),
            "请选择不同的部门或岗位。",
        )
        require(getdate(employee.date_of_joining) <= getdate(), "员工尚未入职。")
        original = employee.department
        fields = dict(department=dept)
        if job:
            fields["designation"] = job
        # Keep the native work-history rows. A full Employee.save on a linked
        # account also updates the User profile, which is outside a transfer.
        changes = [
            frappe._dict(fieldname=k, current=employee.get(k), new=v)
            for k, v in fields.items()
            if employee.get(k) != v
        ]
        _work_history(employee, fields, getdate())
        employee.validate_department_company()
        employee.update_child_table("internal_work_history")
        frappe.db.set_value("Employee", employee.name, fields)
        frappe.clear_document_cache("Employee", employee.name)
        detail = "、".join(f"{v.current or '未分配'} → {v.new}" for v in changes)
        _log(
            company,
            "人员调动",
            employee.employee_name + " · " + detail,
            dept,
            employee.name,
        )
        if original and original != dept:
            _log(
                company,
                "人员调出",
                employee.employee_name + " · " + detail,
                original,
                employee.name,
            )
    elif op == "leave":
        require(
            not employee.user_id
            or not frappe.db.get_value("User", employee.user_id, "enabled"),
            "请先由管理员完成离职交接并停用关联账号。",
        )
        require(
            not frappe.db.exists(
                ENTRY, dict(company=company, kind="lead", employee=employee.name)
            ),
            "请先更换该员工负责的部门负责人。",
        )
        date = _day(p.get("date"))
        require(date >= getdate(employee.date_of_joining), "离职日期不可早于入职日期。")
        employee.status = "Left"
        employee.relieving_date = date
        require(
            not frappe.db.exists(
                "Employee", dict(reports_to=employee.name, status="Active")
            ),
            "请先调整该员工下属的汇报关系。",
        )
        employee.validate_status()
        if employee.user_id:
            employee.validate_user_access()
        require(
            not frappe.db.exists(
                "Attendance",
                {
                    "employee": employee.name,
                    "attendance_date": [">", date],
                    "docstatus": 1,
                },
            ),
            "离职日期之后存在已确认考勤，请先核对。",
        )
        frappe.db.set_value(
            "Employee", employee.name, dict(status="Left", relieving_date=date)
        )
        frappe.clear_document_cache("Employee", employee.name)
        _log(
            company,
            "登记离职",
            employee.employee_name + " · " + str(date),
            employee.department,
            employee.name,
        )
    else:
        require(False, "无效人员操作。")
    return employee.name


@frappe.whitelist(methods=["GET"])
def attendance(company, day):
    caps = _context(company)
    permission(caps.attendance)
    date = _day(day)
    result = []
    for record in _rows(
        "Attendance",
        dict(company=company, attendance_date=date, docstatus=["<", 2]),
        "employee status docstatus",
    ):
        result.append(
            dict(
                employee=record.employee,
                status=PRESENT.get(record.status, record.status),
                draft=not record.docstatus,
            )
        )
    return result


@frappe.whitelist(methods=["POST"])
def mark(company, data):
    caps = _context(company, True)
    permission(caps.mark)
    p = _input(data)
    doc = _employee(company, p)
    date = _day(p.get("date"))
    require(
        p.get("status") in ("Present", "Absent", "Work From Home"),
        "请选择有效考勤结果。",
    )
    require(
        getdate(doc.date_of_joining) <= date
        and not frappe.db.exists(
            "Attendance",
            dict(employee=doc.name, attendance_date=date, docstatus=["<", 2]),
        ),
        "非在职日期或已登记考勤，请刷新核对。",
    )
    record = frappe.new_doc("Attendance")
    record.update(
        dict(
            employee=doc.name, attendance_date=date, status=p["status"], company=company
        )
    )
    record.flags.ignore_permissions = True
    record.insert(ignore_permissions=True)
    record.submit()
    _log(
        company,
        "登记考勤",
        f"{doc.employee_name} · {date} · {PRESENT[p['status']]}",
        doc.department,
        doc.name,
    )
    return record.name


@frappe.whitelist(methods=["GET"])
def history(company, department=""):
    caps = _context(company)
    permission(caps.staff)
    filters = dict(company=company, kind="event")
    if department:
        require(
            isinstance(department, str) and department in _departments(company),
            "请选择本校部门。",
        )
        filters["department"] = department
    hidden = []
    if not caps.attendance:
        hidden.append("登记考勤")
    if not caps.jobs:
        hidden.extend(["新增岗位", "启用岗位", "停用岗位", "人员调动", "人员调出"])
    if not caps.integration:
        hidden.extend(["确认钉钉关联", "解除钉钉关联"])
    if hidden:
        filters["title"] = ["not in", hidden]
    return frappe.get_all(
        ENTRY,
        filters=filters,
        fields=["title", "detail", "creation", "owner"],
        order_by="creation desc",
        limit_page_length=100,
    )


def regional(company):
    from tongjianyun.tongjianyun_supervision import workforce

    permission(isinstance(company, str) and bool(company))
    workforce._scope(company)
    deps = _departments(company)
    counts = Counter(
        frappe.get_all(
            "Employee",
            filters=dict(company=company, status="Active"),
            pluck="department",
            limit_page_length=0,
        )
    )
    return [dict(**d, count=counts[d["id"]]) for d in _tree(deps)]
