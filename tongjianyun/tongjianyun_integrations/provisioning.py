"""Explicit, school-scoped onboarding from an already synchronized directory."""

import json
import re
from collections import Counter, defaultdict

import frappe
from frappe.utils import getdate, today, validate_email_address

from tongjianyun import account_login as login
from tongjianyun import account_policy as policy
from tongjianyun import business_roles as roles
from tongjianyun import school_accounts as accounts
from tongjianyun.tongjianyun_school import organization as org

from . import directory as dd
from . import matching
from .class_matching import digest

# Proposals only. Never infer administrative, portal or supervisory rights.
HINTS = {
    roles.CASHIER: ("出纳",),
    roles.FINANCE: ("会计", "财务室", "财务部"),
    roles.BUYER: ("采购",),
    roles.HEALTH: ("保健", "校医"),
    roles.SAFETY: ("食品安全", "食安员"),
    roles.STOCK: ("库管", "仓管", "仓库管理"),
    roles.KITCHEN: ("厨师", "厨房", "炊事", "帮厨"),
    roles.RECEIVER: ("验收",),
    roles.TEACHER: ("班主任", "教师", "老师"),
    roles.OFFICE: ("总务", "园务经办"),
    roles.ACADEMIC: ("教务主任",),
}
SITE_ROLES = {roles.HEALTH, roles.SAFETY, roles.RECEIVER, roles.BUYER, roles.KITCHEN, roles.STOCK}
SCOPES = dict(sites="食堂", classes="班级", warehouses="仓库")


def _recommend(title, units, rules):
    if any(k in title for k in ("园长", "校长", "系统管理员", "童健云管理员", "书记")):
        return "", "请单独核对管理岗位"
    configured = {rules[d] for d in units if d in rules}
    if configured:
        return (next(iter(configured)), "部门规则") if len(configured) == 1 else ("", "多个部门规则不同")
    for text, hint in ((title, "职务建议"), (" ".join(units.values()), "部门建议")):
        matches = [k for k, words in HINTS.items() if any(w in text for w in words)]
        if matches:
            return (matches[0], hint) if len(matches) == 1 else ("", "请核对岗位")
    return "", "请选择岗位"


def available(company):
    admin, schools = dd.access.scope()
    if not admin or company not in schools:
        return False
    blocked = org.menu_access.restrictions()[0]
    return all(company not in blocked.get(key, ()) for key in ("DocType:Employee", "DocType:Department"))


def _context(company, revision=None):
    policy.authorize(company, lock=revision is not None)
    dd._guard(company)
    caps = org._context(company)
    policy.require(caps.integration and caps.staff, denied=True)
    if revision is not None:
        policy.require(isinstance(revision, str) and revision, "请刷新通讯录。")
        row = dd._locked(company, revision, full=True)
    else:
        row = dd._row(company, full=True)
    if not row or not row.app_key or not row.synced_at:
        return None
    config = frappe.db.get_value(dd.LINK, row.name, ["department_links", "provisioning"], as_dict=True)
    pref = json.loads(config.provisioning or "{}")
    snap = json.loads(row.snapshot or "{}")
    units = {str(u["id"]): u for u in snap.get("departments", [])}
    rules = {k: v["role"] for k, v in pref.get("rules", {}).items()
             if k in units and v.get("name") == units[k]["name"] and v.get("role") in policy.MANAGED}
    return frappe._dict(company=company, row=row, snap=snap, caps=caps, units=units, rules=rules, pref=pref,
                        bindings=json.loads(row.bindings or "{}"), links=json.loads(config.department_links or "{}"),
                        ids={person["key"]: uid for uid, person in snap.get("people", {}).items()})


def _directory(ctx):
    ctx.local = matching.roster(ctx.company)
    people, _ = matching.display(ctx.snap, ctx.bindings, ctx.local)
    ctx.directory = {r["key"]: r for r in people}
    return people


def _user_data(ctx):
    ctx.employees = {e.name: e for e in accounts._records(
        "Employee", {"company": ctx.company, "status": "Active"},
        ["name", "employee_name", "user_id", "company_email", "cell_number", "modified", "department"])}
    ctx.members = accounts._members(ctx.company)
    ctx.by_name, ctx.by_phone = defaultdict(set), defaultdict(set)
    for uid, member in ctx.members.items():
        if member.portal:
            continue
        for name in (member.full_name, member.first_name):
            if name:
                ctx.by_name[name.strip()].add(uid)
        phone = matching._mobile(member.mobile_no)
        if phone:
            ctx.by_phone[phone].add(uid)
    ctx.used = {link["employee"] for link in ctx.bindings.values()}
    from .school_sync import class_suggestions
    ctx.options = accounts._options(ctx.company)
    ctx.class_hints, ctx.advisers = class_suggestions(ctx.row, ctx.snap, ctx.options["classes"], with_advisers=True)
    ctx.depts = {k: org._display(v) for k, v in org._departments(ctx.company).items() if not v.disabled}
    ctx.genders = frappe.get_all("Gender", pluck="name", order_by="name")
    ctx.names = Counter(p["name"] for p in ctx.snap.get("people", {}).values())


def _candidates(ctx, name, emp):
    phone = matching._mobile(emp.cell_number) if emp else ""
    mail = (emp.company_email or "").strip().lower() if emp else ""
    known = ctx.by_name.get(name, set()) | ctx.by_phone.get(phone, set())
    if mail and mail in ctx.members:
        known.add(mail)
    return known


def _can_link(member):
    return bool(member and member.enabled and not (member.locked or member.departed or member.employee or member.portal)
                and not any(g.allow == "Employee" for g in member.limits))


def _deferred(ctx, item):
    """A pending link identifies a single local account, never a reason to grant new roles."""
    return ctx.pref.get("deferred", {}).get(ctx.ids.get(item["key"]))


def _pending_member(ctx, item):
    waiting = _deferred(ctx, item)
    if not waiting or waiting["name"] != item["name"]:
        return None
    member = ctx.members.get(waiting["user"])
    if member and _can_link(member) and member.roles == [roles.TEACHER] and member.classes and (
        set(member.classes) <= ctx.options["classes"].keys() and member.first_name == item["name"]
    ):
        return member


def _check_school(ctx, receiving):
    source = ctx.row.root_title
    policy.require(not source or source == ctx.company or receiving == ctx.company,
                   "钉钉来源与接收学校名称不同，请先核实授权并输入接收学校全称。")


def _state(ctx, item, emp):
    if item.get("absent"):
        return "review", "本次未返回，请核对离职或同步范围"
    if item.get("review") or (item.get("bound") and not emp):
        return "review", "档案关联需复核"
    if emp and emp.employee_name != item["name"]:
        return "review", "人员姓名与档案不一致"
    if _deferred(ctx, item) and not (emp and emp.user_id):
        if not _pending_member(ctx, item):
            return "review", "原开通账号或任教范围已变化，请核对"
        return "deferred", "已开通 · 本人已提交资料" if _deferred(ctx, item).get("submission") else "已开通 · 待补档"
    if emp and emp.user_id:
        member = ctx.members.get(emp.user_id)
        if member and not member.enabled:
            return "review", "账号已停用，须单独核实"
        if not item.get("bound"):
            return "review", "档案已有账号，待确认人员关联"
        if emp.department and any(ctx.links.get(str(k)) not in (None, emp.department)
                                  for k in item["departments"]):
            return "review", "部门有变化，请核对调动及权限"
        return "active", "已关联登录账号"
    uid = ctx.ids[item["key"]]
    if ctx.pref.get("skip", {}).get(uid) == item["name"]:
        return "skip", "无需登录"
    if not item.get("bound") and item.get("reason") not in ("未找到匹配", "手机号一致", "已有钉钉 ID"):
        return "review", item.get("reason")
    if not item.get("bound") and ctx.names[item["name"]] > 1:
        return "review", "通讯录同名，先确认身份"
    if _candidates(ctx, item["name"], emp):
        return "review", "存在相似账号，请核对后关联"
    if not emp:
        return "pending", "待补入职资料"
    return "pending", "待开通" if item.get("bound") else item.get("reason")


def _employee(ctx, item):
    return ctx.employees.get(item.get("bound") or item.get("suggestion"))


_username = accounts.suggest_username


def _entry(ctx, item, assigned):
    emp = _employee(ctx, item)
    units = {str(k):ctx.units[str(k)]["name"] for k in item["departments"] if str(k) in ctx.units}
    depts = {ctx.links[k] for k in units if ctx.links.get(k) in ctx.depts}
    if emp and emp.department:
        depts.add(emp.department)
    state, note = _state(ctx, item, emp)
    role, hint = _recommend(item["title"], units, ctx.rules)
    class_hints = (ctx.class_hints or {}).get(ctx.ids.get(item["key"]), [])
    advisers = (ctx.advisers or {}).get(ctx.ids.get(item["key"]), [])
    if class_hints and hint == "请选择岗位":
        role, hint = roles.TEACHER, "家校任教关系"
    if class_hints:
        hint += " · " + "、".join(class_hints)
    current = ctx.members.get(emp.user_id) if emp else None
    own = bool(emp and emp.user_id)
    candidates = sorted(_candidates(ctx, item["name"], emp)) if not own else []
    possible = [k for k in candidates if _can_link(ctx.members[k])]
    waiting = _deferred(ctx, item)
    conflict = item.get("absent") or item.get("review") or item.get("reason") in {
        "档案信息冲突", "原考勤 ID 不同", "档案已关联", "手机号重复"}
    if conflict or (emp and emp.employee_name != item["name"]):
        action = "review"
    elif waiting and not own:
        current = _pending_member(ctx, item)
        action = "link" if current else "review"
        possible = [waiting["user"]] if current else []
        if current:
            role = roles.TEACHER
        if not depts and waiting.get("dept") in ctx.depts:
            depts.add(waiting["dept"])
    elif own:
        action = "bound" if item.get("bound") else "bind"
    elif candidates:
        action = "link" if possible else "review"
    else:
        action = "create"
    if state == "skip":
        action = "skip"
    return dict(key=item["key"], name=item["name"], title=item["title"], units=list(units), depts=sorted(depts),
                deferred=bool(waiting and not own), submitted=bool(waiting and waiting.get("submission")),
                assigned_classes=current.classes if current else [], advisers=advisers,
                duplicate=ctx.names[item["name"]] > 1,
                state=state, reason=note, action=action, role=role, hint=hint, choices=possible, class_hints=class_hints,
                bound=bool(item.get("bound")), employee=emp.name if emp else "", version=str(emp.modified) if emp else "",
                work_email=bool(emp and emp.company_email),
                dept=emp.department if emp else next(iter(depts)) if len(depts) == 1 else "",
                roles=current.roles if current else [],
                username=(current.username or "") if current else (
                    _username(item["name"], assigned) if action == "create" else ""))


def _load(company, revision=None):
    ctx = _context(company, revision)
    if ctx:
        _directory(ctx)
        _user_data(ctx)
    return ctx


@frappe.whitelist(methods=["POST"])
def workspace(company):
    ctx = _load(company)
    if not ctx:
        return dict(company=company, synced=False)
    assigned = set()
    rows = [_entry(ctx, item, assigned) for item in ctx.directory.values()]
    return dict(company=company, synced=True, source=ctx.row.root_title, synced_at=str(ctx.row.synced_at)[:19],
                verify_school=bool(ctx.row.root_title and ctx.row.root_title != company),
                agent_id=ctx.pref.get("agent_id", ""), saved_count=len(_saved(ctx)),
                busy=bool(ctx.row.active_run), revision=ctx.row.revision, people=rows,
                units=list(ctx.units.values()), rules=ctx.rules, departments=ctx.depts, hire=ctx.caps.hire,
                employees={k: dict(label=v.employee_name, dept=v.department, version=str(v.modified),
                                   linked=bool(v.user_id)) for k, v in ctx.employees.items() if k not in ctx.used},
                members={k: dict(name=m.full_name, username=m.username, version=m.version, roles=m.roles)
                         for k, m in ctx.members.items() if _can_link(m)},
                roles={r: roles.LABELS.get(r, r) for r in policy.MANAGED},
                sites=ctx.options["sites"], classes=ctx.options["classes"], warehouses=ctx.options["warehouses"],
                genders=ctx.genders, today=today(),
                mail=bool(frappe.db.exists("Email Account", {"default_outgoing": 1, "awaiting_password": 0})),
                site_roles=sorted(SITE_ROLES), teacher=roles.TEACHER, stock=roles.STOCK)



@frappe.whitelist(methods=["POST"])
def preferences(company, revision, action, keys=None, unit="", role="", agent_id=""):
    ctx = _context(company, revision)
    policy.require(ctx and revision, "请先同步通讯录。")
    if action == "agent":
        policy.require(ctx.caps.hire and isinstance(agent_id, str)
                       and (not agent_id or re.fullmatch(r"[1-9][0-9]{0,18}", agent_id)),
                       "请填写钉钉应用的数字 AgentId，留空则自动适配。")
        ctx.pref["agent_id"] = agent_id
        operation, detail = "设置花名册读取", "启用" if agent_id else "自动适配"
    elif action == "rule":
        policy.require(isinstance(unit, str) and unit in ctx.units and unit != ctx.row.root_id,
                       "请选择一个有效子部门。")
        rules = ctx.pref.setdefault("rules", {})
        if role:
            policy.check_roles([role])
            rules[unit] = dict(name=ctx.units[unit]["name"], role=role)
        else:
            rules.pop(unit, None)
        operation, detail = "部门岗位建议", ctx.units[unit]["name"] + " · " + (role or "取消建议")
    else:
        policy.require(action in ("skip", "restore"), "请选择名单操作。")
        selected = policy.names(frappe.parse_json(keys))
        policy.require(selected, "请选择人员。")
        _directory(ctx)
        skip = ctx.pref.setdefault("skip", {})
        for key in selected:
            policy.require(key in ctx.ids, "通讯录已变化。")
            uid, person = ctx.ids[key], ctx.directory[key]
            if action == "skip":
                policy.require(not _deferred(ctx, person), "已开通的教师不能标记为无需账号。")
                employee = person.get("bound") or person.get("suggestion")
                policy.require(not employee or not frappe.db.get_value("Employee", employee, "user_id"),
                               "员工已有账号，不能标记为无需账号。")
                skip[uid] = person["name"]
            else:
                skip.pop(uid, None)
        operation = "标记无需账号" if action == "skip" else "恢复待开通"
        detail = "、".join(ctx.directory[k]["name"] for k in selected)
    dd._write(ctx.row, provisioning=dd._json(ctx.pref))
    policy.audit(company, frappe.session.user, operation, detail)
    dd._audit(company, operation, "成功", "已更新本园开通设置，未调整现有登录和权限。")
    return True


def _checked(company, revision, receiving):
    ctx = _load(company)
    policy.require(ctx and revision == ctx.row.revision and not ctx.row.active_run, "通讯录已变化或正在同步，请刷新。")
    _check_school(ctx, receiving)
    return ctx


@frappe.whitelist(methods=["POST"])
def read_profiles(company, revision, keys, receiving="", external=1):
    """Enrich a selected batch on demand. No HR data is added to the directory snapshot."""
    from . import dingtalk, teacher_fields, teacher_self

    ctx = _checked(company, revision, receiving)
    policy.require(ctx.caps.hire, denied=True)
    selected = policy.names(frappe.parse_json(keys), 50)
    policy.require(selected and all(k in ctx.ids for k in selected), "请重新选择本园人员。")
    targets, profiles = {}, {}
    for key in selected:
        item = ctx.directory[key]
        if _employee(ctx, item) or item.get("review") or item.get("absent"):
            continue
        waiting = _deferred(ctx, item)
        if waiting:
            if not _pending_member(ctx, item):
                continue
            own = teacher_self.submitted(waiting)
            if own:
                profiles[key] = dict(values=own, source="本人填报")
                continue
        targets[ctx.ids[key]] = key
    result = dict(profiles=profiles, roster="unused", directory="unused")
    if targets and str(external) == "1":
        try:
            client = dingtalk.Client(ctx.row.app_key, dd._credentials(ctx.row), ctx.row.root_id)
            policy.require(client._root() == ctx.row.root_title, "钉钉来源已变化，请先重新验证学校。")
            departments = {uid: ctx.directory[k]["departments"] for uid, k in targets.items()}
            values = teacher_fields.read_fields(client, list(targets), agent_id=ctx.pref.get("agent_id", ""),
                                                departments=departments,
                                                names={uid: ctx.directory[k]["name"] for uid, k in targets.items()})
        except dingtalk.DirectoryError:
            return dict(result, roster="error", directory="error")
        dd._check_revision(dd._row(company), revision)
        result.update(roster=values["roster"], directory=values["directory"])
        for uid, record in values["values"].items():
            if uid not in targets:
                continue
            fields = {k: v for k, v in record.items() if k in ("gender", "birth", "joined", "email") and v}
            if fields.get("gender") not in ctx.genders:
                fields.pop("gender", None)
            if fields:
                profiles[targets[uid]] = dict(values=fields, source="钉钉")
    return result


def _cache_key(ctx):
    return "tjy-teacher-draft:" + digest([frappe.session.user, ctx.company, ctx.row.name, str(ctx.row.synced_at)])


def _saved(ctx):
    from frappe.utils.password import decrypt

    value = frappe.cache.get_value(_cache_key(ctx))
    if not value:
        return {}
    try:
        records = json.loads(decrypt(value))
    except (ValueError, TypeError, frappe.ValidationError):
        return {}
    return {key: r for key, r in records.items() if key in ctx.ids and not ctx.directory[key].get("review")
            and r.get("action") == ("link" if _deferred(ctx, ctx.directory[key]) else "create")
            and not _employee(ctx, ctx.directory[key]) and (ctx.caps.hire or not any(
                r.get(k) for k in ("gender", "birth", "joined")))}


def _store(ctx, records):
    from frappe.utils.password import encrypt

    if records:
        frappe.cache.set_value(_cache_key(ctx), encrypt(dd._json(records)), expires_in_sec=86400)


@frappe.whitelist(methods=["POST"])
def progress(company, revision, receiving="", changes=None):
    """A temporary, private draft never restores activation, identity confirmation or an account choice."""
    ctx = _checked(company, revision, receiving)
    if changes is None:
        return _saved(ctx)
    changes = frappe.parse_json(changes)
    policy.require(isinstance(changes, list) and len(changes) <= 50, "每批最多保存 50 人。")
    records = {}
    for row in changes:
        policy.require(isinstance(row, dict) and isinstance(row.get("key"), str) and row["key"] in ctx.ids,
                       "名单已变化，请重新选择。")
        key = row["key"]
        item = ctx.directory[key]
        if _employee(ctx, item) or item.get("review") or row.get("employee") or (
            row.get("action") != ("link" if _deferred(ctx, item) else "create")
        ):
            continue
        record = {k: row[k] for k in ("action", "dept", "gender", "birth", "joined", "email", "username", "role")
                  if isinstance(row.get(k), str) and len(row[k]) <= 140}
        policy.require(ctx.caps.hire or not any(record.get(k) for k in ("gender", "birth", "joined")), denied=True)
        for scope in SCOPES:
            record[scope] = [v for v in policy.names(row.get(scope, [])) if v in ctx.options[scope]]
        if row.get("later") is True:
            record["later"] = True
        records[key] = record
    _store(ctx, records)
    return len(records)


class Incomplete(ValueError):
    pass


def _need(condition, reason):
    if not condition:
        raise Incomplete(reason)


def _prepare(ctx, item, change, delivery):
    key = item["key"]
    action = change.get("action")
    _need(key in ctx.ids and not item.get("review"), "请先在人员匹配中复核原关联")
    uid = ctx.ids[key]
    _need(ctx.pref.get("skip", {}).get(uid) != item["name"], "已标记无需登录，请先恢复")
    _need(action in ("create", "link", "bind"), "请选择开通方式")
    _need(item.get("reason") not in {"档案信息冲突", "档案已关联", "手机号重复", "原考勤 ID 不同"},
          "请先处理人员匹配冲突")
    employee = change.get("employee") or ""
    expected = item.get("bound") or item.get("suggestion")
    _need(isinstance(employee, str) and (not expected or employee == expected), "请先核对员工档案关联")
    _need(change.get("confirmed") is True or (item.get("bound") and action == "create"),
          "请核对本人身份及档案后勾选确认")
    emp = ctx.employees.get(employee)
    name = item["name"]
    later = change.get("later") is True
    waiting = _deferred(ctx, item)
    if waiting:
        _need((action == "link" and change.get("user") == waiting["user"] and _pending_member(ctx, item))
              or (action == "bind" and emp and emp.user_id == waiting["user"]),
              "请核对先前开通的教师账号与本人身份")
    if later:
        _need(not employee and action == "create" and change.get("role") == roles.TEACHER
              and not change.get("sites") and not change.get("warehouses"), "仅新班级教师账号可稍后补档")
        _need(not change.get("dept") or (isinstance(change.get("dept"), str) and change["dept"] in ctx.depts),
              "请选择本校部门")
    result = dict(key=key, name=name, action=action, employee=employee, attach=not item.get("bound"))
    if not employee:
        _need(ctx.names[name] == 1 and not any(e.employee_name == name for e in ctx.employees.values()),
              "存在同名人员，请先在人员匹配中核实身份")
    if employee:
        _need(emp and (employee not in ctx.used or employee == item.get("bound"))
              and str(emp.modified) == change.get("version"), "档案已变化，请刷新")
        _need(emp.employee_name == name, "员工姓名不符，请先核对")
        _need(ctx.local[employee]["did"] in ("", uid), "考勤 ID 不同")
    elif later:
        result.update(later=True, dept=change.get("dept") or "", attach=False)
    else:
        _need(ctx.caps.hire, "请先由人事人员建立档案")
        _need(isinstance(change.get("dept"), str) and change["dept"] in ctx.depts and change.get("gender") in ctx.genders, "请选择本校部门和性别")
        try:
            birth, joined = change.get("birth"), change.get("joined")
            _need(isinstance(birth, str) and isinstance(joined, str) and birth and joined
                  and getdate(birth) < getdate(joined) <= getdate(), "请核对出生和入职日期")
        except (TypeError, ValueError):
            raise Incomplete("请核对出生和入职日期") from None
        result["hire"] = dict(action="hire", name=name, dept=change["dept"], gender=change["gender"],
                              birth=birth, joined=joined)
    if emp and emp.user_id:
        _need(action == "bind" and result["attach"], "员工已有账号，请勿重复开通")
        return result
    candidates = _candidates(ctx, name, emp)
    email = (emp.company_email or "").strip().lower() if emp else ""
    if action == "link":
        user = change.get("user")
        _need(isinstance(user, str), "请核对所选账号")
        _need(user in candidates and _can_link(ctx.members.get(user)), "仅能关联本园尚未绑定的普通在用账号")
        member = ctx.members[user]
        _need(change.get("user_version") == member.version and (not email or email == user),
              "账号或工作邮箱有差异，请核对")
        _need(not frappe.db.exists("Employee", {"user_id": user}), "账号已有其他员工档案")
        result.update(user=user, user_version=member.version)
        return result
    _need(action == "create" and not candidates, "存在相似账号，请先核对")
    role = change.get("role")
    _need(role in policy.MANAGED, "请选择普通园内岗位")
    _need(frappe.db.exists("Role", {"name":role,"disabled":0}), "该岗位已停用")
    username = login.normalize(change.get("username"))
    _need(login.available(username), "用户名已占用或格式不正确")
    _need(isinstance(change.get("email") or "", str), "请核对邮箱")
    entered = (change.get("email") or "").strip().lower()
    _need(not email or not entered or email == entered, "请沿用员工档案的工作邮箱")
    email = email or entered
    if email:
        _need(not login.internal(email) and len(email) <= 140 and validate_email_address(email)
              and not frappe.db.exists("User", email), "邮箱不可用，请核对已有账号")
    if delivery == "mail":
        _need(email and ctx.outgoing, "邮件激活需有效邮箱及发件配置")
    elif not email:
        _need(ctx.methods["password"] and ctx.methods["username"], "请提供可用邮箱或开通用户名登录")
    if delivery == "setup":
        _need(ctx.setup, "站点尚未配置激活链接有效期")
    account = dict(name=name, username=username, email=email, roles=[role])
    for scope, label in SCOPES.items():
        values = change.get(scope) or []
        _need(isinstance(values, list) and all(isinstance(v, str) and v in ctx.options[scope] for v in values),
              f"请选择本校的{label}")
        required = {"sites": role in SITE_ROLES, "classes": role == roles.TEACHER,
                    "warehouses": role == roles.STOCK}[scope]
        _need(not required or values, f"请指定{label}")
        account[scope] = values
    result["account"] = account
    return result


def _plans(ctx, changes, delivery):
    policy.require(delivery in ("setup", "password", "mail"), "请选择激活方式。")
    changes = frappe.parse_json(changes)
    policy.require(isinstance(changes, list) and 1 <= len(changes) <= 50, "一次请选择 1 至 50 人。")
    ctx.methods = login.methods()
    ctx.outgoing = frappe.db.exists("Email Account", {"default_outgoing": 1, "awaiting_password": 0})
    ctx.setup = int(frappe.get_system_settings("reset_password_link_expiry_duration") or 0) > 0
    plans, errors, seen = [], [], set()
    for change in changes:
        policy.require(isinstance(change, dict) and isinstance(change.get("key"), str)
                       and change["key"] in ctx.directory, "通讯录已更新，请刷新名单。")
        key = change["key"]
        try:
            plan = _prepare(ctx, ctx.directory[key], change, delivery)
            data = plan.get("account") or {}
            unique = {("key", key), ("employee", plan["employee"]), ("user", plan.get("user")),
                      ("username", data.get("username")), ("email", data.get("email"))}
            if "hire" in plan:
                unique.add(("new", (plan["name"], plan["hire"]["birth"])))
            unique = {pair for pair in unique if pair[1]}
            _need(not seen.intersection(unique), "所选人员的档案、用户名或邮箱重复")
            plans.append(plan)
            seen.update(unique)
        except Incomplete as exc:
            errors.append(dict(key=key, reason=str(exc)))
    return plans, errors


@frappe.whitelist(methods=["POST"])
def preview(company, revision, changes, delivery="setup", receiving=""):
    ctx = _checked(company, revision, receiving)
    plans, errors = _plans(ctx, changes, delivery)
    return dict(ready=[row["key"] for row in plans], errors=errors)


def _attach(company, employee, user, version):
    # A normal Employee.save also copies personal data to User and grants ERPNext's Employee role.
    # Keep this a narrow, audited link and explicitly validate the native user/employee constraints.
    emp = frappe.get_doc("Employee", employee, for_update=True)
    policy.require(emp.company == company and emp.status == "Active" and not emp.user_id
                   and str(emp.modified) == version and not frappe.db.exists("Employee", {"user_id": user}),
                   "员工关联已变化，请刷新名单。")
    policy.require(not emp.company_email or emp.company_email.strip().lower() == user, "工作邮箱不一致。")
    emp.user_id = user
    emp.validate_user_access()
    emp.validate_for_enabled_user_id()
    emp.validate_duplicate_user_id()
    frappe.db.set_value("Employee", employee, "user_id", user)
    frappe.clear_document_cache("Employee", employee)
    emp.reset_employee_emails_cache()
    frappe.clear_cache(user=user)
    policy.audit(company, user, "关联员工档案", employee + " · 经核对确认，保留账号原有权限。")


@frappe.whitelist(methods=["POST"])
def apply(company, revision, changes, delivery="setup", receiving=""):
    ctx = _load(company, revision)
    policy.require(ctx and revision, "请先完成同步。")
    _check_school(ctx, receiving)
    plans, errors = _plans(ctx, changes, delivery)
    policy.require(not errors, "人员或权限信息发生变化，请重新检查。" + (errors[0]["reason"] if errors else ""))
    results = []
    for plan in plans:
        employee = plan["employee"]
        uid = ctx.ids[plan["key"]]
        if "hire" in plan:
            employee = org.staffing(company, plan["hire"])
            ctx.local[employee] = dict(did="", version=str(frappe.db.get_value("Employee", employee, "modified")))
        version = ctx.local[employee]["version"] if employee else None
        if plan["attach"]:
            matching.change(ctx.snap, ctx.bindings, ctx.local, plan["key"], employee, version)
        result = dict(name=plan["name"], action=plan["action"], employee=employee)
        if plan["action"] == "create":
            result.update(accounts.create_account(company, plan["account"], delivery))
            user = frappe.db.get_value("User", {"username": result["username"]}, "name", for_update=True)
            policy.require(user, "无法确认新建账号。")
            if plan.get("later"):
                ctx.pref.setdefault("deferred", {})[uid] = dict(user=user, name=plan["name"], dept=plan["dept"])
                result["deferred"] = True
            else:
                _attach(company, employee, user, version)
        elif plan["action"] == "link":
            user = plan["user"]
            _, member = accounts._target(company, user, plan["user_version"])
            policy.require(_can_link(member), denied=True)
            _attach(company, employee, user, version)
            result["username"] = member.username
        else:
            emp = frappe.get_doc("Employee", employee, for_update=True)
            policy.require(emp.user_id and emp.company == company and str(emp.modified) == version,
                           "原有员工档案已变化。")
        if employee:
            ctx.pref.get("deferred", {}).pop(uid, None)
        policy.audit(company, frappe.session.user, "确认钉钉人员", (employee or "教师待补档") + " · " + plan["name"])
        results.append(result)
    dd._write(ctx.row, bindings=dd._json(ctx.bindings), provisioning=dd._json(ctx.pref))
    dd._audit(company, "人员快速开通", "成功",
              f"确认 {len(results)} 人，新建账号 {sum(r['action'] == 'create' for r in results)} 个，其余保留原账号。")
    return results



def reminder(company):
    """No staff names, contact details or activation credentials on the dashboard."""
    if not available(company):
        return
    ctx = _load(company)
    if not ctx:
        return
    counts = Counter()
    for person in ctx.directory.values():
        state, _ = _state(ctx, person, _employee(ctx, person))
        counts[state] += 1
    pending, review, deferred = counts["pending"], counts["review"], counts["deferred"]
    if pending or review or deferred:
        return dict(title=f"人员账号待处理 · {pending + review + deferred} 人", group="setup", priority=18,
                    detail=f"{company} · 待开通 {pending} 人，待核对 {review} 人，已开通待补档 {deferred} 人",
                    action=dict(kind="provision", company=company, label="立即处理"),
                    date="", waiting=False, blocked=False, waiting_for="", deadline=False, alert=False, context=None)
