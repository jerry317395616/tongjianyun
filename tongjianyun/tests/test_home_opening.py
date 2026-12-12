from datetime import date
from unittest import TestCase
from unittest.mock import patch

import frappe

from tongjianyun.canteen_ops import common, home, home_opening as opening
from tongjianyun.canteen_ops import home_education as education
from tongjianyun import meal_population as population


class OpeningTests(TestCase):
    def test_education_preflight_checks_today_and_future_online_dates(self):
        site = frappe._dict(name="食堂", company="甲园")
        past = frappe._dict(name="old", week_start=date(2026, 11, 23), docstatus=0)
        draft = frappe._dict(name="open", week_start=date(2026, 11, 30), docstatus=0, academic_year=None, academic_term=None)
        with (patch.object(education.home_tasks, "scoped_weeks", return_value=[past, draft]),
              patch.object(education.home_tasks, "visible", return_value=[]),
              patch.object(frappe, "has_permission", return_value=True),
              patch.object(frappe, "get_doc", return_value=draft) as get_doc,
              patch.object(education.meal_planning, "online_start", return_value=date(2026, 12, 3)),
              patch.object(education, "scheduled_dates", return_value={date(2026, 12, 2), date(2026, 12, 3), date(2026, 12, 4)})):
            for today, expected in ((date(2026, 12, 2), [3, 4]), (date(2026, 12, 4), [4])):
                with self.subTest(today=today):
                    self.assertEqual(list(education._targets(site, today)),
                                     [(date(2026, 12, day), None, None, "open") for day in expected])
                    get_doc.assert_called_once_with(common.WEEK, "open")
                    get_doc.reset_mock()

    def test_period_diagnosis_distinguishes_missing_overlap_and_stale_selection(self):
        day = date(2026, 12, 3)
        year = dict(name="本园学年", company="甲园", year_start_date="2026-09-01", year_end_date="2027-08-31")
        global_year = dict(year, name="全站学年", company=None)
        other_school_year = dict(year, name="其他园学年", company="乙园")
        term = dict(name="本园学期", academic_year=year["name"], company="甲园",
                    term_start_date="2026-09-01", term_end_date="2027-01-30")
        for years, terms, selected, expected in (
            ([other_school_year], [], None, "missing_year"),
            ([year, global_year], [term], None, "overlap_year"),
            ([year], [], None, "missing_term"),
            ([year], [term], "已过期学年", "selected_year"),
        ):
            with self.subTest(expected=expected):
                check = lambda: population._period("甲园", day, selected, periods=(years, terms))
                self.assertEqual(education._problem(check).code, expected)
        self.assertEqual(population._period("甲园", day, year["name"],
                                           periods=([year, global_year, other_school_year], [term])), (year, term))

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
        coverage = self.enterContext(patch.object(opening, "role_coverage", return_value=[{"role": "厨房经办员", "count": 0}]))
        response = home.dashboard()
        coverage.assert_called_once_with("甲园", None)
        self.assertEqual(response["coverage"][0]["count"], 0)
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
        with (patch.object(frappe.db, "exists", return_value=True),
              patch.object(opening, "_first", return_value=None),
              patch.object(opening, "_suppliers", return_value=[]),
              patch.object(frappe, "has_permission", return_value=True)):
            new = opening.checklist("甲园", None, "2026-12-03")
            self.assertEqual(new["create"]["defaults"], {"company":"甲园"})
            self.assertIsNone(new["menu"]["action"])
            self.assertEqual(new["supplier"]["action"]["kind"], "opening-supplier")
            active = opening.checklist("甲园", site, "2026-12-03")
            self.assertEqual(active["menu"]["action"]["doctype"], common.TERM)
            self.assertEqual(active["policy"]["action"]["defaults"], {"company":"甲园", "canteen":"食堂"})

    def test_missing_term_project_prefills_authorized_school_and_semester(self):
        site = frappe._dict(name="食堂", company="甲园", service_mode="园外供餐")
        period = frappe._dict(term_name="春季学期", term_start_date=date(2027, 3, 1), term_end_date=date(2027, 7, 1))
        with (patch.object(frappe.db, "exists", return_value=True),
              patch.object(frappe, "has_permission", return_value=True),
              patch.object(opening, "_first", side_effect=[period, None]) as first):
            step = opening._term_project(site, {"company": site.company, "canteen": site.name}, "2027-02-20")
        self.assertEqual(step["action"]["defaults"], dict(company="甲园", canteen="食堂", from_date="2027-03-01",
                                                         to_date="2027-07-01", project_title="春季学期膳食项目"))
        self.assertEqual(first.call_args.args[1]["from_date"], ["<=", period.term_end_date])
        self.assertEqual(first.call_args.args[1]["to_date"], [">=", period.term_start_date])

    def test_first_opening_shows_completed_supplier_and_blocked_steps(self):
        with (patch.object(opening, "_first", return_value=None),
              patch.object(opening, "_suppliers", return_value=["本园供应商"]),
              patch.object(frappe, "has_permission", return_value=True)):
            opening_status = opening.checklist("甲园", None, "2026-12-07")
        self.assertFalse(opening_status["canteen"]["done"])
        self.assertEqual(opening_status["canteen"]["action"]["kind"], "opening-new")
        self.assertEqual(opening_status["menu"]["waiting_for"], "等食堂建档")
        self.assertTrue(opening_status["supplier"]["done"])
        self.assertEqual(opening_status["supplier"]["action"]["name"], "本园供应商")
