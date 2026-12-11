from unittest import TestCase
from unittest.mock import patch

import frappe

from tongjianyun import weekly_menu_checks as checks


def metric(key, value, covered=1, total=1):
    return {"key": key, "value": value, "covered": covered, "total": total}


class TestWeeklyMenuChecks(TestCase):
    def setUp(self):
        self.day = "2026-12-08"

    def test_compliance_requires_complete_days_and_counts_zero_as_measured(self):
        standard = checks.parse_standard({"source": "本园测试标准", "rows": [
            {"scope": "每日", "key": "energy", "min": 80},
            {"scope": "早餐", "key": "sodium", "max": "0"},
        ]})
        totals = {
            "days": [{"date": self.day, "metrics": [metric("energy", 100)]}],
            "meals": [{"date": self.day, "meal": "早餐", "metrics": [metric("sodium", 0)]}],
        }
        expected = {self.day: ["早餐", "午餐"]}
        incomplete = checks._compliance(totals, standard, expected)
        self.assertEqual(incomplete["week"], {"expected": 2, "checked": 1, "rate": None})
        self.assertEqual(incomplete["comparisons"][0]["status"], "资料待补")
        totals["meals"].append({"date": self.day, "meal": "午餐", "metrics": []})
        expected_result = {"expected": 2, "checked": 2, "rate": 100}
        self.assertEqual(checks._compliance(totals, standard, expected)["week"], expected_result)
        totals["meals"][0]["metrics"] = [metric("sodium", 5)]
        result = checks._compliance(totals, standard, expected)
        self.assertEqual(result["days"][self.day]["rate"], 50)
        self.assertEqual(result["comparisons"][1]["status"], "高于上限")

    def test_invalid_standard_and_incomplete_nutrient_do_not_yield_a_pass_rate(self):
        row = {"scope": "午餐", "key": "protein", "min": "0.5", "max": "5"}
        with self.assertRaises(ValueError):
            checks.parse_standard({"source": "测试", "rows": [row, row]})
        with self.assertRaises(ValueError):
            checks.parse_standard({"source": "测试", "rows": [{**row, "min": "NaN"}]})
        with self.assertRaises(ValueError):
            checks.parse_standard({"rows": [row]})
        standard = checks.parse_standard({"source": "测试", "rows": [row]})
        totals = {"days": [], "meals": [{"date": self.day, "meal": "午餐", "metrics": [metric("protein", 2, 1, 2)]}]}
        self.assertIsNone(checks._compliance(totals, standard, {self.day: ["午餐"]})["week"]["rate"])

    def test_diet_warnings_and_severe_conflicts_are_distinct(self):
        labels = checks._terms("蛋，牛奶、虾仁")
        self.assertEqual(checks.conflicts(labels, {"critical": {"牛奶", "虾"}, "caution": {"虾", "鱼", "牛奶"}}),
                         (["牛奶"], ["虾"]))

    def test_submission_rejects_missing_data_out_of_range_and_confirmed_allergens(self):
        metrics = [dict(metric(key, 1), label=label) for key, (label, _) in checks.NUTRIENTS.items()]
        standard = {"rows": [{"scope": "午餐", "key": "protein", "min": 1}]}
        report = {"allergies": [], "has_canteen": True, "can_configure": False,
                  "meals": [{"date": self.day, "meal": "午餐", "metrics": metrics}],
                  "standard": standard, "compliance": {"week": {"expected": 1}, "comparisons": []}}
        with patch.object(checks, "_report", return_value=report):
            checks.check_submission("weekly menu")
            report["standard"] = {"rows": []}
            with self.assertRaisesRegex(frappe.ValidationError, "标准尚未配置.*园务负责人"):
                checks.check_submission("weekly menu")
            report["can_configure"] = True
            with self.assertRaisesRegex(frappe.ValidationError, "营养提醒 → 配置营养标准"):
                checks.check_submission("weekly menu")
            report["has_canteen"] = False
            with self.assertRaisesRegex(frappe.ValidationError, "尚未关联食堂"):
                checks.check_submission("weekly menu")
            report["has_canteen"] = True
            report["standard"] = standard
            report["compliance"]["week"]["expected"] = 0
            with self.assertRaisesRegex(frappe.ValidationError, "没有适用于本周"):
                checks.check_submission("weekly menu")
            report["compliance"]["week"]["expected"] = 1
            metrics[1]["covered"] = 0
            with self.assertRaisesRegex(frappe.ValidationError, "午餐缺少蛋白质"):
                checks.check_submission("weekly menu")
            metrics[1]["covered"] = 1
            report["compliance"]["comparisons"].append(
                {"date": self.day, "scope": "午餐", "label": "蛋白质", "status": "低于下限"})
            with self.assertRaisesRegex(frappe.ValidationError, "午餐 · 蛋白质低于下限"):
                checks.check_submission("weekly menu")
            report["allergies"].append(dict(date=self.day, slot="午餐", dish="虾仁", critical=["虾仁"]))
            with self.assertRaisesRegex(frappe.ValidationError, "午餐 · 虾仁.*禁止共餐"):
                checks.check_submission("weekly menu")
