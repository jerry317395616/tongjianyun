"""Privacy and abandoned request housekeeping only. Scheduled jobs never initiate capture."""

from datetime import timedelta
import json
import frappe
from frappe.utils import now_datetime
from . import access as a, meter, rules as r


def fallback():
    """Use the existing foreground service only on sites whose general scheduler is off."""
    from .setup import JOB

    marker = "tjy_visual_housekeeping"
    if frappe.cache.get_value(marker) or not frappe.db.exists(
        "Scheduled Job Type", dict(method=JOB, stopped=0)
    ):
        return
    lock = frappe.cache.lock(f"tjy-visual-tick:{frappe.local.site}", timeout=300, blocking_timeout=0)
    if lock.acquire(blocking=False):
        try:
            if not frappe.cache.get_value(marker):
                tick()
                frappe.db.commit()
                frappe.cache.set_value(marker, str(now_datetime())[:19], expires_in_sec=540)
        except Exception:
            frappe.db.rollback()
            frappe.logger("tjy_visual").error("Visual expiry maintenance failed")
        finally:
            if lock.owned():
                lock.release()


def _prune(filters, cfg, now):
    guard = {
        **filters,
        "captured": ["<=", now - timedelta(days=cfg["keep"])],
        "scene": r.MEAL,
        "evidence": ["is", "set"],
    }
    frappe.db.set_value(a.EVENT, guard, "evidence", None, update_modified=False)
    border = now.date() - timedelta(days=cfg["records"])
    month = now.date().replace(day=1)
    # Preserve expenditure in the current budget month without identifiable fields.
    expired = {**filters, "day": ["<", border]}
    frappe.db.delete(a.DECISION, expired)
    frappe.db.set_value(
        a.EVENT,
        {**expired, "billed_on": [">=", month], "scene": ["!=", meter.ARCHIVE]},
        dict(
            scene=meter.ARCHIVE,
            camera="",
            employee="",
            batch="",
            meal="",
            direction="",
            revision="",
            result="{}",
            evidence=None,
        ),
        update_modified=False,
    )
    frappe.db.delete(a.EVENT, {**expired, "billed_on": ["<", month]})
    frappe.db.delete(a.EVENT, {**expired, "billed_on": ["is", "not set"]})


def tick():
    if not frappe.db.table_exists(a.EVENT):
        return
    now = now_datetime()
    from . import media

    if frappe.db.table_exists(media.TABLE):
        frappe.db.delete(media.TABLE, {"expires": ["<=", now]})
    frappe.db.set_value(
        a.EVENT,
        dict(accounted=meter.HOLD, creation=["<", now - timedelta(minutes=5)]),
        dict(
            state=meter.FAIL,
            accounted=meter.CHECK,
            result=a.encode({"note": "接口中断，请核对本次用量。"}),
        ),
    )
    frappe.db.set_value(
        a.CHANNEL,
        dict(pending=["is", "set"], requested=["<", str(now - timedelta(minutes=2))]),
        "pending",
        None,
        update_modified=False,
    )
    configured = set()
    for row in frappe.get_all(a.POLICY, fields=["name", "company", "canteen"]):
        doc = frappe.get_doc(a.POLICY, row.name, for_update=True)
        configured.add((row.company, row.canteen))
        cfg = json.loads(doc.config)
        grant = json.loads(doc.approval or "{}")
        today = str(now.date())
        expired = [k for k, p in cfg["roster"].items() if p["until"] < today]
        for k in expired:
            del cfg["roster"][k]
        if expired or (grant and grant.get("until", "") < today):
            if not cfg["roster"]:
                cfg["staff"] = False
            if grant.get("until", "") < today:
                grant = {}
                cfg.update(staff=False, meal=False)
            a.persist(
                frappe._dict(co=row.company, id=row.canteen),
                doc,
                cfg,
                grant,
                "清理过期授权",
            )
        else:
            media.prune(dict(company=row.company, canteen=row.canteen), cfg, grant, now)
        _prune(dict(company=row.company, canteen=row.canteen), cfg, now)
    # A non-biometric phone check-in needs no AI policy.
    for school in frappe.get_all(
        a.EVENT,
        filters={"scene": r.STAFF, "billed_on": ["is", "not set"]},
        fields=["company", "canteen"],
        distinct=True,
        order_by="",
    ):
        if (school.company, school.canteen) not in configured:
            _prune(dict(company=school.company, canteen=school.canteen), r.defaults(), now)
    # Synthetic requests can exist before an operator saves a policy.
    frappe.db.delete(a.EVENT, dict(scene=r.TRIAL, billed_on=["<", now.date() - timedelta(days=90)]))
