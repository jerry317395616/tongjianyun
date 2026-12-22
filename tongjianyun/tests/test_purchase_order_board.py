from collections import defaultdict
from unittest import TestCase

import frappe
from frappe.utils import getdate

from tongjianyun.canteen_ops.purchase_order_board import amount_check, project


class PurchaseOrderBoardTest(TestCase):
    def test_amount_check_retains_subcent_differences_and_does_not_reprice(self):
        lines = [frappe._dict(qty=0.003, rate=1, amount=0), frappe._dict(qty=2.662, rate=2, amount=5.25)]
        self.assertEqual(amount_check(lines), dict(raw="5.327", posted="5.25", delta="0.077", zeros=1))
        self.assertEqual(lines[0].amount, 0)

    def test_split_arrival_and_partial_rejection_stay_on_one_order_line(self):
        order = frappe._dict(docstatus=1, status="To Receive and Bill", per_billed=0)
        item = frappe._dict(name="line", qty=10, received_qty=3, uom="Kg", schedule_date=getdate())
        batches = [frappe._dict(name="a", progress="到货"), frappe._dict(name="b", progress="到货")]
        manifests = {key: [frappe._dict(name=key, order_item="line", quantity=5)] for key in ("a", "b")}
        receipts = {"a": frappe._dict(docstatus=1)}
        checks = {"a": frappe._dict(accepted_qty=3, rejected_qty=1)}
        lines = project(order, [item], batches, manifests, receipts, checks)
        self.assertEqual((lines[0]["arrived"], lines[0]["received"]), (9, 3))
        self.assertEqual((order.stage, order.awaiting, order.done, order.exceptions), ("待入库", ["b"], 0, 1))

    def test_native_receipt_and_invoice_progress_survive_missing_delivery_history(self):
        item = frappe._dict(name="line", qty=10, received_qty=10, schedule_date=getdate())
        for billed, expected in [(0, "待开票"), (50, "待开票"), (100, "已完成")]:
            order = frappe._dict(docstatus=1, status="To Bill", per_billed=billed)
            project(order, [item], [], defaultdict(list), {}, {})
            self.assertEqual((order.stage, order.done), (expected, 1))
