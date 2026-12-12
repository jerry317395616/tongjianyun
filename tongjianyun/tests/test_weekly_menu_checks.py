from datetime import date

from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import patch

import frappe

from tongjianyun import preschool_nutrition as template, weekly_menu_checks as checks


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

    def test_preschool_targets_follow_birthday_sex_and_mode(self):
        students = [dict(date_of_birth="2022-12-09", gender="Female"), dict(date_of_birth="2020-12-01", gender="Male")]
        tue = template.summarize_roster(date(2026, 12, 8), students)
        wed = template.summarize_roster(date(2026, 12, 9), students)
        self.assertEqual(tue["groups"][0]["girls"], 1)
        self.assertEqual(wed["groups"][1]["girls"], 1)
        full = template.targets(tue, "全日制")
        boarding = template.targets(tue, "寄宿制")
        self.assertEqual(full["energy"], (1150 + 1600) / 2 * 0.8)
        self.assertEqual(boarding["protein"], (30 + 35) / 2 * 0.9)
        self.assertEqual(boarding["calcium"], full["calcium"])
        self.assertGreater(template.targets(wed, "全日制")["energy"], full["energy"])
        invalid = template.summarize_roster(date(2026, 12, 8), students + [
            dict(date_of_birth=None, gender=None), dict(date_of_birth="2011-12-01", gender="Male")])
        self.assertEqual((invalid["missing_birth"], invalid["missing_sex"], invalid["outside"]), (1, 1, 1))
        self.assertFalse(template.targets(invalid, "全日制"))
        with self.assertRaises(ValueError):
            template.standard("自主经营")

    def test_template_week_uses_student_days_and_keeps_gaps_distinct(self):
        one = template.summarize_roster(date(2026, 12, 8), [dict(date_of_birth="2022-12-08", gender="Male")])
        two = template.summarize_roster(date(2026, 12, 9), [dict(date_of_birth="2022-12-08", gender="Male")] * 2)
        dates = ["2026-12-08", "2026-12-09", "2026-12-10"]
        roster = dict(zip(dates, [one, two, one], strict=True))
        expected = dict(zip(dates, [["午餐"], ["午餐"], []], strict=True))
        totals = {"meals": [{"date": d, "meal": "午餐", "metrics": []} for d in dates[:2]],
                  "days": [{"date": d, "metrics": [metric(k, energy if k == "energy" else 1000) for k in template.KEYS]}
                           for d, energy in zip(dates[:2], [800, 1200], strict=True)]}
        config = template.standard("全日制")
        result = template.evaluate(totals, expected, roster, config["mode"])
        self.assertEqual(result["comparisons"][0]["status"], "低于参考目标")
        energy = result["averages"][0]
        self.assertAlmostEqual(energy["value"], (800 + 2400) / 3)
        self.assertAlmostEqual(energy["min"], 1040)
        self.assertEqual(energy["status"], "达标")
        self.assertEqual(result["week"]["rate"], 100)
        report = dict(totals, standard=config, compliance=result, roster=roster, allergies=[])
        with patch.object(checks, "_report", return_value=report):
            self.assertEqual(checks.check_submission("week")["standard"], config)
            totals["meals"][0]["metrics"] = [dict(metric("protein", 0, covered=0), label="蛋白质")]
            with self.assertRaisesRegex(frappe.ValidationError, "缺少蛋白质"):
                checks.check_submission("week")
        totals["days"][0]["metrics"][0]["covered"] = 0
        incomplete = template.evaluate(totals, expected, roster, config["mode"])
        self.assertIsNone(incomplete["averages"][0]["value"])
        self.assertEqual(incomplete["averages"][0]["status"], "资料待补")
        self.assertIsNone(incomplete["week"]["rate"])
        roster[dates[0]] = template.summarize_roster(date(2026, 12, 8), [])
        self.assertIn("没有有效在册学生", checks._standard_notice(report))

    def test_diet_warnings_and_severe_conflicts_are_distinct(self):
        labels = checks._terms("蛋，牛奶、虾仁")
        self.assertEqual(checks.conflicts(labels, {"critical": {"牛奶", "虾"}, "caution": {"虾", "鱼", "牛奶"}}),
                         (["牛奶"], ["虾"]))

    def test_automatic_gross_weight_needs_a_published_recipe_and_valid_net_quantities(self):
        from tongjianyun.meal_weights import published_weight_basis
        from tongjianyun.standard_recipes import MARKER, NET_QTY, PUBLISHED, STATE

        item = frappe._dict({"qty": 50, "uom": "g", NET_QTY: 45})
        fields = {MARKER: 1, STATE: PUBLISHED}
        bom = SimpleNamespace(docstatus=1, is_active=True, items=[item], get=fields.get)
        plans = [SimpleNamespace(po_items=[frappe._dict(bom_no="BOM1")])]
        with patch.object(frappe, "get_doc", return_value=bom):
            self.assertTrue(published_weight_basis(plans))
            for invalid in (None, 0, 51):
                item[NET_QTY] = invalid
                self.assertFalse(published_weight_basis(plans))
            item[NET_QTY] = 50
            self.assertTrue(published_weight_basis(plans))
            fields[MARKER] = 0
            self.assertFalse(published_weight_basis(plans))
            fields[MARKER], fields[STATE] = 1, "草稿"
            self.assertFalse(published_weight_basis(plans))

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
            checks.check_submission("weekly menu", for_review=True)
            report["standard"] = {"template": True}
            report["compliance"]["days"] = {}
            checks.check_submission("weekly menu", for_review=True)
            report["compliance"]["comparisons"][0]["status"] = "资料待补"
            with self.assertRaisesRegex(frappe.ValidationError, "缺少蛋白质资料"):
                checks.check_submission("weekly menu", for_review=True)
            report["allergies"].append(dict(date=self.day, slot="午餐", dish="虾仁", critical=["虾仁"]))
            with self.assertRaisesRegex(frappe.ValidationError, "午餐 · 虾仁.*禁止共餐"):
                checks.check_submission("weekly menu", for_review=True)
            with self.assertRaisesRegex(frappe.ValidationError, "午餐 · 虾仁.*禁止共餐"):
                checks.check_submission("weekly menu")
