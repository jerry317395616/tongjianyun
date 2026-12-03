"""Daily kitchen and meal evidence must depend on this operating day."""
from datetime import date
from decimal import Decimal
from unittest import TestCase
from unittest.mock import patch

import frappe
from tongjianyun import meal_adjustments, meal_kitchen
from tongjianyun.canteen_ops import service_flow, week_execution_scope


class OnlineKitchenDayTests(TestCase):
    monday = date(2026, 11, 30)
    wednesday = date(2026, 12, 2)

    def test_intraday_documents_can_continue_during_stock_check_for_an_active_meal(self):
        parent = frappe._dict(name="SERVICE", week_start=self.monday, workflow_state="待库存核对",
                              service_mode="自主经营", company="园所", canteen="食堂")
        menu = frappe._dict(name="MENU", docstatus=1)
        meal = frappe._dict(meal_date=self.wednesday, service_suspended=0, meal_type="午餐")
        doc = frappe._dict(doctype=service_flow.c.DAY, company=parent.company, meal_week="MENU", meal_date=self.wednesday)
        with (patch.object(week_execution_scope, "execution_start", return_value=self.wednesday),
              patch.object(service_flow, "WeekMenus") as menus,
              patch.object(frappe, "get_doc"),
              patch.object(meal_adjustments, "_effective_meals_from_doc", return_value=[meal]),
              patch.object(frappe, "has_permission", return_value=False)):
            menus.return_value.match.return_value = menu, []
            self.assertIsNone(service_flow._kitchen_stage_guidance(doc, self.monday, parent))
            doc.meal_date = self.monday
            self.assertIn("历史供餐日", service_flow._kitchen_stage_guidance(doc, self.monday, parent)["instruction"])
            doc.meal_date = self.wednesday
            meal.service_suspended = 1
            self.assertIn("生效周食谱", service_flow._indoor_daily_issue(doc, parent))
            meal.service_suspended = 0
            doc.meal_week = "OTHER"
            self.assertIn("已审核", service_flow._indoor_daily_issue(doc, parent))
            doc.meal_week, doc.meal_type = "MENU", "早餐"
            self.assertIn("对应餐次", service_flow._indoor_daily_issue(doc, parent))
            doc.meal_type = "午餐"
            for kind in (service_flow.c.SAMPLE, service_flow.c.COMPANION,
                         service_flow.ops.FEEDBACK, service_flow.ops.HANDOVER):
                doc.doctype = kind
                self.assertIsNone(service_flow._indoor_daily_issue(doc, parent))
            parent.service_mode = "园外供餐"
            doc.doctype = service_flow.c.DAY
            self.assertIsNotNone(service_flow._kitchen_stage_guidance(doc, self.monday, parent))

    def test_stock_difference_names_the_affected_item_and_ignores_other_ingredients(self):
        day = frappe._dict(name="DAY", company="园所", kitchen_warehouse="厨房")
        facts = {"totals": {"RICE": {"balance_qty": Decimal(3)}}}
        rice = frappe._dict(item_code="RICE", actual_qty=3)
        unrelated = frappe._dict(item_code="OIL", actual_qty=2)
        def fail(message):
            raise ValueError(message)

        with (patch.object(frappe.db, "sql", side_effect=[[rice, unrelated], [], [rice, unrelated], []]),
              patch.object(frappe.db, "get_value", return_value={"item_name": "稻米", "stock_uom": "Kg"}),
              patch.object(meal_kitchen, "_fail", side_effect=fail)):
            meal_kitchen._assert_actual_kitchen_stock(day, facts)
            rice.actual_qty = 2
            with self.assertRaisesRegex(ValueError, "稻米.*2 Kg.*3 Kg"):
                meal_kitchen._assert_actual_kitchen_stock(day, facts)
