"""Read-only checks for cross-day controls and historical sample sources."""

from datetime import date
from unittest import TestCase
from unittest.mock import Mock, patch

import frappe

from tongjianyun import meal_kitchen as kitchen
from tongjianyun.canteen_ops import food_sample_board as samples
from tongjianyun.canteen_ops import kitchen_day_board as board
from tongjianyun.canteen_ops import safety


class CrossDayReleaseTest(TestCase):
    def setUp(self):
        self.day = frappe._dict(name="DAY", company="A", kitchen_warehouse="W", meal_week="WK",
                                docstatus=0, meal_date=date(2026, 12, 25))
        self.prior = frappe._dict(name="PREV", meal_week="WK", meal_date=date(2026, 12, 24),
                                  docstatus=0, started_service=1)

    def test_batch_checks_the_same_order_as_locked_save(self):
        with (patch.object(board, "records", return_value=[self.day]),
              patch.object(frappe, "has_permission", return_value=True),
              patch.object(frappe.db, "sql", return_value=[self.prior]),
              patch.object(frappe.db, "count", return_value=1)):
            blocked = board.count_holds(["DAY"])
            self.assertEqual(blocked[0]["name"], "DAY")
            self.assertIn("1/5", blocked[0]["reason"])
            with self.assertRaises(frappe.ValidationError):
                kitchen._check_execution_order(self.day)
            self.prior.docstatus = 1
            self.assertEqual(board.count_holds(["DAY"]), [])
            kitchen._check_execution_order(self.day)

    def test_native_draft_and_advance_issue(self):
        stock = frappe._dict(company="A", custom_meal_kitchen_day="DAY", custom_meal_week="WK",
                             docstatus=0, custom_meal_action="领用", posting_date=self.day.meal_date,
                             set_onload=Mock())
        with (patch.object(frappe, "has_permission", return_value=True),
              patch.object(frappe.db, "get_value", return_value=self.day),
              patch.object(kitchen, "_prior_close_gaps", return_value=["16 项余料待实盘"]) as summary,
              patch.object(frappe.db, "sql", return_value=[self.prior]),
              patch.object(frappe.db, "count", return_value=1)):
            kitchen.stock_order_onload(stock)
            self.assertEqual(stock.set_onload.call_args.args[1]["day_name"], "PREV")
            self.assertIn("16 项余料待实盘", stock.set_onload.call_args.args[1]["message"])
            stock.set_onload.reset_mock()
            stock.posting_date = self.prior.meal_date
            kitchen.stock_order_onload(stock)
            stock.set_onload.assert_not_called()
            stock.posting_date = self.day.meal_date
            self.prior.docstatus = 1
            kitchen.stock_order_onload(stock)
            stock.set_onload.assert_not_called()
            summary.assert_called_once_with(self.prior)

    def test_unreadable_prior_day_keeps_the_gate_without_link(self):
        with (patch.object(frappe, "has_permission", return_value=False),
              patch.object(frappe.db, "sql", return_value=[self.prior])):
            self.assertIsNone(kitchen.execution_hold(self.day)["day_name"])
            with patch.object(board, "records", return_value=[self.day]):
                with self.assertRaises(frappe.PermissionError):
                    board.count_holds(["DAY"])

    def test_sample_sources_only_include_the_selected_kitchen_day(self):
        self.day.meals = [
            frappe._dict(meal_type="早餐", actual_headcount=29, actual_confirmed=1, planned_headcount=30),
            frappe._dict(meal_type="午餐", actual_headcount=0, actual_confirmed=0, planned_headcount=30),
        ]
        refs = {samples.DAY: [self.day], samples.CANTEEN: [frappe._dict(name="C")]}
        sources = []
        with (patch.object(frappe, "has_permission", return_value=True),
              patch.object(samples, "records", side_effect=lambda dt, *a, **kw: refs.get(dt, [])),
              patch.object(samples, "linked", side_effect=lambda dt, name: self.day if dt == samples.DAY
                           else frappe._dict(docstatus=1)),
              patch.object(samples, "canteen_for", return_value="C"),
              patch.object(samples, "active_policy", return_value=frappe._dict(sample_required=True)),
              patch.object(samples, "sample_scope_dishes", return_value=["DISH"])):
            actual = samples.required_dishes(self.day.meal_date, [[samples.SAMPLE,"meal_day","=","DAY"]], sources)
            self.assertEqual([(s.meal_type, s.confirmed) for s in sources], [("早餐",True), ("午餐",False)])
            self.assertEqual([r.dish for r in actual], ["DISH"])
            other = []
            samples.required_dishes(self.day.meal_date, [[samples.SAMPLE,"meal_day","=","OTHER"]], other)
            self.assertEqual(other, [])
        with self.assertRaises(frappe.ValidationError):
            safety.meal_evidence_date("2026-12-25 08:00:00", self.prior.meal_date)
