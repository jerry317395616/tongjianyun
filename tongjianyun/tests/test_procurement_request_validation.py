from datetime import date
from decimal import Decimal
from unittest import TestCase
from unittest.mock import patch

import frappe
from tongjianyun import meal_procurement as procurement


class ProcurementRequestValidationTests(TestCase):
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
