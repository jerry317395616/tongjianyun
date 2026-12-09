from types import SimpleNamespace
from unittest import TestCase

import frappe

from tongjianyun.canteen_ops import receiving_board as board


class InspectionLine(frappe._dict):
    def set(self, key, value):
        self[key] = value


class ReceivingBoardTests(TestCase):
    def setUp(self):
        self.row = InspectionLine(
            idx=1, expected_qty=10, accepted_qty=0, rejected_qty=0
        )
        self.doc = SimpleNamespace(items=[self.row])

    def edit(self, actual, result, **changes):
        board.apply_line(self.row, dict(actual=actual, result=result, **changes))

    def test_count_is_not_quality_acceptance(self):
        self.edit(8, "待检查", weight=1, gross=9, tare=1)
        self.assertEqual(self.row.accepted_qty, 0)
        self.assertFalse(board.checked(self.row))
        self.assertTrue(board.exceptional(self.row))
        self.assertEqual(self.row.gross_weight - self.row.tare_weight, 8)
        with self.assertRaises(frappe.ValidationError):
            board.require_decisions(self.doc)
        self.edit(8, "部分拒收", rejected=2, reason="短送两份，两份包装破损")
        self.assertEqual((self.row.accepted_qty, self.row.rejected_qty), (6, 2))
        self.assertTrue(board.checked(self.row))
        board.require_decisions(self.doc)

    def test_notes_and_zero_counts_require_a_decision(self):
        for actual in (None, 0):
            self.edit(actual, "待检查", reason="等待核实短送")
            self.assertFalse(board.checked(self.row))
            with self.assertRaises(frappe.ValidationError):
                board.require_decisions(self.doc)
        self.edit(0, "未到货", reason="整箱未送达")
        self.assertTrue(board.checked(self.row))
        board.require_decisions(self.doc)

    def test_hold_blocks_submission_after_quality_check(self):
        self.edit(10, "合格", hold="待补货")
        with self.assertRaises(frappe.ValidationError):
            board.require_decisions(self.doc)
        self.edit(10, "合格")
        board.require_decisions(self.doc)

    def test_invalid_split_or_shortage_cannot_be_saved(self):
        for actual, quality, changes in [
            (11, "合格", {}),
            (9, "合格", {}),
            (10, "部分拒收", {"rejected": 10}),
            (0, "合格", {}),
            ("Infinity", "待检查", {}),
        ]:
            with (
                self.subTest(actual=actual, quality=quality),
                self.assertRaises(frappe.ValidationError),
            ):
                self.edit(actual, quality, **changes)
