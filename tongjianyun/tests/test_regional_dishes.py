"""Checks for the regional, read-only school dish register."""

from datetime import date
from decimal import Decimal
from unittest import TestCase
from unittest.mock import patch

import frappe

from tongjianyun.tongjianyun_supervision import dishes as api, dish_usage as use

D = frappe._dict
DAY = date(2026, 12, 16)


def recipe(company="A", code="rice", status=1):
    return D(
        name=company + "-1",
        company=company,
        item=code,
        docstatus=status,
        is_active=1,
        is_default=1,
        quantity=2,
        modified=DAY,
        creation=DAY,
        **{api.sr.MARKER: 1},
    )


class TestDishScope(TestCase):
    def test_inspector_needs_explicit_grant(self):
        role = "监管检查员"
        grant = D(actions="read,dish_cost", assigned_role=role, jurisdiction="")
        self.assertEqual(api.directory._rights(role, grant, {}), ["read"])
        grant.actions = "read,dishes,dish_cost,edit"
        self.assertEqual(set(api.directory._rights(role, grant, {})), {"read", "dishes", "dish_cost"})
        self.assertEqual(api.directory._rights("集团管理员", grant, {}), [])

    def test_only_granted_schools(self):
        records = [
            dict(company=k, disabled=k == "D", school_name=k, area_label="", rights=rights.split())
            for k, rights in (
                ("A", "read dishes"),
                ("B", "read dishes dish_cost"),
                ("C", "read"),
                ("D", "read dishes"),
            )
        ]
        with (
            patch.object(api.directory, "_actor", return_value=("集团管理员", set("ABCD"))),
            patch.object(api.directory, "_records", return_value=(records, {})),
        ):
            schools, admin = api._scope()
            self.assertFalse(admin)
            self.assertEqual(set(schools), {"A", "B"})
            self.assertFalse(schools["A"]["cost"])
            self.assertTrue(schools["B"]["cost"])
            records.clear()
            with self.assertRaises(frappe.PermissionError):
                api.overview()

    def test_reject_company_and_recipe_substitution(self):
        with (
            patch.object(api, "_scope", return_value=({"A": {"cost": True}}, False)),
            patch.object(api.board, "_rows", return_value=[recipe("B")]) as read,
            patch.object(api, "_details") as load,
        ):
            for company, code in (("B", "B-1"), (["!=", "A"], "A-1"), ("A", ["like", "%"])):
                with self.assertRaises(frappe.PermissionError):
                    api.detail(company, code)
            read.assert_not_called()
            with self.assertRaises(frappe.PermissionError):
                api.detail("A", "B-1")
            load.assert_not_called()

    def test_no_price_read_without_independent_grant(self):
        with (
            patch.object(api.frappe, "get_all", return_value=[]),
            patch.object(api.recipe_nutrition, "recipe_values", return_value={}),
            patch.object(api, "_prices") as price,
        ):
            row = api._details(recipe(), {"cost": False}, DAY, history=False)
            self.assertIsNone(row["cost"])
            self.assertTrue(row["incomplete"])
            price.assert_not_called()

    def test_compare_checks_both_schools(self):
        scopes = {"A": {"cost": True}, "B": {"cost": False}}
        with (
            patch.object(api, "_scope", return_value=(scopes, False)),
            patch.object(api.board, "_rows", side_effect=[[recipe()], [recipe("B")]]),
            patch.object(frappe.db, "exists", return_value=True),
            patch.object(
                api, "_details", side_effect=lambda bom, rights, *a, **k: (bom.company, rights["cost"])
            ),
        ):
            self.assertEqual(api.compare("A", "A-1", "B", "B-1"), [("A", True), ("B", False)])
        with (
            patch.object(api, "_scope", return_value=({"A": {}}, False)),
            patch.object(api.board, "_rows", return_value=[recipe()]),
            patch.object(api, "_details") as load,
        ):
            with self.assertRaises(frappe.PermissionError):
                api.compare("A", "A-1", "B", "B-1")
            load.assert_not_called()

    def test_no_comparison_by_title_or_unpublished_version(self):
        for right in [recipe(), recipe("B", "other"), recipe("B", status=0)]:
            with (
                patch.object(api, "_scope", return_value=({"A": {}, "B": {}}, False)),
                patch.object(api.board, "_rows", side_effect=[[recipe()], [right]]),
                patch.object(api, "_details") as load,
            ):
                with self.assertRaises(frappe.ValidationError):
                    api.compare("A", "A-1", right.company, right.name)
                load.assert_not_called()

    def test_no_private_or_external_media(self):
        for path in (
            "/private/files/p.png",
            "https://example.org/a.jpg",
            "//a.jpg",
            "/files/../a.png",
            "/files/%2e%2e/food.png",
        ):
            self.assertFalse(api._safe_image(path))
        self.assertEqual(api._safe_image("/files/菜.png"), "/files/菜.png")


class TestDishMeasures(TestCase):
    def test_missing_is_not_zero(self):
        item = dict(amounts={"energy": 0}, estimated=["energy"])

        def energy(lines):
            return next(m for m in api._nutrition(lines) if m["key"] == "energy")

        self.assertEqual(energy([item])["value"], 0)
        self.assertEqual(energy([item])["estimated"], 1)
        self.assertIsNone(energy([item, dict(amounts={})])["value"])

    def test_weighted_stock_rate_and_missing_price(self):
        line = D(item_code="flour", stock_uom="Kg", stock_qty=4, base_net_rate=8, conversion_factor=2)
        rows = [
            line,
            D(line, stock_qty=2, base_net_rate=14),
            D(line, is_free_item=1),
            D(line, returned_qty=2),
            D(line, conversion_factor=0),
            D(line, base_net_rate=0),
        ]
        prices = api._rates(rows)
        self.assertEqual(prices, {("flour", "Kg"): Decimal("5")})
        self.assertEqual(api._cost([line], Decimal(2), prices, "CNY", DAY)["value"], 10)
        partial = api._cost([line, D(line, stock_uom="Gram")], Decimal(2), prices, "CNY", DAY)
        self.assertEqual(partial["covered"], 1)
        self.assertIsNone(partial["value"])
        self.assertIsNone(api._cost([], Decimal(2), prices, "CNY", DAY)["value"])

    def test_order_scope_and_cutoff(self):
        orders = [
            D(name="O", company="A", custom_meal_week="W"),
            D(name="X", company="B", custom_meal_week="W"),
        ]
        with patch.object(api.board, "_rows", side_effect=[orders, [D(name="W", company="A")], []]) as read:
            self.assertEqual(api._prices("A", DAY, {"flour"}), {})
            filters = read.call_args_list[0].args[1]
            self.assertEqual((filters["company"], filters["docstatus"]), ("A", 1))
            start, end = filters["transaction_date"][1]
            self.assertEqual((end, (end - start).days), (DAY, 89))
            self.assertEqual(read.call_args_list[-1].args[1]["parent"], ("in", ["O"]))


class TestDishUsage(TestCase):
    def test_confirmation_requires_valid_day(self):
        week = D(company="A", name="W", kitchen_reconciled=0)
        day = D(company="A", meal_week="W", meal_date=DAY, source_warehouse="R", kitchen_warehouse="K")
        site = D(raw_warehouse="R", kitchen_warehouse="K")
        proof = {"actual_meals": [{"meal_type": "午餐", "actual_headcount": 0}]}

        def actual(*days):
            return use._actual(week, [], days, site, set()).get(str(DAY), {}).get("午餐")

        with (
            patch.object(use.meal_ledger, "_day_proof", return_value=proof) as check,
            patch.object(use.meal_ledger, "_week_proof", return_value=None),
        ):
            self.assertIsNone(actual())
            self.assertIsNone(actual(D(day, company="B")))
            self.assertIsNone(actual(D(day, source_warehouse="WRONG")))
            self.assertEqual(actual(day), 0)
            self.assertIsNone(actual(day, day))
            week.kitchen_reconciled = 1
            self.assertIsNone(actual(day))
            week.kitchen_reconciled = 0
            check.return_value = None
            self.assertIsNone(actual(day))

    def test_adjustment_is_tied_to_its_school_and_code(self):
        bom = recipe()
        bom[use.SOURCE] = "origin"
        line = D(bom_no="portion", item_code="rice")
        for origin, expected in [(recipe(), "A-1"), (recipe("B"), None), (recipe(code="soup"), None)]:
            self.assertEqual(use._match(line, {"company": "A"}, {"portion": bom, "origin": origin}), expected)

    def test_single_meal_count_and_plan_identity(self):
        ref = dict(company="A", week="W", site="site", day=str(DAY), meal="午餐", planned=10, actual=None)
        plan = D(name="P", company="A", custom_meal_week="W", custom_meal_date=DAY, custom_meal_type="午餐")
        self.assertFalse(use._same_plan(D(plan, company="B"), ref))
        self.assertFalse(use._same_plan(D(plan, custom_meal_type="晚餐"), ref))
        line = D(parent="P", item_code="rice", bom_no="A-1", planned_qty=10)
        with (
            patch.object(use, "_plan_index", return_value={"P": ref}),
            patch.object(
                use.board, "_rows", side_effect=[[plan], [line, line, D(line, planned_qty=9)], [recipe()]]
            ),
        ):
            notes = set()
            rows = use._indoor({}, [], DAY, DAY, notes)
            self.assertEqual(len(rows), 1)
            self.assertTrue(notes)
            self.assertIsNone(rows[0]["actual"])
