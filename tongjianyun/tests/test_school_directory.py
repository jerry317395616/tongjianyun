"""Registry rules run without a database, production accounts or any Frappe writes."""

import csv
import importlib.util
import io
from pathlib import Path
import sys
from types import ModuleType, SimpleNamespace as NS
import unittest
from unittest.mock import Mock, patch

ROOT = Path(__file__).parents[1] / "tongjianyun_supervision"


def load(name):
    spec = importlib.util.spec_from_file_location(name, ROOT / (name + ".py"))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def check(ok, message="不允许", error=ValueError):
    if not ok:
        raise error(message)


def csv_text(d, rows):
    stream = io.StringIO()
    writer = csv.writer(stream)
    writer.writerow(d.HEADERS.values())
    for r in rows:
        writer.writerow([d._cell(r.get(k)) for k in d.HEADERS])
    return stream.getvalue()


class DirectoryTests(unittest.TestCase):
    def setUp(self):
        frappe = ModuleType("frappe")
        frappe.whitelist = lambda **kw: lambda fn: fn
        frappe.ValidationError = ValueError
        frappe.throw = lambda message: check(False, message)
        frappe.db = Mock()
        frappe.db.get_value.return_value = None
        frappe.get_all = Mock(return_value=[])
        frappe.session = NS(user="test")
        roles = NS(
            ADMIN="童健云管理员",
            DIRECTOR="园务负责人",
            PORTAL_ROLES=("家长", "供应商门户"),
            SUPERVISION_ROLES=("市级监管员", "区县监管员", "集团管理员", "监管检查员"),
        )
        board = NS(c=NS(CANTEEN="Canteen"))
        package = NS(regional_board=board)
        with patch.dict(
            sys.modules,
            {
                "frappe": frappe,
                "frappe.utils": NS(getdate=None, today=None),
                "tongjianyun": NS(business_roles=roles, business_admin=Mock()),
                "tongjianyun.canteen_ops.common": NS(
                    require=check, permission=lambda v, msg="": check(v, msg, PermissionError)
                ),
                "tongjianyun.tongjianyun_supervision": package,
            },
        ):
            self.geo = package.geography = load("geography")
            self.d = load("directory")
        self.area = dict(
            codes=["01", "02", "03"], city="甲市", district="乙县", label="甲省 / 甲市 / 乙县", disabled=False
        )
        self.areas = {"03": self.area}
        self.old = dict(
            key="p:a",
            version="v1",
            school_name="甲校",
            company="A",
            area="03",
            rights=["read", "edit"],
            school_code="AB",
            disabled=False,
        )
        self.index = {"p:a": self.old}

    def test_separate_role_grant_and_geography(self):
        rights = self.d._rights
        self.assertFalse(rights("市级监管员", None, self.area))
        g = NS(actions="read,edit,export", jurisdiction="01/02/03", assigned_role="区县监管员")
        self.assertIn("edit", rights("区县监管员", g, self.area))
        self.assertFalse(rights("市级监管员", g, self.area))
        self.assertFalse(rights("区县监管员", g, None))
        self.assertFalse(rights("区县监管员", g, dict(self.area, codes=["01", "02", "04"])))
        g.assigned_role, g.jurisdiction = "监管检查员", ""
        self.assertEqual(rights("监管检查员", g, None), ["read"])

    def test_no_canteen_and_same_named_counties(self):
        schools = {"A": {"sites": []}, "B": {"sites": []}}
        places = {"A": self.area, "B": self.area}
        self.geo.check_boundaries("区县监管员", schools, places)
        places["B"] = dict(self.area, codes=["01", "02", "04"])
        self.geo.check_boundaries("市级监管员", schools, places)
        with self.assertRaises(PermissionError):
            self.geo.check_boundaries("区县监管员", schools, places)
        with self.assertRaises(PermissionError):
            self.geo.check_boundaries("市级监管员", schools, {})
        schools["A"]["sites"].append(dict(city="其他市", district="乙县"))
        with self.assertRaises(PermissionError):
            self.geo.check_boundaries("市级监管员", schools, places)

    def test_identity_lock_and_no_company_switch(self):
        source = dict(key="p:a", version="v1", phone="12345678")
        plan = self.d._plan(source, self.index, self.areas, False)
        self.assertEqual(plan["changed"], ["联系电话"])
        for attack in (
            dict(key="p:b"),
            dict(area=""),
            dict(company="B"),
            dict(school_name="改名"),
            dict(school_code="CC"),
        ):
            with self.assertRaises(PermissionError):
                self.d._plan({**source, **attack}, self.index, self.areas, False)
        for change in (dict(version="old"), dict(disabled="1"), dict(phone=["like", "%"])):
            with self.assertRaises(ValueError):
                self.d._plan({**source, **change}, self.index, self.areas, True)
        with self.assertRaises(PermissionError):
            self.d._plan(dict(source, company="B"), self.index, self.areas, True)
        self.old["disabled"] = True
        with self.assertRaises(ValueError):
            self.d._plan(source, self.index, self.areas, True)

    def test_unbound_school_does_not_pick_up_frappe_company_or_area_defaults(self):
        d = self.d
        d.frappe.new_doc = Mock()
        d.frappe.new_doc.return_value.name = "school"
        d._event = Mock()
        plan = d._plan(dict(school_name="独立学校", school_code="ZZ01"), {}, {}, True)
        d._apply(plan)
        fields = d.frappe.new_doc.return_value.update.call_args.args[0]
        self.assertEqual(fields["company"], "")
        self.assertEqual(fields["area"], "")

    def test_unique_and_atomic_import(self):
        d = self.d
        d._context = lambda: (self.index, self.areas, True)
        d._locked = Mock()
        d._apply = Mock()
        first = dict(school_name="乙校", school_code="0012", area="03")
        data = csv_text(d, [first])
        self.assertEqual(d.import_schools(data)["creates"], 1)
        d._apply.assert_not_called()
        for bad in (dict(first), dict(first, school_code="other", area="bad")):
            with self.assertRaises(ValueError):
                d.import_schools(csv_text(d, [first, bad]), "apply")
        d._apply.assert_not_called()
        d.import_schools(data, "apply")
        d._apply.assert_called_once()
        d.frappe.db.get_value.return_value = "existing"
        with self.assertRaises(ValueError):
            d.import_schools(data, "apply")
        d._apply.assert_called_once()

    def test_export_import_must_be_authorized_per_school(self):
        d = self.d
        d._context = lambda: (self.index, self.areas, False)
        d._event = Mock()
        with self.assertRaises(PermissionError):
            d.export_schools(["p:a"])
        self.old["rights"].append("export")
        with self.assertRaises(PermissionError):
            d.export_schools(["p:a", "p:b"])
        d._event.assert_not_called()
        self.old.update(contact="=SUM(A1)", phone="01234567")
        content = d.export_schools(["p:a"])
        self.assertIn("'=SUM", content)
        self.assertEqual(d._csv_rows(content)[0]["phone"], "01234567")
        with self.assertRaises(PermissionError):
            d.import_schools(content)
        self.old["rights"].append("import")
        self.assertEqual(d.import_schools(content)["unchanged"], 1)

    def test_disabled_or_foreign_area_and_invalid_parent(self):
        d = self.d
        for area in ("99", "03"):
            with self.assertRaises(ValueError):
                d._plan(
                    dict(school_name="乙校", school_code="BB", area=area),
                    {},
                    {"03": dict(self.area, disabled=True)},
                    True,
                )
        with self.assertRaises(ValueError):
            self.geo.save_area(dict(code="120", title="乙县", parent="01"))
        with self.assertRaises(ValueError):
            self.geo.save_area(dict(code="x", title="甲省"))

    def test_unlinked_profile_can_bind_only_available_company(self):
        d = self.d
        self.old.update(company="")
        with self.assertRaises(PermissionError):
            d._plan(dict(key="p:a", version="v1", company="B"), self.index, self.areas, True)
        self.index["c:B"] = dict(company="B")
        plan = d._plan(dict(key="p:a", version="v1", company="B"), self.index, self.areas, True)
        self.assertEqual(plan["company"], "B")
        self.assertIn("关联公司", plan["changed"])

    def test_lists_existing_companies_without_writing_or_exposing_ungranted_details(self):
        class Row(dict):
            __getattr__ = dict.get

        d = self.d
        d.frappe._dict = Row
        companies = {"A": dict(sites=[]), "B": dict(sites=[])}
        d.board._schools = Mock(return_value=(companies, {}))
        p = Row(name="aa", company="A", school_name="甲校", area="03", modified="first", phone="10086")
        independent = Row(name="i", company="", school_name="未绑定", modified="independent")
        grants = [Row(company="A", assigned_role="区县监管员", jurisdiction="01/02/03", actions="read")]
        d.geo.paths = lambda: self.areas
        d.frappe.get_all = lambda table, **kw: [p, independent] if table == d.geo.PROFILE else grants
        rows, _ = d._records("童健云管理员", None)
        self.assertEqual([row["key"] for row in rows], ["p:aa", "c:B", "p:i"])
        rows, _ = d._records("区县监管员", {"A", "B"})
        self.assertEqual([row["company"] for row in rows], ["A"])
        self.assertEqual(rows[0]["phone"], "10086")
        grants.clear()
        self.assertEqual(d._records("区县监管员", {"A", "B"}), ([], {}))
        d.board._schools.return_value = ({"B": companies["B"]}, {})
        rows, _ = d._records("园务负责人", {"B"})
        self.assertEqual(len(rows), 1)
        self.assertFalse(rows[0]["phone"])
        self.assertNotIn("export", rows[0]["rights"])

    def test_grant_is_an_intersection_and_revocation_survives_missing_user_scope(self):
        d = self.d
        d._locked = Mock()
        d._manager = Mock()
        d._event = Mock()
        d.frappe.new_doc = Mock()
        d.frappe.delete_doc = Mock()
        d.board._scope = Mock(return_value=("监管检查员", {"A"}))
        d.board._schools = Mock(return_value=({"A": {}}, {}))
        d.geo.locations = Mock(return_value={"A": self.area})
        request = dict(user="inspector", company="A", actions=["read", "edit"])
        with self.assertRaises(PermissionError):
            d.set_access(request)
        d.board._scope.return_value = ("区县监管员", {"B"})
        with self.assertRaises(PermissionError):
            d.set_access(request)
        d.frappe.new_doc.assert_not_called()
        d.board._scope.return_value = ("区县监管员", {"A"})
        d.set_access(request)
        grant = d.frappe.new_doc.return_value.update.call_args.args[0]
        self.assertEqual(grant["jurisdiction"], "01/02/03")
        self.assertEqual(grant["actions"], "read,edit")
        d.frappe.db.get_value.return_value = NS(modified="last")
        d.board._scope.return_value = ("区县监管员", set())
        with self.assertRaises(ValueError):
            d.set_access(dict(request, version="old", actions=[]))
        d.set_access(dict(request, version="last", actions=[]))
        d.frappe.delete_doc.assert_called_once_with(
            d.ACCESS, d._grant_key("inspector", "A"), ignore_permissions=True
        )
        self.assertEqual(d._event.call_count, 2)

    def test_no_grant_or_log_writes_for_institution_or_mixed_portal_role(self):
        d = self.d
        d.frappe.get_roles = Mock(return_value=["园务负责人", "家长"])
        with self.assertRaises(PermissionError):
            d.directory()
        d.frappe.get_roles.return_value = ["园务负责人"]
        for method in (d.access_list, d.history):
            with self.assertRaises(PermissionError):
                method()
        with self.assertRaises(PermissionError):
            d.area_save(dict(title="区划", code="03"))
        with self.assertRaises(PermissionError):
            d.campus_save({})
        with self.assertRaises(PermissionError):
            d.set_access({})
        d.frappe.get_all.assert_not_called()

    def test_disable_and_export_are_not_inherited_from_edit(self):
        d = self.d
        d._context = lambda: (self.index, self.areas, False)
        d._locked = Mock()
        d.frappe.get_doc = Mock()
        with self.assertRaises(PermissionError):
            d.toggle_school("p:a", "v1")
        with self.assertRaises(PermissionError):
            d.toggle_school("p:b", "v1")
        self.old["rights"].append("disable")
        with self.assertRaises(ValueError):
            d.toggle_school("p:a", "stale")
        d.frappe.get_doc.assert_not_called()
        d._event = Mock()
        self.assertTrue(d.toggle_school("p:a", "v1"))
        self.assertEqual(d._event.call_args.args[0], "停用档案")

    def test_no_other_application_doc_write_grants(self):
        import json

        files = list((ROOT / "doctype").glob("*/*.json"))
        expected = {
            "complaint", "companion_booking", "companion_slot", "meal_guide_rate", "menu_price_snapshot",
            "regional_price_sheet", "regional_price_snapshot", "meal_balance_basis", "meal_balance_rule", "meal_settlement", "video_point", "video_log", "video_alarm", "safety_ledger", "warning_rule", "warning_event", "warning_dispatch", "nutrition_report", "bureau_report", "inventory_report",
            "food_folder", "food_setting", "food_library_access", "food_proposal",
            "guidance_bulletin", "diet_policy", "vendor_profile", "vendor_cooperation", "supply_access", "supply_rate", "admission_case", "admission_policy",
            "menu_template", "school_access", "school_area", "school_event", "school_menu",
            "school_profile", "staff_posting", "worker_check", "worker_link",
        }
        self.assertCountEqual((file.stem for file in files), ["tongjianyun_" + key for key in expected])
        for file in files:
            dt = json.loads(file.read_text(encoding="utf-8"))
            self.assertEqual(dt["module"], "Tongjianyun Supervision")
            for field in dt["fields"]:
                if (dt["name"], field["fieldname"]) in {
                    ("Tongjianyun Menu Price Snapshot", "payload"),
                    ("Tongjianyun Regional Price Snapshot", "entries"),
                    *(("Tongjianyun Food Proposal", k) for k in ("payload", "history")),
                    *(("Tongjianyun Regional Price Sheet", k) for k in ("history","prices","recipients")),
                    ("Tongjianyun Complaint", "history"),
                    ("Tongjianyun Video Alarm", "history"),
                    ("Tongjianyun Bureau Report", "snapshot"),
                    ("Tongjianyun Inventory Report", "snapshot"),
                    *(("Tongjianyun Nutrition Report", k) for k in ("snapshot", "totals", "alerts")),
                    *(("Tongjianyun Safety Ledger", k) for k in ("details", "history")),
                    ("Tongjianyun Admission Case", "evidence"),
                    *(("Tongjianyun Guidance Bulletin", k) for k in ("evidence","history","prices","recipients"))
                }:
                    self.assertEqual(field["fieldtype"], "Long Text")
                else:
                    self.assertIn(field["fieldtype"], {"Link", "Data", "Check", "Small Text", "Date", "Select", "Int", "Datetime"})
                if field["fieldname"] in {"address", "summary"}:
                    self.assertEqual(field["fieldtype"], "Small Text")
            self.assertEqual(dt["permissions"], [dict(role="System Manager", read=1)])
            self.assertEqual(dt["field_order"], [field["fieldname"] for field in dt["fields"]])

    def test_meal_summary_is_school_scoped_and_never_guesses_servings(self):
        d = self.d
        d._actor = lambda: ("集团管理员", {"A", "B"})
        d._records = Mock(return_value=([self.old], {}))
        d.board._schools = Mock(return_value=({}, {"site": (None, dict(actual=None))}))
        d.board._inside = lambda rows: list(rows)
        d.board._menus = Mock()
        d.today = lambda: "2026-12-15"
        d.getdate = lambda date: date
        with self.assertRaises(PermissionError):
            d.today_service("p:b")
        d.board._schools.assert_not_called()
        self.assertIsNone(d.today_service("p:a")["servings"])
        d.board._schools.assert_called_once_with("集团管理员", {"A"})
        self.assertEqual(d.board._menus.call_args.args[1]["company"], ["A"])
        d.board._schools.return_value = ({}, {"site": (None, dict(actual=23)), "site2": (None, dict(actual=17))})
        summary = d.today_service("p:a")
        self.assertEqual((summary["servings"], summary["reported"]), (40, 2))

    def test_campus_cannot_be_moved_between_companies(self):
        d = self.d
        d._manager = Mock()
        d._locked = Mock()
        d._has_campus = lambda: True
        d._event = Mock()
        d.frappe.db.exists = lambda dt, filters: dt == "Company" or (dt == "Campus" and filters["company"] == "A")
        d.frappe.get_doc = Mock()
        item = dict(
            key="Main",
            company="B",
            title="Main",
            code="01",
            version="v1",
            disabled=False,
            main=True,
            address="",
            phone="",
        )
        with self.assertRaises(PermissionError):
            d.campus_save(item)
        d.frappe.get_doc.assert_not_called()
        d.frappe.get_doc.return_value = NS(
            campus_name="Main", name="Main", modified="v1", disabled=0, save=Mock(), update=Mock()
        )
        self.assertEqual(d.campus_save(dict(item, company="A")), "Main")
        d._event.assert_called_once()
