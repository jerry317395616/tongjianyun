"""Keep explicit User Permissions intact while allowing the app role to run across schools.

Frappe applies User Permissions after the role check, including to linked records.
When an administrator has an existing narrow filter, complete only that dimension
and only for the app's own business forms. Never extend global user permissions.
"""
from collections import defaultdict
from contextvars import ContextVar
from hashlib import sha256

import frappe

from tongjianyun.business_roles import ADMIN, PORTAL_ROLES, SUPERVISION_ROLES

DIMENSIONS = ("Company", "Tongjianyun Canteen", "Warehouse", "Student Batch Name")
_PREFIX = "tjy-admin-scope-"
_BUSY = ContextVar("tjy_admin_scope_sync", default=False)


def _key(user, dimension, value, target):
    return _PREFIX + sha256("\0".join([user, dimension, value, target]).encode()).hexdigest()[:32]


def _targets(dimensions):
    from tongjianyun.business_admin import app_admin_grants

    linked = defaultdict(set)
    installed = frappe.get_all("DocType", filters={"name": ["in", list(app_admin_grants())]}, pluck="name")
    for dt in installed:
        meta = frappe.get_meta(dt)
        if dt in dimensions:
            linked[dt].add(dt)
        for schema in [meta, *(frappe.get_meta(f.options) for f in meta.get_table_fields() if f.options)]:
            for f in schema.get_link_fields():
                if f.options in dimensions and not f.ignore_user_permissions:
                    linked[f.options].add(dt)
    return linked


def _required(user, original):
    dimensions = {row.allow for row in original}
    if not dimensions:
        return {}
    companies = frappe.get_all("Company", filters={"is_group": 0}, pluck="name")
    unrestricted = {(r.allow, r.for_value) for r in original if not r.applicable_for}
    limited = {(r.allow, r.for_value, r.applicable_for) for r in original if r.applicable_for}
    required = {}
    for dimension, targets in _targets(dimensions).items():
        values = companies if dimension == "Company" else frappe.get_all(
            dimension, filters={"company": ["in", companies]}, pluck="name")
        for value in values:
            if (dimension, value) in unrestricted:
                continue
            for target in targets:
                if (dimension, value, target) not in limited:
                    required[_key(user, dimension, value, target)] = (dimension, value, target)
    return required


def _sync(user):
    if not user or user in ("Guest", "Administrator"):
        return
    # Read persisted roles, including during a User save before caches are invalidated.
    roles = set(frappe.get_all("Has Role", filters={"parenttype": "User", "parent": user}, pluck="role"))
    enabled = (ADMIN in roles and roles.isdisjoint((*PORTAL_ROLES, *SUPERVISION_ROLES))
               and frappe.db.exists("User", {"name": user, "enabled": 1, "user_type": "System User"})
               and frappe.db.exists("Role", {"name": ADMIN, "disabled": 0}))
    if not enabled and not frappe.db.exists("User Permission", {"user": user, "name": ["like", _PREFIX + "%"]}):
        return
    records = frappe.get_all("User Permission", filters={"user": user, "allow": ["in", DIMENSIONS]},
                             fields=["name", "allow", "for_value", "applicable_for"])
    managed = {r.name for r in records if r.name.startswith(_PREFIX)}
    original = [r for r in records if r.name not in managed]
    required = _required(user, original) if enabled else {}
    for name in sorted(managed - required.keys()):
        frappe.delete_doc("User Permission", name, ignore_permissions=True)
    for name in sorted(required.keys() - managed):
        dimension, value, target = required[name]
        frappe.get_doc(dict(doctype="User Permission", user=user, allow=dimension, for_value=value,
                            applicable_for=target, apply_to_all_doctypes=0, hide_descendants=1)
                       ).insert(ignore_permissions=True, set_name=name)
    if managed != required.keys():
        frappe.clear_cache(user=user)


def _sync_users(users):
    if _BUSY.get():
        return
    token = _BUSY.set(True)
    try:
        for user in sorted(users):
            _sync(user)
    finally:
        _BUSY.reset(token)


def sync_all(doc=None, method=None):
    if _BUSY.get() or not frappe.db.exists("Role", ADMIN):
        return
    users = set(frappe.get_all("Has Role", filters={"parenttype": "User", "role": ADMIN}, pluck="parent"))
    users.update(frappe.get_all("User Permission", filters={"name": ["like", _PREFIX + "%"]}, pluck="user"))
    _sync_users(users)


def on_change(doc, method=None):
    if _BUSY.get() or frappe.flags.in_install:
        return
    if doc.doctype == "User":
        _sync_users({doc.name})
    elif doc.doctype == "User Permission":
        if doc.allow in DIMENSIONS:
            _sync_users({doc.user})
    elif doc.doctype == "Role":
        if doc.name == ADMIN:
            sync_all()
    elif doc.doctype in DIMENSIONS:
        sync_all()
