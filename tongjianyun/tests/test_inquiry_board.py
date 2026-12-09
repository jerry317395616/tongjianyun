from unittest import TestCase

import frappe

from tongjianyun.canteen_ops.inquiry_board import basket


class InquiryComparisonTests(TestCase):
    def setUp(self):
        self.item = frappe._dict(name="rfq-1", item_code="CARROT", stock_qty=6, stock_uom="Kg",
                                 material_request_item="mr-1")
        self.bid = frappe._dict(item_code="CARROT", stock_qty=6, stock_uom="Kg", base_net_rate=12,
                                conversion_factor=3, request_for_quotation_item="rfq-1")

    def test_normalizes_case_price_to_the_requested_stock_quantity(self):
        self.assertEqual(basket([self.item], [self.bid]), ({"rfq-1": 4}, 24))

    def test_partial_quantity_duplicate_and_mismatched_units_are_not_ranked(self):
        for changes in ({"stock_qty": 5}, {"stock_uom": "Box"}, {"item_code": "APPLE"}):
            with self.subTest(changes=changes):
                self.assertIsNone(basket([self.item], [frappe._dict(self.bid, **changes)])[1])
        self.assertIsNone(basket([self.item], [self.bid, self.bid])[1])

    def test_legacy_source_fallback_requires_a_unique_line(self):
        bid = frappe._dict(self.bid, request_for_quotation_item=None, material_request_item="mr-1")
        self.assertEqual(basket([self.item], [bid])[1], 24)
        self.assertIsNone(basket([self.item, frappe._dict(self.item, name="rfq-2")], [bid])[1])

    def test_explicit_free_offer_is_distinct_from_missing_price(self):
        self.assertEqual(basket([self.item], [frappe._dict(self.bid, base_net_rate=0)])[1], 0)
        self.assertIsNone(basket([self.item], [frappe._dict(self.bid, base_net_rate=None)])[1])
