from datetime import date, timedelta
from decimal import Decimal
from unittest import TestCase
from unittest.mock import patch

import frappe
from tongjianyun.tongjianyun_mobile import quarantine as q


class TestIsolation(TestCase):
    def setUp(self):
        self.day = date(2026, 12, 28)
        self.ctx = frappe._dict(
            id="site",
            co="A",
            actor="reviewer",
            today=self.day,
            day=self.day,
            actions={"loss": "损耗", "count": "盘点"},
            site=frappe._dict(raw_warehouse="raw", quarantine_warehouse="q"),
            stores={"raw": "raw"},
            loss_stores={"raw": "raw", "q": "q"},
        )
        self.lines = [dict(code="a", qty=4.025, book=4.025)]
        self.count = dict(store="raw", lines=self.lines)
        self.exp = dict(
            item_code="a",
            posted_qty=0.025,
            stage="已过期",
            lot_key="expired",
            source="receipt",
            lot_number="A",
            expires_on=self.day - timedelta(days=1),
        )
        self.fresh = dict(self.exp, posted_qty=4, stage="临期", expires_on=self.day, lot_key="today")

    def test_only_expired_quantity_for_mixed_item(self):
        rows = q._plan(self.lines, [self.fresh, self.exp, dict(self.exp, item_code="b")])
        self.assertEqual([(r["key"], r["qty"]) for r in rows], [("expired", 0.025)])

    def test_changed_balance_or_untraced_stock_blocks(self):
        self.assertFalse(q._plan(self.lines, [self.exp]))
        self.assertFalse(q._plan(self.lines, [self.exp, dict(self.fresh, lot_key="")]))

    @patch.object(q.registers, "stock_allowed", return_value=True)
    @patch.object(frappe, "has_permission", return_value=True)
    def test_requires_independent_reviewer_same_day_and_access(self, *args):
        self.assertTrue(q._eligible(self.ctx, "clerk", self.count))
        self.assertFalse(q._eligible(self.ctx, "reviewer", self.count))
        self.assertFalse(q._eligible(self.ctx, "clerk", dict(self.count, store="kitchen")))
        self.assertFalse(q._eligible(self.ctx, "clerk", dict(self.count, lines=[dict(qty=1, book=0)])))
        for changes in [
            dict(day=self.day - timedelta(days=1)),
            dict(loss_stores={}),
            dict(actions={"count": 1}),
        ]:
            self.assertFalse(q._eligible(frappe._dict({**self.ctx, **changes}), "clerk", self.count))

    def test_loss_never_uses_valid_lots_and_transfer_requires_exact_receipt(self):
        plan = q._plan(self.lines, [self.exp, self.fresh])
        actual = [("a", "expired", "receipt", Decimal(".025"), self.exp["expires_on"])]
        transfer = ("isolate", "site", plan)
        loss = ("isolated_loss", "site", [])
        q.verify_lots(transfer, actual, self.day)
        q.verify_lots(loss, actual, self.day)
        with patch.object(frappe, "throw", side_effect=frappe.ValidationError):
            for proof, picks in [
                (transfer, []),
                (loss, []),
                (transfer, [("a", "expired", "other", *actual[0][3:])]),
                (transfer, actual * 2),
                (loss, [(*actual[0][:4], self.day)]),
            ]:
                with self.assertRaises(frappe.ValidationError):
                    q.verify_lots(proof, picks, self.day)

    def test_store_scope(self):
        self.ctx.admin = False
        self.ctx.site.kitchen_warehouse = "k"
        with (
            patch.object(q.c, "allowed_values", return_value=[]),
            patch.object(frappe.db, "exists", return_value=True),
            patch.object(frappe, "get_list", return_value=[]),
            patch.object(frappe, "get_meta") as meta,
        ):
            meta.return_value.has_field.return_value = False
            self.assertNotIn("q", q.registers.options(self.ctx, "issue")["store"])
            self.assertIn("q", q.registers.options(self.ctx, "loss")["store"])
            with patch.object(q.c, "allowed_values", return_value=["raw"]):
                self.assertNotIn("q", q.registers.options(self.ctx, "loss")["store"])
