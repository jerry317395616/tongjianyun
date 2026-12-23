"""Cross-role regression cases for daily service and price comparison."""
from datetime import date
from unittest import TestCase
from unittest.mock import Mock

import frappe

from tongjianyun.canteen_ops.kitchen_day_board import meal_state
from tongjianyun.canteen_ops.kitchen_station import suggest_issue
from tongjianyun.tongjianyun_supervision.meal_cost import _reprice


class ServiceFlowTests(TestCase):
    def setUp(self):
        self.counts = dict(enrolled=30, present=29, expected=29, leave=1)
        self.meal = frappe._dict(planned_headcount=30, actual_headcount=29, actual_confirmed=1,
                                 reason="整日请假 1 人，按当日点名实供", meal_type="早餐")
        self.meals = [dict(forecast=self.counts, planned=30, actual=None, suspended=False)]
        self.item = dict(can_issue=True, planned_qty="3.001", opening_qty="0.1", issued_qty="0.2",
                         suggested_issue_qty="2.701", stock_uom="Kg")
        self.ledger = dict(can_draft=True, drafts=False, rows=[self.item])

    def test_exact_leave_with_complete_roll_call(self):
        state = meal_state([self.meal], [], 1, self.counts)
        self.assertEqual(state["service"], "正常供餐")
        self.assertIn("请假 1 人", state["attendance_note"])
        self.assertEqual((state["planned"], state["actual"]), (30, 29))

    def test_open_incident_is_never_hidden(self):
        finding = frappe._dict(finding_title="食材短缺")
        state = meal_state([self.meal], [finding], 1, self.counts)
        self.assertEqual(state["issues"], ["食材短缺"])
        self.assertEqual(state["service"], "存在异常")

    def test_no_matching_counts_or_incomplete_attendance(self):
        for counts in (None, dict(self.counts, present=28), dict(self.counts, enrolled=31)):
            self.assertTrue(meal_state([self.meal], [], 0, counts)["issues"])
        self.meal.reason += "，另有异常"
        self.assertTrue(meal_state([self.meal], [], 0, self.counts)["issues"])

    def test_issue_subtracts_opening_and_prior_issue(self):
        suggest_issue(self.meals, self.ledger)
        self.assertEqual(self.item["attendance_qty"], "2.601")
        self.assertEqual(self.item["suggested_issue_qty"], "2.701")

    def test_skip_mixed_group_and_incomplete_roll_call(self):
        for extra in [dict(planned=25), dict(actual=26), dict(forecast=None)]:
            suggest_issue(self.meals + [dict(self.meals[0], **extra)], self.ledger)
            self.assertNotIn("attendance_qty", self.item)
        self.counts["present"] = 12
        suggest_issue(self.meals, self.ledger)
        self.assertNotIn("attendance_qty", self.item)

    def test_no_fractional_pieces_or_overwriting_draft(self):
        self.item["stock_uom"] = "个"
        suggest_issue(self.meals, self.ledger)
        self.assertNotIn("attendance_qty", self.item)
        self.item["stock_uom"] = "Kg"
        self.ledger["drafts"] = True
        suggest_issue(self.meals, self.ledger)
        self.assertNotIn("attendance_qty", self.item)

    def test_reprice_keeps_audit_recipe_and_price(self):
        original = dict(code="X", unit="Kg", qty="0.567", rate=None, kind="待补价", source="")
        data = dict(lines=[original], priced_on="2026-12-20")
        book = Mock(as_of=date(2026, 12, 23))
        book.lookup.return_value = dict(rate="2.12", kind="本餐订单", source="P1")
        result = _reprice(data, book, frappe._dict(meal_date=date(2026, 12, 24), production_plan="B"))
        book.lookup.assert_called_once_with("X", "Kg", "2026-12-24", "B")
        self.assertEqual(result["lines"][0]["qty"], "0.567")
        self.assertEqual(result["lines"][0]["source"], "P1")
        self.assertEqual(result["priced_on"], "2026-12-23")
        self.assertIsNone(original["rate"])
        self.assertEqual(data["priced_on"], "2026-12-20")
