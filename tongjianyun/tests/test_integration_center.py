"""Read-only integration checks. No DingTalk client, accounts or fixtures required."""

import unittest
from unittest.mock import patch

import frappe

from tongjianyun.setup import module_dock
from tongjianyun.tongjianyun_integrations import access, api, setup


class IntegrationCenterTest(unittest.TestCase):
    def test_local_summary_counts_people_not_keys(self):
        values = [" unique-id ", None, "", "   ", " duplicate ", "duplicate", "other"]
        self.assertEqual(api._summarize(values), dict(mapped=2, missing=3, conflicts=2))
        self.assertEqual(api._summarize([]), dict(mapped=0, missing=0, conflicts=0))

    def test_role_and_school_menu_intersection(self):
        with (
            patch.object(access, "is_module_visible", return_value=True),
            patch.object(access.school, "identity") as identity,
            patch.object(access.school, "schools", return_value={"甲园": {}, "乙园": {}}),
            patch.object(
                access.menu_access, "restrictions", return_value=({"Page:integration-center": {"乙园"}},)
            ),
        ):
            identity.return_value = ({access.roles.DIRECTOR}, False)
            self.assertEqual(access.scope(), (False, ["甲园"]))
            identity.return_value = ({access.roles.OFFICE}, False)
            self.assertTrue(access.can_open())
            identity.return_value = ({access.roles.KITCHEN}, False)
            self.assertFalse(access.can_open())
            identity.return_value = (set(), False)
            self.assertFalse(access.can_open())

    def test_company_must_be_visible_before_reading_counts(self):
        with (
            patch.object(access, "scope", return_value=(False, ["甲园"])),
            patch.object(api, "_available") as query,
        ):
            for company in ("乙园", ["甲园"], {"name": "甲园"}):
                with self.assertRaises(frappe.PermissionError):
                    api.overview(company)
            query.assert_not_called()

    def test_no_school_admin_and_unauthorized_user(self):
        with patch.object(access, "scope") as scope, patch.object(api, "_available") as query:
            scope.return_value = (True, [])
            self.assertIsNone(api.overview()["employees"])
            scope.return_value = (False, [])
            with self.assertRaises(frappe.PermissionError):
                api.overview()
            query.assert_not_called()

    def test_school_summary_never_exposes_external_ids(self):
        with (
            patch.object(access, "scope", return_value=(True, ["甲园", "乙园"])),
            patch("tongjianyun.tongjianyun_integrations.directory.view", return_value={}),
            patch.object(api, "_available", return_value=True),
            patch.object(frappe.db, "count", return_value=2),
            patch.object(frappe, "get_meta"),
            patch.object(frappe, "get_all", return_value=["private", None]) as query,
        ):
            result = api.overview("乙园")
            self.assertEqual(result["employees"]["mapping"], dict(mapped=1, missing=1, conflicts=0))
            self.assertNotIn("private", str(result))
            self.assertEqual(query.call_args.kwargs["filters"], {"company": "乙园", "status": "Active"})

    def test_no_field_read_rights_and_partial_read(self):
        with (
            patch.object(api, "_available", return_value=True),
            patch.object(frappe.db, "count", return_value=2),
            patch.object(frappe, "get_meta") as meta,
            patch.object(frappe, "has_permission", return_value=True),
            patch.object(frappe, "get_list", return_value=["private"]) as query,
        ):
            meta.return_value.get_permitted_fieldnames.return_value = []
            self.assertIsNone(api._employee_stats("甲园", False)["mapping"])
            query.assert_not_called()
            meta.return_value.get_permitted_fieldnames.return_value = ["dingtalk_userid"]
            result = api._employee_stats("甲园", False)
            self.assertIsNone(result["mapping"])
            self.assertNotIn("private", str(result))
            meta.return_value.get_field.return_value = None
            self.assertIn("未安装", api._employee_stats("甲园", True)["notice"])

    def test_hide_empty_icon_without_changing_personal_dock(self):
        rows = [
            dict(link_type="Sidebar", link_to="学校管理中心"),
            dict(link_type="Sidebar", link_to=setup.SHELL),
            dict(link_type="Sidebar", link_to="膳食与食堂", hidden=1),
        ]
        dock = {"tongjianyun": rows}
        info = {"dock": dock, "module_sidebars": {setup.SHELL: {"items": []}}}
        access.filter_dock(info)
        self.assertEqual(info["dock"]["tongjianyun"], [rows[0], rows[2]])
        self.assertEqual(len(dock["tongjianyun"]), 3)
        authorized = {"dock": dock, "module_sidebars": {setup.SHELL: {"items": [{"link_to": setup.PAGE}]}}}
        access.filter_dock(authorized)
        self.assertIs(authorized["dock"], dock)

    def test_no_duplicate_dock_entry_or_replacement(self):
        rows = [dict(link_type="Sidebar", link_to="学校管理中心")]
        with (
            patch.object(setup, "_check_owner"),
            patch.object(frappe.db, "exists", return_value=True),
            patch.object(module_dock, "resolve_app_dock", side_effect=lambda *a, **kw: list(rows)),
            patch.object(module_dock, "get_dock", return_value=None),
            patch.object(
                module_dock, "save_site_dock", side_effect=lambda app, items: rows.__setitem__(slice(None), items)
            ) as save,
        ):
            setup.install()
            setup.install()
            save.assert_called_once()
            self.assertEqual([row["link_to"] for row in rows], ["学校管理中心", setup.SHELL])
            self.assertEqual(rows[-1]["icon"], "puzzle")

    def test_extra_panels_require_admin_before_any_directory_or_task_data(self):
        with (
            patch.object(access, "scope", return_value=(False, ["甲园"])),
            patch.object(api, "_available", return_value=False),
            patch.object(frappe.db, "table_exists", return_value=True),
            patch("tongjianyun.tongjianyun_integrations.directory.view") as view,
        ):
            for panel in ("tasks", "issues", "students", "families", ["tasks"]):
                with self.assertRaises(frappe.PermissionError):
                    api.overview("甲园", panel)
            view.assert_not_called()

    def test_summaries_exclude_full_lists_and_recent_log_text(self):
        with (
            patch.object(access, "scope", return_value=(True, ["甲园"])),
            patch.object(api, "_available", return_value=False),
            patch.object(frappe.db, "table_exists", return_value=True),
            patch("tongjianyun.tongjianyun_integrations.directory.view") as view,
            patch("tongjianyun.tongjianyun_integrations.workbench.build", return_value={"todos": []}),
        ):
            for panel in ("home", "tasks", "issues"):
                view.return_value = dict(manager=True, logs=[dict(owner="private", note="private")])
                result = api.overview("甲园", panel)
                view.assert_called_with("甲园", True, "home")
                self.assertIn("workbench", result)
                self.assertNotIn("private", str(result))

    def test_refresh_navigation_only_reloads_the_two_owned_records(self):
        with patch.object(setup, "_check_owner") as owner, patch.object(frappe, "reload_doc") as reload_doc:
            setup.refresh_navigation()
            owner.assert_called_once()
            self.assertEqual([c.args[1:] for c in reload_doc.call_args_list],
                             [("page", "integration_center"), ("sidebar", setup.SHELL)])
