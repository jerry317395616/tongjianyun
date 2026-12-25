"""Business-day boundaries for the kitchen ledger and school roll calls."""
from datetime import date
from unittest import TestCase
from unittest.mock import patch

import frappe

from tongjianyun import meal_rollcall as roll
from tongjianyun.canteen_ops import common as c
from tongjianyun.tongjianyun_supervision import ledger_sources as sources

D = frappe._dict


class DailyFollowupTests(TestCase):
    def test_samples_survive_midnight_but_not_an_unrelated_execution(self):
        day = date(2026, 12, 24)
        site = D(name="C", company="A", service_mode="自主经营", raw_warehouse="R", kitchen_warehouse="K")
        week = D(name="W", company="A", custom_tjy_canteen="C")
        draft = D(company="A", name="DAY", meal_week="W", meal_date=day, source_warehouse="R", kitchen_warehouse="K")
        samples = [D(name=dish, company="A", canteen="C", meal_day="DAY", meal_date=day, meal_type="早餐",
                     creation=day, dish=dish, photo="photo") for dish in ("米粥", "鸡蛋")]

        def read(dt, filters, fields):
            if dt == c.DAY and filters.get("docstatus") == 0:
                self.assertEqual(filters["meal_date"], ("between", [day, day]))
                return [draft]
            if dt == "Meal Kitchen Meal":
                self.assertEqual(filters["actual_confirmed"], 1)
                self.assertEqual(filters["actual_headcount"], (">", 0))
                return [D(parent="DAY", meal_type="早餐")]
            return {c.WEEK: [week], c.SAMPLE: samples}.get(dt, [])

        def collect():
            refs = {}
            rows, _ = sources.collect(D(start=day, end=day, site="C"), {"A": dict(rights={"ledgers"})},
                                      {"C": (site, {})}, date(2026, 12, 25), report_refs=refs)
            return [r for r in rows if r["kind"] == sources.SAMPLE], refs

        with (
            patch.object(sources.board, "_rows", side_effect=read),
            patch.object(frappe.db, "get_value", return_value=date(2026, 12, 1)),
            patch.object(frappe, "get_doc", return_value=week),
            patch.object(sources.meal_adjustments, "_effective_meals_from_doc", return_value=[]),
            patch.object(sources.weekly_menu_checks, "_expected", return_value={str(day): ["早餐", "午餐"]}),
            patch.object(sources.meal_ledger, "_week_proof", return_value={}),
        ):
            rows, refs = collect()
            self.assertEqual(len(rows), 2)
            breakfast, = [r for r in rows if r["slot"] == "早餐"]
            self.assertTrue(breakfast["pending_close"] and breakfast["filled"])
            self.assertEqual(refs[breakfast["id"]], ["米粥", "鸡蛋"])
            self.assertEqual([r["slot"] for r in rows if not r["filled"]], ["午餐"])
            draft.kitchen_warehouse = "OTHER"
            rows, _ = collect()
            self.assertFalse(any(r.get("pending_close") for r in rows))
            self.assertEqual(len([r for r in rows if not r["filled"]]), 2)

    def test_multischool_requires_selection_and_rechecks_batch_after_lock(self):
        day = date(2026, 12, 24)
        with patch.object(roll, "_scope", return_value={"one": "A", "two": "B"}):
            with self.assertRaises(frappe.ValidationError):
                roll.roster(day)
        with (
            patch.object(roll, "_scope", side_effect=[{"one": "A"}, {"one": "A"}, {}]),
            patch.object(c, "lock_company") as lock,
            patch.object(roll, "_roster") as pupils,
        ):
            with self.assertRaises(frappe.PermissionError):
                roll.roster(day, "two", company="A")
            with self.assertRaises(frappe.PermissionError):
                roll.record(day, "one", {"student": {"status": "Present"}}, company="A")
            lock.assert_called_once_with("A")
            pupils.assert_not_called()
