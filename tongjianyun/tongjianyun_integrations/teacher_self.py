"""One-time staff details submitted by a provisioned teacher for local HR review."""

import json
from datetime import date
from hashlib import sha256

import frappe
from frappe.utils import today
from frappe.utils.password import decrypt, encrypt

from tongjianyun.account_policy import SCOPE
from tongjianyun.business_roles import TEACHER
from tongjianyun.canteen_ops.common import lock_company, locked_rows, permission, require

from . import directory as dd


def _dates(birth, joined):
    try:
        born, started = date.fromisoformat(birth), date.fromisoformat(joined)
        return (born.isoformat() == birth and started.isoformat() == joined
                and born < started <= date.fromisoformat(today()))
    except (TypeError, ValueError):
        return False


def submitted(record):
    """Only the administrator's authorized hiring flow may prefill these values."""
    value = record.get("submission") if isinstance(record, dict) else None
    if not value or not isinstance(value, str):
        return {}
    try:
        data = json.loads(decrypt(value))
    except (TypeError, ValueError, frappe.ValidationError):
        return {}
    if (isinstance(data, dict) and set(data) == {"gender", "birth", "joined"}
            and isinstance(data["gender"], str) and data["gender"] and _dates(data["birth"], data["joined"])):
        return data
    return {}


def _pending(*, lock=False):
    # Derive the target exclusively from the current session, even if a stale tab submits.
    user = frappe.session.user
    if user in ("Administrator", "Guest") or TEACHER not in frappe.get_roles(user):
        return
    company = frappe.db.get_value("User Permission", {"user": user, "allow": "Company"}, "for_value")
    if not company:
        return
    if lock:
        lock_company(company)
    row = frappe.db.get_value(
        dd.LINK, {"company": company},
        ["name", "app_key", "synced_at", "active_run", "snapshot", "bindings", "provisioning"],
        as_dict=True, for_update=lock,
    )
    if not row or not row.app_key or not row.synced_at or row.active_run or not row.provisioning:
        return
    pref = json.loads(row.provisioning)
    matches = [(uid, rec) for uid, rec in pref.get("deferred", {}).items() if rec.get("user") == user]
    if len(matches) != 1:
        return
    uid, record = matches[0]
    name = record.get("name")
    if not name or record.get("submission") or uid in json.loads(row.bindings or "{}"):
        return
    people = json.loads(row.snapshot or "{}").get("people", {})
    if people.get(uid, {}).get("name") != name or sum(p.get("name") == name for p in people.values()) != 1:
        return
    account = frappe.db.get_value("User", user, ["enabled", "user_type", "first_name", "last_login"],
                                  as_dict=True, for_update=lock)
    if not account or not account.enabled or account.user_type != "System User" or account.first_name != name:
        return

    def rows(dt, filters, fields):
        if lock:
            return locked_rows(dt, filters, fields)
        return frappe.get_all(dt, filters=filters, fields=fields)

    assigned = rows("Has Role", {"parenttype": "User", "parent": user}, ["role"])
    if ({r.role for r in assigned} - {"Flow User"} != {TEACHER}
            or not rows("Role", {"name": TEACHER, "disabled": 0}, ["name"])
            or rows("Employee", {"user_id": user}, ["name"])):
        return
    grants = rows("User Permission", {"user": user},
                  ["allow", "for_value", "apply_to_all_doctypes", "applicable_for"])
    batch = SCOPE["classes"]
    if (any(g.allow not in ("Company", batch) or not g.apply_to_all_doctypes or g.applicable_for for g in grants)
            or {g.for_value for g in grants if g.allow == "Company"} != {company}):
        return
    classes = {g.for_value for g in grants if g.allow == batch}
    if not classes:
        return
    active = rows(batch, {"company": company, "disabled": 0, "name": ["in", list(classes)]},
                  ["name", "start_date", "end_date"])
    day = today()
    if classes != {r.name for r in active if (not r.start_date or str(r.start_date) <= day)
                   and (not r.end_date or str(r.end_date) >= day)}:
        return
    return row, pref, record, account.last_login


def boot(bootinfo):
    """Never send directory IDs, other people's details or existing submissions to Desk."""
    if bootinfo.get("read_only"):
        return
    try:
        pending = _pending()
    except (ValueError, TypeError, AttributeError):
        # Invalid provider metadata should not block access to other Desk functions.
        return
    if pending:
        genders = frappe.get_all("Gender", pluck="name", order_by="name")
        if genders:
            reminder = sha256(f"{frappe.session.user}:{pending[3]}".encode()).hexdigest()
            bootinfo["tjy_teacher_profile"] = dict(genders=genders, reminder=reminder)


@frappe.whitelist(methods=["POST"])
def submit(gender: str, birth: str, joined: str):
    pending = _pending(lock=True)
    permission(pending, "当前无需补档或资料正在更新，请刷新后查看。")
    require(isinstance(gender, str) and gender and len(gender) <= 140 and frappe.db.exists("Gender", gender),
            "请选择有效的性别。")
    require(_dates(birth, joined), "出生日期须早于入职日期，入职日期不能晚于今天。")
    row, pref, record, _ = pending
    record["submission"] = encrypt(dd._json(dict(gender=gender, birth=birth, joined=joined)))
    dd._write(row, provisioning=dd._json(pref))
    return {"pending_review": True}
