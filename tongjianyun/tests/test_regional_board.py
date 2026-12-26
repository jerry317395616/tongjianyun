"""Use synthetic schools only. No account or permission is created by these tests."""
from datetime import date
from unittest import TestCase
from unittest.mock import patch

import frappe

from tongjianyun import business_roles as roles, role_controls
from tongjianyun.canteen_ops import regional_board as previous
from tongjianyun.setup import module_dock
from tongjianyun.tongjianyun_supervision import regional_board as b
from tongjianyun.tongjianyun_supervision import setup


class SupervisionTests(TestCase):
    def test_previously_loaded_pages_use_the_same_authorized_method(self):
        self.assertIs(previous.board, b.board)

    def test_add_only_one_module_to_site_dock(self):
        entries = [dict(link_type="Sidebar", link_to="膳食与食堂", title="原有标题", icon="utensils")]
        def save(app, rows):
            self.assertEqual(app, "tongjianyun")
            entries[:] = rows

        with (patch.object(frappe.db, "get_value", side_effect=lambda dt, *_: setup.APP if dt == "Module Def" else setup.MODULE),
              patch.object(frappe.db, "exists", return_value=True),
              patch.object(module_dock, "get_dock", return_value=None),
              patch.object(module_dock, "resolve_app_dock", side_effect=lambda *a, **kw: list(entries)),
              patch.object(module_dock, "save_site_dock", side_effect=save) as saved):
            setup.install()
            setup.install()
        self.assertEqual([e["link_to"] for e in entries], ["膳食与食堂", "区域监管中心"])
        self.assertEqual(entries[0]["title"], "原有标题")
        self.assertEqual(entries[1]["icon"], "shield-check")
        self.assertEqual(saved.call_count, 1)

    def test_separate_roles_and_period(self):
        for role in roles.SUPERVISION_ROLES:
            self.assertEqual(roles.supervision_role([role, "All", "Desk User"]), role)
            self.assertEqual(roles.supervision_role([role, "All", "Desk User", "Suite User"]), role)
            self.assertFalse(role_controls.conflicts([role]))
            for other in [roles.BUYER, roles.PARENT, roles.DIRECTOR, "System Manager", "Accounts User"]:
                self.assertTrue(role_controls.conflicts([role, other]))
        self.assertTrue(role_controls.conflicts(roles.SUPERVISION_ROLES[:2]))
        now = date(2026, 12, 15)
        self.assertEqual(b._period(None, None, now), (date(2026, 12, 14), date(2026, 12, 20)))
        for start, end in (("2026-12-15", "2026-12-12"), ("2026-01-01", "2026-12-15"), ([], "2026-12-01")):
            with self.assertRaises(frappe.ValidationError):
                b._period(start, end, now)

    def test_scope_never_falls_back_to_all(self):
        grant = frappe._dict(allow="Company", for_value="A", apply_to_all_doctypes=1)
        with (patch.object(frappe, "session", frappe._dict(user="regional")),
              patch.object(frappe, "get_roles", return_value=["监管检查员"]) as current,
              patch.object(frappe.db, "exists", return_value=True), patch.object(b, "_rows") as fetch):
            fetch.return_value = []
            self.assertEqual(b.board()["schools"], [])
            fetch.assert_called_once_with("User Permission", {"user": "regional"},
                                          "allow for_value apply_to_all_doctypes applicable_for")
            fetch.return_value = [grant]
            self.assertEqual(b._scope(), ("监管检查员", {"A"}))
            fetch.return_value = [grant, frappe._dict(allow="Supplier", for_value="B")]
            with self.assertRaises(frappe.PermissionError):
                b._scope()
            fetch.return_value = [frappe._dict(grant, applicable_for="Sales Invoice")]
            with self.assertRaises(frappe.PermissionError):
                b._scope()
            for assigned in ([], ["园务负责人"], ["市级监管员", "采购经办员"], ["System Manager"],
                             [roles.ADMIN, roles.SUPPLIER], [roles.ADMIN, roles.PARENT]):
                current.return_value = assigned
                with self.assertRaises(frappe.PermissionError):
                    b.board()

    def test_application_admin_can_supervise_all_schools_without_a_second_role(self):
        with (patch.object(frappe, "session", frappe._dict(user="app-admin")),
              patch.object(frappe, "get_roles", return_value=[roles.ADMIN, "All", "Desk User"]),
              patch.object(frappe.db, "exists", return_value=True) as enabled):
            self.assertEqual(b._scope(), (roles.ADMIN, None))
            enabled.return_value = False
            with self.assertRaises(frappe.PermissionError):
                b._scope()

    def test_area_and_multiple_canteens(self):
        companies = [frappe._dict(name=name, default_currency="CNY") for name in ["A", "B", "C"]]
        sites = [frappe._dict(company=company, name=key, region="甲市", district=district) for company, key, district
                 in [("A", "a1", "西区"), ("A", "a2", "西区"), ("B", "b1", "东区"), ("C", "c1", "东区")]]

        def rows(dt, filters, fields):
            if dt == "Company":
                self.assertEqual(filters["is_group"], 0)
                return [co for co in companies if co.name in filters["name"][1]]
            self.assertEqual(filters["disabled"], 0)
            return [s for s in sites if s.company in filters["company"][1]]

        with patch.object(b, "_rows", side_effect=rows), patch.object(b.geography, "locations", return_value={}):
            schools, canteens = b._schools("市级监管员", {"A", "B"})
            self.assertEqual(set(schools), {"A", "B"})
            self.assertEqual(len(schools["A"]["sites"]), 2)
            self.assertEqual(set(canteens), {"a1", "a2", "b1"})
            self.assertIsNone(b._site(canteens, frappe._dict(company="C", canteen="a1")))
            self.assertIsNone(b._menu_site(frappe._dict(company="B", custom_tjy_canteen="a1"), canteens))
            with self.assertRaises(frappe.PermissionError):
                b._schools("区县监管员", {"A", "B"})
            sites[2].region = ""
            with self.assertRaises(frappe.PermissionError):
                b._schools("市级监管员", {"A", "B"})
            self.assertEqual(len(b._schools("集团管理员", {"A", "B"})[0]), 2)

    def test_group_by_stock_unit_and_retain_item_identity(self):
        schools = {"A": {"prices": []}}
        eligible = {"PO": (frappe._dict(company="A"), "canteen")}
        order = {"PO": {"inquiry": False}}
        def line(qty, rate, factor, unit="Kg"):
            return frappe._dict(parent="PO", item_code="X", item_name="食材", stock_uom=unit, stock_qty=qty,
                                conversion_factor=factor, base_net_rate=rate)
        with patch.object(b, "_rows", return_value=[line(10, 20, 5), line(1, 4, 1), line(1, 5, 1, "盒"), line(1, 12, 0)]):
            b._prices(schools, eligible, order)
        self.assertEqual(len(schools["A"]["prices"]), 2)
        self.assertEqual(schools["A"]["prices"][0]["value"], 44)
        self.assertEqual(schools["A"]["prices"][0]["qty"], 11)
        self.assertFalse(order["PO"]["inquiry"])

    def test_delivery_no_cross_company_or_future_batches(self):
        site = dict(due=0, on_time=0, inspected=0, accepted=0, overdue=0, rejected=0)
        eligible = {"po": (frappe._dict(supplier="v"), "site")}
        sites = {"site": (frappe._dict(company="A"), site)}
        day = date(2026, 12, 15)
        def batch(name, company="A", when=day):
            return frappe._dict(name=name, company=company, canteen="site", expected_on=when, supplier="v", purchase_order="po")
        batches = [batch("1"), batch("2", "B"), batch("3", when=date(2026, 12, 16)), batch("4", when=date(2026, 12, 12))]
        rec = frappe._dict(company="A", canteen="site", delivery="1", supplier="v", arrived_at=day, name="check")
        check = frappe._dict(parent="check", expected_qty=2, rejected_qty=0, accepted_qty=1)
        with patch.object(b, "_rows", side_effect=[[rec], [check]]):
            b._deliveries(sites, {}, eligible, batches, day)
        self.assertEqual(site, dict(due=2, on_time=1, overdue=1, inspected=1, accepted=0, rejected=0))

    def test_shared_finance_center_cannot_double_count_or_include_out_of_period(self):
        schools = {"A": {"finance": None}}
        sites = {k: (frappe._dict(company="A"), {}) for k in ("1", "2")}
        rows = [frappe._dict(company="A", canteen=k, cost_center="C", from_date="2026-12-14", to_date="2026-12-19")
                for k in sites]
        accounts = [frappe._dict(company="A", name="income", root_type="Income")]
        ledger = [frappe._dict(company="A", cost_center="C", posting_date=d, account="income", credit=100, debit=0)
                  for d in ("2026-12-12", "2026-12-15")]
        with patch.object(b, "_rows", side_effect=[rows, accounts, ledger]):
            b._finance(schools, sites, date(2026, 12, 12), date(2026, 12, 18))
        self.assertEqual(schools["A"]["finance"]["income"], 100)
