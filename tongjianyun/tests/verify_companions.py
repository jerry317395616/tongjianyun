"""Exercise real booking rows and capacity locks on the disposable CI school only."""

from datetime import datetime, time, timedelta
from unittest.mock import patch

import frappe
from frappe.utils import getdate

from tongjianyun import demo
from tongjianyun.tongjianyun_supervision import companion_calendar as cal, companions as service


def verify():
    demo._require_demo()
    assert frappe.local.site == "tjy-demo.test"
    initial = frappe.session.user
    frappe.flags.mute_emails = True
    today = getdate()
    day = today + timedelta(days=7 - today.weekday())
    current = datetime.combine(day, time(10))

    def simulated(value=None):
        return getdate(value) if value else day

    def actor(user):
        frappe.set_user(user)
        return service.overview(cal.SCHOOL, str(day))

    def send(action, row, **values):
        return service.change(
            dict(
                mode=cal.SCHOOL,
                action=action,
                site=row["site"],
                day=row["day"],
                meal=row["meal"],
                id=row.get("id"),
                version=row["version"],
                **values,
            )
        )

    try:
        with (
            patch.object(cal, "getdate", simulated),
            patch.object(service, "getdate", simulated),
            patch.object(service, "now_datetime", return_value=current),
        ):
            manager = "director-qht@example.com"
            visitor = "buyer@example.com"
            target = actor(manager)["calendar"][0]
            assert target["day"] == str(day)
            assert send("capacity", target, capacity=1, parents=0)
            free = actor(visitor)["calendar"][0]
            assert free["bookable"] and send("book", free)
            other = actor("kitchen@example.com")
            assert not other["bookings"] and not other["calendar"][0]["bookable"]
            try:
                send("book", free)
            except frappe.ValidationError:
                frappe.clear_messages()
            else:
                raise AssertionError("Quota exhaustion must be enforced on the server")
            request = actor(visitor)["bookings"][0]
            assert send("cancel", request)
            assert send("book", actor(visitor)["calendar"][0])

            def latest(user, stage):
                return next(r for r in actor(user)["bookings"] if r["status"] == stage)

            assert send("approve", latest(manager, "待审核"))
            approved = latest(manager, "已通过")
            code = service.code({**approved, "mode": cal.SCHOOL})
            mine = latest(visitor, "已通过")
            assert mine["signin"] and "check_code" not in mine and send("signin", mine, code=code)
            signed = latest(visitor, "已签到")
            assert not signed["sources"]
            try:
                send("evaluate", signed, source="missing", evaluation="满意", feedback="示例", attested=1)
            except frappe.ValidationError:
                frappe.clear_messages()
            else:
                raise AssertionError("Cannot evaluate before actual service")
            assert not actor(visitor)["records"]
    finally:
        frappe.set_user(initial)
        frappe.db.rollback()
    return "Companion booking checked and rolled back"
