from collections import defaultdict
from datetime import date
from decimal import Decimal
from unittest import TestCase
from unittest.mock import patch

import frappe

from tongjianyun import meal_purchasing
from tongjianyun.canteen_ops import purchasing


class MealSupplierQuoteTests(TestCase):
    def test_expiry_is_explicit_and_includes_the_day_of_expiry(self):
        today = date(2026, 12, 2)
        with patch.object(purchasing, "getdate", return_value=today), patch.object(frappe, "throw", side_effect=ValueError):
            self.assertEqual(purchasing.valid_quote_date("2026-12-02"), today)
            for value in (None, "", "2026-02-30", "2026-12-01"):
                with self.subTest(value=value), self.assertRaises(ValueError):
                    purchasing.valid_quote_date(value)

    def test_distinct_demand_rows_cannot_borrow_each_others_offers(self):
        quoted = frappe._dict(name="Q1", request_for_quotation="Q", material_request_item="M1", qty=2, uom="Kg")
        row = frappe._dict(item_name="小麦粉", material_request_item="M2", qty=1)
        with patch.object(meal_purchasing, "_", side_effect=str), patch.object(frappe, "throw", side_effect=ValueError):
            with self.assertRaises(ValueError):
                meal_purchasing._validate_quoted_quantity(row, quoted, defaultdict(Decimal))

    def test_a_group_offer_caps_the_sum_of_delivery_rows(self):
        quoted = frappe._dict(name="Q1", request_for_quotation="Q", qty="0.720", uom="Kg")
        row = frappe._dict(item_name="小麦粉", qty="0.240")
        totals = defaultdict(Decimal)
        with patch.object(meal_purchasing, "_", side_effect=str), patch.object(frappe, "throw", side_effect=ValueError):
            meal_purchasing._validate_quoted_quantity(row, quoted, totals)
            row.qty = "0.480"
            meal_purchasing._validate_quoted_quantity(row, quoted, totals)
            self.assertEqual(totals["Q1"], Decimal("0.720"))
            row.qty = "0.001"
            with self.assertRaises(ValueError):
                meal_purchasing._validate_quoted_quantity(row, quoted, totals)
