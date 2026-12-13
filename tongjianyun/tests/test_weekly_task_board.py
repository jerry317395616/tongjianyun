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

    def test_reopen_live_procurement_without_rewriting_signed_history(self):
        for status in ("部分下单", "申请已审核，待下单", "申请已取消"):
            for state in (0, 1):
                step = {"kind": "准备采购", "status": status, "complete": False}
                self.assertEqual(projection(state, step), ("进行中", None))
        self.assertEqual(projection(0, {"kind": "准备采购", "status": "已全部下单", "complete": True}), ("已完成", 100))
