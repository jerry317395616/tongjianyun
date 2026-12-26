from datetime import date
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import patch

import frappe

from tongjianyun.canteen_ops import briefing, campus_review, home_opening, system_status


class CampusReviewTests(TestCase):
    def test_only_authorized_roles_can_open_school_totals(self):
        with (patch.object(frappe, "session", SimpleNamespace(user="test")),
              patch.object(frappe, "has_permission", return_value=True),
              patch.object(briefing.c, "roles", return_value={"采购经办员"}) as roles):
            self.assertFalse(briefing.permitted("campus"))
            for role in ("园务负责人", "财务经办员", "童健云管理员"):
                roles.return_value = {role}
                self.assertTrue(briefing.permitted("campus"))
            self.assertEqual(briefing.resolve("today", "2026-12-14", "有没有待核对的收费单？")[0], "campus")

    def test_finance_cannot_read_staff_or_class_details_and_prompt_excludes_sources(self):
        board = briefing.Brief(SimpleNamespace(name="site-001", company="private-school"), "campus", date(2026, 12, 14))
        with (patch.object(frappe, "session", SimpleNamespace(user="finance")),
              patch.object(campus_review.common, "roles", return_value={"财务经办员"}),
              patch.object(campus_review.school_briefing, "_roster") as roster,
              patch.object(campus_review.school_briefing, "_staff") as staff,
              patch.object(campus_review, "_allowed", side_effect=lambda dt: dt == "Fees"),
              patch.object(campus_review, "_count", return_value=3) as count,
              patch.object(frappe, "has_permission", return_value=True)):
            campus_review.populate(board)
        roster.assert_not_called()
        staff.assert_not_called()
        self.assertEqual(len(board.facts), 1)
        self.assertEqual(board.sources[0]["filters"]["company"], "private-school")
        self.assertEqual(count.call_args.args[1], board.sources[0]["filters"])
        prompt = briefing.prompt(dict(vars(board)))
        self.assertNotIn("private-school", prompt)
        self.assertNotIn("site-001", prompt)
        self.assertNotIn("查看付款草稿", prompt)

    def test_opening_rejects_unrelated_canteen_before_inspecting(self):
        from tongjianyun import business_admin
        other = SimpleNamespace(company="乙园", disabled=0)
        with (patch.object(business_admin, "is_business_admin", return_value=True),
              patch.object(home_opening, "can_manage", return_value=True),
              patch.object(home_opening.common, "allowed_values", return_value=set()),
              patch.object(home_opening.common, "linked", return_value=other),
              patch.object(home_opening, "_suppliers") as suppliers):
            with self.assertRaises(frappe.PermissionError):
                home_opening.inspection("甲园", "乙园食堂")
        suppliers.assert_not_called()

    def test_class_summary_does_not_infer_absence_or_publish_names(self):
        from tongjianyun.canteen_ops import class_desk, school_briefing
        site = frappe._dict(name="食堂", company="甲园", class_only=True)
        day = date(2026, 12, 14)
        with (patch.object(frappe, "has_permission", return_value=True),
              patch.object(school_briefing.term_schedule, "off_service_day", return_value=False) as off_day,
              patch.object(school_briefing, "_roster", return_value=({"A": "A"}, {"student-id": "A"})) as roster,
              patch.object(school_briefing.home_tasks, "visible", return_value=[])):
            self.assertEqual(class_desk._attendance_summary(site, day, "2026-12-13"), "")
            roster.assert_not_called()
            self.assertEqual(class_desk._attendance_summary(site, day, day), "在册 1 人 · 待核对 1 人")
            off_day.return_value = True
            with patch.object(school_briefing, "_meal_only_exemptions", return_value={"A"}):
                self.assertEqual(class_desk._attendance_summary(site, day, day), "在册 1 人 · 当日无供餐点名任务")

    def test_monitor_checks_system_manager_before_queries(self):
        with (patch.object(frappe, "only_for", side_effect=frappe.PermissionError) as guard,
              patch.object(frappe, "get_all") as fetch):
            with self.assertRaises(frappe.PermissionError):
                system_status.snapshot()
        guard.assert_called_once_with("System Manager")
        fetch.assert_not_called()
