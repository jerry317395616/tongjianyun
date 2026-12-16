"""School-specific menu restrictions. Never edit a shared Frappe role or grant access."""

import hashlib
import json

import frappe

from tongjianyun import business_roles as roles
from tongjianyun.canteen_ops.common import permission, require
from tongjianyun.tongjianyun_supervision import directory
from tongjianyun.tongjianyun_supervision.menu_catalog import DISH, ENTRIES, INGREDIENT

POLICY = "Tongjianyun School Menu"
TEMPLATE = "Tongjianyun Menu Template"
PAGE = "school-role-menus"
MANAGED = tuple(role for role in roles.SCHOOL_ROLES if role != roles.ADMIN)


def _key(*parts):
    return hashlib.sha256(json.dumps(parts, ensure_ascii=False).encode()).hexdigest()


def managers(action="menus"):
    role, allowed = directory._actor()
    permission(role in directory.ADMIN or role in roles.SUPERVISION_ROLES[:3])
    rows, _ = directory._records(role, allowed)
    result = [
        dict(id=r["company"], title=r["school_name"], code=r["school_code"], area=r["area_label"])
        for r in rows
        if r["company"] and not r["disabled"] and action in r["rights"]
    ]
    permission(result or role in directory.ADMIN, "未获对应学校管理授权，请联系童健云管理员。")
    return result


def can_manage(user, action="menus"):
    if user == "Administrator" or roles.is_app_admin(user):
        return True
    # Do not attempt directory access or send permission errors during an ordinary user's boot.
    inspection = action in directory.INSPECTION_RIGHTS
    permitted = roles.SUPERVISION_ROLES if inspection else roles.SUPERVISION_ROLES[:3]
    if user != frappe.session.user or roles.supervision_role(frappe.get_roles(user)) not in permitted:
        return False
    if not frappe.db.table_exists(directory.ACCESS):
        return False
    return any(
        action in (item or "").split(",")
        for item in frappe.get_all(directory.ACCESS, filters={"subject": user}, pluck="actions")
    )


def _grants(kind, target):
    from frappe.core.doctype.custom_role.custom_role import get_custom_allowed_roles

    if kind == "Library":
        kind, target = "DocType", "Item"
    if not frappe.db.exists(kind, target):
        return set()
    if kind == "DocType":
        return {p.role for p in frappe.get_meta(target).permissions if p.read and not p.permlevel}
    doc = frappe.get_cached_doc(kind, target)
    if doc.get("disabled"):
        return set()
    declared = {p.role for p in doc.roles}
    custom = set(get_custom_allowed_roles(kind.lower(), target) or [])
    allowed = custom if kind == "Report" and custom else declared | custom
    if not allowed or "All" in allowed:
        allowed = set(MANAGED)
    if kind == "Report" and doc.ref_doctype:
        allowed &= {p.role for p in frappe.get_meta(doc.ref_doctype).permissions if p.report and not p.permlevel}
    return allowed


def catalog(keys=None):
    granted = {}
    rows = []
    for key, (section, kind, target, label) in ENTRIES.items():
        if keys is not None and key not in keys:
            continue
        identity = DISH if key == INGREDIENT else key
        if identity not in granted:
            granted[identity] = _grants(kind, target)
        eligible = [r for r in MANAGED if r in granted[identity]]
        if eligible:
            rows.append(dict(key=key, group=section, label=label, kind=kind, roles=eligible))
    return rows


def _template_rows():
    return [
        dict(title=r.title, role=r.role_name, denied=json.loads(r.restrictions), version=str(r.modified))
        for r in frappe.get_all(
            TEMPLATE,
            filters={"owner": frappe.session.user},
            order_by="title",
            fields=["title", "role_name", "restrictions", "modified"],
        )
    ]


@frappe.whitelist(methods=["GET"])
def settings():
    schools = managers()
    ids = [r["id"] for r in schools]
    rules = (
        frappe.get_all(
            POLICY, filters={"company": ["in", ids]}, fields=["company", "role_name", "restrictions", "modified"]
        )
        if ids
        else []
    )
    menus = catalog()
    enabled = set(frappe.get_all("Role", filters={"name": ["in", MANAGED], "disabled": 0}, pluck="name"))
    return dict(
        schools=schools,
        menus=menus,
        roles=[dict(id=r, title=roles.LABELS.get(r, r)) for r in MANAGED if r in enabled],
        saved=[
            dict(school=r.company, role=r.role_name, denied=json.loads(r.restrictions), version=str(r.modified))
            for r in rules
        ],
        templates=_template_rows(),
    )


def _validate(role, denied):
    require(
        isinstance(role, str) and role in MANAGED and frappe.db.exists("Role", {"name": role, "disabled": 0}),
        "请核对所选业务角色。",
    )
    require(
        isinstance(denied, list) and len(denied) <= len(ENTRIES) and all(isinstance(k, str) for k in denied),
        "请核对菜单选择。",
    )
    choices = {r["key"] for r in catalog(set(denied)) if role in r["roles"]}
    require(set(denied) <= choices, "所选菜单超出岗位权限或已停用，请刷新后重试。")
    return sorted(set(denied))


def _current(dt, key, expected):
    row = frappe.db.get_value(dt, key, ["name", "modified", "restrictions"], as_dict=True, for_update=True)
    require((str(row.modified) if row else "") == expected, "配置已被其他管理员修改，请刷新后重试。")
    return row


def _clear_users(role, companies):
    # A request's menu decisions are cached only in frappe.flags. Refresh boot data after commit.
    users = set(frappe.get_all("Has Role", filters={"parenttype": "User", "role": role}, pluck="parent"))
    if not users:
        return
    affected = set(
        frappe.get_all(
            "User Permission",
            filters={
                "user": ["in", list(users)],
                "allow": "Company",
                "apply_to_all_doctypes": 1,
                "for_value": ["in", companies],
            },
            pluck="user",
        )
    )
    for user in affected:
        frappe.clear_cache(user=user)


@frappe.whitelist(methods=["POST"])
def apply(data):
    payload = directory._object(data)
    directory._locked()
    allowed = {r["id"] for r in managers()}
    role = payload.get("role")
    targets = payload.get("versions")
    require(
        isinstance(targets, dict)
        and targets
        and all(isinstance(k, str) and isinstance(v, str) for k, v in targets.items()),
        "请勾选学校并核对配置版本。",
    )
    permission(set(targets) <= allowed, "只能配置已授权且启用的学校。")
    choices = payload.get("denied")
    require(isinstance(choices, dict) and set(choices) == set(targets), "每所学校都需要确认菜单配置。")
    permission(
        isinstance(role, str) and role in MANAGED and frappe.db.exists("Role", {"name": role, "disabled": 0})
    )
    valid = {row["key"] for row in catalog() if role in row["roles"]}
    planned = []
    for school in sorted(targets):
        values = choices[school]
        require(
            isinstance(values, list)
            and len(values) <= len(ENTRIES)
            and all(isinstance(k, str) and k in valid for k in values),
            "只能调整岗位已有的菜单。",
        )
        denied = sorted(set(values))
        key = _key(school, role)
        old = _current(POLICY, key, targets[school])
        previous = json.loads(old.restrictions) if old else []
        if previous != denied:
            planned.append((school, key, old, previous, denied))
    for school, key, old, previous, denied in planned:
        if denied:
            doc = frappe.get_doc(POLICY, key) if old else frappe.new_doc(POLICY)
            doc.update(dict(policy_key=key, company=school, role_name=role, restrictions=json.dumps(denied)))
            doc.save(ignore_permissions=True)
        else:
            frappe.delete_doc(POLICY, key, ignore_permissions=True)
        changed = []
        for title, keys in (("关闭", set(denied) - set(previous)), ("恢复", set(previous) - set(denied))):
            if keys:
                changed.append(title + " " + "、".join(ENTRIES[k][3] if k in ENTRIES else k for k in sorted(keys)))
        directory._event("配置角色菜单" if denied else "恢复默认菜单", role, "。".join(changed), school)
    if planned:
        frappe.flags.pop("tjy_menu_policy", None)
        frappe.db.after_commit.add(lambda: _clear_users(role, [r[0] for r in planned]))
    return len(planned)


@frappe.whitelist(methods=["POST"])
def template(data):
    payload = directory._object(data)
    directory._locked()
    managers()
    title, role = payload.get("title"), payload.get("role")
    require(
        isinstance(title, str)
        and 0 < len(title.strip()) <= 50
        and not any(c in title for c in "\r\n<>")
        and role in MANAGED,
        "请核对岗位和模板名称。",
    )
    title = title.strip()
    key = _key(frappe.session.user, role, title)
    old = _current(TEMPLATE, key, payload.get("version", ""))
    if old:
        permission(frappe.db.get_value(TEMPLATE, key, "owner") == frappe.session.user)
    if payload.get("remove") is True:
        require(old, "模板不存在。")
        frappe.delete_doc(TEMPLATE, key, ignore_permissions=True)
        directory._event("删除菜单模板", title, role)
    else:
        denied = _validate(role, payload.get("denied"))
        doc = frappe.get_doc(TEMPLATE, key) if old else frappe.new_doc(TEMPLATE)
        doc.update(dict(policy_key=key, title=title, role_name=role, restrictions=json.dumps(denied)))
        doc.save(ignore_permissions=True)
        directory._event("保存菜单模板", title, role)
    return _template_rows()
