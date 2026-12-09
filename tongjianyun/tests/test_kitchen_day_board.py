from unittest import TestCase

import frappe

from tongjianyun.canteen_ops.kitchen_day_board import meal_state, month_limits, weighed


class KitchenDayBoardTests(TestCase):
    def meal(self, planned, actual, confirmed, reason=None):
        return frappe._dict(
            meal_type="午餐",
            planned_headcount=planned,
            actual_headcount=actual,
            actual_confirmed=confirmed,
            reason=reason,
        )

    def test_pending_is_distinct_from_confirmed_zero(self):
        pending = meal_state([self.meal(12, 0, False)], [], 0)
        self.assertIsNone(pending["actual"])
        self.assertEqual(pending["stage"], "待填写")
        stopped = meal_state([self.meal(12, 0, True, "临时停餐")], [], 0)
        self.assertEqual((stopped["actual"], stopped["service"]), (0, "存在异常"))
        self.assertIn("临时停餐", stopped["issues"][0])

    def test_same_people_at_two_meals_count_as_person_meals(self):
        r = meal_state([self.meal(12, 12, True), self.meal(12, 12, True)], [], 1)
        self.assertEqual((r["planned"], r["actual"], r["stage"]), (24, 24, "已结算"))

    def test_weighed_totals_only_include_confirmed_measurements(self):
        measured = frappe._dict(weighed=1, served_g=1500, plate_g=0)
        unknown = frappe._dict(weighed=0, served_g=0, plate_g=0)
        self.assertEqual(weighed([frappe._dict(docstatus=0, observations=[measured])])["count"], 0)
        self.assertEqual(
            weighed([frappe._dict(docstatus=1, observations=[measured, unknown])]),
            {"served": 1500, "left": 0, "count": 1},
        )

    def test_month_includes_leap_day(self):
        self.assertEqual(str(month_limits("2028-02")[1]), "2028-02-29")
