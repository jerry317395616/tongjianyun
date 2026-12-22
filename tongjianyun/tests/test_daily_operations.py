"""Cross-step regressions. No site resets, sample inserts or role changes."""
from datetime import date
from unittest import TestCase
from unittest.mock import patch

import frappe

from tongjianyun.canteen_ops import common as c, inventory, reviewers
from tongjianyun.tongjianyun_mobile import supplement


class DailyOperations(TestCase):
    def test_review_requires_both_submission_permissions_and_current_site(self):
        with patch.object(frappe.db, "exists", return_value=True), patch.object(
            c, "restricted_supplier", return_value=False
        ), patch.object(c, "allowed_values", side_effect=lambda dt, user: {"S"} if dt == c.CANTEEN else {"A"}), patch.object(
            frappe, "has_permission", side_effect=lambda dt, mode, user: dt != c.VOUCHER or mode != "submit"
        ) as can:
            self.assertFalse(reviewers.eligible("clerk", "A", "S"))
            can.side_effect = None
            can.return_value = True
            self.assertTrue(reviewers.eligible("lead", "A", "S"))
            self.assertFalse(reviewers.eligible("lead", "B", "S"))
            self.assertFalse(reviewers.eligible("lead", "A", "other"))

    def test_only_independent_maker(self):
        policy = frappe._dict(finance_reviewer="lead", company="A", canteen="S")
        with patch.object(reviewers, "eligible", return_value=True):
            self.assertTrue(reviewers.issue(policy, "lead"))
            self.assertFalse(reviewers.issue(policy, "clerk"))

    def test_supplement_isolated_from_other_receipts_and_expired_lots(self):
        base = dict(receiving=None, item_code="flour", manufactured_on="2026-12-01",
                    quantity=5, from_warehouse=None, to_warehouse="raw", lot_number="F")
        first = frappe._dict(base, lot_key="SUP-A", supplement="A", expires_on="2026-12-21")
        second = frappe._dict(base, lot_key="SUP-B", supplement="B", expires_on="2027-02-01")
        balances, lots = inventory.lot_balances([first, second])
        picks, shortage = inventory.allocate(balances, lots, "raw", "flour", c.decimal(6), date(2026, 12, 22))
        self.assertEqual([(lot.supplement, qty) for lot, qty in picks], [("B", 5)])
        self.assertEqual(shortage, 1)
        self.assertEqual(balances[("raw", "SUP-A", None)], 5)

    def test_production_date_and_expiry_at_supplement(self):
        posted = date(2026, 12, 19)
        now = date(2026, 12, 22)
        self.assertEqual(supplement.dates(dict(made=str(posted), expires=str(now)), posted, now), (posted, now))
        with patch.object(frappe, "throw", side_effect=ValueError):
            for made, expires in [("2026-12-20", "2026-12-31"), ("2026-12-18", "2026-12-21"), (None, None)]:
                with self.assertRaises(ValueError):
                    supplement.dates(dict(made=made, expires=expires), posted, now)
