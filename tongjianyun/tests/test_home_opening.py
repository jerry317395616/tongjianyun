from datetime import date
from unittest import TestCase
from unittest.mock import patch

import frappe

from tongjianyun.canteen_ops import common, home, home_opening as opening


class OpeningTests(TestCase):
    def test_authorized_school_without_canteen_reaches_opening(self):
        self.enterContext(patch.object(home, "is_business_admin", return_value=True))
        self.enterContext(patch.object(home, "allowed_companies", return_value={"甲园"}))
        self.enterContext(patch.object(common, "allowed_values", return_value=set()))
        self.enterContext(patch.object(home, "_list", side_effect=lambda dt, *a: [frappe._dict(name="甲园")] if dt == "Company" else []))
        self.enterContext(patch.object(frappe, "has_permission", return_value=True))
        self.enterContext(patch.object(frappe.defaults, "get_user_default", return_value=None))
        self.enterContext(patch.object(home.home_tasks, "role_labels", return_value=[]))
        self.enterContext(patch.object(common, "roles", return_value=set()))
        self.enterContext(patch.object(opening, "checklist", return_value={"create": True}))
        response = home.dashboard()
        self.assertEqual(response["company"], "甲园")
        self.assertIsNone(response["canteen"])
        self.assertTrue(response["opening"]["create"])
        with self.assertRaises(frappe.PermissionError):
            home.dashboard(company="乙园")
        with patch.object(home, "is_business_admin", return_value=False):
            self.assertNotIn("opening", home.dashboard())

    def test_draft_and_expired_evidence_do_not_complete_credentials(self):
        site = frappe._dict(name="食堂", service_mode="自主经营")
        rows = [frappe._dict(name="A1", supplier="A", from_date=date(2026,1,1), to_date=date(2026,12,2), docstatus=1),
                frappe._dict(name="A2", supplier="A", docstatus=0)]
        with patch.object(frappe, "get_list", return_value=rows), patch.object(frappe, "has_permission", return_value=True):
            step = opening._credential(site, ["A"], {"company":"甲园", "canteen":site.name}, "2026-12-03")
            self.assertFalse(step["done"])
            self.assertEqual(step["action"]["name"], "A2")
            rows[0].to_date=date(2026,12,3)
            self.assertTrue(opening._credential(site, ["A"], {}, "2026-12-03")["done"])

    def test_menu_and_purchasing_can_start_independently(self):
        site = frappe._dict(name="食堂", service_mode="自主经营", service_supplier=None)
        with (patch.object(opening, "_first", return_value=None),
              patch.object(opening, "_suppliers", return_value=[]),
              patch.object(frappe, "has_permission", return_value=True)):
            new = opening.checklist("甲园", None, "2026-12-03")
            self.assertEqual(new["create"]["defaults"], {"company":"甲园"})
            self.assertIsNone(new["menu"]["action"])
            self.assertEqual(new["supplier"]["action"]["kind"], "opening-supplier")
            active = opening.checklist("甲园", site, "2026-12-03")
            self.assertEqual(active["menu"]["action"]["doctype"], common.TERM)
            self.assertEqual(active["policy"]["action"]["defaults"], {"company":"甲园", "canteen":"食堂"})
