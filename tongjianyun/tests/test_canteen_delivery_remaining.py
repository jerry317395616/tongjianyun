from datetime import date
from decimal import Decimal
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import patch

import frappe

from tongjianyun.canteen_ops import purchasing


class RemainingDeliveryTests(TestCase):
    def test_completed_and_in_transit_batches_share_an_order(self):
        earlier = frappe._dict(name="FLOUR-1", item_code="flour", qty=0.24, received_qty=0.24,
                               schedule_date=date(2026, 12, 2))
        later = frappe._dict(name="FLOUR-2", item_code="flour", qty=0.48, received_qty=0.45,
                             schedule_date=date(2026, 12, 3))
        in_transit = frappe._dict(order_item=later.name, quantity=0.01)
        order = SimpleNamespace(name="order", items=[earlier, later])
        with patch.object(frappe, "get_all", side_effect=[["arrived", "dispatched"], ["arrived"], [in_transit]]):
            remaining = list(purchasing.remaining_delivery_items(order))
        self.assertEqual(remaining, [(later, Decimal("0.02"))])
        self.assertEqual(purchasing.first_delivery_date(remaining, earlier.schedule_date), later.schedule_date)

    def test_later_draft_does_not_hide_shortage_or_duplicate_reserved_lines(self):
        a = frappe._dict(name="eggs-24", item_code="eggs", schedule_date="2026-12-24")
        b = frappe._dict(name="eggs-25", item_code="eggs", schedule_date="2026-12-25")
        due = [(b, Decimal("3")), (a, Decimal("0.105"))]
        lots = [frappe._dict(parent="D25", order_item=b.name, quantity=q) for q in ("1", "2")]
        with patch.object(frappe, "get_all", return_value=lots):
            self.assertEqual(purchasing.dispatch_balance(due, None, ["D25"]), (None, [(a, Decimal("0.105"))]))
            lots.append(frappe._dict(parent="D24", order_item=a.name, quantity="0.005"))
            self.assertEqual(purchasing.dispatch_balance(due, None, ["D25", "D24"]), (None, [(a, Decimal("0.100"))]))
            lots.append(frappe._dict(parent="D24", order_item=a.name, quantity="0.1"))
            self.assertEqual(purchasing.dispatch_balance(due, None, ["D25", "D24"]), ("D24", []))

    def test_refused_batches_free_the_demand(self):
        with patch.object(frappe, "get_all", return_value=[]) as find:
            self.assertEqual(purchasing.delivery_drafts("PO1"), [])
            self.assertEqual(find.call_args.kwargs["filters"], {
                "purchase_order": "PO1", "docstatus": 0, "progress": ("!=", "拒接")})

    def test_earlier_shortage_has_priority_in_weekly_progress(self):
        from tongjianyun.canteen_ops.supplier_progress import route_deliveries
        group = dict(
            supplier="演练供应商",
            orders=[dict(name="PO", remaining=3, next_day="2026-12-24")],
            batches=[dict(name="D25", order="PO", received=False, arrived=False,
                          planned="2026-12-25", status="已接单")],
        )
        self.assertEqual([r["ref"] for r in route_deliveries([group])], ["PO", "D25"])
        group["orders"][0]["next_day"] = "2026-12-26"
        self.assertEqual([r["ref"] for r in route_deliveries([group])], ["D25"])

    def test_legacy_item_without_a_schedule_date_uses_order_date(self):
        order_date = date(2026, 12, 2)
        remaining = [(frappe._dict(schedule_date=None), Decimal("1"))]
        self.assertEqual(purchasing.first_delivery_date(remaining, order_date), order_date)
