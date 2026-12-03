from datetime import date
from decimal import Decimal
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import Mock, patch

import frappe
from tongjianyun import meal_procurement as procurement


class ProcurementRequestValidationTests(TestCase):
	def test_business_admin_purchase_review_is_company_scoped_and_independent(self):
		from tongjianyun import meal_purchasing as purchasing

		week = frappe._dict(company="园所")
		with patch.object(frappe, "get_roles", return_value=[purchasing.BUSINESS_ADMIN]), \
			patch.object(purchasing, "can_manage", side_effect=lambda company, user: company == week.company), \
			patch.object(frappe, "session", SimpleNamespace(user="reviewer")), \
			patch.object(purchasing, "_request_scope", return_value=(week, {})), \
			patch.object(purchasing, "_original_creator", return_value="reviewer"), \
			patch.object(purchasing, "_", side_effect=str), patch.object(frappe, "throw", side_effect=ValueError) as reject:
			self.assertTrue(purchasing._can_review(week.company, "reviewer"))
			self.assertFalse(purchasing._can_review("另一园", "reviewer"))
			self.assertFalse(purchasing._can_review(None))
			with self.assertRaises(ValueError):
				purchasing.before_submit_material_request(frappe._dict())
			self.assertIn("different authorized purchaser", reject.call_args.args[0])

	def test_reopening_purchase_uses_only_serving_plans_as_sources(self):
		week = frappe._dict(company="园所", meals=[
			frappe._dict(production_plan="breakfast", service_suspended=0),
			frappe._dict(production_plan="dinner", service_suspended=1),
		])
		source = frappe._dict(name="ingredient", item_code="flour")
		plans = {name: frappe._dict(mr_items=[source]) for name in procurement._serving_plan_names(week)}
		row = frappe._dict(production_plan="breakfast", material_request_plan_item=source.name, item_code="flour")
		request = frappe._dict(company=week.company, material_request_type="Purchase", items=[row])
		procurement._verify_existing_request(week, request, plans)
		with patch.dict(row, production_plan="dinner"), patch.object(procurement, "_", side_effect=str), \
			patch.object(frappe, "throw", side_effect=ValueError), self.assertRaises(ValueError):
			procurement._verify_existing_request(week, request, plans)

	def test_operator_access_is_limited_to_submitted_source_of_matching_week_and_meal(self):
		meal = frappe._dict(production_plan="P", meal_type="午餐", meal_date="2026-12-01")
		week = frappe._dict(name="W", company="园所")
		plan = frappe._dict(name="P", company=week.company, docstatus=1, custom_meal_week="W",
			custom_meal_date=meal.meal_date, custom_meal_type=meal.meal_type, check_permission=Mock())
		procurement._check_meal_source(week, meal, plan, "read", True)
		plan.check_permission.assert_not_called()
		for field, changed in (("name", "P2"), ("company", "另一园"), ("docstatus", 0),
				("custom_meal_week", "W2"), ("custom_meal_type", "早点"), ("custom_meal_date", "2026-12-02")):
			with self.subTest(field=field), patch.dict(plan, {field: changed}), \
				patch.object(procurement, "_", side_effect=str), \
				patch.object(frappe, "throw", side_effect=frappe.PermissionError), self.assertRaises(frappe.PermissionError):
				procurement._check_meal_source(week, meal, plan, "read", True)
		procurement._check_meal_source(week, meal, plan, "write", False)
		plan.check_permission.assert_called_once_with("write")

	def test_approved_quantity_keeps_its_precision_and_checks_the_native_source(self):
		source = frappe._dict(item_code="R", warehouse="W", uom="Kg", quantity=1, required_bom_qty=0.108,
			from_bom="B", main_item_code="D")
		plan = frappe._dict(mr_items=[source], for_warehouse="W")
		meal = frappe._dict(meal_type="午餐", meal_date="2026-12-01")
		row = dict(item_code="R", warehouse="W", purchase_uom="Kg", purchase_qty="1",
			required_qty="0.10799999999999998", meal_date=meal.meal_date, meal_type=meal.meal_type)
		with patch("tongjianyun.meal_planning._recipe_signature", return_value="hash"), \
				patch.object(procurement, "_", side_effect=str), patch.object(frappe, "throw", side_effect=ValueError):
			native = procurement._approved_ingredient_rows(plan, meal, [row], "hash")
			self.assertEqual(native[0]["required_bom_qty"], row["required_qty"])
			self.assertEqual(native[0]["from_bom"], "B")
			for change in ({"purchase_qty": "2"}, {"required_qty": "0.2"}, {"warehouse": "Other"},
					{"item_code": "X"}, {"purchase_uom": "Box"}):
				with self.subTest(change=change), self.assertRaises(ValueError):
					procurement._approved_ingredient_rows(plan, meal, [dict(row, **change)], "hash")
			with self.assertRaises(ValueError):
				procurement._approved_ingredient_rows(plan, meal, [row], "previous")
			with self.assertRaises(ValueError):
				procurement._approved_ingredient_rows(plan, meal, [], "hash")

	def test_compare_quantities_at_native_storage_precision(self):
		for saved, calculated in (
			("0.108", "0.10799999999999998"),
			("0.084", "0.08399999999999999"),
			("1.32", "1.3199999999999998"),
			("0.123456789", "0.1234567885"),
			("-0.123456789", "-0.1234567885"),
		):
			with self.subTest(saved=saved, calculated=calculated):
				self.assertTrue(procurement.plan_quantity_matches(saved, calculated))
				self.assertFalse(procurement.plan_quantity_matches(Decimal(saved) + Decimal("1e-9"), calculated))

	def test_mismatch_identifies_meal_item_and_field_in_its_own_unit(self):
		source = frappe._dict(item_code="BEAN", warehouse="STORE", uom="Box", quantity=2,
		                      required_bom_qty=0.108, requested_qty=0)
		plan = frappe._dict(docstatus=1, mr_items=[source])
		public = dict(production_plan="PLAN", meal_type="午餐", meal_date="2026-11-30",
		              item_name="豆油", purchase_qty="2", required_qty="0.10799999999999998",
		              status="purchase", stock_uom="Kg", purchase_uom="Box")
		rows = [dict(public=public, native=source)]
		self.assertEqual(procurement._find_source_rows({"PLAN": plan}, rows), [(public, source)])
		for field, different, label, saved, expected, unit in (
			("quantity", 3, "Purchase quantity", "3", "2", "Box"),
			("required_bom_qty", 0.108000001, "Ingredient requirement", "0.108000001", "0.108", "Kg"),
		):
			with self.subTest(field=field), patch.object(procurement, "_", side_effect=str), \
				patch.object(frappe, "throw", side_effect=ValueError) as fail:
				with patch.dict(source, {field: different}), self.assertRaises(ValueError):
					procurement._find_source_rows({"PLAN": plan}, rows)
				message = fail.call_args.args[0]
				for value in ("2026-11-30", "午餐", "豆油", label, f"{saved} {unit}", f"{expected} {unit}"):
					self.assertIn(value, message)

	def test_request_scope_includes_today_and_counts_only_positive_purchase_rows(self):
		def row(day, qty="1", status="purchase"):
			return dict(meal_date=day, purchase_qty=qty, status=status)

		today = date(2026, 12, 1)
		current = [row("2026-12-01"), row("2026-12-02"), row("2026-11-29", qty="0"),
		           row("2026-11-28", status="kitchen_water")]
		self.assertEqual(procurement._request_date_scope(current, today)["expired_count"], 0)
		past = [row("2026-11-30")] * 2
		scope = procurement._request_date_scope(current + past, today)
		self.assertEqual(scope, dict(cutoff="2026-12-01", eligible_count=2, expired_count=2,
			first_date="2026-12-01", last_date="2026-12-02", expired_dates=["2026-11-30"]))
		self.assertEqual(procurement._request_date_scope(past, today)["eligible_count"], 0)
		self.assertIsNone(procurement._request_date_scope([], today)["first_date"])

	def test_a_skipped_purchase_cannot_supply_a_later_meal_from_pack_rounding(self):
		today = date(2026, 12, 1)
		week = frappe._dict(name="W", company="园", week_start="2026-11-30", week_end="2026-12-04")
		native = dict(item_code="X", warehouse="STORE", required_bom_qty=1)
		demands = [dict(meal_date=d, meal_type="午餐", production_plan=d, native=native, headcount=1)
		           for d in ("2026-11-30", "2026-12-01")]
		item = frappe._dict(name="X", item_name="大米", stock_uom="Kg", purchase_uom="Box",
		                    uoms=[frappe._dict(uom="Box", conversion_factor=2)], is_purchase_item=1,
		                    custom_meal_procurement_policy=procurement.POLICY_PURCHASE)
		context = dict(items={"X": item}, bins={}, purchase_orders=[], requests=[], prices=[], whole_uoms={"Box": True})
		with (
			patch.object(procurement, "_", side_effect=str),
			patch.object(procurement, "_native_demands", return_value=({}, demands, [])),
			patch.object(procurement, "_load_context", return_value=context),
			patch.object(procurement, "_quantity_precision", return_value=3),
		):
			_, _, _, preview = procurement._compute(week, request_date=today)
		self.assertEqual([row["purchase_qty"] for row in preview["rows"]], ["1", "0"])
		self.assertEqual(preview["totals"]["blocked_count"], 1)
		self.assertIn("2026-12-01 午餐", preview["blockers"][0])
