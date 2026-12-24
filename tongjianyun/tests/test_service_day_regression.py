"""Cross-role regression cases for daily service and price comparison."""
from datetime import date
from unittest import TestCase
from unittest.mock import Mock, patch
import json

import frappe

from tongjianyun.canteen_ops.kitchen_day_board import meal_state
from tongjianyun.canteen_ops.kitchen_station import suggest_issue
from tongjianyun.tongjianyun_supervision.meal_cost import _reprice, _estimate_missing, _meal
from tongjianyun.canteen_ops import reports, service_flow
from tongjianyun.tongjianyun_mobile import access as mobile


class ServiceFlowTests(TestCase):
    def setUp(self):
        self.counts = dict(enrolled=30, present=29, expected=29, leave=1)
        self.meal = frappe._dict(planned_headcount=30, actual_headcount=29, actual_confirmed=1,
                                 reason="整日请假 1 人，按当日点名实供", meal_type="早餐")
        self.meals = [dict(forecast=self.counts, planned=30, actual=None, suspended=False)]
        self.item = dict(can_issue=True, planned_qty="3.001", opening_qty="0.1", issued_qty="0.2",
                         suggested_issue_qty="2.701", stock_uom="Kg")
        self.ledger = dict(can_draft=True, drafts=False, rows=[self.item])

    def test_exact_leave_with_complete_roll_call(self):
        state = meal_state([self.meal], [], 1, self.counts)
        self.assertEqual(state["service"], "正常供餐")
        self.assertIn("请假 1 人", state["attendance_note"])
        self.assertEqual((state["planned"], state["actual"]), (30, 29))

    def test_attendance_counts_not_a_specific_comment_template(self):
        other = frappe._dict(actual_confirmed=0, planned_headcount=30, meal_type="午餐")
        for note in ("【青禾演练】整日请假1人，点名29人", "实到 29 人， 请假1人", "按点名实供", ""):
            self.meal.reason = note
            self.assertEqual(meal_state([self.meal, other], [], 0, self.counts)["service"], "供餐中")
        for note in ("请假2人", "点名28人", "【供餐不足】请假1人", "请假1人，另有异常", "食材短缺"):
            self.meal.reason = note
            self.assertTrue(meal_state([self.meal], [], 0, self.counts)["issues"])
            self.assertFalse(self.meal.attendance_matched)
        self.meal.update(reason="请假1人", actual_headcount=28)
        self.assertTrue(meal_state([self.meal], [], 0, self.counts)["issues"])

    def test_open_incident_is_never_hidden(self):
        finding = frappe._dict(finding_title="食材短缺")
        state = meal_state([self.meal], [finding], 1, self.counts)
        self.assertEqual(state["issues"], ["食材短缺"])
        self.assertEqual(state["service"], "存在异常")

    def test_no_matching_counts_or_incomplete_attendance(self):
        for counts in (None, dict(self.counts, present=28), dict(self.counts, enrolled=31)):
            self.assertTrue(meal_state([self.meal], [], 0, counts)["issues"])
        self.meal.reason += "，另有异常"
        self.assertTrue(meal_state([self.meal], [], 0, self.counts)["issues"])

    def test_issue_subtracts_opening_and_prior_issue(self):
        suggest_issue(self.meals, self.ledger)
        self.assertEqual(self.item["attendance_qty"], "2.601")
        self.assertEqual(self.item["suggested_issue_qty"], "2.701")

    def test_skip_mixed_group_and_incomplete_roll_call(self):
        for extra in [dict(planned=25), dict(actual=26), dict(forecast=None)]:
            suggest_issue(self.meals + [dict(self.meals[0], **extra)], self.ledger)
            self.assertNotIn("attendance_qty", self.item)
        self.counts["present"] = 12
        suggest_issue(self.meals, self.ledger)
        self.assertNotIn("attendance_qty", self.item)

    def test_no_fractional_pieces_or_overwriting_draft(self):
        self.item["stock_uom"] = "个"
        suggest_issue(self.meals, self.ledger)
        self.assertNotIn("attendance_qty", self.item)
        self.item["stock_uom"] = "Kg"
        self.ledger["drafts"] = True
        suggest_issue(self.meals, self.ledger)
        self.assertNotIn("attendance_qty", self.item)

    def test_reprice_keeps_audit_recipe_and_price(self):
        original = dict(code="X", unit="Kg", qty="0.567", rate=None, kind="待补价", source="")
        data = dict(lines=[original], priced_on="2026-12-20")
        book = Mock(as_of=date(2026, 12, 23))
        book.lookup.return_value = dict(rate="2.12", kind="本餐订单", source="P1")
        result = _reprice(data, book, frappe._dict(meal_date=date(2026, 12, 24), production_plan="B"))
        book.lookup.assert_called_once_with("X", "Kg", "2026-12-24", "B")
        self.assertEqual(result["lines"][0]["qty"], "0.567")
        self.assertEqual(result["lines"][0]["source"], "P1")
        self.assertEqual(result["priced_on"], "2026-12-23")
        self.assertIsNone(original["rate"])
        self.assertEqual(data["priced_on"], "2026-12-20")

    def test_next_due_uses_only_open_order_lines(self):
        first = frappe._dict(schedule_date="2026-12-21", qty=2, received_qty=2)
        last = frappe._dict(schedule_date="2026-12-25", qty=2, received_qty=0)
        self.assertEqual(service_flow.next_due([first, last], first.schedule_date), date(2026, 12, 25))
        first.received_qty = 1.9
        self.assertEqual(service_flow.next_due([first, last], first.schedule_date), date(2026, 12, 21))

    def test_partial_estimate_never_overrides_an_approved_price_or_zero_fills(self):
        meal = frappe._dict(meal_type="早餐", meal_date="2026-12-24", planned_headcount=30, production_plan="B")
        frozen = dict(day=meal.meal_date, meal="早餐", people=30, lines=[
            dict(code="A", unit="Kg", qty="2", rate="4"), dict(code="B", unit="Kg", qty="0.5", rate=None),
        ])
        book = Mock(as_of=date(2026, 12, 24))
        for rate, expected in ((None, None), ("6", 11)):
            book.lookup.return_value = dict(rate=rate, source="PO")
            entry = _meal(meal, frozen, "审核快照")
            _estimate_missing(entry, book, meal)
            book.lookup.assert_called_once_with("B", "Kg", meal.meal_date, "B")
            book.reset_mock()
            self.assertEqual(entry["estimate"], expected)
            self.assertIsNone(entry["amount"])
            self.assertEqual(entry["missing"], 1)
            self.assertEqual(entry["estimate_missing"], int(rate is None))
            self.assertNotIn("estimate_price", frozen["lines"][1])

    def test_physical_counts_and_linked_adjustments_are_not_counted_twice(self):
        site = frappe._dict(name="K", company="A", raw_warehouse="W")
        scope = frappe._dict(filters=dict(company="A", canteen="K"), stores=["W"])
        ctx = frappe._dict(sites=[site], start="2026-12-23", end="2026-12-24", filters=frappe._dict(),
                           scope=lambda site: dict(canteen=site.name))
        data = dict(result=dict(store="W", lines=[
            dict(code="X", book="2", qty="2.00"), dict(code="Y", book="2", qty="1.50"),
        ]))
        count = frappe._dict(name="count", work_date=ctx.start, payload=json.dumps(data))
        log = frappe._dict(reference=count.name, payload=json.dumps(dict(doc="adjust")))
        adjustment = Mock(docstatus=1, items=[frappe._dict(warehouse="W", item_code="Y", qty=1.5)])
        adjustment.name = "adjust"
        with (
            patch.object(mobile, "schools", return_value={"A": {"K": site}}),
            patch.object(mobile.school, "context", return_value=scope),
            patch.object(mobile, "enabled", return_value=True),
            patch.object(mobile, "allowed", return_value=["count"]) as allowed,
            patch.object(mobile, "context", return_value=scope),
            patch.object(reports, "accessible", return_value=[adjustment]),
            patch.object(reports, "linked", return_value=adjustment),
            patch.object(frappe, "get_all", side_effect=[[count], [log], [count], [log]]),
        ):
            rows = reports.stock_count(ctx)[1]
            self.assertEqual([(r["stage"], r["difference"]) for r in rows], [("账实相符", 0), ("已过账", -0.5)])
            self.assertEqual(rows[1]["source"], "adjust")
            ctx.filters.warehouse = "OTHER"
            self.assertFalse(reports.stock_count(ctx)[1])
            allowed.return_value = []
            self.assertFalse(reports._count_history(ctx, site, {}))
