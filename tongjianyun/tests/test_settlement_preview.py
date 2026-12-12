"""Monthly selection, native draft integrity and complete cost evidence."""
from datetime import date
from decimal import Decimal
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import Mock, patch

import frappe
from frappe.utils import getdate

from tongjianyun.canteen_ops import settlement_preview as settlement


TODAY = date(2027, 1, 11)
MONTH = "2026-12-01"
SITE = frappe._dict(company="A", name="C", service_mode="自主经营")


def group(start="2026-11-30", end="2026-12-06", receipt="R-1", policy="POL"):
    return frappe._dict(supplier="vendor", currency="CNY", start=getdate(start), end=getdate(end),
                        policy=policy, lines=[dict(purchase_receipt=receipt, receipt_item="line-" + receipt,
                        item_name="食材", item_code="food", uom="kg", quantity=3.25, disputed=0, reason=None)])


class StatementTests(TestCase):
    def setUp(self):
        self.enterContext(patch.object(settlement, "getdate", side_effect=lambda day=None: getdate(day or TODAY)))
        self.enterContext(patch.object(settlement, "_site", return_value=SITE))
        self.enterContext(patch.object(settlement, "is_allowed", return_value=True))
        self.can_read = self.enterContext(patch.object(frappe, "has_permission", return_value=True))
        self.group = group()
        self.open = self.enterContext(patch.object(settlement.reconciliation_tasks, "open_groups", return_value=[self.group]))
        self.create = self.enterContext(patch.object(settlement.reconciliation_tasks, "start_statement", return_value="S"))
        self.lock = self.enterContext(patch.object(settlement.c, "lock_company"))

    def preview(self, day=MONTH):
        return settlement.preview(SITE.name, day)

    def test_month_preserves_whole_intersecting_cycles_and_numbers_only(self):
        self.open.return_value = [
            group("2026-11-01", "2026-11-29", "old"), self.group,
            group("2026-12-28", "2027-01-03", "R-2"), group("2027-01-04", "2027-01-10", "future"),
        ]
        response = self.preview()
        self.open.assert_called_once_with(SITE, TODAY, lock=False)
        self.assertEqual([(g["start"], g["end"]) for g in response["groups"]],
                         [("2026-11-30", "2026-12-06"), ("2026-12-28", "2027-01-03")])
        self.assertEqual(response["facts"]["跨月对账组数"], 2)
        self.assertEqual(response["facts"]["待对账供应商数"], 1)
        self.assertTrue(all(type(v) is int for v in response["facts"].values()))
        self.assertNotEqual(response["groups"][0]["fingerprint"], self.preview("2026-11-30")["groups"][1]["fingerprint"])
        self.lock.assert_not_called()
        self.create.assert_not_called()

    def test_partial_access_does_not_expose_or_split_an_incomplete_group(self):
        self.group.lines.extend(group(receipt="private").lines)
        self.can_read.side_effect = lambda dt, ptype, doc=None: doc != "private"
        self.assertEqual(self.preview()["groups"], [])
        self.create.assert_not_called()

    def test_unconfigured_policy_or_revoked_permission_blocks_creation(self):
        self.group.policy = None
        view = self.preview()["groups"][0]
        self.assertFalse(view["can_create"])
        with self.assertRaises(frappe.ValidationError):
            settlement.create_draft(SITE.name, MONTH, view["fingerprint"])
        with patch.object(settlement, "is_allowed", return_value=False), self.assertRaises(frappe.PermissionError):
            settlement.create_draft(SITE.name, MONTH, view["fingerprint"])
        self.create.assert_not_called()

    def test_stale_quantities_or_changed_dispute_are_rejected(self):
        token = self.preview()["groups"][0]["fingerprint"]
        for change in ({"quantity": 2}, {"receipt_item": "replacement"}, {"disputed": 1, "reason": "暂缓"}):
            with patch.dict(self.group.lines[0], change), self.assertRaises(frappe.ValidationError):
                settlement.create_draft(SITE.name, MONTH, token)
        self.create.assert_not_called()

    def test_native_creation_locks_rechecks_and_cannot_repeat_reserved_group(self):
        self.group.lines[0].update(disputed=1, reason="旧凭证")
        view = self.preview()["groups"][0]
        self.assertEqual(view["lines"][0]["disputed"], 1)
        self.assertNotIn("reason", view["lines"][0])
        doc = SimpleNamespace(name="S", docstatus=0, canteen=SITE.name, company=SITE.company, supplier="vendor",
                              currency="CNY", from_date=self.group.start, to_date=self.group.end,
                              policy="POL", items=self.group.lines)
        with patch.object(settlement.c, "linked", return_value=doc):
            result = settlement.create_draft(SITE.name, MONTH, view["fingerprint"])
        self.assertEqual(result, dict(doctype=settlement.c.STATEMENT, name="S", created=True))
        self.lock.assert_called_once_with("A")
        self.open.assert_called_with(SITE, TODAY, lock=True)
        self.open.return_value = []
        with self.assertRaises(frappe.ValidationError):
            settlement.create_draft(SITE.name, MONTH, view["fingerprint"])
        self.create.assert_called_once_with("R-1", "line-R-1")

    def test_native_scope_changed_after_recheck_raises_for_transaction_rollback(self):
        token = self.preview()["groups"][0]["fingerprint"]
        with (patch.object(settlement.c, "linked", return_value=SimpleNamespace(docstatus=0, company="B")),
              self.assertRaises(frappe.ValidationError)):
            settlement.create_draft(SITE.name, MONTH, token)


class BudgetTests(TestCase):
    def setUp(self):
        self.days = {date(2026, 12, 1), date(2026, 12, 2)}
        self.rows = [dict(date=day, currency="CNY", stage="已日结", actual=count, used_value=used)
                     for day, count, used in zip(sorted(self.days), [10, 90], [20, 810])]

    def test_month_cost_is_weighted_by_diners_and_triggers_only_above_budget(self):
        self.assertEqual(settlement._cost(self.rows, self.days, "CNY", Decimal("8")),
                         {"limit": 8, "actual": 8.30, "currency": "CNY"})
        self.assertIsNone(settlement._cost(self.rows, self.days, "CNY", Decimal("8.30")))

    def test_missing_unposted_duplicate_or_invalid_day_prevents_alert(self):
        for rows in ([], self.rows[:1], self.rows * 2, self.rows[:1] * 2):
            self.assertIsNone(settlement._cost(rows, self.days, "CNY", Decimal(1)))
        for change in (dict(used_value=None), dict(used_value="NaN"), dict(actual=0), dict(actual=1.5),
                       dict(stage="待日结"), dict(currency="USD"), dict(date=TODAY)):
            with patch.dict(self.rows[0], change):
                self.assertIsNone(settlement._cost(self.rows, self.days, "CNY", Decimal(1)))

    def test_exact_site_month_currency_and_online_meal_calendar_are_required(self):
        config = {"tjy_meal_cost_budgets": {"A": {"C": {"2026-12": {"currency": "CNY", "limit": 8}}}}}
        with (patch.object(frappe, "conf", config), patch.object(frappe, "db", Mock()) as db,
              patch.object(frappe, "has_permission", return_value=True),
              patch.object(settlement, "_finance_user", return_value=True),
              patch.object(settlement, "_site", return_value=SITE),
              patch.object(settlement, "getdate", side_effect=lambda day=None: getdate(day or TODAY)),
              patch.object(settlement.home_tasks, "scoped_weeks", return_value=[
                  frappe._dict(name="week", week_start="2026-11-30", docstatus=1)]),
              patch.object(settlement.c, "linked"), patch.object(settlement, "effective_dates"),
              patch.object(settlement, "online_dates", return_value=self.days) as calendar,
              patch.object(settlement.reports, "Context"),
              patch.object(settlement.reports, "operations_report", return_value=([], self.rows, "")) as report):
            db.get_value.return_value = "USD"
            self.assertIsNone(settlement.cost_alert(SITE, MONTH))
            db.get_value.return_value = "CNY"
            self.assertIsNone(settlement.cost_alert(SITE, "2026-11-30"))
            self.assertIsNone(settlement.cost_alert(frappe._dict(company="A", name="D"), MONTH))
            self.assertIsNone(settlement.cost_alert(frappe._dict(company="B", name="C"), MONTH))
            report.assert_not_called()
            self.assertEqual(settlement.cost_alert(SITE, MONTH)["actual"], 8.30)
            calendar.return_value = self.days | {date(2026, 12, 3)}
            self.assertIsNone(settlement.cost_alert(SITE, MONTH))
