"""Boundary, versioning and calculation checks without production mutations."""

from datetime import date, timedelta
from decimal import Decimal
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import patch, Mock

import frappe
from tongjianyun.tongjianyun_supervision import (
    directory,
    supply_access as access,
    supply_rates as api,
    supply_pricing as price,
    meal_prices,
)

D = frappe._dict
DAY = date(2027, 1, 3)
ITEM = dict(code="001", title="大米", unit="Kg")


def rate(**kwargs):
    return D(
        dict(
            dict(
                name="R",
                company="A",
                supplier="S",
                item_code="001",
                stock_uom="Kg",
                item_title="大米",
                unit_rate="5.0",
                stage="已通过",
                currency="CNY",
                valid_from=DAY,
                valid_to=DAY + timedelta(days=30),
                owner="buyer",
                modified="v1",
            ),
            **kwargs,
        )
    )


class PriceWorkflow(TestCase):
    def test_view_depends_on_vendor_scope_and_inspector_cannot_write(self):
        grant = D(
            assigned_role="集团管理员",
            actions="read,rates,rate_write,rate_export,rate_review",
            jurisdiction="",
        )
        self.assertEqual(directory._rights(grant.assigned_role, grant, {}), ["read"])
        grant.actions += ",vendors"
        self.assertIn("rate_write", directory._rights(grant.assigned_role, grant, {}))
        grant.assigned_role = "监管检查员"
        self.assertEqual(set(directory._rights(grant.assigned_role, grant, {})), {"read", "vendors", "rates"})

    def test_supplier_school_pair_required(self):
        reg = D(schools={"A": {"write": False}, "B": {"write": True}}, vendors={"S": D(visible=["A"])})
        for co, supplier in [("A", "S"), ("B", "S"), ("B", "T")]:
            with self.assertRaises(frappe.PermissionError):
                access.pair(reg, co, supplier, "write")
        self.assertTrue(access.pair(reg, "A", "S"))

    def test_approval_requires_different_user(self):
        r = rate(stage="待审核")
        school = dict(write=True, review=True)
        api._guard(r, school, "通过", "other")
        api._guard(r, school, "撤回", "buyer")
        for user, action in (("buyer", "通过"), ("buyer", "驳回"), ("other", "撤回")):
            with self.assertRaises(frappe.PermissionError):
                api._guard(r, school, action, user)
        with self.assertRaises(frappe.PermissionError):
            api._guard(r, dict(school, review=False), "通过", "other")
        with self.assertRaises(frappe.PermissionError):
            api._guard(rate(), school, "通过", "other")

    def test_stale_record_and_unscoped_selection(self):
        self.assertEqual(api._selected(dict(R="v1"), [rate()])[0].name, "R")
        with self.assertRaises(frappe.ValidationError):
            api._selected(dict(R="old"), [rate()])
        with self.assertRaises(frappe.PermissionError):
            api._selected(dict(R="v1", other="v1"), [rate()])

    def test_period_conflicts_are_inclusive(self):
        r = rate()
        start, end = r.valid_from, r.valid_to
        for old in [r, rate(stage="待审核")]:
            with self.assertRaises(frappe.ValidationError):
                api._overlap([old], {"001"}, end, end, {})
        api._overlap([r], {"001"}, end + timedelta(days=1), end + timedelta(days=2), {})
        api._overlap([r], {"001"}, start, end, {"001": "R"})
        with self.assertRaises(frappe.ValidationError):
            api._overlap([r], {"001"}, start, end, {"001": "bad"})
        with self.assertRaises(frappe.ValidationError):
            api._overlap([r], {"001"}, start, start, {"001": "R"})

    def test_cutoff_preserves_historical_price(self):
        old = rate(stop_before=DAY + timedelta(days=1))
        new = rate(name="next", valid_from=old.stop_before, unit_rate="7")
        self.assertEqual(price.select([old, new], DAY), old)
        self.assertEqual(price.select([old, new], old.stop_before), new)
        self.assertEqual(price.label(old, old.stop_before), "已替换")
        self.assertEqual(price.label(new, DAY), "待生效")
        self.assertEqual(price.label(new, new.valid_to + timedelta(days=1)), "已过期")

    def test_import_rechecks_current_catalog(self):
        with patch.object(meal_prices, "admin_items", return_value=[ITEM]):
            good = dict(ITEM, rate="3.100005")
            self.assertEqual(api._validated([good]), [good])
            for rows in (
                [good, good],
                [dict(good, unit="g")],
                [dict(good, rate="NaN")],
                [dict(good, rate="0")],
                [dict(good, rate="-1")],
                [dict(good, rate="0.0000005")],
                [dict(good, company="B")],
            ):
                with self.assertRaises(frappe.ValidationError):
                    api._validated(rows)

    def test_portal_sees_no_other_pending_records(self):
        reg = D(schools={"A": {}}, vendors={"S": D(visible=["A"])}, mode="portal")
        rows = [
            rate(),
            rate(stage="待审核", owner="tester"),
            rate(stage="待审核", owner="other"),
            rate(company="B"),
            rate(supplier="T"),
        ]
        with (
            patch.object(frappe, "session", D(user="tester")),
            patch.object(api.board, "_rows", return_value=rows),
        ):
            self.assertEqual(api._list(reg), rows[:2])

    def test_ended_or_suspended_agreements_rejected(self):
        o = D(doc=D(disabled=0), agreements={"A": D(stage="已暂停")})
        with self.assertRaises(frappe.ValidationError):
            api._eligible(o, "A", DAY, DAY)
        o.agreements["A"].update(stage="合作中", ends_on=DAY)
        with self.assertRaises(frappe.ValidationError):
            api._eligible(o, "A", DAY, DAY + timedelta(days=1))


class PriceCalculations(TestCase):
    def test_supplier_specific_lookup_and_conflicting_prices(self):
        rows = [rate(), rate(supplier="B", unit_rate="2"), rate(stage="待审核", unit_rate="1")]
        self.assertEqual(price.select(rows, DAY).supplier, "B")
        self.assertEqual(price.select(rows, DAY, "S").unit_rate, "5.0")
        self.assertIsNone(price.select(rows, DAY, "Z"))
        self.assertIsNone(price.select([rate(), rate()], DAY))

    def test_price_book_respects_contract_then_offer_then_guidance(self):
        guide = D(
            company="A",
            currency="CNY",
            unit_rate="3",
            valid_from=DAY,
            valid_to=DAY,
            item_code="001",
            stock_uom="Kg",
            authority="局",
        )
        agreement = dict(code="001", unit="Kg", rate=Decimal(4), start=DAY, end=DAY, source="协议")
        with (
            patch.object(meal_prices, "orders", return_value=([], 0)),
            patch.object(meal_prices, "guides", return_value=[guide]),
            patch.object(meal_prices, "contracts", return_value=[agreement]),
            patch.object(price, "candidates", return_value={("001", "Kg"): [rate()]}),
        ):
            book = meal_prices.PriceBook("A", "W", "CNY", DAY, DAY, DAY)

            def lookup():
                return book.lookup("001", "Kg", DAY, "P")

            self.assertEqual(lookup()["rate"], "4")
            book.contracts.clear()
            self.assertEqual(lookup()["kind"], "供货价估算")
            book.supply["001", "Kg"] = []
            self.assertEqual(lookup()["kind"], "指导价")

    def test_monitor_normalization(self):
        for actual, state in (("5", "正常"), ("5.25", "关注"), ("5.75", "预警")):
            result = price.comparison([rate()], "S", "Kg", "CNY", DAY, Decimal(actual), (5, 15))
            self.assertEqual(result["supply_status"], state)
        self.assertIsNone(price.comparison([rate()], "S", "g", "CNY", DAY, Decimal(6), (5, 15))["supply"])

    def test_drafts_use_dates_factors_and_protect_quotations(self):
        line = D(
            item_code="001",
            stock_uom="Kg",
            qty=3,
            conversion_factor=2,
            schedule_date=DAY,
            material_request_item="x",
        )
        doc = SimpleNamespace(
            items=[line],
            company="A",
            supplier="S",
            currency="CNY",
            transaction_date=DAY,
            get=lambda k: [],
            calculate_taxes_and_totals=Mock(),
        )
        week = D(company="A")
        with (
            patch.object(frappe.db, "table_exists", return_value=True),
            patch.object(frappe, "get_cached_value", return_value="CNY"),
            patch.object(
                price, "candidates", return_value={("001", "Kg"): [rate(), rate(supplier="B", unit_rate="3")]}
            ),
        ):
            price.fill(doc, week)
            self.assertEqual((line.rate, line.amount), (6, 18))
            price.fill(doc, week, True)
            self.assertEqual(line.rate, 10)
            line.supplier_quotation = "SQ"
            line.rate = 11
            price.fill(doc, week, True)
            self.assertEqual(line.rate, 11)
            doc.supplier = "unknown"
            line.supplier_quotation = ""
            price.fill(doc, week, True, {"x": D(custom_tjy_supply_basis="R")})
            self.assertEqual(line.rate, 0)
