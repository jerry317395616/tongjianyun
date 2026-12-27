"""Opt-in local checks only. Revalidate the requesting manager on every scheduled run."""

import json
import frappe
from frappe.utils import now_datetime

from . import access, records, setup
from .access import DT


def tick():
    now = now_datetime()
    if not frappe.db.table_exists(DT):
        return
    if any(
        frappe.conf.get(k)
        for k in ("maintenance_mode", "disable_scheduler", "pause_scheduler")
    ):
        return
    prior = frappe.session.user
    for row in frappe.get_all(
        DT,
        filters={"kind": "policy"},
        fields=["company", "canteen", "actor", "payload"],
    ):
        cfg = json.loads(row.payload)
        if not cfg["enabled"] or now.hour != cfg["hour"]:
            continue
        try:
            if not frappe.db.exists(
                "User", dict(name=row.actor, enabled=1, user_type="System User")
            ):
                continue
            frappe.set_user(row.actor)
            ctx = access.context(row.canteen)
            if ctx.co != row.company:
                continue
            records.run(ctx, now.date(), scheduled=True)
            frappe.db.commit()
        except Exception as exc:
            frappe.db.rollback()
            frappe.logger("tjy_intelligence").warning(
                "Skipped daily checks (%s)", type(exc).__name__
            )
        finally:
            frappe.set_user(prior)


def fallback():
    marker = "tjy_intelligence_daily_check"
    if frappe.cache.get_value(marker) or not frappe.db.exists(
        "Scheduled Job Type", dict(method=setup.JOB, stopped=0)
    ):
        return
    frappe.cache.set_value(marker, "1", expires_in_sec=300)
    tick()
