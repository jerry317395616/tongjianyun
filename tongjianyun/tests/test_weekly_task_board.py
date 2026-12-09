from datetime import date
from unittest import TestCase

from tongjianyun.canteen_ops.weekly_task_board import projection, week_of


class WeeklyTaskBoardTests(TestCase):
    def test_week_starts_on_monday_across_year_boundary(self):
        self.assertEqual(week_of("2027-01-01"), date(2026, 12, 28))

    def test_partial_service_uses_actual_days(self):
        self.assertEqual(projection(0, {"status": "已日结 1/3 天"}), ("进行中", 33))
        self.assertEqual(projection(0, {"status": "已交接 0/6 餐"}), ("待开始", 0))
        self.assertEqual(projection(0, {"complete": True, "status": "无需采购"}), ("已完成", 100))

    def test_review_requires_real_handoff_and_history_keeps_its_state(self):
        self.assertEqual(projection(0, {"status": "等待编排人送审"}), ("待开始", 0))
        self.assertEqual(projection(0, {"status": "待审核"}, True), ("待审核", None))
        self.assertEqual(projection(1, {}, True), ("已完成", 100))
        self.assertEqual(projection(2, {"complete": True}), ("已取消", None))
