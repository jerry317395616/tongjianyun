"""Regional administration of ordinary single-school accounts.

A person's postings are linked only for administration. Frappe roles belong to
a login, so no permissions, credentials or business documents cross schools.
"""

from collections import Counter, defaultdict
from datetime import date
import secrets

import frappe
from frappe.utils import today

from tongjianyun import account_policy as policy, business_roles as roles, school_accounts as accounts
from tongjianyun.canteen_ops.common import permission, require
from tongjianyun.role_controls import conflicts, SEPARATION
from tongjianyun.tongjianyun_supervision import directory, school_menus as menus

POSTING = "Tongjianyun Staff Posting"
WINDOW = ("valid_from", "valid_until")
POST_FIELDS = ["name", "account", "company", "person_key", "modified", *WINDOW]
REF_FIELDS = {"company", "user", "version", "posting_version"}


def _dates(data):
    values = []
    for field in WINDOW:
        raw = data.get(field, "")
        require(isinstance(raw, str), "请检查授权日期。")
        try:
            value = date.fromisoformat(raw).isoformat() if raw else ""
        except ValueError:
            frappe.throw("请填写有效的授权日期。")
        values.append(value)
    start, end = values
    require(not (start and end and start > end), "截止日不能早于开始日。")
    return start, end


def _period(post, now):
    if post and post.valid_from and str(post.valid_from) > now:
        return "未生效"
    if post and post.valid_until and str(post.valid_until) < now:
        return "已到期"
    return "有效"


def _check_window(user):
    if not user or user in ("Guest", "Administrator") or frappe.flags.in_migrate or frappe.flags.in_install:
        return
    if not frappe.db.table_exists(POSTING):
        return
    row = frappe.db.get_value(POSTING, {"account": user}, ["company", *WINDOW], as_dict=True)
    if not row or _period(row, today()) == "有效":
        return
    assigned = set(frappe.get_roles(user))
    if not assigned.intersection(policy.MANAGED) or assigned.intersection((*roles.ADMIN_ROLES, "System Manager")):
        return
    permission(False, "当前学校账号不在授权有效期内，请联系管理员核对起止日期。")


def guard_login(login_manager):
    _check_window(login_manager.user)


def guard_request():
    request = frappe.local.request
    if request and request.path not in ("/api/method/logout", "/api/v1/method/logout", "/logout"):
        _check_window(frappe.session.user)


def _schools():
    return {s["id"]: s for s in menus.managers("staff")}


def _postings(companies):
    if not companies:
        return {}
    return {
        r.account: r
        for r in frappe.get_all(POSTING, filters={"company": ["in", list(companies)]}, fields=POST_FIELDS)
    }


def _issues(row, opts, period):
    issues = sorted(conflicts(row.roles))
    if row.departed and row.enabled:
        issues.append("已离职仍启用")
    if period == "已到期" and row.enabled:
        issues.append("授权已到期")
    if row.locked or not row.enabled:
        return issues
    assigned = set(row.roles)
    needs = {
        "classes": roles.TEACHER in assigned,
        "warehouses": roles.STOCK in assigned,
        "sites": bool(
            assigned.intersection(
                {roles.KITCHEN, roles.STOCK, roles.BUYER, roles.RECEIVER, roles.HEALTH, roles.SAFETY}
            )
        ),
    }
    for key, label in accounts.LIMIT_LABELS.items():
        if needs[key] and not row[key]:
            issues.append("未指定" + label)
        elif set(row[key]) - set(opts[key]):
            issues.append(label + "范围失效")
    return issues


def _pending(company, people):
    # Do not expose draft data or assume an administrator without purchasing read access has no drafts.
    counts = defaultdict(Counter)
    if not people:
        return counts
    for task in accounts._work(company, people):
        counts[task["user"]]["tasks"] += task["count"]
    for dt in accounts.PURCHASING:
        docs = accounts._records(dt, {"company": company, "docstatus": 0}, ["name", "owner"])
        if not docs:
            continue
        assignees = defaultdict(set)
        for todo in accounts._records(
            "ToDo",
            {"reference_type": dt, "status": "Open", "reference_name": ["in", [d.name for d in docs]]},
            ["reference_name", "allocated_to"],
        ):
            assignees[todo.reference_name].add(todo.allocated_to)
        for doc in docs:
            for user in (assignees[doc.name] or {doc.owner}).intersection(people):
                counts[user]["drafts"] += 1
    return counts


def _people(company):
    return {
        u: r
        for u, r in accounts._members(company).items()
        if not r.portal and set(r.roles).intersection(roles.SCHOOL_ROLES)
    }


def _roster(company, posts, now):
    people = _people(company)
    pending = _pending(company, people)
    options = accounts._options(company)
    output = []
    for user, row in people.items():
        post = posts.get(user)
        period = _period(post, now)
        entry = dict(
            company=company,
            user=user,
            username=row.username,
            title=row.full_name or row.first_name or row.username,
            roles=row.roles,
            enabled=bool(row.enabled),
            departed=bool(row.departed),
            locked=bool(row.locked),
            issues=_issues(row, options, period),
            tasks=pending[user]["tasks"],
            drafts=pending[user]["drafts"],
            period=period,
            related=[],
        )
        if not row.locked:
            entry.update(
                version=row.version,
                posting_version=str(post.modified) if post else "",
                disabled=row.disabled,
                **{k: row[k] for k in policy.SCOPE},
                **{k: str(post.get(k) or "") if post else "" for k in WINDOW},
            )
        output.append(entry)
    for employee, name in options["employees"].items():
        output.append(
            dict(
                company=company,
                user="",
                username="",
                title=name or employee,
                employee=employee,
                roles=[],
                enabled=False,
                departed=False,
                locked=True,
                issues=["待关联校内账号"],
                tasks=0,
                drafts=0,
                period="待开户",
                related=[],
            )
        )
    return output, {key: options[key] for key in policy.SCOPE}


def _relatives(rows, posts):
    grouped = defaultdict(list)
    for person in rows:
        post = posts.get(person["user"])
        if not person["locked"] and post and post.person_key:
            grouped[post.person_key].append(person)
    for group in grouped.values():
        for person in group:
            person["related"] = [p["user"] for p in group if p is not person]


@frappe.whitelist(methods=["GET"])
def roster():
    schools = _schools()
    posts = _postings(schools)
    people, options = [], {}
    now = today()
    for company in schools:
        rows, options[company] = _roster(company, posts, now)
        people.extend(rows)
    _relatives(people, posts)
    limits = (
        frappe.get_all(
            menus.POLICY,
            filters={"company": ["in", list(schools)]},
            fields=["role_name", "company", "restrictions"],
        )
        if schools
        else []
    )
    return dict(
        schools=list(schools.values()),
        people=people,
        today=now,
        options=options,
        admin=directory._actor()[0] in directory.ADMIN,
        roles=[dict(id=r, title=roles.LABELS.get(r, r)) for r in policy.MANAGED],
        labels={r: roles.LABELS.get(r, r) for r in roles.SCHOOL_ROLES},
        matrix=policy.matrix(),
        actions=policy.ACTIONS,
        conflicts=SEPARATION,
        menus=menus.catalog(),
        restrictions=[
            dict(company=r.company, role=r.role_name, denied=frappe.parse_json(r.restrictions)) for r in limits
        ],
    )


def _refs(rows, allowed):
    require(isinstance(rows, list) and 1 <= len(rows) <= 50, "一次请选择 1 至 50 个校内账号。")
    users = set()
    for item in rows:
        require(
            isinstance(item, dict) and all(isinstance(item.get(k), str) for k in REF_FIELDS), "请刷新人员清单。"
        )
        permission(
            item["company"] in allowed and item["user"] not in ("Administrator", "Guest", frappe.session.user)
        )
        require(item["user"] not in users, "请勿重复选择同一个账号。")
        users.add(item["user"])


def _lock(rows):
    directory._locked()
    _refs(rows, _schools())
    for company in sorted({r["company"] for r in rows}):
        permission(frappe.db.get_value("Company", company, "name", for_update=True))


def _target(item):
    company, user = item["company"], item["user"]
    doc, row = accounts._target(company, user, item["version"])
    permission(not row.portal and doc.user_type == "System User" and set(row.roles) <= set(policy.MANAGED))
    post = frappe.db.get_value(POSTING, {"account": user}, POST_FIELDS, as_dict=True, for_update=True)
    permission(not post or post.company == company)
    require((str(post.modified) if post else "") == item["posting_version"], "任职信息刚刚变更，请刷新。")
    return doc, row, post


def _posting(company, user, post, **fields):
    record = frappe.get_doc(POSTING, post.name) if post else frappe.new_doc(POSTING)
    record.update(dict(company=company, account=user, **fields))
    record.save(ignore_permissions=True)


def _check_work(company, row, selected, scope=None, disabled=()):
    # Retain the ordinary school's duty checks even for a delegated regulator.
    accounts._check_duties(company, row, selected, scope and scope["sites"])
    removed = set(row.roles) - set(selected)
    reducing = bool(set(disabled) - set(row.disabled))
    if scope:
        for k in policy.SCOPE:
            if scope[k] and (not row[k] or set(row[k]) - set(scope[k])):
                reducing = True
    if not selected or removed or reducing:
        counts = _pending(company, {row.name: row})[row.name]
        if not selected:
            require(not counts["tasks"], "请先在原校交接未完成的周任务。")
        if not selected or removed or reducing:
            require(not counts["drafts"], "请先在原校交接采购、配送或验收草稿。")


def _plan(item, mode):
    company = item["company"]
    doc, row, post = _target(item)
    require(row.enabled and not row.departed, "仅在职且启用的账号可调整岗位。")
    require(
        set(item) <= REF_FIELDS | set(policy.SCOPE) | {"roles", "disabled", *WINDOW}, "不允许修改身份或登录资料。"
    )
    selected = policy.check_roles(item.get("roles"))
    if mode == "add":
        selected = sorted(set(selected) | set(row.roles))
        data = dict(roles=selected, disabled=row.disabled, **{k: row[k] or item.get(k, []) for k in policy.SCOPE})
        dates = tuple(str(post.get(k) or "") if post else "" for k in WINDOW)
    else:
        require(
            all(k in item for k in (*policy.SCOPE, "disabled", *WINDOW)), "请核对岗位、个人权限、范围和有效期。"
        )
        data = item
        dates = _dates(item)
    selected, scope, disabled, _ = accounts._choice(company, data)
    _check_work(company, row, selected, scope, disabled)
    previous = tuple(str(post.get(k) or "") if post else "" for k in WINDOW)
    if previous != dates and _period(frappe._dict(valid_from=dates[0], valid_until=dates[1]), today()) != "有效":
        _check_work(company, row, [])
    changes = []
    if set(selected) != set(row.roles):
        changes.append("岗位 " + "、".join(roles.LABELS.get(r, r) for r in selected))
    for k, label in accounts.LIMIT_LABELS.items():
        if set(scope[k]) != set(row[k]):
            changes.append(label + " " + ("、".join(scope[k]) or "本校全部"))
    if set(disabled) != set(row.disabled):
        for title, values in (
            ("取消", set(disabled) - set(row.disabled)),
            ("恢复", set(row.disabled) - set(disabled)),
        ):
            if values:
                labels = []
                for value in sorted(values):
                    dt, _, operation = value.rpartition(".")
                    labels.append(policy.DOCUMENTS.get(dt, dt) + "·" + policy.ACTIONS.get(operation, operation))
                changes.append(title + " " + "、".join(labels))
    if dates != previous:
        changes.append(f"授权期 {dates[0] or '即日'} 至 {dates[1] or '长期'}")
    return dict(
        doc=doc,
        row=row,
        post=post,
        company=company,
        selected=selected,
        scope=scope,
        disabled=disabled,
        dates=dates,
        previous=previous,
        changes=changes,
    )


def _save(plan):
    doc, row, company = plan["doc"], plan["row"], plan["company"]
    if not plan["changes"]:
        return
    selected = plan["selected"]
    if set(row.roles) != set(selected):
        doc.flags.no_welcome_mail = True
        doc.send_welcome_email = 0
        doc.set("roles", [{"role": r} for r in selected])
        accounts._save_user(doc)
        permission({r.role for r in doc.roles} - {"Flow User"} == set(selected) and doc.user_type == "System User")
    scope = plan["scope"]
    if any(set(scope[k]) != set(row[k]) for k in policy.SCOPE):
        accounts._scope_grants(row.name, {dt: scope[k] for k, dt in policy.SCOPE.items()}, row.limits)
    if set(plan["disabled"]) != set(row.disabled) or set(row.roles) != set(selected):
        accounts._policy(company, row.name, plan["disabled"], "")
    if plan["dates"] != plan["previous"]:
        _posting(
            company,
            row.name,
            plan["post"],
            valid_from=plan["dates"][0] or None,
            valid_until=plan["dates"][1] or None,
        )
    saved = accounts._members(company, row.name).get(row.name)
    require(
        saved
        and not saved.locked
        and set(saved.roles) == set(selected)
        and set(saved.disabled) == set(plan["disabled"])
        and all(set(saved[k]) == set(scope[k]) for k in scope),
        "保存后校验未通过，已停止本批授权。",
    )
    policy.audit(company, row.name, "区域岗位授权", accounts._summary(row) + " → " + accounts._summary(saved))
    directory._event("人员授权", row.username or row.name, "。".join(plan["changes"]), company)


def _finalize(users):
    for user in users:
        frappe.clear_cache(user=user)


@frappe.whitelist(methods=["POST"])
def assign(data):
    data = directory._object(data)
    mode, items = data.get("mode"), data.get("rows")
    require(mode in ("edit", "add"), "请确认授权方式。")
    _lock(items)
    require(mode == "add" or len(items) == 1, "批量操作只允许追加岗位。")
    plans = [_plan(r, mode) for r in sorted(items, key=lambda item: item["user"])]
    changes = [dict(company=p["company"], user=p["row"].name, changes=p["changes"]) for p in plans if p["changes"]]
    if data.get("confirm") is True:
        for plan in plans:
            _save(plan)
        if changes:
            frappe.db.after_commit.add(lambda: _finalize([c["user"] for c in changes]))
    return changes


def _same_person(left, right):
    # A name match never establishes identity. The operator must independently confirm both accounts.
    def normalize(v):
        return "".join((v or "").split()).casefold()

    require(
        normalize(left.full_name) and normalize(left.full_name) == normalize(right.full_name),
        "两校账号姓名不一致，请先核实人员档案。",
    )


def _link_postings(left, right):
    a, b = left["post"], right["post"]
    group_a = a.person_key if a else None
    group_b = b.person_key if b else None
    require(not group_a or not group_b or group_a == group_b, "两校账号已有不同的人员关联，不能合并。")
    group = group_a or group_b or secrets.token_hex(20)
    current = {
        r.company: r.account
        for r in frappe.get_all(POSTING, filters={"person_key": group}, fields=["company", "account"])
    }
    for item in (left, right):
        company = item["company"]
        require(company not in current or current[company] == item["row"].name, "该人员在同一学校已有其他账号。")
    for item in (left, right):
        if not item["post"] or item["post"].person_key != group:
            _posting(item["company"], item["row"].name, item["post"], person_key=group)


def _disable(source, reason):
    doc, row, company = source["doc"], source["row"], source["company"]
    doc.enabled = 0
    doc.send_welcome_email = 0
    doc.flags.no_welcome_mail = True
    doc.save(ignore_permissions=True)
    policy.audit(company, row.name, "停用账号", reason + " · " + accounts._summary(row))


@frappe.whitelist(methods=["POST"])
def move(data):
    data = directory._object(data)
    action = data.get("action")
    require(action in ("link", "transfer", "leave", "unlink"), "请选择人员变动方式。")
    items = data.get("rows")
    _lock(items)
    require(
        len(items) == (1 if action == "leave" else 2) and all(set(i) == REF_FIELDS for i in items),
        "请核对学校及人员账号。",
    )
    resolved = {}
    for item in sorted(items, key=lambda r: r["user"]):
        doc, row, post = _target(item)
        resolved[row.name] = dict(doc=doc, row=row, post=post, company=item["company"])
    source = resolved[items[0]["user"]]
    target = resolved[items[1]["user"]] if len(items) == 2 else None
    require(source["row"].enabled or action == "unlink", "原校账号已停用。")
    reason = data.get("reason")
    require(
        isinstance(reason, str) and 1 <= len(reason.strip()) <= 200 and not any(c in reason for c in "<>\r\n"),
        "请填写 200 字以内的办理原因。",
    )
    permission(data.get("verified") is True, "请核实人员身份并确认办理。")
    if target:
        require(source["company"] != target["company"], "请指定不同的学校。")
        if action == "unlink":
            require(
                source["post"]
                and target["post"]
                and source["post"].person_key
                and source["post"].person_key == target["post"].person_key,
                "两校任职关联已变更，请刷新。",
            )
        else:
            _same_person(source["row"], target["row"])
            require(
                target["row"].enabled
                and not target["row"].departed
                and _period(target["post"], today()) == "有效",
                "接收学校的独立账号须在职、启用且在授权有效期内。",
            )
            require(
                not _issues(target["row"], accounts._options(target["company"]), "有效"),
                "请先补齐接收学校账号的权限和数据范围。",
            )
            if action == "link":
                require(
                    not source["row"].departed and _period(source["post"], today()) == "有效",
                    "原校账号已离职或不在授权期。",
                )
    if action in ("leave", "transfer"):
        _check_work(source["company"], source["row"], [])
    if action == "unlink":
        _posting(source["company"], source["row"].name, source["post"], person_key="")
    elif target:
        _link_postings(source, target)
    if action in ("leave", "transfer"):
        _disable(source, reason)
    label = {"leave": "离职停用", "link": "跨校兼岗", "transfer": "跨校调动", "unlink": "解除任职关联"}[action]
    description = reason.strip()
    if target:
        description += f" · {source['company']} → {target['company']}"
    for item in resolved.values():
        directory._event(label, item["row"].username or item["row"].name, description, item["company"])
        policy.audit(item["company"], item["row"].name, label, reason.strip())
    frappe.db.after_commit.add(lambda: _finalize(list(resolved)))
    return label
