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

    def test_legacy_item_without_a_schedule_date_uses_order_date(self):
        order_date = date(2026, 12, 2)
        remaining = [(frappe._dict(schedule_date=None), Decimal("1"))]
        self.assertEqual(purchasing.first_delivery_date(remaining, order_date), order_date)
