"""Kitchen close must advertise the same week stages enforced by normal submission."""
import unittest
from datetime import date
from unittest.mock import patch

import frappe
from tongjianyun import meal_kitchen
from tongjianyun.canteen_ops import service_flow


class KitchenDayCloseTests(unittest.TestCase):
    def setUp(self):
        self.day = frappe._dict(name="DAY", meal_week="WEEK", meal_date=date(2026, 12, 2),
                                company="School", kitchen_warehouse="Kitchen")

    def test_inactive_weekly_workflow_has_no_gate(self):
        with patch.object(frappe.db, "exists", return_value=False), patch.object(frappe, "get_doc") as get_doc:
            self.assertIsNone(service_flow.kitchen_close_workflow(self.day))
            get_doc.assert_not_called()

    def test_stage_and_permission_determine_hold_and_link(self):
        week = frappe._dict(name="WEEK", company=self.day.company)
        parent = frappe._dict(name="SERVICE", workflow_state="待食谱审核", service_mode="自主经营")
        with (patch.object(frappe.db, "exists", return_value=True), patch.object(frappe, "get_doc", return_value=week),
              patch.object(service_flow, "_menu_scope", return_value=("CANTEEN", self.day.meal_date)),
              patch.object(service_flow, "_week_for_stage", return_value=parent) as get_parent,
              patch.object(frappe, "has_permission", return_value=False) as permission,
              patch.object(service_flow, "_indoor_daily_issue", return_value=None)):
            hold = service_flow.kitchen_close_workflow(self.day)
            self.assertIn("待食谱审核", hold["message"])
            self.assertIsNone(hold["service"])
            permission.return_value = True
            self.assertEqual(service_flow.kitchen_close_workflow(self.day)["service"], "SERVICE")
            for state in ("待库存核对", "采购与备料中", "供餐执行中", "待周核验", "供餐已核验", "待全部办结", "待归档复核"):
                parent.workflow_state = state
                self.assertIsNone(service_flow.kitchen_close_workflow(self.day))
            parent.workflow_state = "已归档"
            self.assertIn("修订", service_flow.kitchen_close_workflow(self.day)["message"])
            get_parent.return_value = None
            self.assertIn("建立", service_flow.kitchen_close_workflow(self.day)["message"])

    def test_order_preview_and_locked_write_use_same_business_dates(self):
        later = frappe._dict(meal_date=date(2026, 12, 3), docstatus=0, started_service=1)
        earlier = frappe._dict(meal_date=date(2026, 12, 1), docstatus=0, started_service=1)
        with patch.object(frappe.db, "sql", return_value=[later]) as query:
            self.assertIn("后日", meal_kitchen._execution_order_blocker(self.day))
            self.assertNotIn("FOR UPDATE", query.call_args.args[0])
            self.assertIn("后日", meal_kitchen._execution_order_blocker(self.day, lock=True))
            self.assertIn("FOR UPDATE", query.call_args.args[0])
            query.return_value = [earlier]
            self.assertIn("前一", meal_kitchen._execution_order_blocker(self.day))
            self.assertIsNone(meal_kitchen._execution_order_blocker(self.day, advance_prep=True))
            earlier.docstatus = 1
            self.assertIsNone(meal_kitchen._execution_order_blocker(self.day))
