from unittest import TestCase
from unittest.mock import patch

import frappe

from tongjianyun import meal_planning, weekly_menu_editor as editor


class TestMealPlanSources(TestCase):
    def test_only_independent_managed_meals_skip_sales_order_validation(self):
        checked = []

        class NativePlan(frappe._dict):
            def validate_sales_orders(self, sales_order=None):
                checked.append(sales_order)
                return "validated"

        class Plan(editor.MealMenuDraftPlan, NativePlan):
            pass

        plan = Plan(custom_is_meal_plan=1, custom_meal_week="W", po_items=[])
        self.assertEqual(plan.validate_sales_orders(), "validated")
        with meal_planning._managed():
            self.assertIsNone(plan.validate_sales_orders())
            self.assertEqual(plan.validate_sales_orders("SO-1"), "validated")
            for change in ({"custom_is_meal_plan": 0}, {"custom_meal_week": ""},
                           {"get_items_from": "Sales Order"}, {"sales_orders": [frappe._dict(sales_order="SO-2")]},
                           {"po_items": [frappe._dict(sales_order="SO-3")]}):
                with self.subTest(change=change), patch.dict(plan, change):
                    self.assertEqual(plan.validate_sales_orders(), "validated")
        self.assertEqual(len(checked), 7)

    def test_catalog_uses_read_rights_for_full_recipe_details(self):
        for rights, expected in [
            ({"read": 1}, None),
            ({"select": 1}, {"name": ["in", ["shared"]]}),
            ({"read": 1, "if_owner": {"read": 0}}, {"owner": frappe.session.user, "name": ["in", ["shared"]]}),
        ]:
            with self.subTest(rights=rights), patch.object(editor, "get_role_permissions", return_value=rights), \
                    patch.object(frappe.share, "get_shared", return_value=["shared"]):
                self.assertEqual(editor._catalog_read_scope("Item"), expected)
