"""Offline calendar drawer checks, including restricted roles and original meal actions."""
import sys
from datetime import date, timedelta
from importlib.util import module_from_spec, spec_from_file_location
from pathlib import Path
from types import SimpleNamespace as NS
from unittest import TestCase
from unittest.mock import Mock, patch


TODAY = date(2026, 12, 12)


class HomeDayTests(TestCase):
    def setUp(self):
        self.site = NS(name="east", company="school", service_mode="自主经营")
        self.denied = set()
        self.meals = [dict(slot="早餐", status="已确认零供餐", actual=0, planned=10, menu="米粥",
                           action=dict(kind="form", doctype="day", name="day1", label="查看")),
                      dict(slot="午餐", status="待确认", actual=None, menu="炒饭", planned=9,
                           action=dict(kind="kitchen", week="w", date=str(TODAY), label="开始登记"))]
        self.menu = dict(kind="form", doctype="week", name="w", label="看食谱")
        self.rows = {"day": [NS(name="day1", docstatus=0)], "Stock Entry": [NS(docstatus=1), NS(docstatus=0)],
                     "samples": [NS(docstatus=0)], "checks": [NS(docstatus=1)],
                     "findings": [NS(progress="待复核")], "handover": []}
        self.oc = NS(scope=Mock(return_value=self.site), period_date=Mock(side_effect=date.fromisoformat),
                     _overview=Mock(return_value=(self.meals, self.menu, "原说明", False)),
                     _list=lambda dt, label, filters: dict(kind="list", doctype=dt, label=label, filters=filters),
                     _component=lambda view, day, label: dict(kind="control", view=view, date=day, label=label))
        self.stock = NS(is_allowed=Mock(return_value=False))
        self.visible = Mock(side_effect=self.read)
        tasks = NS(visible=self.visible, form=lambda dt, name, label, **kw:
                   dict(kind="form", doctype=dt, name=name, label=label, **kw))
        common = NS(WEEK="week", DAY="day", SAMPLE="samples", FINDING="findings")
        ops = NS(common=common, home_tasks=tasks, operations_center=self.oc, supply_outlook=self.stock,
                 meal_operations=NS(PUBLIC="public", DELIVERY="handover", SAFETY="checks"))
        self.frappe = NS(has_permission=lambda dt, p, doc=None: dt not in self.denied and doc not in self.denied,
                         whitelist=Mock(return_value=lambda fn: fn))
        path = Path(__file__).parents[1] / "canteen_ops" / "home_day.py"
        spec = spec_from_file_location("home_day", path)
        self.api = module_from_spec(spec)
        with patch.dict(sys.modules, {"frappe": self.frappe, "frappe.utils": NS(getdate=lambda: TODAY),
                                     "tongjianyun.canteen_ops": ops}):
            spec.loader.exec_module(self.api)

    def read(self, dt, filters, fields):
        self.assertNotIn(dt, self.denied)
        self.assertEqual(filters["company"], "school")
        self.assertEqual(filters["docstatus"], ["<", 2])
        if dt == "day":
            self.assertEqual(filters["meal_week"], "w")
        elif dt == "Stock Entry":
            self.assertEqual(filters["custom_meal_kitchen_day"], "day1")
            self.assertEqual(filters["custom_meal_action"], "领用")
        else:
            self.assertEqual(filters["canteen"], "east")
        return self.rows[dt]

    def details(self, day=TODAY):
        data = self.api.details("east", str(day))
        return data, {row["key"]: row for row in data["checks"]}

    def test_count_confirmed_zero_preserve_actions_filter_sources_by_selected_day(self):
        data, checks = self.details()
        self.frappe.whitelist.assert_called_once_with(methods=["GET", "POST"])
        self.oc._overview.assert_called_once_with(self.site, TODAY)
        self.assertEqual((data["rows"], data["menu"], data["note"]), (self.meals, self.menu, "原说明"))
        self.assertEqual(checks["stock"]["action"]["view"], "prep")
        self.assertEqual(checks["close"]["action"]["view"], "close")
        self.assertIn("已确认 1 餐", checks["close"]["note"])
        self.assertEqual(checks["samples"]["state"], "待提交")
        for key, field in (("samples", "meal_date"), ("safety", "service_date"), ("findings", "due_date")):
            self.assertEqual(checks[key]["action"]["filters"][field], str(TODAY))

    def test_submitted_day_without_valid_proof_is_not_closed(self):
        self.rows["day"][0].docstatus = 1
        self.assertEqual(self.details()[1]["close"]["state"], "待核对")
        self.oc._overview.return_value = (self.meals, self.menu, "", True)
        self.assertEqual(self.details()[1]["close"]["state"], "已日结")

    def test_no_read_permission_skips_source_and_never_implies_zero(self):
        self.denied.update(self.rows)
        self.denied.add("week")
        data, checks = self.details()
        self.assertEqual(checks, {})
        self.assertFalse(data["rows"] or data["menu"])
        self.oc._overview.assert_not_called()
        self.visible.assert_not_called()

    def test_scope_denies_before_any_business_read(self):
        self.oc.scope.side_effect = PermissionError
        with self.assertRaises(PermissionError):
            self.details()
        self.oc.period_date.assert_not_called()
        self.oc._overview.assert_not_called()
        self.visible.assert_not_called()

    def test_forecast_action_uses_selected_date_without_running_preview_or_creating_day(self):
        tomorrow = TODAY + timedelta(days=1)
        self.rows["day"] = []
        self.stock.is_allowed.return_value = True
        data, checks = self.details(tomorrow)
        self.assertEqual(data["date"], str(tomorrow))
        self.assertEqual(checks["close"]["state"], "未到时间")
        self.assertEqual(checks["stock"]["action"]["view"], "forecast")
        self.assertEqual(checks["stock"]["action"]["date"], str(tomorrow))
        self.assertNotIn("Stock Entry", [v.args[0] for v in self.visible.call_args_list])

    def test_external_delivery_does_not_mix_in_kitchen_or_other_publications(self):
        self.site.service_mode = "园外供餐"
        self.menu.update(doctype="public", name="pub1")
        self.meals[0].update(status="部分拒收", actual=12, action=dict(kind="handovers", publication="pub1"))
        self.rows["handover"] = [NS(docstatus=1, result="接收"), NS(docstatus=1, result="拒收")]
        data, checks = self.details()
        self.assertTrue(data["external"])
        self.assertEqual(checks["handover"]["state"], "需处理")
        self.assertEqual(checks["handover"]["action"]["filters"]["publication"], "pub1")
        self.assertFalse({"stock", "close"} & checks.keys())
        self.assertEqual(data["rows"][0]["action"]["kind"], "handovers")
        self.denied.add("handover")
        data, checks = self.details()
        self.assertNotIn("handover", checks)
        self.assertIsNone(data["rows"][0]["actual"])
        self.assertEqual(data["rows"][0]["action"], self.menu)

    def test_ambiguous_execution_does_not_choose_an_arbitrary_day(self):
        self.rows["day"].append(NS(name="day2", docstatus=0))
        _, checks = self.details()
        self.assertEqual(checks["close"]["state"], "需处理")
        self.assertEqual(checks["close"]["action"]["kind"], "list")
        self.assertNotIn("stock", checks)
