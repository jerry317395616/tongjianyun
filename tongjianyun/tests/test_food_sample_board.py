import unittest
from datetime import datetime, timedelta

import frappe

from tongjianyun.canteen_ops.food_sample_board import retention, sample_key


class FoodSampleBoardTest(unittest.TestCase):
    def setUp(self):
        self.now = datetime(2026, 12, 9, 12)
        self.row = frappe._dict(docstatus=1, dispose_after=self.now)

    def test_due_at_exact_deadline(self):
        self.assertEqual(retention(self.row, self.now), ("待处置", 0))
        self.assertEqual(
            retention(self.row, self.now - timedelta(seconds=1)), ("留样中", 1)
        )

    def test_only_submitted_samples_become_due(self):
        self.row.docstatus = 0
        self.assertEqual(retention(self.row, self.now), ("草稿", None))
        self.row.docstatus = 2
        self.assertEqual(retention(self.row, self.now), ("已取消", None))
        self.row.docstatus = 1
        self.row.disposed_at = self.now
        self.assertEqual(retention(self.row, self.now), ("已处置", None))

    def test_missing_deadline_requires_review(self):
        self.row.dispose_after = None
        self.assertEqual(retention(self.row, self.now), ("待核对", None))

    def test_same_dish_from_separate_meals_or_handovers_is_distinct(self):
        first = frappe._dict(meal_day="DAY-1", meal_type="早餐", dish="BOM-1")
        second = frappe._dict(meal_day="DAY-1", meal_type="午餐", dish="BOM-1")
        self.assertNotEqual(sample_key(first), sample_key(second))
        self.assertEqual(
            sample_key(
                frappe._dict(
                    external_handover="EXT", meal_type="午餐", external_dish="南瓜"
                )
            ),
            ("EXT", "午餐", "南瓜"),
        )
