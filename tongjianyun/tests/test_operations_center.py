"""Read-only meal readiness with scoped and incomplete evidence."""
from datetime import date, datetime
from unittest import TestCase
from unittest.mock import Mock, patch

import frappe
from frappe.utils import getdate

from tongjianyun import business_admin, business_roles as roles, canteen_staffing as staff
from tongjianyun.canteen_ops import briefing, common as c, operations_center as oc, settlement_preview, supply_outlook


TODAY = date(2026, 12, 14)
SITE = frappe._dict(company="A", name="A1", canteen_name="第一食堂", service_mode="自主经营")
OUTSIDE = frappe._dict(company="A", name="A2", service_mode="园外供餐")


class OperationsTests(TestCase):
    def setUp(self):
        self.enterContext(patch.object(oc, "getdate", side_effect=lambda d=None: getdate(d or TODAY)))
        self.enterContext(patch.object(frappe, "session", frappe._dict(user="operator")))
        self.db = self.enterContext(patch.object(frappe, "db", Mock()))
        self.read = self.enterContext(patch.object(frappe, "has_permission", return_value=True))
        self.roles = self.enterContext(patch.object(frappe, "get_roles", return_value=[roles.KITCHEN]))
        self.forecast = self.enterContext(patch.object(supply_outlook, "is_allowed", return_value=False))

    def test_scope_rechecks_role_company_site_and_canteen_access_before_reading(self):
        with (patch.object(oc.flow, "site_for_user", return_value=SITE),
              patch.object(business_admin, "allowed_companies", return_value={"A"}) as companies,
              patch.object(c, "allowed_values", return_value={"A1"}) as canteens,
              patch.object(oc, "checks") as checks):
            self.db.exists.return_value = True
            self.assertEqual(oc.scope("A1"), SITE)
            for member, company, site, enabled, read in (
                ([roles.KITCHEN], "B", "A1", True, True),
                ([roles.KITCHEN], "A", "A2", True, True),
                ([roles.KITCHEN, roles.SUPPLIER], "A", "A1", True, True),
                ([roles.KITCHEN], "A", "A1", False, True),
                ([roles.KITCHEN], "A", "A1", True, False),
            ):
                self.roles.return_value = member
                companies.return_value, canteens.return_value = {company}, {site}
                self.db.exists.return_value, self.read.return_value = enabled, read
                with self.subTest(role=member, company=company, site=site, enabled=enabled, read=read):
                    with self.assertRaises(frappe.PermissionError):
                        oc.readiness("A1")
            checks.assert_not_called()

    def test_tabs_gate_finance_kitchen_and_indoor_forecast_separately(self):
        with patch.object(settlement_preview, "is_allowed", return_value=True) as statement:
            self.assertEqual(set(oc.dashboard_tabs(SITE)), {"readiness", "issues", "station"})
            self.forecast.return_value = True
            self.assertIn("forecast", oc.dashboard_tabs(SITE))
            self.assertEqual(set(oc.dashboard_tabs(OUTSIDE)), {"readiness", "issues"})
            self.roles.return_value = [roles.FINANCE]
            self.assertEqual(set(oc.dashboard_tabs(OUTSIDE)), {"readiness", "issues", "director", "settlement"})
            statement.return_value = False
            self.assertNotIn("settlement", oc.dashboard_tabs(OUTSIDE))

    def test_default_tomorrow_counts_and_dates_outside_limit(self):
        rows = [dict(state=s) for s in (oc.READY, oc.BLOCKED, oc.REVIEW, oc.REVIEW, oc.LATER, oc.SKIP)]
        with patch.object(oc, "scope", return_value=SITE), patch.object(oc, "checks", return_value=rows) as checks:
            result = oc.readiness(SITE.name)
            self.assertEqual(result["date"], "2026-12-15")
            self.assertEqual(result["counts"], dict(total=6, ready=1, blocked=1, review=2, later=1, skipped=1))
            for n in (-3661, 3661):
                with self.assertRaises(frappe.ValidationError):
                    oc.readiness(SITE.name, str(TODAY + n * oc.DAY))
            checks.assert_called_once_with(SITE, TODAY + oc.DAY)

    def test_shortages_override_uncertainty_and_unreceived_supply_is_not_ready(self):
        base = dict(shortages=0, review=0, requested=0, expected=0, items=4, status="已覆盖")
        for change, state in (
            (dict(shortages=1, review=1, requested=1), oc.BLOCKED), (dict(review=1), oc.REVIEW),
            (dict(requested=1), oc.REVIEW), (dict(expected=1), oc.REVIEW),
            (dict(items=0), oc.REVIEW), (dict(status="无有效供餐计划"), oc.REVIEW), ({}, oc.READY),
        ):
            with self.subTest(change=change):
                self.assertEqual(oc.forecast_check({**base, **change})[0], state)

    def test_delivery_risk_follows_due_date_and_only_submitted_arrivals_count(self):
        self.read.side_effect = lambda dt, perm: dt == c.DELIVERY
        from tongjianyun.canteen_ops import supplier_progress
        with (patch.object(briefing, "permitted", return_value=False),
              patch.object(oc, "now_datetime", return_value=datetime(2026, 12, 14, 12)),
              patch.object(oc.flow, "readable") as readable,
              patch.object(supplier_progress, "enrich"),
              patch.object(oc, "staff_checks", return_value=[]),
              patch.object(oc.home_tasks, "visible") as visible):
            for offset, status, progress, expected in (
                (-1, 1, "待配送", oc.BLOCKED), (0, 1, "待配送", oc.REVIEW), (1, 1, "待配送", oc.LATER),
                (-1, 0, "到货", oc.BLOCKED), (-1, 1, "到货", oc.REVIEW), (0, None, None, oc.REVIEW),
            ):
                day = TODAY + offset * oc.DAY
                batches = [] if status is None else [frappe._dict(name="B", docstatus=status, progress=progress,
                                                                 expected_on=day)]
                visible.side_effect = lambda dt, filters: batches if dt == c.DELIVERY else []
                readable.return_value = {c.DELIVERY: batches, c.RECEIVING: []}
                row, = oc.checks(SITE, day)
                self.assertEqual((row["key"], row["state"]), ("delivery", expected))
                filters = dict(company="A", canteen="A1", expected_on=str(day), docstatus=["<", 2])
                visible.assert_any_call(c.DELIVERY, filters)
                self.assertEqual(row["action"]["filters"], filters)

    def test_external_meal_plan_includes_actual_handover_risk(self):
        self.read.side_effect = lambda dt, perm: dt == oc.ops.PUBLIC
        action = dict(kind="form", name="H")
        menu = dict(slot="午餐", menu="粥", action=action)
        with patch.object(briefing, "permitted", return_value=False), patch.object(oc, "_overview") as overview:
            for status, offset, expected in (
                ("已拒收", 0, oc.BLOCKED), ("部分拒收", 0, oc.BLOCKED), ("已接收", 0, oc.READY),
                ("待交接", -1, oc.BLOCKED), ("待交接", 0, oc.REVIEW), ("待交接", 1, oc.LATER),
            ):
                overview.return_value = ([dict(menu, status=status)], dict(name="P"), "", False)
                row = oc.checks(OUTSIDE, TODAY + offset * oc.DAY)[0]
                self.assertEqual((row["key"], row["state"]), ("menu", expected))
                if status != "已接收":
                    self.assertEqual(row["action"], action)
            overview.return_value = ([dict(menu, status="待交接", menu="")], dict(name="P"), "", False)
            self.assertEqual(oc.checks(OUTSIDE, TODAY + oc.DAY)[0]["state"], oc.BLOCKED)

    def test_suspended_day_and_closed_day_do_not_launch_supply_or_staff_checks(self):
        self.read.side_effect = lambda dt, perm: dt == c.WEEK
        self.forecast.return_value = True
        with (patch.object(oc, "_overview") as overview, patch.object(briefing, "permitted", return_value=False),
              patch.object(oc, "staff_checks") as roster, patch.object(supply_outlook, "preview") as supply):
            overview.return_value = ([dict(status="已停供"), dict(status="未编排")], None, "", False)
            self.assertEqual([r["state"] for r in oc.checks(SITE, TODAY)], [oc.SKIP])
            self.db.get_value.return_value = 1
            overview.return_value = ([dict(status="已编排", slot="午餐", menu="粥", planned=50)], dict(name="W"), "", True)
            self.assertEqual([r["state"] for r in oc.checks(SITE, TODAY)], [oc.READY, oc.REVIEW])
            roster.assert_not_called()
            supply.assert_not_called()

    def test_empty_calendar_off_day_skips_false_menu_alarm_but_retains_actual_delivery(self):
        from tongjianyun.canteen_ops import term_schedule
        self.read.side_effect = lambda dt, perm: dt in (c.WEEK, c.DELIVERY)
        self.forecast.return_value = True
        with (patch.object(oc, "_overview", return_value=([], dict(name="W"), "", False)),
              patch.object(term_schedule, "off_service_day", return_value=True) as off_day,
              patch.object(oc.home_tasks, "visible", return_value=[]),
              patch.object(supply_outlook, "preview") as supply):
            row, = oc.checks(SITE, TODAY)
            self.assertEqual((row["key"], row["state"]), ("menu", oc.SKIP))
            supply.assert_not_called()
            with patch.object(oc, "_delivery_check", return_value={"key": "delivery", "state": oc.BLOCKED}):
                self.assertEqual([r["state"] for r in oc.checks(SITE, TODAY)], [oc.SKIP, oc.BLOCKED])
            off_day.return_value = False
            self.assertEqual(oc.checks(SITE, TODAY)[0]["state"], oc.REVIEW)

    def test_draft_menu_missing_roster_and_estimated_nutrition_are_flagged(self):
        self.read.side_effect = lambda dt, perm: dt == c.WEEK
        meal = dict(status="已编排", slot="午餐", menu="粥", planned=50)
        facts = {"menu": {"周营养达标率（%）": 100, "含估算指标": 1},
                 "school": {"当日可见在册学生": 50, "未见在册学生班级": 1}}
        population = dict(enrolled=50, leave=0, expected=50, present=0)
        with (patch("tongjianyun.student_presence.kitchen_population", return_value=population),
              patch.object(oc, "_overview", return_value=([meal], dict(name="W"), "", False)),
              patch.object(oc, "staff_checks", return_value=[]),
              patch.object(briefing, "permitted", side_effect=lambda topic: topic in facts),
              patch.object(briefing, "describe", side_effect=lambda site, topic, day: {"facts": facts[topic]})):
            self.db.get_value.return_value = 0
            self.assertEqual({r["key"]: r["state"] for r in oc.checks(SITE, TODAY)},
                             dict(menu=oc.BLOCKED, population=oc.REVIEW, nutrition=oc.REVIEW))
            self.db.get_value.return_value = 1
            facts["menu"]["含估算指标"] = facts["school"]["未见在册学生班级"] = 0
            self.assertEqual([r["state"] for r in oc.checks(SITE, TODAY)], [oc.READY] * 3)
            population.update(leave=1, expected=49)
            row = oc.checks(SITE, TODAY)[1]
            self.assertEqual(row["state"], oc.REVIEW)
            self.assertIn("整日请假 1 人，应到 49 人", row["note"])
            meal["planned"] = 49
            self.assertEqual(oc.checks(SITE, TODAY)[1]["state"], oc.READY)
            facts["school"]["当日可见在册学生"] = 51
            row = oc.checks(SITE, TODAY)[1]
            self.assertEqual(row["state"], oc.REVIEW)
            self.assertIn("无法核对全校请假人数", row["note"])

    def test_staff_matches_people_once_and_does_not_expose_employee_names(self):
        rule = frappe._dict(day_scope=staff.WEEKDAYS)
        slot = frappe._dict(assignment=frappe._dict(name="shift", employee="private-employee"))
        with (patch.object(oc.credentials, "visible_at", return_value=True) as allowed,
              patch.object(oc, "now_datetime", return_value=datetime(2026, 12, 14, 8)),
              patch.object(frappe, "get_all", return_value=[rule, rule]) as rules,
              patch.object(staff, "Roster") as roster,
              patch.object(oc.credentials, "_documents", return_value=[]),
              patch.object(oc.credentials, "_missing_people", return_value=["private-employee"]) as missing):
            roster.return_value.slots = {"kitchen": [slot]}
            roster.return_value.coverage.return_value.data = dict(plan_gap=0, assignments=["shift"])
            rows = oc.staff_checks(SITE, TODAY)
            self.assertEqual([row["state"] for row in rows], [oc.READY, oc.REVIEW])
            self.assertNotIn("private-employee", str(rows))
            missing.assert_called_once_with({"private-employee"}, [], TODAY)
            roster.return_value.coverage.return_value.data["plan_gap"] = 1
            self.assertEqual(oc.staff_checks(SITE, TODAY)[0]["state"], oc.BLOCKED)
            roster.return_value.coverage.return_value.data["plan_gap"] = None
            self.assertEqual(oc.staff_checks(SITE, TODAY)[0]["state"], oc.REVIEW)
            rules.reset_mock()
            allowed.return_value = False
            self.assertEqual(oc.staff_checks(SITE, TODAY), [])
            rules.assert_not_called()
