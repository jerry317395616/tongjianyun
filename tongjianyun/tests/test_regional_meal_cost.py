"""Regional cost boundaries, price priority and immutable audit facts."""

import json
from datetime import date, timedelta
from decimal import Decimal
from unittest import TestCase
from unittest.mock import patch, Mock

import frappe
from tongjianyun.tongjianyun_supervision import meal_cost as c, meal_prices as p

D = frappe._dict
DAY = date(2026, 12, 17)


def order(**values):
    return dict(
        dict(
            week="W",
            day=str(DAY),
            date=DAY,
            plan="P",
            order="O",
            unit="Kg",
            qty=Decimal(2),
            code="x",
            rate=Decimal(6),
        ),
        **values,
    )


def book(orders=(), contracts=(), guides=()):
    with (
        patch.object(p, "orders", return_value=(orders, 0)),
        patch.object(p, "contracts", return_value=contracts),
        patch.object(p, "guides", return_value=guides),
    ):
        return p.PriceBook("A", "W", "CNY", DAY, DAY, DAY)


def lookup(prices):
    return prices.lookup("x", "Kg", DAY, "P")


def meal():
    return D(production_plan="P", planned_headcount=4, meal_date=DAY, meal_type="午餐", adjustment=None)


class TestPricing(TestCase):
    def test_priority_and_weight(self):
        contract = dict(code="x", unit="Kg", rate=Decimal(7), source="B", start=DAY, end=DAY)
        guide = D(
            company="A",
            currency="CNY",
            unit_rate=8,
            item_code="x",
            stock_uom="Kg",
            authority="教育局",
            valid_from=DAY,
            valid_to=DAY,
        )
        recent = order(week="old", date=DAY - timedelta(days=89))
        rows = [recent, order(), order(qty=Decimal(1), rate=Decimal(3)), order(plan="Q", rate=Decimal(44))]
        self.assertEqual(lookup(book(rows, [contract], [guide]))["rate"], "5")
        self.assertEqual(lookup(book([recent, order(plan="Q")], [contract], [guide]))["kind"], "本周订单")
        self.assertEqual(lookup(book([recent], [contract], [guide]))["kind"], "协议价")
        self.assertEqual(lookup(book([recent], [], [guide]))["kind"], "指导价")
        self.assertEqual(
            lookup(book([recent], [], [D(guide, company="B"), D(guide, currency="USD")]))["kind"], "90 天均价"
        )
        self.assertIsNone(
            lookup(book([order(week="old", date=DAY - timedelta(days=90)), order(unit="g")]))["rate"]
        )
        self.assertIsNone(lookup(book([recent], [contract, dict(contract, rate=9)]))["rate"])

    def test_stock_conversion_and_missing(self):
        self.assertEqual(
            c._amount(D(qty=30, conversion_factor=".001"), Decimal(2), Decimal(50)), Decimal(".75")
        )
        self.assertIsNone(c._amount(D(qty=30, conversion_factor=0), Decimal(1), Decimal(50)))
        self.assertIsNone(c._total([Decimal(2), None]))
        self.assertEqual(c._total([0]), 0)
        self.assertIsNone(c._total([]))

    def test_source_plan_day_not_delivery_day(self):
        doc = D(name="PO", company="A", custom_meal_week="W", transaction_date=DAY)
        row = D(
            parent="PO",
            material_request="MR",
            material_request_item="i",
            item_code="x",
            conversion_factor=5,
            base_net_rate=10,
            stock_qty=25,
            stock_uom="Kg",
            schedule_date=DAY,
            base_net_amount=50,
        )
        items = {"i": D(parent="MR", production_plan="P", item_code="x")}
        plan = D(
            company="A",
            name="P",
            custom_meal_week="W",
            custom_meal_date=DAY - timedelta(days=1),
            custom_meal_type="早餐",
        )
        refs = [{"W": D(company="A")}, items, {"MR": D(company="A")}, {"P": plan}]
        with (
            patch.object(p.board, "_rows", side_effect=[[doc], [doc], [row, D(row, material_request="OTHER")]]),
            patch.object(p, "_indexed", side_effect=refs),
        ):
            rows, bad = p.orders("A", "W", DAY, DAY)
        self.assertEqual(bad, 1)
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["rate"], 2)
        self.assertEqual(rows[0]["day"], "2026-12-16")
        # Received quantity is already net of returns. Full returns must not supply a usable rate.
        for received, weight in ((4, 20), (0, None), (5, 25)):
            row.update(received_qty=received, returned_qty=1)
            with (
                patch.object(p.board, "_rows", side_effect=[[doc], [doc], [row]]),
                patch.object(p, "_indexed", side_effect=refs),
            ):
                priced = p.orders("A", "W", DAY, DAY)[0][0]
            self.assertEqual(priced["price_weight"], weight)
            self.assertEqual(priced["qty"], 25)
            self.assertEqual(priced["rate"], 2 if weight else None)

    def test_guidance_rejects_duplicate_or_invalid_dates(self):
        with patch.object(frappe.db, "get_value", side_effect=[D(name="x", stock_uom="Kg"), "existing"]):
            with self.assertRaises(frappe.ValidationError):
                p.publish("A", "CNY", "x", 1, str(DAY), str(DAY), "文件")
        for rate in (0, "-1", "NaN", "0.0000001"):
            with self.assertRaises(frappe.ValidationError):
                p.publish("A", "CNY", "x", rate, str(DAY), str(DAY), "文件")


class TestScope(TestCase):
    def test_authorization_not_inherited_from_dish_cost(self):
        grant = D(assigned_role="监管检查员", jurisdiction="", actions="read,dishes,dish_cost")
        self.assertNotIn("meal_cost", c.directory._rights("监管检查员", grant, {}))
        grant.actions += ",meal_cost"
        self.assertIn("meal_cost", c.directory._rights("监管检查员", grant, {}))
        records = [
            dict(company=co, rights=rights, disabled=disabled, school_name=co, area_label="")
            for co, rights, disabled in (
                ("A", ["meal_cost"], False),
                ("B", ["dishes", "dish_cost"], False),
                ("C", ["meal_cost"], True),
            )
        ]
        with (
            patch.object(c.board, "_scope", return_value=("监管检查员", set("ABC"))),
            patch.object(c.directory, "_records", return_value=(records, {})),
            patch.object(c.board, "_rows", return_value=[D(name="A", default_currency="CNY")]),
        ):
            schools, admin = c._scope()
            self.assertFalse(admin)
            self.assertEqual(set(schools), {"A"})
            for bad in ("B", "C", ["!=", "X"]):
                with self.assertRaises(frappe.PermissionError):
                    c._scope(bad)

    def test_regulator_cannot_manage_prices_or_read_other_school(self):
        with patch.object(c, "_scope", return_value=({"A": {}}, False)), patch.object(p, "publish") as save:
            with self.assertRaises(frappe.PermissionError):
                c.publish_guide("A", "x", 5, str(DAY), str(DAY), "文件")
            with self.assertRaises(frappe.PermissionError):
                c.withdraw_guide("A", "rate")
            save.assert_not_called()
        with patch.object(c, "_query", return_value={"rows": [dict(company="B", site="S", week="W")]}):
            with self.assertRaises(frappe.PermissionError):
                c.detail("A", "S", "W", str(DAY))

    def test_snapshot_distinguishes_revisions_and_rejects_changed_currency(self):
        week = D(company="A", name="W", docstatus=1)
        rows = [
            D(name=c._key("W", k), origin=k or "W", currency="CNY", payload=json.dumps({"P": k}))
            for k in ("", "change")
        ]
        with patch.object(c.board, "_rows", return_value=rows):
            self.assertEqual(c._frozen(week, "CNY"), {"": {"P": ""}, "change": {"P": "change"}})
            with self.assertRaises(frappe.ValidationError):
                c._frozen(week, "USD")

    def test_approval_freezes_price_and_does_not_revalue_later(self):
        doc = D(doctype=c.board.c.WEEK, name="W", company="A", week_start=DAY, week_end=DAY, docstatus=1)
        line = dict(qty="0.5", rate="4", dish="粥")
        snap = {"P": dict(day=str(DAY), meal="午餐", people=4, lines=[line], metrics={}, priced_on=str(DAY))}
        with (
            patch.object(c, "_meals", return_value=([meal()], [meal()])),
            patch.object(frappe.db, "get_value", return_value="CNY"),
            patch.object(c, "_live", return_value=snap),
            patch.object(p, "PriceBook", return_value=book()),
            patch.object(frappe, "get_doc") as store,
        ):
            c.freeze(doc)
            payload = store.call_args.args[0]
            self.assertEqual(payload["snapshot_key"], c._key("W", ""))
            store.return_value.insert.assert_called_once_with(ignore_permissions=True)
        with (
            patch.object(c, "_meals", return_value=([meal()], [meal()])),
            patch.object(c, "_frozen", return_value={"": json.loads(payload["payload"])}),
            patch.object(c, "_actual", return_value={}),
            patch.object(p, "PriceBook", return_value=book([order(rate=10,amount=20)])),
        ):
            r = c._week(doc, D(name="S"), "CNY", DAY, DAY, True)[0]
            self.assertEqual(r["planned"], 2)
            self.assertIsNone(r["used"])
            self.assertEqual(r["meals"][0]["basis"], "审核快照")

    def test_adjustment_snapshot_only_prices_revised_meal(self):
        week = D(name="W", company="A", week_start=DAY, week_end=DAY, docstatus=1)
        doc = D(doctype=c.ADJUST, name="adj", meal_week="W", docstatus=1)
        changed = D(meal(), adjustment="adj")
        with (
            patch.object(c, "_meals", return_value=([], [meal(), changed])),
            patch.object(frappe.db, "get_value", return_value="CNY"),
            patch.object(c, "_live", return_value={}) as live,
            patch.object(p, "PriceBook", return_value=book()),
            patch.object(frappe, "get_doc", side_effect=[week, Mock()]),
        ):
            c.freeze(doc)
            self.assertEqual(live.call_args.args[1], [changed])

    def test_day_requires_proof_and_stock_ledger(self):
        site = D(name="S", company="A", raw_warehouse="R", kitchen_warehouse="K")
        week = D(docstatus=1, name="W", company="A")
        day = D(
            name="D", meal_date=DAY, company="A", meal_week="W", source_warehouse="R", kitchen_warehouse="K"
        )
        proof = dict(
            actual_meals=[dict(actual_headcount=12)], stock_entries=[dict(action="耗用", name="stock")]
        )
        ledger = [D(company="A", warehouse="K", voucher_no="stock", stock_value_difference=-21)]
        with (
            patch.object(c.meal_ledger, "_week_proof", return_value=None),
            patch.object(c.meal_ledger, "_day_proof", return_value=proof) as verify,
            patch.object(c.board, "_rows", side_effect=[[day], ledger, [day], [], [day]]),
        ):
            self.assertEqual(c._actual(week, site, [], DAY, DAY)[str(DAY)]["used"], 21)
            self.assertIsNone(c._actual(week, site, [], DAY, DAY)[str(DAY)]["used"])
            verify.return_value = None
            self.assertFalse(c._actual(week, site, [], DAY, DAY))
