"""Offline tests of the menu path, including the actual Flow projection."""
from datetime import date, timedelta
from importlib.util import module_from_spec, spec_from_file_location
from pathlib import Path
import sys
from types import SimpleNamespace as NS
from unittest import TestCase
from unittest.mock import Mock, patch

from tongjianyun.canteen_ops import menu_briefing as menu


class Row(dict):
    __getattr__ = dict.get


DAY = date(2026, 12, 14)
PREVIOUS = DAY - timedelta(days=7)


def meal(day, plan, stopped=False):
    return Row(meal_date=day, meal_type="午餐", menu="菜名不用于匹配", production_plan=plan,
               service_suspended=stopped)


def nutrition():
    values = [dict(key="sodium", date=str(DAY), scope="午餐", label="钠", unit="mg",
                   value=120, max=100, status="高于上限"),
              dict(key="protein", date=str(DAY), scope="每日", label="蛋白质", status="资料待补")]
    return dict(ingredient_count=3, frozen=True, days=[], meals=[dict(date=str(DAY), meal="午餐",
                metrics=[dict(key="sodium", estimated=1)])], compliance={
                    "week": dict(expected=2, checked=1, rate=None), "comparisons": values})


class MenuBriefingTests(TestCase):
    def setUp(self):
        self.site = Row(company="company-private", name="canteen-private", service_mode="自主经营")
        self.current = Row(name="week-secret", docstatus=0, meals=[
            meal(DAY, "a"), meal(DAY + timedelta(days=1), "b"), meal(DAY + timedelta(days=2), "off", True)])
        self.prior = Row(name="prior-secret", docstatus=1, meals=[meal(PREVIOUS, "old")])
        self.weeks = {DAY: self.current, PREVIOUS: self.prior}
        self.denied = set()
        self.effective = Mock(return_value=[meal(PREVIOUS, "pre-launch"), meal(PREVIOUS + timedelta(days=1), "new")])
        self.diagnostics = Mock(return_value=nutrition())

        def visible(dt, filters, fields):
            self.assertEqual(filters["company"], self.site.company)
            self.assertEqual(filters["custom_tjy_canteen"], self.site.name)
            week = self.weeks.get(filters["week_start"])
            return [week] if week else []

        def expected(week, meals):
            return {day: ([] if row.service_suspended else [slot]) for (day, slot), row in meals.items()
                    if day != str(PREVIOUS)}

        def plan(week, row):
            self.assertIn(row.production_plan, ("a", "b", "new"))
            dish = Row(item_code="dish-secret", custom_dish_name="青菜豆腐", bom_no=row.production_plan)
            return Row(docstatus=0, po_items=[dish, dish])

        common = NS(WEEK="Meal Planning Week", TASK="task", DAY="day", SAMPLE="sample", DISPATCH="dispatch",
                    STATEMENT="statement", CANTEEN="canteen",
                    DELIVERY="delivery", RECEIVING="receiving", linked=lambda dt, key: next(
                        w for w in self.weeks.values() if w.name == key), require=lambda ok, msg: self.assertTrue(ok))
        common.permission = common.require
        ops = NS(common=common, menu_briefing=menu, home_tasks=NS(visible=visible, form=lambda *a: a),
                 service_flow=NS(monday_of=lambda day: day - timedelta(days=day.weekday())),
                 meal_operations=NS(), reports=NS())
        app = NS(business_roles=NS(), meal_planning=NS(_bound_plan=plan, _json=lambda x: x),
                 preschool_nutrition=NS(SNAPSHOT="ref"),
                 weekly_menu_checks=NS(_expected=expected, diagnostics=self.diagnostics))
        modules = {"frappe": NS(has_permission=lambda dt, action, doc=None: doc not in self.denied),
                   "frappe.utils": NS(flt=float, getdate=lambda d=None: d or PREVIOUS, now_datetime=None),
                   "tongjianyun": app, "tongjianyun.canteen_ops": ops,
                   "tongjianyun.meal_adjustments": NS(get_effective_meals=self.effective)}
        self.enterContext(patch.dict(sys.modules, modules))
        spec = spec_from_file_location("menu_test_briefing", Path(menu.__file__).with_name("briefing.py"))
        self.briefing = module_from_spec(spec)
        spec.loader.exec_module(self.briefing)

    def query(self):
        return self.briefing.describe(self.site, None, question="下周食谱，减少本周重复 private-question")

    def test_effective_meals_custom_estimate_and_private_flow_projection(self):
        report = self.query()
        facts = report["facts"]
        self.assertEqual(report["date"], str(DAY))
        self.assertEqual(facts["与前一周重复菜品种数"], 1)
        self.assertEqual(facts["周内重复菜品种数"], 1)
        self.assertEqual((facts["已编排餐次"], facts["停供餐次"]), (2, 1))
        self.assertEqual((facts["偏离参考指标"], facts["含估算指标"], facts["待补或待编排指标"]), (1, 1, 1))
        self.assertNotIn("周营养达标率（%）", facts)
        self.effective.assert_called_once_with(self.prior)
        lines = " ".join(report["lines"])
        for label in ("青菜豆腐", "2026-12-15 午餐", "钠", "含估算", "高于上限", "资料待补"):
            self.assertIn(label, lines)
        prompt = self.briefing.prompt(report)
        self.assertTrue(all(type(n) in (int, float) for n in facts.values()))
        for private in ("青菜豆腐", "private", "secret", "钠", "蛋白质"):
            self.assertNotIn(private, prompt)

    def test_denied_previous_doc_or_plan_never_causes_a_zero_overlap(self):
        for key in ("prior-secret", "new"):
            self.denied = {key}
            report = self.query()
            self.assertNotIn("与前一周重复菜品种数", report["facts"])
            self.assertNotIn("前一周已编排餐次", report["facts"])
            self.assertIn("周内重复菜品种数", report["facts"])

    def test_no_target_week_keeps_rotation_advice_local(self):
        del self.weeks[DAY]
        report = self.query()
        self.assertIn("优先轮换 · 青菜豆腐", " ".join(report["lines"]))
        self.assertIn("按规则推荐", report["note"])
        self.assertNotIn("与前一周重复菜品种数", report["facts"])
        self.diagnostics.assert_not_called()

    def test_inaccessible_current_plan_disables_nutrition(self):
        self.denied.add("b")
        report = self.query()
        self.assertNotIn("周内重复菜品种数", report["facts"])
        self.diagnostics.assert_not_called()

    def test_historical_missing_standard_does_not_use_current_rules(self):
        self.current.update(docstatus=1, population_snapshot={})
        self.effective.side_effect = lambda week: week.meals
        report = self.query()
        self.assertIn("缺少营养标准快照", " ".join(report["lines"]))
        self.diagnostics.assert_not_called()

    def test_weighted_template_does_not_double_count_daily_or_disclose_roster(self):
        report = nutrition()
        report["roster"] = {"student": "private"}
        report["compliance"].update(week=dict(expected=1, checked=1, rate=0), averages=[
            dict(key="energy", label="能量", estimated=True, min=500, value=430, unit="kcal", status="低于参考目标")])
        self.diagnostics.return_value = report
        result = self.query()
        self.assertEqual(result["facts"]["周营养达标率（%）"], 0)
        self.assertEqual(result["facts"]["偏离参考指标"], 1)
        self.assertIn("周日均 · 能量 · 低于参考目标", " ".join(result["lines"]))
        self.assertNotIn("student", str(result))

    def test_missing_historical_recipe_snapshot_never_uses_new_values(self):
        self.current.update(docstatus=1, population_snapshot={"ref": {"standard": {"source": "saved"}}})
        self.effective.side_effect = lambda week: week.meals
        self.diagnostics.return_value["frozen"] = False
        report = self.query()
        self.assertIn("缺少配方营养快照", " ".join(report["lines"]))
        self.assertNotIn("周营养指标", report["facts"])

    def test_external_site_does_not_offer_rule_based_drafts(self):
        self.site.service_mode = "园外供餐"
        report = self.query()
        self.assertFalse(report["facts"])
        self.assertIn("供餐方", report["note"])
        self.assertNotIn("按规则推荐", report["note"])
        self.diagnostics.assert_not_called()
