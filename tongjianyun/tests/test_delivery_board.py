from datetime import date
from unittest import TestCase

import frappe

from tongjianyun.canteen_ops.delivery_board import _project


class DeliveryBoardTests(TestCase):
    def setUp(self):
        self.today = date(2026, 12, 9)
        self.batch = frappe._dict(docstatus=1, progress="配送", expected_on=date(2026, 12, 8))
        self.receipt = frappe._dict(name="R1", docstatus=0)
        self.check = frappe._dict(delivery_item="D1", expected_qty=10, accepted_qty=0, rejected_qty=0,
                                  reason="待现场核对")

    def project(self, receipt=None):
        return _project(self.batch, ["D1"], receipt, [self.check] if receipt else [], self.today)

    def test_placeholder_is_not_a_short_delivery(self):
        self.assertEqual(self.project()["issues"], ["配送逾期"])
        result = self.project(self.receipt)
        self.assertEqual((result["acceptance"], result["done"], result["issues"]), ("验收中", 0, []))

    def test_changed_receipt_discrepancy_needs_new_resolution(self):
        self.check.update(accepted_qty=7, rejected_qty=2, reason="短送一份，另有两份包装破损")
        self.receipt.docstatus = 1
        result = self.project(self.receipt)
        self.assertEqual(result["issues"], ["数量异常", "食材拒收"])
        self.assertEqual((result["done"], result["acceptance"]), (1, "验收有异常"))
        self.batch.resolved_issue_key = result["issue_key"]
        self.assertFalse(self.project(self.receipt)["pending"])
        self.check.update(accepted_qty=8, rejected_qty=2)
        self.assertTrue(self.project(self.receipt)["pending"])

    def test_only_matching_submitted_replacements_clear_both_warnings(self):
        self.batch.purchase_order = "PO"
        self.receipt.docstatus = 1
        self.check.update(accepted_qty=7, rejected_qty=2, reason="短送和破损")
        checks = [self.check, frappe._dict(self.check, delivery_item="D2", rejected_qty=0)]
        lines = [frappe._dict(name="D1", order_item="L1"), frappe._dict(name="D2", order_item="L2")]
        def state(stocked):
            return _project(self.batch, lines, self.receipt, checks, self.today, stocked)
        self.assertTrue(state({("PO", "L1"), ("OTHER", "L2")})["pending"])
        full = {("PO", "L1"), ("PO", "L2")}
        result = state(full)
        self.assertFalse(result["pending"])
        self.assertEqual(result["issues"], ["数量异常", "食材拒收"])
        self.assertTrue(result["replenished"])
        self.assertEqual(result["covered_rejections"], 1)
        self.receipt.docstatus = 0
        self.assertTrue(state(full)["pending"])

    def test_cancelled_batch_is_never_overdue(self):
        self.batch.docstatus = 2
        self.assertEqual(self.project()["stage"], "已取消")
        self.assertFalse(self.project()["pending"])
