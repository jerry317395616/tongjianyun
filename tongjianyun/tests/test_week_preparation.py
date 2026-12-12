from datetime import date
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import patch

import frappe

from tongjianyun.canteen_ops import week_preparation as prep


class TestWeekPreparation(TestCase):
    today = date(2026, 12, 12)

    def test_counts_only_remaining_days_and_unique_items(self):
        row = dict(item_code="A", status="purchase", price_status="unquoted", purchase_qty=2,
                   meal_date="2026-12-12")
        rows = [row, dict(row, meal_date="2026-12-13"), dict(row, item_code="B", price_status="priced"),
                dict(row, item_code="C", purchase_qty=0), dict(row, item_code="D", status="stock"),
                dict(row, item_code="E", meal_date="2026-12-11")]
        self.assertEqual(prep._counts(rows, self.today), dict(items=2, lines=3, quotes=1, expired=1))

    def test_cannot_create_when_covered_or_expired(self):
        week = frappe._dict(name="W", company="C")
        with patch.object(prep, "_buyer", return_value=True):
            week.procurement_snapshot = '{"rows":[]}'
            self.assertTrue(all(c["done"] for c in prep._purchase(week, self.today, False)))
            week.procurement_snapshot = frappe.as_json({"rows": [
                dict(item_code="A", status="purchase", meal_date="2026-12-11", purchase_qty=1)]})
            self.assertFalse(any(c["action"] for c in prep._purchase(week, self.today, False)))

    def test_missing_request_access_does_not_disclose_links(self):
        week = frappe._dict(company="C", material_request="MR")
        with patch.object(frappe, "has_permission", return_value=False), patch.object(prep.request_progress, "detail") as detail:
            cards = prep._purchase(week, self.today, False)
            self.assertFalse(any(c["action"] for c in cards))
            detail.assert_not_called()

    def test_inquiry_requires_confirmed_dispatch_and_assigned_buyer(self):
        week = frappe._dict(company="C", material_request="MR")
        state = dict(company="C", group="active", step=0, docstatus=0, stage="待审核",
                     links={"dispatch": None, "inquiry": None}, action=None)
        with patch.object(frappe, "has_permission", return_value=True), patch.object(
            prep.request_progress, "detail", return_value=state
        ), patch.object(frappe.db, "get_value", return_value="other") as assignee:
            purchase, quote = prep._purchase(week, self.today, False)
            self.assertEqual(purchase["action"]["kind"], "form")
            self.assertIsNone(quote["action"])
            state.update(docstatus=1, step=2, action="make_inquiry", stage="已下发")
            state["links"]["dispatch"] = "D"
            self.assertIsNone(prep._purchase(week, self.today, False)[1]["action"])
            assignee.return_value = frappe.session.user
            action = prep._purchase(week, self.today, False)[1]["action"]
            self.assertEqual((action["kind"], action["dispatch"], action["request"]), ("inquiry", "D", "MR"))
            state.update(action="inquiry")
            state["links"]["inquiry"] = "RFQ"
            self.assertEqual(prep._purchase(week, self.today, False)[1]["action"]["name"], "RFQ")

    def test_inquiry_preview_verifies_populated_request_without_saving(self):
        from tongjianyun.canteen_ops import inquiry_board, ui

        line = frappe._dict(name="line", item_code="A", stock_qty=10, ordered_qty=4, received_qty=3,
                            conversion_factor=2, schedule_date=self.today)
        source = SimpleNamespace(name="MR", company="C", material_request_type="Purchase", status="Submitted",
                                 custom_meal_superseded_by=None, schedule_date=self.today)
        source.items = [line, frappe._dict(line, name="filled", ordered_qty=10)]
        draft = frappe.new_doc(prep.RFQ)
        checked = []

        def check(ptype):
            checked.append((ptype, draft.company, len(draft.items)))

        with patch.object(inquiry_board, "buyer_access"), patch.object(frappe, "has_permission", return_value=True), \
                patch.object(ui, "_dispatch_source", return_value=source), patch.object(frappe, "new_doc", return_value=draft), \
                patch.object(draft, "check_permission", side_effect=check):
            result = ui.inquiry_draft("D")
        self.assertTrue(result.is_new())
        self.assertEqual(checked, [("create", "C", 1)])
        item = result.items[0]
        self.assertEqual((item.qty, item.stock_qty, item.material_request, item.material_request_item), (3, 6, "MR", "line"))

    def test_kitchen_already_configured_never_replaces_existing_setting(self):
        site = frappe._dict(kitchen_warehouse="本园默认厨房")
        card = prep._warehouse(site, frappe._dict(kitchen_warehouse="本周厨房"))
        self.assertTrue(card["done"])
        self.assertEqual(card["status"], "本周厨房")
        self.assertIsNone(card["action"])
