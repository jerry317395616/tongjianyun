"""School-scoped mobile navigation and date windows. No site records required."""

from datetime import date
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import patch

import frappe
from tongjianyun.canteen_ops import term_schedule
from tongjianyun.tongjianyun_cockpit import business
from tongjianyun.tongjianyun_mobile import api, stock


class MobileFollowupTests(TestCase):
    def setUp(self):
        day = date(2026, 12, 26)
        self.ctx = frappe._dict(
            co="S", id="C", day=day, today=day, site=frappe._dict(company="S", name="C"),
            stores={"W": "W"}, filters={"company": "S", "canteen": "C"},
            actions={"orders": "采购订单"}, now="2026-12-26 08:00:00",
        )

    def test_history_preserves_permissions_and_store_scope(self):
        def document(_, key):
            item = frappe._dict(item_code="F", warehouse="W" if key == "one" else "elsewhere")
            return SimpleNamespace(doctype="Purchase Order", items=[item])
        headers = [frappe._dict(name=k, transaction_date=self.ctx.day) for k in ("one", "two")]
        with (patch.object(frappe, "get_list", return_value=headers) as query,
              patch.object(frappe, "get_doc", side_effect=document),
              patch.object(business, "kitchens", return_value={})):
            result = api.view(self.ctx, "orders", "history30")
            self.assertEqual([row["id"] for row in result["rows"]], ["one"])
            self.assertEqual(result["order_start"], "2026-11-27")
            self.assertEqual(query.call_count, 1)
            self.assertEqual(query.call_args.kwargs["filters"], {
                "company": "S", "transaction_date": ["between", [date(2026, 11, 27), self.ctx.day]],
            })

    def test_today_keeps_open_orders_and_rejects_unknown_window(self):
        with (patch.object(frappe, "get_list", return_value=[]) as query,
              patch.object(business, "kitchens", return_value={}),
              patch.object(frappe, "throw", side_effect=frappe.ValidationError)):
            stock.orders(self.ctx)
            self.assertEqual(query.call_args_list[0].kwargs["filters"]["transaction_date"], self.ctx.day)
            self.assertEqual(query.call_args_list[1].kwargs["filters"]["per_received"], ["<", 100])
            with self.assertRaises(frappe.ValidationError):
                api.view(self.ctx, "orders", "all")
            self.assertEqual(query.call_count, 2)

    def test_candidate_is_a_read_link_only_and_requires_access_to_issue(self):
        row = dict(day="2026-12-22", key="req1", version="v", state="已审核", stock=False,
                   stock_status="待核对补录", values={"库房": "W"}, candidate="SE-1")
        self.ctx.actions = {"dispatch": "出库办理"}
        with patch.object(api.registers, "records", return_value=[row]):
            self.assertFalse(api.entries(self.ctx, "dispatch")[0]["review_issue"])
            self.ctx.actions["issue"] = "出库申请"
            held, = api.entries(self.ctx, "dispatch")
            self.assertTrue(held["review_issue"])
            self.assertEqual(held["actions"], [])
            self.assertNotIn("candidate", held)
            del row["candidate"]
            self.assertFalse(api.entries(self.ctx, "dispatch")[0]["review_issue"])

    def test_nonservice_day_keeps_safety_duty_and_does_not_assume_weekend_closure(self):
        self.ctx.actions = {"daily": "日管控", "weekly": "周排查"}
        with (patch.object(frappe, "has_permission", return_value=True),
              patch.object(frappe.db, "exists", return_value=False),
              patch.object(term_schedule, "off_service_day", return_value=True) as check):
            tasks = api.pending(self.ctx)
            check.assert_called_once_with(self.ctx.site, self.ctx.day)
            self.assertEqual([t["title"] for t in tasks], ["日管控待核对", "周排查待核对"])
            self.assertTrue(all(t["day"] == "2026-12-26" and t["duty"] == "食品安全员" for t in tasks))
            check.return_value = False
            self.assertEqual([t["title"] for t in api.pending(self.ctx)], ["日管控待填报", "周排查待填报"])
