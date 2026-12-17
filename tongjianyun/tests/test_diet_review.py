"""Synthetic district permissions, workflow, verified nutrition and price monitoring."""

import base64
from datetime import date
from decimal import Decimal
from io import BytesIO
import json
from unittest import TestCase
from unittest.mock import patch, Mock

import frappe
from openpyxl import load_workbook

from tongjianyun.tongjianyun_supervision import (
    diet_files as files,
    diet_scope as scope,
    diet_guidance as g,
    diet_reports as reports,
)

D = frappe._dict
DAY = date(2026, 12, 17)
ITEM = dict(code="x", title="大米", unit="Kg")


def edited(value):
    wb = load_workbook(BytesIO(base64.b64decode(files.workbook([ITEM]))))
    wb.active["D2"] = value
    out = BytesIO()
    wb.save(out)
    return base64.b64encode(out.getvalue()).decode()


def doc(**changes):
    return D(
        dict(
            dict(
                name="A",
                stage="待审核",
                owner="maker",
                reviewer="",
                recipients='["A","B"]',
                area_code="city",
                currency="CNY",
                agency="机构",
                valid_from=DAY,
                valid_to=DAY,
                reference_no="G",
                prices=json.dumps([dict(**ITEM, rate="3")]),
                history="[]",
                modified="v1",
            ),
            **changes,
        )
    )


class TestImports(TestCase):
    def test_template_round_trip(self):
        self.assertEqual(files.parse(edited(2.5), [ITEM]), [dict(**ITEM, rate="2.5")])
        for value in (None, "=SUM(1,2)", -1, 0, "NaN", 0.0000001):
            with self.assertRaises(frappe.ValidationError):
                files.parse(edited(value), [ITEM])

    def test_invalid_rows_and_attachment(self):
        row = ("x", "大米", "Kg", 2)
        for rows in [(row, row), [("x", "大米", "g", 1)], [("x", "旧名", "Kg", 1)]]:
            with self.assertRaises(frappe.ValidationError):
                files.validate(rows, [ITEM])
        with self.assertRaises(frappe.ValidationError):
            files.validate([(1, "大米", "Kg", 1), ("1", "大米", "Kg", 2)], [dict(ITEM, code="1")])
        with self.assertRaises(frappe.ValidationError):
            files.original(base64.b64encode(b"test").decode(), "pdf")
        with self.assertRaises(frappe.ValidationError):
            files.parse("broken", [ITEM])


class TestBoundaries(TestCase):
    def test_editor_is_explicit_and_depends_on_existing_grant(self):
        role = "市级监管员"
        area = {"codes": ["01", "02"]}
        grant = D(assigned_role=role, actions="read,guide_editor", jurisdiction="01/02")
        self.assertNotIn("guide_editor", scope.directory._rights(role, grant, area))
        grant.actions += ",meal_cost"
        self.assertIn("guide_editor", scope.directory._rights(role, grant, area))
        grant.update(assigned_role="集团管理员", jurisdiction="")
        self.assertNotIn("guide_editor", scope.directory._rights("集团管理员", grant, area))

    def test_jurisdiction_needs_all_direct_school_grants(self):
        areas = {
            "city": dict(disabled=False, level="市级", codes=["province", "city"], label="市"),
            "county": dict(disabled=False, level="区县", codes=["province", "city", "county"], label="县"),
        }
        grants = [dict(company="A", disabled=False, rights=["guide_editor"])]
        with (
            patch.object(scope.board, "_scope", return_value=("市级监管员", {"A", "B"})),
            patch.object(scope.directory, "_records", return_value=(grants, {})),
            patch.object(scope.geography, "paths", return_value=areas),
            patch.object(scope.board, "_rows", return_value=[D(company=k, area="county") for k in ("A", "B")]),
        ):
            self.assertFalse(scope.jurisdictions({"A": {}, "B": {}}, False))
            grants.append(dict(grants[0], company="B"))
            self.assertEqual(set(scope.jurisdictions({"A": {}, "B": {}}, False)), {"city"})

    def test_only_authorized_schools_in_cards(self):
        paths = {"A": {"city": 1}, "B": {"other": 1}, "C": {"city": 1}}
        self.assertIsNone(g._card(doc(), paths, {}, "viewer", False))
        card = g._card(doc(stage="已发布"), paths, {}, "viewer", False)
        self.assertEqual(card["schools"], ["A"])
        self.assertFalse(card["actions"])
        self.assertIsNone(g._card(doc(stage="已发布"), {"C": {"city": 1}}, {}, "viewer", False))

    def test_reassignment_blocks_release_and_allows_admin_to_retire_old_bulletin(self):
        row = doc(stage="已发布")
        self.assertIsNone(g._card(row, {}, {}, "viewer", False))
        card = g._card(row, {}, {}, "admin", True)
        self.assertEqual(card["actions"], ["撤销"])
        self.assertTrue(card["scope_changed"])
        self.assertEqual(card["schools"], [])
        row.stage = "已审核"
        self.assertNotIn("发布", g._card(row, {}, {}, "admin", True)["actions"])

    def test_two_person_rule_and_no_self_approval(self):
        self.assertEqual(g._decision(doc(), "maker", True), ["撤回"])
        self.assertIn("审核通过", g._decision(doc(), "reviewer", True))
        row = doc(stage="已审核", reviewer="reviewer")
        self.assertNotIn("发布", g._decision(row, "reviewer", True))
        self.assertIn("发布", g._decision(row, "maker", True))
        self.assertFalse(g._decision(row, "maker", False))
        self.assertFalse(g._decision(doc(stage="已撤销"), "maker", True))

    def test_visible_requires_explicit_school_role(self):
        with patch.object(scope, "school_views", return_value=({"A"}, set())):
            for kind in ("monitor", "compliance"):
                with self.assertRaises(frappe.PermissionError):
                    scope.view(kind, True)
        with patch.object(scope, "school_views", return_value=(set(), {"A"})):
            with self.assertRaises(frappe.PermissionError):
                scope.view("prices", True)

    def test_stale_and_conflicting_version_rejected(self):
        row = doc(stage="已审核", reviewer="reviewer")
        with (
            patch.object(g.directory, "_locked"),
            patch.object(g, "_visible", return_value=(row, {"actions": ["发布"]})),
            patch.object(g.board, "_rows", return_value=[doc(stage="已发布")]),
        ):
            for version in ("v1", "old"):
                with self.assertRaises(frappe.ValidationError):
                    g.decide("A", version, "发布")

    def test_approval_publication_and_withdrawal(self):
        row = doc(save=Mock())
        with (
            patch.object(g.directory, "_locked"),
            patch.object(
                g,
                "_visible",
                side_effect=lambda name: (row, {"actions": g._decision(row, frappe.session.user, True)}),
            ),
            patch.object(g, "_check_conflict"),
            patch.object(g.prices, "admin_items", return_value=[ITEM]),
            patch.object(frappe, "session", D(user="reviewer")),
        ):
            self.assertEqual(g.decide("A", "v1", "审核通过"), "已审核")
            with self.assertRaises(frappe.PermissionError):
                g.decide("A", "v1", "发布")
            frappe.session.user = "maker"
            self.assertEqual(g.decide("A", "v1", "发布"), "已发布")
            self.assertEqual(g.decide("A", "v1", "撤销", "重新核对"), "已撤销")
            self.assertEqual(len(json.loads(row.history)), 3)


class TestReporting(TestCase):
    def test_deviation_and_priority(self):
        po = D(base_net_rate=22, conversion_factor=2)

        def guide(rate, priority):
            return D(
                stock_uom="Kg",
                valid_from=DAY,
                valid_to=DAY,
                unit_rate=rate,
                currency="CNY",
                priority=priority,
                authority="文件",
            )

        def check(pool):
            return reports._price(po, "Kg", DAY, "CNY", (5, 15), pool)

        self.assertEqual(check([])["status"], "暂无指导价")
        self.assertEqual(check([guide(8, 1)])["status"], "预警")
        self.assertEqual(check([guide(8, 1), guide(10, 2)])["delta"], Decimal(10))
        self.assertEqual(check([guide(10, 2), guide(9, 2)])["status"], "指导价冲突")
        self.assertEqual(check([guide(10, 2), guide(12, 3)])["status"], "正常")
        self.assertEqual(check([D(guide(2, 1), currency="USD")])["status"], "单位或币种待核对")
        po.returned_qty = 1
        self.assertIsNone(check([guide(5, 2)])["delta"])

    def test_one_region_applies_only_to_current_recipients(self):
        with (
            patch.object(frappe.db, "table_exists", return_value=True),
            patch.object(g, "membership", return_value={"A": {"city": 1}, "B": {"moved": 1}, "C": {"city": 1}}),
            patch.object(g.board, "_rows", return_value=[doc(stage="已发布")]),
        ):
            self.assertEqual(
                [(r.company, r.unit_rate) for r in g.regional_rates(["A", "B", "C"], DAY, DAY)], [("A", "3")]
            )

    def test_age_and_missing_roster(self):
        roster = dict(groups=[dict(age=4, boys=3, girls=1)], total=4, ready=True)
        self.assertEqual(reports._for_age(roster, 4)["total"], 4)
        self.assertFalse(reports._for_age(roster, 5)["ready"])
        self.assertIsNone(reports._score([dict(metrics=[], status="学籍待补")])["rate"])

    def test_period_uses_weighted_reference_not_mean_daily_rates(self):
        def row(value, weight):
            return dict(
                metrics=[
                    dict(key=k, min=10, max=None, value=value, status="达标" if value >= 10 else "低于参考目标")
                    for k in reports.preschool.KEYS
                ],
                weight=weight,
                status="已核对",
            )

        self.assertEqual(reports._period_score([row(8, 1), row(11, 3)])["rate"], 100)
        self.assertEqual(reports._period_score([row(8, 4), row(11, 1)])["rate"], 0)
        self.assertIsNone(reports._period_score([row(8, 4), dict(metrics=[], status="资料待补")])["rate"])

    def test_upper_limit_is_not_inferred(self):
        metric = dict(value=100, min=50, max=None, status="达标")
        result = reports._score(
            [dict(metrics=[metric, dict(metric, max=80, status="高于上限")], status="已核对")]
        )
        self.assertEqual((result["high"], result["rate"]), (1, 50))
