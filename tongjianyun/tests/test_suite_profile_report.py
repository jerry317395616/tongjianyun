from unittest import TestCase
from unittest.mock import patch

from tongjianyun import report_analysis, weekly_nutrition_api
from tongjianyun.canteen_ops import flow_assistant


class ProfileReportTests(TestCase):
    def test_table_escapes_food_names_and_missing_values_are_not_zero(self):
        table = report_analysis._table(["分类"], [["<img onerror=alert(1)>"]])
        self.assertNotIn("<img", table)
        self.assertEqual(report_analysis._value({"value": None}), "待核对")
        self.assertEqual(report_analysis._value({"value": 0, "estimated": 0}), "0")
        self.assertEqual(report_analysis._value({"value": 2.55, "estimated": 1}), "2.55 *")

    def test_no_obsolete_remote_generation_or_download_actions(self):
        for name in ("generate", "report_data", "download", "result", "preview", "discard", "_rpc"):
            self.assertFalse(hasattr(weekly_nutrition_api, name), name)
        with patch.object(weekly_nutrition_api, "_authorized_source", side_effect=PermissionError), \
                patch.object(flow_assistant, "preview") as preview:
            with self.assertRaises(PermissionError):
                weekly_nutrition_api.flow_preview(week_name="unavailable")
            preview.assert_not_called()

    def test_replacing_a_week_invalidates_preview_even_with_the_same_numbers(self):
        from types import SimpleNamespace

        site = SimpleNamespace(company="园所", name="A")
        report = dict(topic="menu", date="2026-12-14", period="week", facts={"count": 5},
                      sources=[dict(doctype="Meal Planning Week", name="W1")])
        with patch.object(flow_assistant, "frappe") as api:
            api.session.user = "test"
            old = flow_assistant._fingerprint(site, report)
            report["sources"][0]["name"] = "W2"
            self.assertNotEqual(old, flow_assistant._fingerprint(site, report))
