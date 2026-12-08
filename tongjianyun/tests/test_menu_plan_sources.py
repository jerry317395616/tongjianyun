from contextlib import nullcontext
from datetime import date
from unittest import TestCase
from unittest.mock import Mock, patch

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


    def test_copy_meal_preserves_target_headcount_and_rejects_occupied_or_stopped_slots(self):
        monday = date(2026, 12, 7)
        source = frappe._dict(meal_date=str(monday), meal_type="早餐", service_suspended=0, menu="蒸蛋")
        target = frappe._dict(meal_date=str(monday), meal_type="午餐", service_suspended=0, menu=None,
                              base_student_count=32, excluded_count=2)
        week = frappe._dict(name="WEEK", company="本园", week_start=monday, modified="current",
                            meals=[source, target], save=Mock(), revision=2)
        source_plan = frappe._dict(name="SOURCE", docstatus=0)
        target_plan = frappe._dict(name="TARGET", docstatus=0, po_items=[], check_permission=Mock())
        standard = [frappe._dict(bom_no="STANDARD-BOM")]
        bound = lambda _week, meal: source_plan if meal is source else target_plan

        with (
            patch.object(editor, "_meal_lock", return_value=nullcontext()),
            patch.object(editor, "_editable_week", return_value=week),
            patch.object(editor, "scheduled_dates", return_value={monday}),
            patch.object(meal_planning, "draft_start", return_value=monday),
            patch.object(meal_planning, "_bound_plan", side_effect=bound),
            patch.object(editor, "_copy_menu", return_value=(frappe._dict(po_items=standard), 0)) as copy_menu,
            patch.object(editor, "_dish_rows", return_value=standard) as dish_rows,
            patch.object(editor, "_write_menu") as write,
        ):
            args = (week.name, str(monday), "早餐", str(monday), "午餐")
            self.assertEqual(editor.copy_meal(*args, "current")["count"], 1)
            copy_menu.assert_called_once_with(source_plan.name, week.company)
            dish_rows.assert_called_once_with(week, target_plan, ["STANDARD-BOM"])
            write.assert_called_once_with(week, target, target_plan, standard, monday, "午餐", 30)
            week.save.assert_called_once()
            self.assertEqual(week.revision, 3)
            self.assertEqual(target.excluded_count, 2)

            with self.assertRaisesRegex(frappe.ValidationError, "更新或已送审"):
                editor.copy_meal(*args, "earlier")
            for change in ({"menu": "青菜"}, {"service_suspended": 1}):
                with self.subTest(change=change), patch.dict(target, change):
                    with self.assertRaisesRegex(frappe.ValidationError, "尚未编排"):
                        editor.copy_meal(*args, "current")
            week.save.assert_called_once()


    def test_edit_dish_preserves_adjusted_recipes_and_rejects_stale_writes(self):
        day = date(2026, 12, 8)
        week = frappe._dict(name="WEEK", modified="current", save=Mock(), revision=2)
        meal = frappe._dict(base_student_count=32, excluded_count=2, adjustment_reason="外出 2 人",
                           custom_tjy_recommendation="自动推荐")
        adjusted = frappe._dict(bom_no="ADJUSTED", item_code="A")
        dish = frappe._dict(bom_no="STANDARD", item_code="B")
        plan = frappe._dict(po_items=[adjusted])
        with (
            patch.object(editor, "_meal_lock", return_value=nullcontext()),
            patch.object(editor, "_editable_week", return_value=week),
            patch.object(editor, "_draft_meal", return_value=(day, meal, plan)) as draft,
            patch.object(editor, "_dish_rows", return_value=[dish]) as validate,
            patch("tongjianyun.weekly_menu_checks.exclude_restricted", return_value={}),
            patch.object(editor, "_write_menu") as write,
        ):
            args = (week.name, str(day), "午餐")
            self.assertEqual(editor.edit_dish(*args, "current", dish.bom_no, "add"), {"changed": True})
            draft.assert_called_once_with(week, str(day), "午餐")
            validate.assert_called_once_with(week, plan, [dish.bom_no])
            write.assert_called_once_with(week, meal, plan, [adjusted, dish], day, "午餐", 30)
            self.assertEqual(meal.excluded_count, 2)
            self.assertIsNone(meal.custom_tjy_recommendation)
            self.assertEqual(week.revision, 3)

            plan.po_items.append(dish)
            self.assertEqual(editor.edit_dish(*args, "current", dish.bom_no, "add"), {"changed": False})
            self.assertEqual(editor.edit_dish(*args, "current", "UNRELATED", "remove"), {"changed": False})
            with self.assertRaisesRegex(frappe.ValidationError, "其他操作更新"):
                editor.edit_dish(*args, "stale", dish.bom_no, "remove")
            with patch.dict(meal, service_suspended=1):
                with self.assertRaisesRegex(frappe.ValidationError, "本餐已停供"):
                    editor.edit_dish(*args, "current", dish.bom_no, "remove")
            week.save.assert_called_once()

            self.assertEqual(editor.edit_dish(*args, "current", dish.bom_no, "remove"), {"changed": True})
            write.assert_called_with(week, meal, plan, [adjusted], day, "午餐", 30)
