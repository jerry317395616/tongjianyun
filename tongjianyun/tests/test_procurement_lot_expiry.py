from datetime import date, timedelta
from decimal import Decimal
from unittest import TestCase
from unittest.mock import patch

import frappe

from tongjianyun import meal_procurement as procurement
from tongjianyun.canteen_ops import inventory

AS_OF = date(2026, 12, 26)
MONDAY = date(2026, 12, 28)
TUESDAY = MONDAY + timedelta(days=1)
KEY = ("rice", "raw")


def receipt(lot, qty, expiry=TUESDAY, warehouse="raw", posted=AS_OF):
	return frappe._dict(
		item_code="rice", lot_key=lot, receiving="RCV-" + lot, quantity=qty,
		source_type=inventory.RECEIPT, posting_date=posted, to_warehouse=warehouse,
		manufactured_on=date(2026, 12, 20), expires_on=expiry,
	)


class ProcurementLotExpiryTests(TestCase):
	def setUp(self):
		self.enterContext(patch.object(procurement, "_", side_effect=str))
		self.enterContext(patch.object(procurement, "_quantity_precision", return_value=3))
		item = frappe._dict(
			name="rice", item_name="大米", stock_uom="Kg", is_purchase_item=1,
			custom_meal_procurement_policy=procurement.POLICY_PURCHASE,
		)
		self.context = dict(
			items={"rice": item}, bins={KEY: frappe._dict(actual_qty=10)},
			purchase_orders=[], requests=[], prices=[], whole_uoms={},
		)

	def allocate(self, *quantities):
		demands = [
			dict(meal_date=MONDAY + timedelta(days=i), meal_type="午餐", production_plan=f"P{i}",
			     headcount=30, native=dict(item_code="rice", warehouse="raw", required_bom_qty=qty))
			for i, qty in enumerate(quantities)
		]
		rows, _, blockers = procurement._allocate({}, demands, self.context, as_of=AS_OF)
		self.assertEqual(blockers, [])
		return [r["public"] for r in rows]

	def test_expired_now_or_before_service_and_untraceable_stock_do_not_reduce_purchase(self):
		for moves in ([], [receipt("old", 10, date(2026, 12, 25))], [receipt("soon", 10, date(2026, 12, 27))],
		              [receipt("elsewhere", 10, warehouse="other")]):
			with self.subTest(moves=moves):
				self.context["lot_movements"] = moves
				row, = self.allocate("0.765")
				self.assertEqual((row["allocated_stock_qty"], row["purchase_qty"]), ("0", "0.765"))

	def test_consumed_quantity_cannot_be_allocated_again(self):
		lot = receipt("used", 4)
		used = frappe._dict(lot, source_type=inventory.STOCK, from_warehouse="raw", to_warehouse=None, quantity=3)
		self.context["lot_movements"] = [lot, used]
		row, = self.allocate(4)
		self.assertEqual((row["allocated_stock_qty"], row["purchase_qty"]), ("1", "3"))

	def test_supplement_requires_verified_original_entry_and_trace(self):
		lot = frappe._dict(receipt("sup", 3), receiving=None, source_type=inventory.STOCK,
		                   source="IN", supplement="IN", lot_source="补录核验", receipt_trace_no="SUP-1")
		for changes, expected in [({}, "3"), ({"source": "OTHER"}, "0"), ({"receipt_trace_no": None}, "0"),
		                          ({"from_warehouse": "kitchen"}, "0"), ({"expires_on": AS_OF}, "0")]:
			with self.subTest(changes=changes):
				self.context["lot_movements"] = [frappe._dict(lot, **changes)]
				self.assertEqual(self.allocate(5)[0]["allocated_stock_qty"], expected)

	def test_fefo_includes_expiry_day_and_rebuilds_balances_for_each_preview(self):
		self.context["lot_movements"] = [receipt("A", 3), receipt("Z", 2, MONDAY)]
		rows = self.allocate(2, 4)
		self.assertEqual([(r["allocated_stock_qty"], r["purchase_qty"]) for r in rows], [("2", "0"), ("3", "1")])
		self.assertEqual(self.allocate(2, 4), rows)

	def test_receipt_becomes_available_only_on_posting_date(self):
		self.context["lot_movements"] = [receipt("future", 2, posted=TUESDAY)]
		self.assertEqual([r["purchase_qty"] for r in self.allocate(2, 2)], ["2", "0"])

	def test_lots_cannot_override_bin_reservations_or_other_weeks_claims(self):
		self.context["lot_movements"] = [receipt("A", 10)]
		self.context["bins"][KEY].reserved_qty = 2
		self.assertEqual(self.allocate(10)[0]["allocated_stock_qty"], "8")
		self.context["claims"] = dict(
			own={KEY: Decimal(2)}, other={KEY: Decimal(5)}, managed_reservations={}, advance=False,
		)
		row, = self.allocate(10)
		self.assertEqual((row["allocated_owned_stock_qty"], row["new_physical_claim_qty"], row["purchase_qty"]),
		                 ("2", "1", "7"))

	def test_legacy_context_keeps_bin_allocation_without_lot_tracking(self):
		self.assertEqual(self.allocate(12)[0]["purchase_qty"], "2")
		self.context["lot_movements"] = None
		self.assertEqual(self.allocate(12)[0]["purchase_qty"], "2")
