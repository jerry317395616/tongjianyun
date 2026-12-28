"""Provision native Flow without granting Desk to website accounts."""

import json

import frappe

from tongjianyun import business_roles as r

MODEL = "童健云业务模型"
AGENT = "tongjianyun/童健云业务助手"
PORTAL = "tongjianyun/门户解读"
ROLE = "Flow User"
PREFIX = "tjy-flow-"
RESOURCES = (("Flow Agent", PORTAL), ("Flow Model", MODEL))


def audience(roles):
    roles = set(roles)
    if "System Manager" in roles:
        return None
    if roles.intersection(r.PORTAL_ROLES):
        if len(roles.intersection(r.PORTAL_ROLES)) == 1 and not roles.intersection(
            (*r.SCHOOL_ROLES, *r.SUPERVISION_ROLES, ROLE)
        ):
            return PORTAL
        return None
    if roles.intersection(r.SUPERVISION_ROLES):
        return AGENT if r.supervision_role(roles) else None
    return AGENT if roles.intersection(r.SCHOOL_ROLES) else None


def _internal(user):
    return (
        user not in ("Administrator", "Guest")
        and audience(frappe.get_roles(user)) == AGENT
    )


def _scope(user, doctype):
    if not _internal(user):
        return None
    if doctype == "Flow Agent":
        return "name", AGENT
    if doctype == "Flow Model":
        return "name", MODEL
    if doctype in ("Flow Session", "Flow Run"):
        return "owner", user


def condition(user=None, doctype=None):
    scope = _scope(user or frappe.session.user, doctype)
    if scope:
        key, value = scope
        return f"`tab{doctype}`.`{key}` = {frappe.db.escape(value)}"
    return ""


def permitted(doc, ptype, user):
    scope = _scope(user, doc.doctype)
    if not scope:
        return True
    key, value = scope
    if doc.doctype == "Flow Session" and (doc.agent != AGENT or ptype == "share"):
        return False
    return doc.get(key) == value


def protect_session(doc, method=None):
    if _internal(frappe.session.user):
        if (
            doc.agent != AGENT
            or doc.model != MODEL
            or doc.general_access == "Everyone"
            or doc.source == "Trigger"
            or doc.owner != frappe.session.user
        ):
            frappe.throw("请使用本人的童健云业务助手会话。", frappe.PermissionError)
        doc.approval_mode = "Ask"
    elif doc.agent == PORTAL and not frappe.flags.tjy_portal_flow and doc.is_new():
        frappe.throw("请从供应商或家长门户发起解读。", frappe.PermissionError)


def prevent_sharing(doc, method=None):
    if doc.share_doctype == "Flow Session" and frappe.db.get_value(
        "Flow Session", doc.share_name, "agent"
    ) in (AGENT, PORTAL):
        frappe.throw("童健云业务会话仅本人可见。", frappe.PermissionError)


def prevent_triggers(doc, method=None):
    if _internal(frappe.session.user) or doc.get("agent") in (AGENT, PORTAL):
        frappe.throw("业务助手仅支持本人发起的对话。", frappe.PermissionError)


@frappe.whitelist()
def boot():
    from frappe.flow.api import boot as native_boot

    data = native_boot()
    internal = _internal(frappe.session.user)
    if internal:
        data["permissions"]["Flow Trigger"] = []
    if (internal or not data.get("default_agent")) and any(a["name"] == AGENT for a in data["agents"]):
        data["default_agent"] = AGENT
    return data


@frappe.whitelist()
def find_users(query=None):
    if _internal(frappe.session.user):
        return []
    from frappe.flow.api import find_users as native_find_users

    return native_find_users(query)


def _target(doc):
    if not doc.enabled or doc.name in ("Administrator", "Guest"):
        return None
    target = audience(row.role for row in doc.roles)
    if target == PORTAL and doc.user_type == "Website User":
        return PORTAL
    if target == AGENT and doc.user_type == "System User":
        return AGENT


def _derived(row):
    return row.role == ROLE and (row.name or "").startswith(PREFIX)


def before_user(doc, method=None):
    # Remove only our own grant before Frappe infers Desk access from roles.
    if _target(doc) != AGENT:
        for row in list(doc.roles):
            if _derived(row):
                doc.remove(row)


def _portal_access(user, grant):
    from frappe.share import add_docshare

    for dt, name in RESOURCES:
        filters = dict(share_doctype=dt, share_name=name, user=user)
        share = frappe.db.exists("DocShare", filters)
        if grant and not share:
            add_docshare(
                dt,
                name,
                user=user,
                read=1,
                notify=0,
                flags={"ignore_share_permission": True},
            )
        elif share and not grant:
            # Revoking this derived access must not require a school administrator
            # to hold global sharing rights on Flow models or agents.
            frappe.delete_doc(
                "DocShare",
                share,
                ignore_permissions=True,
                flags={"ignore_share_permission": True},
            )


def sync_user(doc, method=None):
    if doc.name in ("Administrator", "Guest") or not frappe.db.exists(
        "DocType", "Flow Agent"
    ):
        return
    target = _target(doc)
    if not frappe.db.exists("Flow Agent", AGENT):
        return
    if target == AGENT and not any(row.role == ROLE for row in doc.roles):
        # Do not re-save the user or run identity, email or password side effects.
        row = doc.append("roles", {"role": ROLE})
        row.name = PREFIX + frappe.generate_hash(length=16)
        row.db_insert()
    elif target != AGENT:
        for row in list(doc.roles):
            if _derived(row):
                frappe.db.delete(
                    "Has Role", dict(name=row.name, parent=doc.name, parenttype="User")
                )
                doc.remove(row)
    _portal_access(doc.name, target == PORTAL)
    frappe.clear_cache(user=doc.name)


def agents():
    if not frappe.db.exists("Flow Model", MODEL):
        return []
    from tongjianyun.flow_tools import assistant, explainer

    return [assistant, explainer]


def _set_roles(doc, roles):
    if {row.role for row in doc.roles} != set(roles):
        doc.set("roles", [{"role": role} for role in roles])
        doc.save(ignore_permissions=True)


def sync_installed():
    if not frappe.db.exists("DocType", "Flow Agent") or not frappe.db.exists(
        "Role", ROLE
    ):
        return
    from tongjianyun.canteen_ops.flow_assistant import MODEL_ID, MODEL_PARAMS

    provider = frappe.db.get_value(
        "Flow Provider", {"name": "deepseek", "enabled": 1}, "base_url"
    )
    if (provider or "").rstrip("/") != "https://api.deepseek.com":
        return
    roles = (*r.SCHOOL_ROLES, *r.SUPERVISION_ROLES)
    if not frappe.db.exists("Flow Model", MODEL):
        # A new enabled model bootstraps Flow's general-purpose assistant.
        # Install ours disabled and enable it only after its scope is set.
        model = frappe.get_doc(
            dict(
                doctype="Flow Model",
                title=MODEL,
                model_id=MODEL_ID,
                provider="deepseek",
                enabled=0,
                extra_params=json.dumps(MODEL_PARAMS),
                roles=[dict(role=role) for role in (*roles, *r.PORTAL_ROLES)],
            )
        )
        model.insert(ignore_permissions=True)
        model.enabled = 1
        model.save(ignore_permissions=True)
    else:
        model = frappe.get_doc("Flow Model", MODEL)
        if (
            model.provider != "deepseek"
            or model.model_id != MODEL_ID
            or model.embedding
        ):
            frappe.throw("童健云业务模型与已有配置冲突，请核对。")
        _set_roles(model, (*roles, *r.PORTAL_ROLES))
    for agent in agents():
        agent.sync()
        doc = frappe.get_doc("Flow Agent", agent.name)
        _set_roles(doc, roles if agent.name == AGENT else r.PORTAL_ROLES)
    users = set(
        frappe.get_all(
            "Has Role",
            filters={
                "parenttype": "User",
                "role": ["in", [*roles, *r.PORTAL_ROLES, ROLE]],
            },
            pluck="parent",
        )
    )
    for dt, name in RESOURCES:
        users.update(
            frappe.get_all(
                "DocShare",
                filters=dict(share_doctype=dt, share_name=name),
                pluck="user",
            )
        )
    for user in sorted(filter(None, users)):
        sync_user(frappe.get_doc("User", user))
