"""Offline authorization, privacy and read-only contracts of the kitchen station."""
import sys
from datetime import date, timedelta
from importlib.util import module_from_spec, spec_from_file_location
from pathlib import Path
from types import SimpleNamespace as NS
from unittest import TestCase
from unittest.mock import Mock, patch


class Row(dict):
    __getattr__ = dict.get


TODAY = date(2026, 12, 10)
MONDAY = date(2026, 12, 7)
SLOTS = ("早餐", "早点", "午餐", "午点", "晚餐")


def require(condition, msg="", error=ValueError):
    if not condition:
        raise error(msg)


class KitchenStationTests(TestCase):
    def setUp(self):
        self.site = Row(name="site", company="school", canteen_name="厨房", service_mode="自主经营")
        self.week = Row(name="week", company="school", week_start=MONDAY, docstatus=1, kitchen_warehouse="wh")
        self.plans = [Row(meal_date=TODAY, meal_type=s, planned_headcount=20, menu="米饭", service_suspended=0)
                      for s in SLOTS]
        self.day = Row(name="day", company="school", meal_week="week", meal_date=TODAY, docstatus=0, modified="rev",
                       has_permission=lambda p: True, meals=[Row(meal_type=s, planned_headcount=20, actual_headcount=0,
                                                                actual_confirmed=0) for s in SLOTS])
        self.denied = {"diet"}
        self.roles = {"cook"}
        self.rows = {"day": [Row(name="day")], "samples": [], "handover": [], "diet": []}
        self.common = Mock(DAY="day", WEEK="week", SAMPLE="samples", require=require,
                           permission=lambda ok: require(ok, error=PermissionError))
        self.common.restricted_supplier.return_value = False
        self.common.roles.return_value = self.roles
        self.common.linked.side_effect = lambda dt, name: {"day": self.day, "week": self.week}[dt]
        self.common.active_policy.return_value = Row(sample_required=1)
        self.kitchen = Mock(SLOTS=SLOTS)
        self.kitchen._has_stock_role.return_value = True
        self.kitchen.get_kitchen_ledger.return_value = dict(
            rows=[], stock_entries=[dict(name="hidden-entry"), dict(name="readable")], blockers=["人数待确认"],
            carry_reviewer="private-person", has_drafts=True, carry_required=True, carry_confirmation_current=False,
            can_close=False)
        self.denied.add("hidden-entry")
        self.flow = Mock()
        self.flow.site_for_user.return_value = self.site
        self.flow.monday_of.return_value = MONDAY
        self.index = Mock()
        self.index.return_value.match.return_value = (self.week, [])
        self.ops = Mock(HANDOVER="handover", DIET="diet")
        self.ops.scope_links.return_value = [("小一班",)]
        self.ops.diet_list.return_value = [Row(name="private-plan", student="child-secret", alternative="米糕")]
        home_tasks = NS(visible=Mock(side_effect=self.visible))
        app = NS(business_roles=NS(ADMIN_ROLES=("admin",), KITCHEN="cook", HEALTH="health", STOCK="stock"),
                 meal_kitchen=self.kitchen)
        canteen = NS(common=self.common, home_tasks=home_tasks, meal_operations=self.ops, service_flow=self.flow)
        self.frappe = NS(session=NS(user="cook"), PermissionError=PermissionError, ValidationError=ValueError,
                         has_permission=lambda dt, action, doc=None: dt not in self.denied and doc not in self.denied,
                         whitelist=lambda: lambda fn: fn)
        modules = {
            "frappe": self.frappe, "frappe.utils": NS(getdate=lambda d=None: date.fromisoformat(str(d or TODAY))),
            "tongjianyun.student_presence": NS(kitchen_forecast=Mock()),
            "tongjianyun": app, "tongjianyun.meal_adjustments": NS(get_effective_meals=lambda w: self.plans),
            "tongjianyun.canteen_ops": canteen,
            "tongjianyun.canteen_ops.food_sample_board": NS(recipe_cards=lambda dishes: {}),
            "tongjianyun.canteen_ops.safety": NS(sample_scope_dishes=lambda day, week, slot: {"dish1", "dish2"}),
            "tongjianyun.canteen_ops.task_menus": NS(WeekMenus=self.index),
        }
        path = Path(__file__).parents[1] / "canteen_ops" / "kitchen_station.py"
        spec = spec_from_file_location("kitchen_station", path)
        self.station = module_from_spec(spec)
        with patch.dict(sys.modules, modules):
            spec.loader.exec_module(self.station)

    def visible(self, dt, filters, *args):
        self.assertNotIn(dt, self.denied)
        self.assertEqual(filters["company"], "school")
        if dt == "day":
            self.assertEqual(filters["meal_week"], "week")
        else:
            self.assertEqual(filters["canteen"], "site")
        if dt == "samples":
            self.assertEqual(filters["meal_day"], "day")
        return self.rows[dt]

    def test_read_never_starts_or_confirms_and_future_is_preview_only(self):
        self.rows["day"] = []
        data = self.station.board("site")
        self.assertTrue(data["can_start"])
        self.station.kitchen_forecast.assert_called_once_with("school", TODAY, data["meals"])
        self.assertTrue(all(m["actual"] is None for m in data["meals"]))
        self.kitchen.get_kitchen_day.assert_not_called()
        self.kitchen.get_kitchen_ledger.assert_not_called()
        future = TODAY + timedelta(days=1)
        for plan in self.plans:
            plan.meal_date = future
        data = self.station.board("site", str(future))
        self.assertFalse(data["can_start"] or data["diet"]["create"])
        self.assertEqual(data["date"], str(future))

    def test_only_confirmed_actuals_drive_dish_checklist_and_print(self):
        self.day.meals[0].update(actual_confirmed=1, actual_headcount=0)
        self.day.meals[2].update(actual_confirmed=1, actual_headcount=18)
        self.rows["samples"] = [Row(name="s1", meal_type="午餐", dish="dish1", docstatus=0),
                                Row(name="s2", meal_type="午餐", dish="dish2", docstatus=1)]
        data = self.station.board("site")
        self.assertEqual([m["actual"] for m in data["meals"]], [0, None, 18, None, None])
        self.assertEqual(data["meals"][0]["samples"], [])
        self.assertEqual([r["printable"] for r in data["meals"][2]["samples"]], [False, True])
        self.assertEqual(data["modified"], "rev")
        self.assertTrue(data["writable"])
        self.assertEqual(data["ledger"]["entries"], [{"name": "readable"}])
        self.assertNotIn("private-person", str(data))
        self.denied.add("s2")
        self.assertFalse(self.station.board("site")["meals"][2]["samples"][1]["printable"])

    def test_special_handover_matches_only_this_meal_and_omits_child_and_medical_data(self):
        self.rows["handover"] = [Row(name="link", arrangement="private-plan", meal_type="午餐", docstatus=1)]
        data = self.station.board("site")
        self.ops.diet_list.assert_called_once_with(company="school", canteen="site", student_group="小一班",
                                                   service_date=TODAY)
        self.assertEqual(data["meals"][2]["specials"][0],
                         dict(name="link", alternative="米糕", group="小一班", submitted=True))
        self.assertFalse(data["meals"][0]["specials"][0]["submitted"])
        self.assertNotIn("child-secret", str(data))
        self.assertNotIn("private-plan", str(data))

    def test_read_only_user_does_not_inherit_optional_permissions(self):
        self.denied.update({"handover", "samples", "Stock Entry"})
        self.day.has_permission = lambda p: p == "read"
        data = self.station.board("site")
        self.assertFalse(data["writable"])
        self.assertIsNone(data["diet"])
        self.assertIsNone(data["samples"])
        self.assertIsNone(data["ledger"])
        self.assertNotIn("readable", str(data))
        self.kitchen.get_kitchen_ledger.assert_not_called()
        self.ops.diet_list.assert_not_called()
        self.common.active_policy.assert_not_called()

    def test_guest_wrong_role_or_denied_source_cannot_read(self):
        self.frappe.session.user = "Guest"
        with self.assertRaises(PermissionError):
            self.station.board("site")
        self.frappe.session.user = "staff"
        self.roles.clear()
        with self.assertRaises(PermissionError):
            self.station.board("site")
        self.roles.add("cook")
        self.denied.add("day")
        with self.assertRaises(PermissionError):
            self.station.board("site")
        self.flow.site_for_user.assert_not_called()

    def test_suspended_slot_has_no_implied_meals_and_duplicates_block_start(self):
        self.rows["day"] = []
        self.plans[0].service_suspended = 1
        data = self.station.board("site")
        self.assertFalse(data["meals"][0]["specials"])
        self.plans.append(self.plans[1])
        self.assertFalse(self.station.board("site")["can_start"])

    def test_mismatched_day_and_ambiguous_or_unapproved_week_do_not_enable_actions(self):
        self.day.company = "other"
        with self.assertRaises(PermissionError):
            self.station.board("site")
        self.week.docstatus = 0
        self.assertFalse(self.station.board("site")["can_start"])
        self.index.return_value.match.return_value = (None, [self.week])
        self.assertIsNone(self.station.board("site")["week"])
        self.site.service_mode = "园外供餐"
        with self.assertRaises(ValueError):
            self.station.board("site")

    def test_changed_closed_or_unverified_day_is_not_ready_for_new_stock(self):
        self.day.meals[0].planned_headcount = 21
        data = self.station.board("site")
        self.assertFalse(data["writable"] or data["ledger"]["can_draft"])
        self.day.meals[0].planned_headcount = 20
        self.day.docstatus = 1
        data = self.station.board("site")
        self.assertTrue(data["closed"])
        self.assertFalse(data["writable"] or data["ledger"]["can_draft"])
        self.kitchen.get_kitchen_ledger.side_effect = ValueError("private validation detail")
        data = self.station.board("site")
        self.assertIsNone(data["ledger"])
        self.assertNotIn("private validation detail", str(data))
