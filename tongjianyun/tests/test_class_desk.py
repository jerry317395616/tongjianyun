from datetime import date
from unittest import TestCase
from unittest.mock import patch

import frappe

from tongjianyun.canteen_ops import class_desk as desk


class ClassDeskTests(TestCase):
    def test_link_only_sites_limit_title_and_scope(self):
        with (patch.object(desk, "enabled", return_value=True),
              patch.object(desk, "allowed_companies", return_value={"甲园"}),
              patch.object(desk.c, "allowed_values", side_effect=lambda dt: {"C1"} if dt == desk.c.CANTEEN else {"甲园", "乙园"}),
              patch.object(frappe, "get_list", return_value=[frappe._dict(name="C1", canteen_name="一食堂")]) as visible):
            self.assertEqual(desk.sites(), [dict(company="甲园", name="C1", canteen_name="一食堂", class_only=True)])
            self.assertEqual(visible.call_args.kwargs["filters"], {"company": "甲园", "disabled": 0, "name": ("in", ["C1"])})
            self.assertEqual(visible.call_args.kwargs["fields"], ["name", "canteen_name"])
            with self.assertRaises(frappe.PermissionError):
                desk.site_for_user("C2")

    def test_unassigned_teacher_never_queries_the_school_roster(self):
        with (patch.object(desk.c, "allowed_values", return_value=set()),
              patch.object(frappe, "get_all") as query):
            self.assertEqual(desk.classes(frappe._dict(company="甲园"), date.today()), [])
            query.assert_not_called()

    def test_disabled_other_school_and_out_of_term_classes_excluded(self):
        site = frappe._dict(company="甲园")
        with (patch.object(desk.c, "allowed_values", return_value={"一班", "二班"}),
              patch.object(desk, "allowed_companies", return_value={"甲园"}),
              patch.object(frappe, "get_all", return_value=[
                  frappe._dict(name="一班", start_date="2026-08-01", end_date="2027-01-31"),
                  frappe._dict(name="二班", start_date="2027-01-01"),
              ]) as query):
            self.assertEqual(desk.classes(site, date(2026, 12, 12)), ["一班"])
            self.assertEqual(query.call_args.kwargs["filters"], {
                "company": "甲园", "name": ["in", ["一班", "二班"]], "disabled": 0})
            self.assertEqual(desk.classes(frappe._dict(company="乙园"), date.today()), [])
            query.assert_called_once()
