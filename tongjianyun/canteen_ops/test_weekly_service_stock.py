"""Regression cases for native workflow stock routing, using the real lot allocator."""
from datetime import date, timedelta
from decimal import Decimal
from unittest import TestCase
from unittest.mock import patch

import frappe

from tongjianyun.canteen_ops import weekly_service_stock as stock


class WeeklyServiceStockTests(TestCase):
    def test_date_order_expiry_and_other_week_reservations(self):
        first = date(2026, 11, 30)
        second = first + timedelta(days=1)
        site = frappe._dict(name="C", company="K", kitchen_warehouse="Kitchen")
        week = frappe._dict(name="W", raw_material_warehouse="Raw")
        item = {"item_code": "R", "stock_uom": "公斤", "planned_qty": 1}
        lot = frappe._dict(lot_key="L", receiving="A", source_type="Purchase Receipt", source="PR",
                           to_warehouse="Raw", item_code="R", quantity=2, manufactured_on=first,
                           expires_on=second, posting_date=first)
        key = ("R", "Raw")
        claims = {"own": {}, "other": {}, "managed_reservations": {}, "advance": False}
        bin_row = frappe._dict(item_code="R", actual_qty=2)
        with (
            patch.object(stock.meal_kitchen, "_effective_day", return_value=([], [item])),
            patch.object(stock.c, "locked_rows", return_value=[bin_row]),
            patch.object(stock, "build_claim_context", return_value=claims),
            patch.object(stock.inventory, "live_movements", return_value=[lot]),
            patch.object(frappe.db, "get_value", return_value="大米"),
        ):
            def check():
                return stock.readiness(week, site, {first, second}, [])

            self.assertEqual(check()[0], "全周已备齐")
            lot.expires_on = first
            status, message = check()
            self.assertEqual(status, "首日已备齐")
            self.assertIn(str(second), message)
            shortage_rows = []
            self.assertEqual(stock.readiness(week, site, {first, second}, [], shortages=shortage_rows), check())
            self.assertEqual([(r["date"], r["shortage"]) for r in shortage_rows], [(second, 1)])
            lot.expires_on = first - timedelta(days=1)
            shortage_rows = []
            status, _ = stock.readiness(week, site, {first, second}, [], shortages=shortage_rows)
            self.assertEqual(status, "待补料")
            self.assertEqual([(r["date"], r["planned"], r["issued"], r["allocated"], r["shortage"])
                              for r in shortage_rows], [(first, 1, 0, 0, 1), (second, 1, 0, 0, 1)])
            self.assertEqual(check()[0], "待补料")
            lot.expires_on = second
            claims["other"][key] = Decimal("2")
            self.assertEqual(check()[0], "待补料")
            claims["other"].clear()
            lot.posting_date = second
            self.assertEqual(check()[0], "待补料")
