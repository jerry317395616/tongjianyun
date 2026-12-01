from datetime import date
from decimal import Decimal
from unittest import TestCase
from unittest.mock import patch

import frappe

from tongjianyun.canteen_ops import finance
from tongjianyun.canteen_ops.reconciliation_tasks import settlement_period


class StatementQueueTests(TestCase):
    def test_period_uses_receipt_week_effective_rule_and_current_date(self):
        policy = frappe._dict(settlement_cycle="按周", from_date="2026-11-29", to_date="2026-12-20")
        day = date(2026, 12, 1)
        self.assertEqual(settlement_period(policy, day, day), (date(2026, 11, 30), day))
        policy.from_date = "2026-12-01"
        policy.to_date = "2026-12-03"
        self.assertEqual(settlement_period(policy, day, date(2026, 12, 5)), (day, date(2026, 12, 3)))
        policy.settlement_cycle = "按月"
        self.assertEqual(settlement_period(policy, day, day), (day, day))
        policy.settlement_cycle = "按送货验收"
        self.assertEqual(settlement_period(policy, day, date(2026, 12, 3)), (day, day))

    def test_drafts_reserve_submitted_disputes_carry_forward(self):
        def line(status, disputed, qty, reason=None):
            return frappe._dict(docstatus=status, disputed=disputed, quantity=qty, reason=reason, receipt_item="row")
        history = [line(1, 1, ".012", "旧凭证"), line(1, 1, ".012", "待补送货单"),
                   line(0, 1, ".003", "本单核对中"), line(1, 0, ".002")]
        with patch.object(frappe, "get_all", return_value=history) as query:
            used, reasons = finance.allocated_receipt_lines(["receipt"], exclude="current")
        self.assertEqual(used, {"row": Decimal(".005")})
        self.assertEqual(reasons, {"row": "待补送货单"})
        self.assertEqual(query.call_args.kwargs["filters"]["parent"], ("!=", "current"))
        self.assertEqual(query.call_args.kwargs["filters"]["docstatus"], ("<", 2))

    def test_invoice_sources_reopen_cancelled_and_only_link_readable_invoices(self):
        def row(receipt, invoice=None, disputed=0):
            return frappe._dict(purchase_receipt=receipt, purchase_invoice=invoice, disputed=disputed)
        lines = [row("a", "draft"), row("a", "draft"), row("b", "cancelled"), row("b", "cancelled"),
                 row("c", "submitted"), row("d", disputed=1)]
        states = [frappe._dict(name="draft", docstatus=0), frappe._dict(name="cancelled", docstatus=2),
                  frappe._dict(name="submitted", docstatus=1)]
        with patch.object(frappe, "get_all", return_value=states), patch.object(
                frappe, "has_permission", side_effect=lambda dt, action, doc: doc == "draft"):
            receipts, invoices = finance.invoice_sources(lines)
        self.assertEqual(receipts, ["b"])
        self.assertEqual(invoices, ["draft"])
