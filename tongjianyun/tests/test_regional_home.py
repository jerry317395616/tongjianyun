"""No accounts or business records are written by these tests."""

from collections import Counter, defaultdict
from datetime import datetime
import json
from unittest import TestCase
from unittest.mock import Mock, patch

import frappe

from tongjianyun import business_roles as roles
from tongjianyun.tongjianyun_supervision import regional_home as home

D = frappe._dict
NOW = datetime(2026, 12, 16, 12)
DAY = NOW.date()


class TestRegionalHome(TestCase):
    def test_login_routes_only_dedicated_regulators(self):
        def login(assigned, **options):
            request = D(method="POST", path="/api/method/login")
            response = Mock(status_code=200)
            response.get_json.return_value = {"message": "Logged In", "home_page": "/desk", **options}
            with (
                patch.object(home.frappe, "get_roles", return_value=assigned),
                patch.object(home.frappe, "session", D(user="test")),
            ):
                home.login_home(response, request)
            return (
                json.loads(response.set_data.call_args.args[0])["home_page"]
                if response.set_data.called
                else None
            )

        for role in roles.SUPERVISION_ROLES:
            self.assertEqual(login(["Desk User", role]), "/desk/regional-home")
            self.assertIsNone(login([role], redirect_to="/desk/other"))
            self.assertIsNone(login([role], message="No App"))
        for role in roles.SCHOOL_ROLES:
            self.assertEqual(login([role, "Suite User"]), "/desk/膳食与食堂")
            self.assertIsNone(login([role], home_page="/desk/my-page"))
            self.assertIsNone(login([role], redirect_to="/desk/other"))
        for assigned in (
            [roles.ADMIN, "System Manager"],
            [roles.PARENT],
            ["System Manager"],
            [roles.BUYER, roles.SUPERVISION_ROLES[0]],
        ):
            self.assertIsNone(login(assigned))

    def test_unauthorized_actor_cannot_read_board(self):
        with (
            patch.object(home.board, "_scope", side_effect=frappe.PermissionError),
            patch.object(home.board, "_schools") as schools,
        ):
            with self.assertRaises(frappe.PermissionError):
                home.overview()
            schools.assert_not_called()

    def test_no_grants_never_run_wide_queries(self):
        with (
            patch.object(home.board, "_scope", return_value=("集团管理员", set())),
            patch.object(home.board, "_schools", return_value=({}, {})),
            patch.object(home.workforce, "_register") as staff,
            patch.object(home.visits, "build") as visits,
            patch.object(home.directory, "_records") as directory,
        ):
            self.assertEqual(home.overview()["schools"], [])
            for query in (staff, visits, directory):
                query.assert_not_called()

    def test_detail_rights_intersect_enabled_scoped_schools(self):
        schools = {k: dict(name=k, sites=[], students=None) for k in "ABC"}
        profiles = [
            dict(company=k, school_name=k, area_label="", missing=[], rights=grants, disabled=k == "C")
            for k, grants in [
                ("A", ["workers"]),
                ("B", ["companion"]),
                ("C", ["workers"]),
                ("D", ["companion"]),
            ]
        ]
        with (
            patch.object(home, "now_datetime", return_value=NOW),
            patch.object(home.board, "_scope", return_value=("集团管理员", set(schools))),
            patch.object(home.board, "_schools", return_value=(schools, {})),
            patch.object(home.board, "_enrollment"),
            patch.object(home.directory, "_records", return_value=(profiles, {})),
            patch.object(home, "_workforce", return_value={"A": {"count": 1}}) as staff,
            patch.object(home, "_visits", return_value={"B": {"required": 0}}) as visits,
        ):
            result = home.overview()
            staff.assert_called_once_with({"A"}, NOW)
            visits.assert_called_once_with({"B"}, {}, DAY, False)
            self.assertEqual(result["start"], "2026-12-14")
            a, b, c = result["schools"]
            self.assertIsNone(a["visits"])
            self.assertIsNone(b["workers"])
            self.assertIsNone(c["complete"])
            self.assertIsNone(c["people"])

    def test_workforce_uses_highest_risk_once_per_worker(self):
        def member(state):
            return dict(company="A", worker="sensitive", state=state, morning="异常", noon="—")

        with (
            patch.object(home.workforce, "_register", return_value={"members": [1, 2]}),
            patch.object(home.workforce, "_summary", side_effect=[member("即将到期"), member("已过期")]),
        ):
            result = home._workforce({"A"}, NOW)
            self.assertEqual(result, {"A": dict(count=1, soon=0, expired=1, checks=2)})

    def test_only_permitted_companion_aggregates(self):
        sites = {"k": (D(company="A"), {}), "j": (D(company="B"), {})}
        booking = D(company="A", canteen="k", meal_date=DAY, applicant="other", stage="待审核")
        facts = {("k", DAY, "午餐"): Counter(required=2, done=1), ("j", DAY, "早餐"): Counter(required=10)}
        with (
            patch.object(
                home.visits,
                "build",
                return_value=D(bookings=[booking, D(booking, applicant=frappe.session.user)]),
            ) as build,
            patch.object(home.visits, "_facts", return_value=(set(), facts)),
        ):
            stats = home._visits({"A"}, sites, DAY, True)
            self.assertEqual(stats, {"A": dict(required=2, done=1, unknown=0, pending=1)})
            self.assertEqual(set(build.call_args.args[0].sites), {"k"})

    def test_findings_scoped_by_both_company_and_site(self):
        a = D(company="A", canteen="k", progress="已销项")
        with patch.object(
            home.board, "_rows", return_value=[a, D(a, company="B"), D(a, canteen="j"), D(a, progress="待复核")]
        ):
            counts = home._findings({"k": (D(company="A"), {})}, {})
            self.assertEqual(counts, {"A": Counter(total=2, closed=1)})

    def test_meal_evidence_uses_verified_servings(self):
        site = dict(
            today_count=5, expected=3, closed=1, missing=1, findings=[{"late": True}], meals=3, sampled=2
        )
        row = home._project(dict(name="A", sites=[site]), {}, {}, {}, defaultdict(Counter))
        self.assertEqual((row["people"], row["samples"], row["late"]), (5, 1, 1))
