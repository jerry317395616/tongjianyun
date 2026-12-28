"""No network requests, new business records or role changes."""

from datetime import datetime
from unittest import TestCase
from unittest.mock import patch

import frappe

from tongjianyun import meal_kitchen
from tongjianyun.tongjianyun_intelligence import records
from tongjianyun.tongjianyun_mobile import service, sourcing, workbench


class DailyHandoverTests(TestCase):
    def test_inbox_keeps_prep_and_groups_only_meals_on_same_day(self):
        base = dict(kind="kitchen", ref="D", day="2026-12-28", waiting=False, alert=False, deadline=False)
        prep = dict(base, title="备料", category="prep")
        meals = [
            dict(base, title=k, category="meals", meal_slot=k, stop=k == "晚餐")
            for k in service.SLOTS
        ]
        ctx = frappe._dict(co="S", id="C")
        tasks = workbench._events(ctx, workbench._meal_tasks([prep, *meals]))
        self.assertEqual(len(tasks), 2)
        self.assertEqual(tasks[1]["info"], "待填人数 早餐、早点、午餐、午点 · 待确认停供 晚餐")
        self.assertEqual(meals[0]["title"], "早餐")
        self.assertEqual(workbench._meal_tasks(meals[-1:])[0]["title"], "确认停供")
        self.assertEqual(len(workbench._meal_tasks([*meals, dict(meals[0], day="2026-12-29")])), 2)

    def test_stop_uses_plan_flag_not_zero_and_requires_explicit_confirmation(self):
        row = frappe._dict(meal_type="晚餐", planned_headcount=0, actual_headcount=0, actual_confirmed=0)
        stop = {"suspended": True, "reason": "全日制园不供晚餐"}
        self.assertEqual(service._meal_row(row, {})["state"], "待填报")
        self.assertEqual(service._meal_row(row, stop)["state"], "待确认停供")
        self.assertIsNone(service._meal_row(row, stop)["actual"])
        breakfast = frappe._dict(meal_type="早餐", actual_confirmed=0)
        self.assertEqual(
            meal_kitchen._pending_meal_checks([breakfast, row], {"晚餐": stop}),
            ["早餐待确认实供人数。", "晚餐待确认停供。"],
        )
        row.actual_confirmed = 1
        self.assertEqual(service._meal_row(row, stop)["state"], "已确认停供")
        self.assertEqual(meal_kitchen._pending_meal_checks([row], {"晚餐": stop}), [])
        row.actual_headcount = 5
        self.assertEqual(service._meal_row(row, stop)["actual"], 5)
        self.assertEqual(service._meal_row(row, stop)["state"], "已确认")

    def test_warehouse_choices_and_server_guard(self):
        from tongjianyun.canteen_ops import common, service_flow

        week = frappe._dict(company="S", kitchen_warehouse=None, raw_material_warehouse="R")
        site = frappe._dict(company="S", kitchen_warehouse="K")
        with (
            patch.object(meal_kitchen, "_week", return_value=week),
            patch.object(meal_kitchen, "_role"),
            patch.object(service_flow, "_menu_scope", return_value=("C", None)),
            patch.object(common, "linked", return_value=site),
            patch.object(frappe, "get_all", return_value=["Q", None]),
            patch.object(frappe, "get_list", return_value=["Q", "R", "B", "K"]) as allowed,
        ):
            result = meal_kitchen.kitchen_warehouse_options("W")
            self.assertEqual(result, {"default": "K", "options": ["K", "B"]})
            self.assertEqual(allowed.call_args.kwargs["filters"]["company"], "S")
            allowed.return_value = ["B"]
            self.assertEqual(meal_kitchen.kitchen_warehouse_options("W")["default"], "")
        with patch.object(frappe.db, "exists", return_value=True), patch.object(
            meal_kitchen, "_fail", side_effect=ValueError
        ):
            with self.assertRaises(ValueError):
                meal_kitchen._exclude_quarantine("S", "Q")

    def test_coverage_is_not_physical_stock(self):
        row = dict(required=3, shortage=0, requested=0, expected=0, uom="kg")
        for fields, expected in (
            ({}, "现货可用"),
            (dict(issued=3), "已领用"),
            (dict(expected=3, unconfirmed=1), "待确认配送"),
            (dict(expected=3, unconfirmed=0, transit=3), "配送中"),
            (dict(expected=3, unconfirmed=0, arrived=3), "到货待验收"),
            (dict(requested=1), "已申请待下单"),
            (dict(shortage=1, expected=2), "缺 1 kg"),
        ):
            self.assertEqual(sourcing._supply_state({**row, **fields})[1], expected)

    def test_only_live_scoped_sample_reminder_is_actionable(self):
        def task(day, label="当前到期待处置"):
            return frappe._dict(
                kind="task", state="待跟进", payload={"code": "safety"}, label=label,
                name=str(day), creation=datetime(2026, 12, day, 11),
            )

        tasks = [task(26), task(27), task(28, "当前待整改")]
        sample = frappe._dict(creation=datetime(2026, 12, 24), dispose_after=datetime(2026, 12, 26))
        with (
            patch.object(records, "now_datetime", return_value=datetime(2026, 12, 28)),
            patch.object(frappe, "has_permission", return_value=True) as has,
            patch.object(frappe, "get_list", return_value=[sample]) as read,
        ):
            def check():
                return records.sample_reminder_status("S", "C", tasks)

            self.assertEqual(check(), {"26": "已有更新提醒"})
            filters = read.call_args.kwargs["filters"]
            self.assertEqual((filters["company"], filters["canteen"], filters["docstatus"]), ("S", "C", 1))
            self.assertEqual(filters["disposed_at"], ["is", "not set"])
            read.return_value = []
            self.assertEqual(set(check()), {"26", "27"})
            read.return_value = [sample]
            sample.dispose_after = datetime(2026, 12, 28)
            self.assertEqual(set(check()), {"26", "27"})
            sample.dispose_after = datetime(2026, 12, 26)
            sample.creation = datetime(2026, 12, 28)
            self.assertEqual(set(check()), {"26", "27"})
            has.return_value = False
            read.reset_mock()
            self.assertEqual(set(check()), {"26", "27"})
            read.assert_not_called()
