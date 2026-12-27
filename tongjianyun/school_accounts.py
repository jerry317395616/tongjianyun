"""Delegated account management. No write permission on User or Role is exposed to the school."""
import hashlib
import json
import re
from collections import Counter, defaultdict
from contextvars import ContextVar

import frappe
from frappe.utils import now_datetime, today, validate_email_address

from tongjianyun import account_policy as p, account_login as login
from tongjianyun import business_roles as r
from tongjianyun.canteen_ops import common as c
from tongjianyun.role_controls import conflicts

BATCH = p.SCOPE["classes"]
LIMITS = ("Company", *p.SCOPE.values(), "Supplier", "Employee")
STAFF_FIELDS = ["name", "username", "full_name", "first_name", "mobile_no", "enabled", "user_type", "modified"]
BASIC = {"name", "username", "phone", "email", "roles", *p.SCOPE, "disabled", "template", "employee", "association"}
PORTAL = {r.PARENT, r.SUPPLIER}
_DELEGATED_INSERT = ContextVar("tjy_delegated_user_insert", default=None)
LIMIT_LABELS = {"sites": "食堂", "classes": "班级", "warehouses": "仓库"}


def limit_new_account_roles(doc, method=None):
    """Suite adds its own role on before_insert, before User determines Desk access."""
    if doc is not _DELEGATED_INSERT.get() or not doc.is_new():
        return
    for row in list(doc.get("roles") or []):
        if row.role == "Suite User":
            doc.remove(row)


def _save_user(doc):
    # This identity never comes from request data. It does not apply to nested inserts or edits.
    if not doc.is_new():
        return doc.save(ignore_permissions=True)
    token = _DELEGATED_INSERT.set(doc)
    try:
        return doc.save(ignore_permissions=True)
    finally:
        _DELEGATED_INSERT.reset(token)


def _records(dt, filters, fields):
    if not frappe.db.exists("DocType", dt):
        return []
    return frappe.get_all(dt, filters=filters, fields=fields, order_by="name")


def _options(company):
    canteens = _records(c.CANTEEN, {"company": company, "disabled": 0}, ["name", "canteen_name"])
    batches = _records(BATCH, {"company": company, "disabled": 0}, ["name", "start_date", "end_date"])
    warehouses = _records("Warehouse", {"company": company, "is_group": 0, "disabled": 0}, ["name"])
    employees = _records("Employee", {"company": company, "status": "Active", "user_id": ["is", "not set"]},
                         ["name", "employee_name"])
    return dict(
        sites={d.name: d.canteen_name or d.name for d in canteens},
        classes={d.name: d.name for d in batches if (not d.start_date or str(d.start_date) <= today())
                 and (not d.end_date or str(d.end_date) >= today())},
        warehouses={d.name: d.name for d in warehouses},
        employees={e.name: e.employee_name for e in employees},
    )


def _parties(company):
    # Only parties exclusively affiliated with this school may receive a portal login.
    from tongjianyun.business_admin_scope import Record, _supplier_write
    predicate = _supplier_write(Record("Supplier", "s"), {company})
    suppliers = frappe.db.sql(f"SELECT s.name, s.supplier_name FROM `tabSupplier` s "
                              f"WHERE s.disabled=0 AND {predicate} ORDER BY s.supplier_name")
    guardians = []
    if frappe.db.exists("DocType", "Guardian") and frappe.db.has_column("Student", "custom_student_batch"):
        guardians = frappe.db.sql("""
            SELECT g.name, g.guardian_name FROM `tabGuardian` g
            JOIN `tabStudent Guardian` sg ON sg.guardian=g.name AND sg.parenttype='Student' AND sg.parentfield='guardians'
            JOIN `tabStudent` s ON s.name=sg.parent
            LEFT JOIN `tabStudent Batch Name` b ON b.name=s.custom_student_batch
            WHERE COALESCE(g.user,'')=''
            GROUP BY g.name, g.guardian_name
            HAVING COUNT(*)=SUM(CASE WHEN b.company=%s THEN 1 ELSE 0 END)
               AND MAX(CASE WHEN s.enabled=1 AND b.disabled=0 THEN 1 ELSE 0 END)=1
            ORDER BY g.guardian_name
        """, (company,))
    return {r.SUPPLIER: dict(suppliers), r.PARENT: dict(guardians)}


def _members(company, account=None):
    query = {"allow": "Company", "for_value": company, "apply_to_all_doctypes": 1}
    if account:
        query["user"] = account
    ids = set(frappe.get_all("User Permission", filters=query, pluck="user")) - {"Administrator", "Guest"}
    if not ids:
        return {}
    grants = defaultdict(list)
    for item in frappe.get_all("User Permission", filters={"user": ["in", list(ids)]},
                               fields=["name", "user", "allow", "for_value", "apply_to_all_doctypes",
                                       "applicable_for", "hide_descendants", "modified"]):
        grants[item.user].append(item)
    # A role change would affect all schools. Never offer a multi-company identity.
    ids = {n for n in ids if {d.for_value for d in grants[n] if d.allow == "Company"} == {company}}
    if not ids:
        return {}
    people = {row.name: row for row in _records("User", {"name": ["in", list(ids)]}, STAFF_FIELDS)}
    assigned = defaultdict(set)
    for row in _records("Has Role", {"parenttype": "User", "parent": ["in", list(ids)]}, ["parent", "role"]):
        assigned[row.parent].add(row.role)
    policies = {row.account: row for row in _records(p.POLICY, {"account": ["in", list(ids)]},
                                                    ["name", "account", "company", "position", "restrictions", "modified"])}
    profiles = set(frappe.get_all("User Role Profile", filters={"parenttype": "User", "parent": ["in", list(ids)]},
                                  pluck="parent")) if frappe.db.exists("DocType", "User Role Profile") else set()
    employees = defaultdict(list)
    for emp in _records("Employee", {"user_id": ["in", list(ids)]}, ["name", "company", "user_id", "status"]):
        employees[emp.user_id].append(emp)
    for name, row in people.items():
        limits = grants[name]
        policy = policies.get(name)
        current = assigned[name] - {"Flow User"}
        web = current & PORTAL
        restricted = (name == frappe.session.user or name in profiles or not current
                      or bool(current - set(p.MANAGED) - PORTAL)
                      or (web and len(current) != 1)
                      or (not web and any(d.allow == "Supplier" for d in limits))
                      or row.user_type != ("Website User" if web else "System User")
                      or any(e.company != company for e in employees[name])
                      or any(d.allow not in LIMITS or not d.apply_to_all_doctypes or d.applicable_for for d in limits)
                      or (policy and policy.company != company))
        row.locked = bool(restricted)
        row.departed = any(e.status == "Left" for e in employees[name])
        row.employee = next((e.name for e in employees[name] if e.company == company and e.status == "Active"), None)
        row.roles = sorted(current & set(r.APP_ROLES))
        row.portal = bool(web)
        row.limits = limits
        for key, dt in p.SCOPE.items():
            row[key] = sorted(d.for_value for d in limits if d.allow == dt)
        row.template = policy.position if policy and not row.locked else ""
        row.disabled = json.loads(policy.restrictions) if policy and not row.locked else []
        row.version = hashlib.sha256(repr((str(row.modified), sorted(current), policy and str(policy.modified),
                                     sorted((d.name, str(d.modified)) for d in limits))).encode()).hexdigest()
    return people


def _target(company, user, version):
    p.require(isinstance(user, str) and user and user not in ("Administrator", "Guest", frappe.session.user), denied=True)
    p.require(frappe.db.exists("User Permission", {"user": user, "allow": "Company", "for_value": company,
                                                    "apply_to_all_doctypes": 1}), denied=True)
    doc = frappe.get_doc("User", user, for_update=True)
    row = _members(company, user).get(user)
    p.require(row and not row.locked and not doc.role_profiles and not doc.role_profile_name, denied=True)
    p.require(row.version == version, "账号授权已改变，请刷新后重试。")
    return doc, row


def _public(row):
    return {key: row.get(key) for key in ("name", "username", "full_name", "first_name", "enabled", "user_type", "roles",
            "locked", "portal", "departed", "version", *p.SCOPE, "template", "disabled")} | {
        "email": "" if login.internal(row.name) else row.name,
        "phone": row.mobile_no if not row.locked else "", "employee": row.employee if not row.locked else None,
        "conflicts": sorted(conflicts(row.roles)),
    }


@frappe.whitelist(methods=["GET"])
def workspace(company: str):
    p.authorize(company)
    from tongjianyun.tongjianyun_integrations.provisioning import available
    people = _members(company)
    return dict(company=company, can_provision=available(company), login=login.methods(), users=[_public(row) for row in people.values()],
                pending_teachers=sorted(_local_pending(company, people)),
                roles=[dict(id=role, label=r.LABELS.get(role, role), duty=r.DUTIES[role])
                       for role in (*p.MANAGED, *r.PORTAL_ROLES)],
                options=_options(company), parties=_parties(company), matrix=p.matrix(),
                templates=p.templates(company), checks=_work(company, people), drafts=_drafts(company, people))


@frappe.whitelist(methods=["GET"])
def history(company: str, start: int = 0):
    p.authorize(company)
    return frappe.get_all(p.LOG, filters={"company": company}, fields=["actor", "operation", "target_account",
                          "summary", "creation"], order_by="creation desc, name desc",
                          limit_start=max(start, 0), limit_page_length=30)


def _choice(company, data):
    selected = p.check_roles(data.get("roles"), portal=True)
    limits = p.validate_limits(data.get("disabled", []), selected)
    template = data.get("template") or ""
    if template:
        p.require(isinstance(template, str) and any(t["id"] == template and t["roles"] == selected
                  and t["disabled"] == limits for t in p.templates(company)), "模板已更新，请重新选择。")
    scope = {key: p.names(data.get(key, [])) for key in p.SCOPE}
    options = _options(company)
    for key, values in scope.items():
        p.require(set(values) <= set(options[key]), f"请选择本园有效的{LIMIT_LABELS[key]}。")
    if r.TEACHER in selected:
        p.require(scope["classes"], "班级教师必须分配有效班级。")
    if r.STOCK in selected:
        p.require(scope["warehouses"], "请为库管员指定仓库。")
    if set(selected) & {r.KITCHEN, r.STOCK, r.BUYER, r.RECEIVER, r.SAFETY, r.HEALTH}:
        p.require(scope["sites"], "请指定负责的食堂。")
    return selected, scope, limits, template


def _scope_grants(user, scope, existing=()):
    wanted = {(dt, name) for dt, values in scope.items() for name in values}
    for row in existing:
        if row.allow not in scope:
            continue
        key = row.allow, row.for_value
        if key in wanted and (row.hide_descendants or row.allow != "Warehouse"):
            wanted.remove(key)
        else:
            frappe.delete_doc("User Permission", row.name, ignore_permissions=True)
    for dt, name in sorted(wanted):
        frappe.get_doc(dict(doctype="User Permission", user=user, allow=dt, for_value=name,
                            hide_descendants=1, apply_to_all_doctypes=1)).insert(ignore_permissions=True)
    frappe.cache.hdel("user_permissions", user)


def _policy(company, user, disabled, template):
    prior = frappe.db.get_value(p.POLICY, {"account": user}, ["name", "company"], as_dict=True)
    p.require(not prior or prior.company == company, denied=True)
    if prior or disabled or template:
        doc = frappe.get_doc(p.POLICY, prior.name) if prior else frappe.new_doc(p.POLICY)
        doc.update(dict(account=user, company=company, position=template, restrictions=frappe.as_json(disabled)))
        doc.save(ignore_permissions=True)
    frappe.flags.setdefault("tjy_account_limits", {}).pop(user, None)


def _basic(data):
    name, phone = data.get("name"), data.get("phone") or ""
    p.require(isinstance(name, str) and 1 <= len(name.strip()) <= 60 and not re.search(r"[<>\r\n]", name), "请填写有效姓名。")
    p.require(isinstance(phone, str) and (not phone or re.fullmatch(r"\+?[0-9 -]{6,24}", phone)), "请核对手机号码。")
    return name.strip(), phone


def _check_party(company, role, data):
    label = "供应商" if role == r.SUPPLIER else "监护人"
    party = data.get("association")
    p.require(not data.get("employee"), "门户账号不能关联园内员工。")
    p.require(isinstance(party, str) and party.strip(), f"请选择要关联的{label}档案。")
    p.require(party in _parties(company)[role], f"所选{label}档案已不可用，请刷新并重新选择本园档案。")


def _link(company, user, selected, data):
    employee = data.get("employee")
    if set(selected) & PORTAL:
        party = data.get("association")
        role = selected[0]
        if role == r.PARENT:
            g = frappe.get_doc("Guardian", party, for_update=True)
            _check_party(company, role, data)
            p.require(not g.email_address or g.email_address.strip().lower() == user, "请使用监护人档案中的邮箱。")
            p.require(not g.user, "监护人已关联账号。")
            g.user = user
            g.save(ignore_permissions=True)
        else:
            supplier = frappe.get_doc("Supplier", party, for_update=True)
            _check_party(company, role, data)
            # Add only the locked supplier's portal link. Saving the entire supplier would
            # also try to grant ERPNext's broader Supplier role and relink contacts.
            link = supplier.append("portal_users", {"user": user})
            link.insert(ignore_permissions=True)
            supplier.db_set("modified", now_datetime())
            frappe.clear_document_cache("Supplier", party)
            _scope_grants(user, {"Supplier": [party]})
    elif employee:
        p.require(isinstance(employee, str) and employee in _options(company)["employees"], "请核对在岗员工。")
        emp = frappe.get_doc("Employee", employee, for_update=True)
        p.require(not emp.user_id and emp.company == company and emp.status == "Active", denied=True)
        p.require(not emp.company_email or emp.company_email.lower() == user, "请使用员工档案中的工作邮箱。")
        emp.user_id = user
        emp.save(ignore_permissions=True)


def _work(company, people):
    """One row per project and duty. Never reassign a signed business document."""
    from tongjianyun.canteen_ops.term_assignments import RULES
    grouped = defaultdict(int)
    for row in _records(c.TASK, {"company": company, "docstatus": 0},
                        ["term_project", "assigned_to", "task_kind", "canteen"]):
        if row.assigned_to in people and row.task_kind in RULES:
            grouped[row.assigned_to, row.term_project, row.task_kind, row.canteen] += 1
    projects = {d.name: d for d in _records(c.TERM, {"company": company, "docstatus": 1},
                                          ["name", "modified", "separate_week_tasks"])}
    output = []
    for (user, term, kind, site), count in grouped.items():
        project = projects.get(term)
        if not project:
            continue
        required = RULES[kind][1]
        candidates = [ident for ident, row in people.items() if ident != user and row.enabled and not row.departed
                      and required.intersection(row.roles) and (not row.sites or site in row.sites)]
        output.append(dict(user=user, project=term, kind=kind, count=count, site=site, candidates=candidates,
                           modified=str(project.modified), separate=bool(project.separate_week_tasks)))
    return output


def _check_duties(company, row, remaining, sites=None):
    from tongjianyun.canteen_ops.term_assignments import RULES
    if not row or not row.enabled:
        return
    duties = _work(company, {row.name: row})
    for item in duties:
        required = RULES[item["kind"]][1]
        if not required.intersection(remaining) or (sites and item["site"] not in sites):
            frappe.throw("请先交接未提交的「" + item["kind"] + "」任务，再调整岗位或食堂范围。")
    removed = set(row.roles) - set(remaining)
    if removed and removed.intersection({r.BUYER, r.RECEIVER, r.STOCK}):
        people = _members(company)
        p.require(not any(d["user"] == row.name for d in _drafts(company, people)),
                  "请先在离职交接中转交采购、配送及验收草稿。")
    if removed:
        others = [u for u in _members(company).values() if u.name != row.name and u.enabled and not u.departed]
        for role in removed.intersection({r.STOCK, r.FINANCE}):
            dt = c.RECEIVING if role == r.STOCK else "Tongjianyun Weekly Meal Service"
            action = "submit" if role == r.STOCK else "write"
            p.require(any(role in u.roles and dt + "." + action not in p.blocked(u.name)
                          and frappe.has_permission(dt, action, user=u.name) for u in others), f"请先配置另一名「{r.LABELS[role]}」接替关键流程。")


def _summary(row):
    if not row:
        return "无"
    parts = ["启用" if row.enabled else "停用", row.username or "未设置用户名", "、".join(row.roles)]
    for key, label in LIMIT_LABELS.items():
        if row[key]:
            parts.append(label + " " + "、".join(row[key]))
    if row.disabled:
        parts.append("限制 " + "、".join(row.disabled))
    return " · ".join(parts)


def _persist(company, data, *, user=None, version=None, password=None):
    p.require(isinstance(data, dict) and set(data) <= BASIC, "仅允许设置姓名、用户名、联系方式、关联档案、业务岗位及其范围。")
    selected, scope, disabled, template = _choice(company, data)
    name, phone = _basic(data)
    web = bool(set(selected) & PORTAL)
    old = None
    if not user:
        if web:
            _check_party(company, selected[0], data)
        email = data.get("email", "")
        p.require(isinstance(email, str), "请核对邮箱。")
        email = email.strip().lower()
        if email:
            p.require(len(email) <= 140 and not login.internal(email)
                      and re.fullmatch(r"[^@\s<>,;]+@[^@\s<>,;]+", email)
                      and validate_email_address(email), "请输入有效的电子邮箱。")
        user = email or login.stand_in(phone)
        p.require(not frappe.db.exists("User", user) and not frappe.db.exists("User Permission", {"user": user}),
                  "此邮箱不可用于新建账号，请核对或联系系统管理员。")
        doc = frappe.new_doc("User")
        doc.flags.tjy_internal_account = not email
        if password:
            doc.new_password = password
        doc.update(dict(email=user, user_type="Website User" if web else "System User", enabled=1))
    else:
        doc, old = _target(company, user, version)
        p.require(not old.departed and old.enabled, "请核对在职状态及账号启用情况。")
        p.require(not old.portal and not web and not data.get("association") and not data.get("employee")
                  and not data.get("email"), "修改门户身份、关联档案或登录邮箱需由系统管理员核对。")
        _check_duties(company, old, selected, scope["sites"])
    if not web:
        p.require(not data.get("association"), "园内账号不可绑定门户档案。")
    p.require(not web or (not any(scope.values()) and not template and not disabled), "门户账号不能分配园内数据范围。")
    username = login.resolve(data, name, old)
    doc.update(dict(first_name=name, username=username, mobile_no=phone or None, send_welcome_email=0))
    doc.flags.no_welcome_mail = True
    doc.set("roles", [{"role": role} for role in selected])
    _save_user(doc)
    p.require(doc.name == user and doc.username == username, "账号或用户名发生变化，请重新核对。")
    p.require(set(selected) == {d.role for d in doc.roles} - {"Flow User"}
              and doc.user_type == ("Website User" if web else "System User"),
              "保存后的账号类型或岗位与所选不符，请联系系统管理员核对自动分配的角色。")
    grants = {dt: scope[key] for key, dt in p.SCOPE.items()}
    if not old:
        grants["Company"] = [company]
    _scope_grants(user, grants, old.limits if old else ())
    if not old:
        _link(company, user, selected, data)
    _policy(company, user, disabled, template)
    frappe.clear_cache(user=user)
    saved = _members(company, user).get(user)
    p.require(saved and not saved.locked and set(saved.roles) == set(selected), "无法验证本园账号授权。")
    p.audit(company, user, "修改账号与权限" if old else "新建账号", _summary(old) + " → " + _summary(saved))
    return user


@frappe.whitelist(methods=["POST"])
def save_account(company: str, data, user: str = "", version: str = ""):
    p.authorize(company, lock=True)
    return _persist(company, frappe.parse_json(data), user=user, version=version)


@frappe.whitelist(methods=["POST"])
def create_account(company: str, data, delivery: str = "setup"):
    """One new account only. Never return a credential for an existing email."""
    p.authorize(company, lock=True)
    p.require(delivery in ("setup", "password", "mail"), "请选择激活方式。")
    data = frappe.parse_json(data)
    p.require(isinstance(data, dict) and data.get("username"), "请填写用户名。")
    if delivery == "mail":
        p.require(data.get("email") and frappe.db.exists("Email Account", {"default_outgoing": 1, "awaiting_password": 0}),
                  "请填写真实邮箱并配置站点发件邮箱。")
    secret = login.random_password() if delivery == "password" else None
    user = _persist(company, data, password=secret)
    doc = frappe.get_doc("User", user)
    result = dict(username=doc.username, delivery=delivery)
    if delivery == "setup":
        result.update(login.first_setup(doc))
    elif delivery == "password":
        result["password"] = secret
    elif delivery == "mail":
        doc.validate_reset_password()
        doc.send_welcome_mail_to_user()
    return result


@frappe.whitelist(methods=["POST"])
def setup_link(company: str, user: str, version: str):
    """Only for delegated, app-created accounts without a deliverable email."""
    p.authorize(company, lock=True)
    doc, row = _target(company, user, version)
    p.require(row.enabled and not row.departed and login.internal(user) and doc.email == user and
              frappe.db.exists(p.LOG, {"company": company, "target_account": user, "operation": "新建账号"}),
              denied=True)
    result = login.first_setup(doc)
    p.audit(company, user, "签发一次性设置链接", "由管理员核对本人身份后当面交付。")
    return dict(username=doc.username, delivery="setup", **result)


@frappe.whitelist(methods=["POST"])
def batch(company: str, changes):
    """All or nothing. Never send email from imports or bulk assignments."""
    p.authorize(company, lock=True)
    changes = frappe.parse_json(changes)
    p.require(isinstance(changes, list) and 0 < len(changes) <= 50, "每批请提交 1 至 50 个账号。")
    processed = []
    for i, change in enumerate(changes, 1):
        p.require(isinstance(change, dict) and set(change) <= {"user", "version", "data"}, "请核对导入列。")
        user = change.get("user")
        data = change.get("data")
        p.require(isinstance(data, dict) and not data.get("association") and not data.get("employee"),
                  "批量操作仅支持普通园内账号。")
        p.require(not user or (isinstance(user, str) and user not in processed), f"第 {i} 行存在重复账号。")
        processed.append(_persist(company, change.get("data"), user=user, version=change.get("version")))
    return len(processed)


def suggest_username(name, assigned):
    """Reserve a login name across a single preview, including homophones."""
    username = login.suggest(name)
    if username in assigned:
        base = login.base_name(name)
        for i in range(2, 10000):
            suffix = f"{i:02d}"
            username = base[:32-len(suffix)] + suffix
            if username not in assigned and login.available(username):
                break
        else:
            frappe.throw("请另选用户名。")
    assigned.add(username)
    return username


def _school_identities(company):
    # Include disabled and multi-school accounts even though they are not editable here.
    ids = frappe.get_all("User Permission", filters={"allow": "Company", "for_value": company}, pluck="user")
    existing = _records("User", {"name": ["in", ids]}, ["full_name", "first_name"]) if ids else []
    names = {value.strip().casefold() for row in existing for value in (row.full_name, row.first_name) if value}
    for emp in _records("Employee", {"company": company, "status": "Active"}, ["employee_name"]):
        if emp.employee_name:
            names.add(emp.employee_name.strip().casefold())
    return names


def _teacher_rows(company, records, confirmed):
    p.require(isinstance(records, list) and 1 <= len(records) <= 50, "请每次处理 1 至 50 名教师。")
    opts = _options(company)["classes"]
    existing = _school_identities(company)
    rows = []
    for entry in records:
        p.require(isinstance(entry, dict) and set(entry) <= {"name", "username", "classes"}
                  and all(isinstance(entry.get(k, ""), str) for k in ("name", "username")), "请核对教师导入列。")
        rows.append(dict(name=entry.get("name", "").strip(), classes=p.names(entry.get("classes", [])),
                         username=login.normalize(entry.get("username"))))
    names = Counter(row["name"].casefold() for row in rows)
    logins = Counter(row["username"] for row in rows if row["username"])
    assigned = set(logins)
    for row in rows:
        name, username = row["name"], row["username"]
        if not 1 <= len(name) <= 60 or re.search(r"[<>\r\n]", name):
            row["error"] = "请填写有效姓名"
        elif names[name.casefold()] > 1:
            row["error"] = "名单内同名，请核对。同一教师任教多班请合并为一行"
        elif name.casefold() in existing:
            row["error"] = "本园有同名账号或档案，请在用户管理中单独核对"
        elif not row["classes"]:
            row["error"] = "请选择任教班级"
        elif not set(row["classes"]) <= opts.keys():
            row["error"] = "请核对本园当前有效班级"
        elif username and (logins[username] > 1 or not login.available(username)):
            row["error"] = "用户名重复或不可用"
        elif not username:
            p.require(not confirmed, "请先核对生成的用户名。")
            row["username"] = suggest_username(name, assigned)
    return rows


@frappe.whitelist(methods=["POST"])
def teacher_accounts(company: str, records, confirmed: int = 0):
    """Preview first. Revalidate only the confirmed rows under the school lock."""
    p.require(confirmed in (0, 1), "请重新核对名单。")
    p.authorize(company, lock=bool(confirmed))
    p.check_roles([r.TEACHER])
    methods = login.methods()
    p.require(methods["username"] and methods["password"], "本站未开启用户名密码登录，请通过「新建用户」使用其他登录方式。")
    p.require(int(frappe.get_system_settings("reset_password_link_expiry_duration") or 0) > 0,
              "请先为站点设置密码重置链接有效期。")
    rows = _teacher_rows(company, frappe.parse_json(records), confirmed)
    if not confirmed:
        return rows
    p.require(not any(row.get("error") for row in rows), "人员或班级信息有变化，请重新检查。")
    return [_new_teacher(company, row) for row in rows]


def _new_teacher(company, row):
    result = create_account(company, dict(row, roles=[r.TEACHER]), delivery="setup")
    user = frappe.db.get_value("User", {"username": result["username"]}, "name", for_update=True)
    p.require(user and login.internal(user), "未能核对新建的教师账号。")
    p.audit(company, user, "开通本园教师", "已核实本人身份与任教班级，待补员工档案。")
    return result


def _local_pending(company, people):
    # DingTalk identities must finish through their directory binding, not this local flow.
    eligible = [user for user, member in people.items()
                if login.internal(user) and member.roles == [r.TEACHER] and member.enabled and member.classes
                and not (member.employee or member.locked or member.departed or member.portal)
                and all(g.allow in ("Company", BATCH) for g in member.limits)]
    if not eligible:
        return set()
    events = frappe.get_all(p.LOG, filters={"company": company, "target_account": ["in", eligible],
                            "operation": ["in", ["开通本园教师", "关联员工档案"]]}, fields=["target_account", "operation"])
    return ({e.target_account for e in events if e.operation == "开通本园教师"}
            - {e.target_account for e in events if e.operation == "关联员工档案"})


@frappe.whitelist(methods=["POST"])
def teacher_profile(company: str, user: str, version: str, data=None):
    """Complete a verified local teacher's profile without changing their login or grants."""
    from tongjianyun.tongjianyun_integrations.provisioning import _attach
    from tongjianyun.tongjianyun_school import organization as org

    p.authorize(company, lock=True)
    caps = org._context(company)
    p.require(caps.staff and caps.hire, denied=True)
    _, member = _target(company, user, version)
    p.require(user in _local_pending(company, {user: member}) and member.first_name
              and set(member.classes) <= _options(company)["classes"].keys()
              and not frappe.db.exists("Employee", {"user_id": user}), "请核对本园待补档教师及当前班级。")
    matches = _records("Employee", {"company": company, "status": "Active", "employee_name": member.first_name},
                       ["name", "user_id", "department", "company_email", "modified"])
    candidates = {m.name: dict(version=str(m.modified), department=m.department) for m in matches
                  if caps.transfer and not m.user_id and not m.company_email}
    p.require(not matches or candidates, "本园已有同名员工，请先核对档案、账号关联及人事维护权限。")
    if data is None:
        return dict(candidates=candidates, today=today(), genders=frappe.get_all("Gender", pluck="name", order_by="name"),
                    departments={k: org._display(v) for k, v in org._departments(company).items() if not v.disabled})
    data = frappe.parse_json(data)
    p.require(isinstance(data, dict) and data.get("confirmed") is True, "请先核实本人身份与档案。")
    if matches:
        employee = data.get("employee")
        stamp = data.get("stamp")
        p.require(set(data) == {"employee", "stamp", "confirmed"} and isinstance(employee, str)
                  and employee in candidates and candidates[employee]["version"] == stamp, "员工档案已变化，请重新核对。")
    else:
        p.require(set(data) == {"dept", "gender", "birth", "joined", "confirmed"}, "请核对员工档案内容。")
        employee = org.staffing(company, dict(action="hire", name=member.first_name, dept=data["dept"],
                                              gender=data["gender"], birth=data["birth"], joined=data["joined"]))
        stamp = str(frappe.db.get_value("Employee", employee, "modified"))
    _attach(company, employee, user, stamp)
    return employee


TEACHER_HEADER = ("姓名", "任教班级", "用户名（选填）")


@frappe.whitelist(methods=["POST"])
def teacher_sheet(company: str, content: str = ""):
    """Download or read a small workbook without saving personal data as a File."""
    import base64
    import io
    import zipfile

    from openpyxl import Workbook, load_workbook

    p.authorize(company)
    p.check_roles([r.TEACHER])
    if not content:
        book = Workbook()
        sheet = book.active
        sheet.title = "教师开通"
        sheet.append(TEACHER_HEADER)
        sheet.freeze_panes = "A2"
        for column, width in zip("ABC", (20, 50, 26)):
            sheet.column_dimensions[column].width = width
        guide = book.create_sheet("本园班级")
        guide.column_dimensions["A"].width = 78
        guide.append(["请将本园班级复制到「教师开通」表。每位教师一行，多班用顿号分隔。"])
        for name in _options(company)["classes"]:
            guide.append([name])
            guide.cell(guide.max_row, 1).data_type = "s"
        output = io.BytesIO()
        book.save(output)
        return base64.b64encode(output.getvalue()).decode("ascii")
    p.require(isinstance(content, str) and len(content) <= 699052, "请使用不超过 512 KB 的模板。")
    try:
        stream = io.BytesIO(base64.b64decode(content, validate=True))
        with zipfile.ZipFile(stream) as archive:
            p.require(len(archive.infolist()) <= 60 and sum(i.file_size for i in archive.infolist()) <= 4000000
                      and not any("vbaproject" in n.lower() or "externallinks" in n.lower() for n in archive.namelist()),
                      "请使用原始模板，不支持宏和外部链接。")
        book = load_workbook(stream, read_only=True, data_only=False, keep_links=False)
        try:
            p.require("教师开通" in book.sheetnames, "请保留模板中的「教师开通」工作表。")
            sheet = book["教师开通"]
            sheet.reset_dimensions()
            rows = []
            for idx, cells in enumerate(sheet.iter_rows(), 1):
                p.require(idx <= 51 and len(cells) <= 3, "请按三列模板填写，最多 50 人。")
                p.require(not any(c.data_type in ("f", "e") for c in cells), f"第 {idx} 行有公式或错误，请粘贴为数值。")
                rows.append([str(c.value).strip() if c.value is not None else "" for c in cells])
        finally:
            book.close()
    except frappe.ValidationError:
        raise
    except Exception:
        frappe.throw("无法读取文件，请使用未加密的 .xlsx 模板。")
    p.require(rows and tuple(rows[0]) == TEACHER_HEADER, "请保留教师开通模板中的表头。")
    return [row for row in rows[1:] if any(row)]


@frappe.whitelist(methods=["POST"])
def set_active(company: str, user: str, version: str, enabled: int):
    p.authorize(company, lock=True)
    doc, row = _target(company, user, version)
    p.require(enabled in (0, 1) and enabled != row.enabled, "账号状态有变化，请刷新。")
    if enabled:
        p.require(frappe.db.get_value(p.LOG, {"company": company, "target_account": user,
                                             "operation": ["in", ["启用账号", "停用账号"]]},
                                     "operation", order_by="creation desc") == "停用账号",
                  "由系统管理员停用的账号，请由系统管理员核实后重新启用。")
        p.require(not row.departed, "离职人员须先核对员工档案。")
        if not row.portal:
            _choice(company, {**_public(row), "template": ""})
    else:
        _check_duties(company, row, [])
    doc.enabled = enabled
    doc.flags.no_welcome_mail = True
    doc.send_welcome_email = 0
    doc.save(ignore_permissions=True)
    frappe.clear_cache(user=user)
    p.audit(company, user, "启用账号" if enabled else "停用账号", _summary(row))


@frappe.whitelist(methods=["POST"])
def send_reset(company: str, user: str, version: str):
    """Triggered by a separate explicit confirmation. No credentials returned."""
    from frappe.core.doctype.user.user import reset_password
    p.authorize(company, lock=True)
    doc, row = _target(company, user, version)
    p.require(row.enabled and not row.departed and doc.email == user and not login.internal(user), "请先核对账号状态和登录邮箱。")
    p.require(frappe.db.exists("Email Account", {"default_outgoing": 1, "awaiting_password": 0}),
              "请先配置默认发件邮箱。")
    reset_password(user)
    p.audit(company, user, "请求密码重置", "通过系统邮件流程处理，送达情况请核对邮件队列。")


@frappe.whitelist(methods=["POST"])
def transfer(company: str, user: str, project: str, kind: str, successor: str, modified: str):
    from tongjianyun.canteen_ops import term_assignments as ta
    p.authorize(company, lock=True)
    members = _members(company)
    p.require(user in members and successor in members and user != successor and kind in ta.RULES, denied=True)
    other = members[successor]
    p.require(other.enabled and not other.departed and ta.RULES[kind][1].intersection(other.roles), denied=True)
    p.require(frappe.db.exists(c.TERM, {"name": project, "company": company, "docstatus": 1}), denied=True)
    term = frappe.get_doc(c.TERM, project, for_update=True)
    p.require(ta.assignee(term, kind) == user and (not other.sites or term.canteen in other.sites),
              "项目负责人或食堂范围已变化，请核对学期项目。")
    rows = c.locked_rows(c.TASK, {"term_project": project, "company": company, "task_kind": kind, "docstatus": 0},
                         ["assigned_to"])
    p.require(rows and all(d.assigned_to in (user, successor) for d in rows),
              "任务涉及其他经办人，请从学期项目逐项核对。")
    result = ta.transfer(project, {kind: successor}, modified)
    p.audit(company, user, "周任务交接", f"{project} · {kind} → {successor} · 转交 {result['changed'][kind]} 项")
    return result


# Transfer work, not document ownership or the historical signatures used for review.
PURCHASING = ("Material Request", "Request for Quotation", "Purchase Order",
              "Tongjianyun Canteen Delivery", "Tongjianyun Canteen Receiving")


def _drafts(company, people):
    by_doc = defaultdict(dict)
    for dt in PURCHASING:
        if not frappe.has_permission(dt, "read"):
            continue
        rows = frappe.get_list(dt, filters={"company": company, "docstatus": 0},
                               fields=["name", "owner", "modified"], limit_page_length=0)
        by_doc[dt] = {d.name: d for d in rows}
    tasks = defaultdict(list)
    for item in _records("ToDo", {"reference_type": ["in", list(PURCHASING)], "status": "Open",
                                   "allocated_to": ["in", list(people)]} if people else {"name": ""},
                         ["name", "allocated_to", "reference_name", "reference_type"]):
        tasks[item.reference_type, item.reference_name].append(item)
    drafts = []
    for dt, docs in by_doc.items():
        for name, doc in docs.items():
            links = tasks.get((dt, name))
            assignees = {t.allocated_to for t in links} if links else {doc.owner}
            for user in assignees.intersection(people):
                drafts.append(dict(user=user, doctype=dt, name=name, title=p.DOCUMENTS[dt], modified=str(doc.modified)))
    return drafts


@frappe.whitelist(methods=["POST"])
def transfer_draft(company: str, user: str, successor: str, doctype: str, name: str, modified: str):
    p.authorize(company, lock=True)
    people = _members(company)
    p.require(doctype in PURCHASING and user in people and successor in people and user != successor, denied=True)
    next_user = people[successor]
    p.require(next_user.enabled and not next_user.departed and not next_user.portal, denied=True)
    p.require(frappe.db.exists(doctype, {"name": name, "company": company, "docstatus": 0}), denied=True)
    doc = frappe.get_doc(doctype, name, for_update=True)
    doc.check_permission("read")
    p.require(doc.company == company and not doc.docstatus and str(doc.modified) == modified, "单据已改变，请刷新。")
    p.require(frappe.has_permission(doctype, "write", doc=doc, user=successor)
              and doctype + ".write" not in p.blocked(successor), "接替人没有该单据的办理权限。", denied=True)
    active = c.locked_rows("ToDo", {"reference_type": doctype, "reference_name": name, "status": "Open"},
                           ["name", "allocated_to"])
    p.require(any(t.allocated_to == user for t in active) if active else doc.owner == user, "请核对原负责人。")
    for todo in active:
        if todo.allocated_to == user:
            task = frappe.get_doc("ToDo", todo.name)
            task.status = "Cancelled"
            task.save(ignore_permissions=True)
    if not any(t.allocated_to == successor for t in active):
        frappe.get_doc(dict(doctype="ToDo", reference_type=doctype, reference_name=name, allocated_to=successor,
                             assigned_by=frappe.session.user, status="Open",
                             description="接续办理本园" + p.DOCUMENTS[doctype])).insert(ignore_permissions=True)
    p.audit(company, user, "办理人交接", f"{p.DOCUMENTS[doctype]} {name} → {successor}")
