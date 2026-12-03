"""Reconstruct yesterday's signed kitchen ledger without opening manufacturing forms."""
from datetime import date
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import Mock, patch

import frappe

from tongjianyun import meal_adjustments, meal_kitchen as kitchen, meal_planning


class KitchenLedgerAccessTests(TestCase):
    def setUp(self):
        self.day = SimpleNamespace(
            name="KITCHEN-WED", meal_date=date(2026, 12, 2), meal_week="WEEK",
            company="School", source_warehouse="Raw", kitchen_warehouse="Kitchen",
            owner="cook", prepared_by="cook", approved_by="reviewer", approved_at="2026-12-02 16:00",
            docstatus=1, check_permission=Mock(), has_permission=lambda action: action == "read",
            is_new=lambda: False, items=[], meals=[],
        )
        self.week = frappe._dict(name="WEEK", company="School", docstatus=1,
            week_start="2026-11-30", week_end="2026-12-04", raw_material_warehouse="Raw")
        rows = []
        for index, slot in enumerate(kitchen.SLOTS):
            count = int(index == 0)
            self.day.meals.append(frappe._dict(meal_type=slot, planned_headcount=count,
                actual_headcount=0, actual_confirmed=1, reason="临时停餐"))
            rows.append(frappe._dict(meal_date=self.day.meal_date, meal_type=slot, planned_headcount=count,
                production_plan="PLAN", recipe_hash="recipe", frozen_requirements=[
                    {"item_code": "WATER", "warehouse": "Raw", "policy": "厨房用水"}]))
        self.rows = rows
        self.plan = SimpleNamespace(name="PLAN", company="School", docstatus=1, status="Closed",
            custom_meal_week="WEEK", custom_meal_date=self.day.meal_date, custom_meal_type=kitchen.SLOTS[0],
            po_items=[frappe._dict(planned_qty=1)], has_permission=Mock(return_value=True), check_permission=Mock())
        facts = {"drafts": [], "entries": [], "totals": {}, "issues": {}, "uses": {}, "stock_ledger": []}
        self.enterContext(patch.object(kitchen, "today", return_value="2026-12-03"))
        self.enterContext(patch.object(kitchen, "_week", return_value=self.week))
        self.enterContext(patch.object(kitchen, "_ledger", return_value=facts))
        self.enterContext(patch.object(kitchen, "_carry_confirmation", return_value=(False, "", False, {})))
        self.enterContext(patch.object(kitchen, "_day_plans", return_value=[self.plan]))
        self.enterContext(patch.object(meal_adjustments, "get_effective_meals", return_value=rows))
        self.enterContext(patch.object(meal_planning, "_recipe_signature", return_value="recipe"))
        self.enterContext(patch.object(frappe, "get_cached_doc", return_value=frappe._dict(
            company="School", disabled=0, is_group=0, custom_meal_procurement_policy="厨房用水")))
        self.enterContext(patch.object(frappe, "get_doc", side_effect=lambda dt, *args, **kw:
            self.day if dt == "Meal Kitchen Day" else self.plan))
        self.enterContext(patch.object(frappe, "get_roles", return_value=["Stock Manager"]))
        self.can_read = self.enterContext(patch.object(frappe, "has_permission", return_value=True))
        # Freeze the independently approved day with the original reader's permissions.
        proof = kitchen._day_execution(self.day)
        proof["closed_plans"] = [self.plan.name]
        proof["ledger_hash"] = kitchen._hash(proof)
        self.day.execution_snapshot = proof
        self.can_read.return_value = False
        self.plan.has_permission.return_value = False
        self.plan.check_permission.side_effect = frappe.PermissionError("Production Plan")

    def test_read_next_opening_without_native_plan_permissions(self):
        thursday = frappe._dict(company="School", kitchen_warehouse="Kitchen", meal_date=date(2026, 12, 3))
        with patch.object(frappe.db, "sql", return_value=[frappe._dict(name=self.day.name)]) as query:
            sources, previous = kitchen._opening_sources(thursday)
        self.assertEqual(query.call_args.args[1], ("School", "Kitchen", thursday.meal_date))
        self.assertIn("meal_date<%s", query.call_args.args[0])
        self.assertEqual(sources, [])
        self.assertEqual(previous, {"day_name": self.day.name, "ledger_hash": self.day.execution_snapshot["ledger_hash"]})
        with self.assertRaises(frappe.PermissionError):
            kitchen._effective_day(self.week, self.day.meal_date)

    def test_reverification_rejects_changed_plan_or_frozen_evidence(self):
        for field, value in (("company", "Other school"), ("custom_meal_week", "Other week"),
                             ("custom_meal_date", date(2026, 12, 1)), ("custom_meal_type", kitchen.SLOTS[1])):
            with self.subTest(field=field), patch.object(self.plan, field, value):
                with self.assertRaises(frappe.ValidationError):
                    kitchen._verified_day(self.day)
        with patch.object(self.day, "approved_by", self.day.owner):
            with self.assertRaises(frappe.ValidationError):
                kitchen._verified_day(self.day)
        with patch.object(self.plan, "status", "Open"):
            with self.assertRaises(frappe.ValidationError):
                kitchen._verified_day(self.day)
        self.day.execution_snapshot["ledger_hash"] = "invalid"
        with self.assertRaises(frappe.ValidationError):
            kitchen._verified_day(self.day)

    def test_verification_is_limited_to_the_authorized_day_and_operation(self):
        day, week = self.day, self.week

        def can_verify():
            return kitchen._can_verify_kitchen_source(day, week, day.meal_date)

        self.assertTrue(can_verify())
        for field, value in (("meal_week", "Other week"), ("company", "Elsewhere"),
                             ("execution_snapshot", None), ("approved_at", None), ("approved_by", day.owner)):
            with self.subTest(field=field), patch.object(day, field, value):
                self.assertFalse(can_verify())
        self.assertFalse(kitchen._can_verify_kitchen_source(day, week, date(2026, 12, 3)))
        with patch.object(day, "has_permission", return_value=False):
            self.assertFalse(can_verify())
        with patch.object(frappe, "get_roles", return_value=["Supplier"]):
            self.assertFalse(can_verify())
        with patch.object(day, "docstatus", 2):
            self.assertFalse(can_verify())
        with patch.object(day, "docstatus", 0):
            self.assertFalse(can_verify())
            with patch.object(day, "has_permission", side_effect=lambda action: action == "write"):
                self.assertTrue(can_verify())
            with patch.object(day, "name", None), patch.object(day, "has_permission", side_effect=lambda action: action == "create"):
                self.assertTrue(can_verify())
