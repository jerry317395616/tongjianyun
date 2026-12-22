from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import patch

import frappe

from tongjianyun.canteen_ops import reports


class SupplierSettlementReportTests(TestCase):
    def test_account_currency_and_rounding_match_payable_balance(self):
        invoice = frappe._dict(currency="USD", party_account_currency="CNY", rounded_total=10,
                               grand_total=10.04, base_rounded_total=71, base_grand_total=71.28,
                               outstanding_amount=41)
        state, amounts = reports.invoice_settlement(invoice)
        self.assertEqual(state, "部分结算")
        self.assertEqual(amounts, dict(settlement_currency="CNY", due=71, outstanding=41, paid=30))
        invoice.party_account_currency, invoice.outstanding_amount = "USD", 10
        self.assertEqual(reports.invoice_settlement(invoice)[0], "待付")

    def test_only_posted_undisputed_row_counts_after_dispute_is_settled(self):
        site = frappe._dict(company="公司", name="食堂")
        ctx = SimpleNamespace(sites=[site], start="2026-12-01", end="2026-12-31",
                              filters=frappe._dict(), scope=lambda _: {})
        docs = {}
        for name, status, disputed in [("early-draft", 0, 0), ("original", 1, 1), ("later", 1, 0)]:
            row = frappe._dict(item_code="芝麻", net_value=0.07, quantity=0.012, disputed=disputed,
                               purchase_receipt="receipt", purchase_invoice=None)
            docs[name] = SimpleNamespace(name=name, docstatus=status, supplier="供应商", to_date=ctx.end,
                                         currency="CNY", items=[row])
        with patch.object(reports, "accessible", return_value=list(docs.values())), patch.object(
            reports, "linked", side_effect=lambda _, n: docs[n]
        ), patch.object(reports, "readable", return_value=False):
            _, rows, _ = reports.supplier_accounts(ctx)
            docs["early-draft"].supplier_confirmed_at = ctx.end
            _, after, _ = reports.supplier_accounts(ctx)
            self.assertEqual(after[0]["stage"], "供应商已确认，待园方复核")
            self.assertIsNone(after[0].get("confirmed"))
        self.assertEqual([r["stage"] for r in rows], ["待供应商确认", "本单暂缓", "待开票"])
        self.assertEqual([r.get("confirmed") for r in rows], [None, None, 0.07])
        self.assertEqual([r.get("quantity") for r in rows], [None, None, 0.012])
        self.assertEqual(rows[1]["deferred"], 0.07)
