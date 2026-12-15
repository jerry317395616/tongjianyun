import importlib.util
import json
from pathlib import Path
import sys
from types import ModuleType, SimpleNamespace
import unittest
from unittest.mock import patch


class Denied(Exception):
    pass


class ArchiveBoundaryTests(unittest.TestCase):
    def setUp(self):
        self.frappe = ModuleType("frappe")
        self.frappe.session = SimpleNamespace(user="ordinary")
        self.frappe.PermissionError = Denied
        self.frappe.throw = lambda message, error: (_ for _ in ()).throw(error(message))
        self.frappe.get_roles = lambda user: ["System Manager"] if user == "manager" else ["Desk User"]
        document = ModuleType("frappe.model.document")
        document.Document = type("Document", (), {})
        self.modules = patch.dict(sys.modules, {"frappe": self.frappe, "frappe.model": ModuleType("frappe.model"), "frappe.model.document": document})
        self.modules.start()
        self.addCleanup(self.modules.stop)
        spec = importlib.util.spec_from_file_location("report_archive_test", Path(__file__).parents[1] / "archive.py")
        self.module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(self.module)

    def test_administrator_and_manager_may_read_history_but_not_authorize_writes(self):
        for user in ("Administrator", "manager"):
            self.assertEqual(self.module.query_condition(user), "")
            self.assertTrue(self.module.document_permission(None, "read", user))
            for action in ("write", "create", "delete", "submit", "cancel"):
                self.assertFalse(self.module.document_permission(None, action, user))

    def test_ordinary_users_cannot_enumerate_or_read_archive(self):
        self.assertEqual(self.module.query_condition("ordinary"), "1=0")
        self.assertFalse(self.module.document_permission(None, "read", "ordinary"))

    def test_all_lifecycle_writes_are_denied_even_for_administrator(self):
        self.frappe.session.user = "Administrator"
        doc = self.module.ReadOnlyArchive()
        for action in ("save", "insert", "delete", "submit", "cancel", "db_update", "db_insert", "before_insert", "before_validate", "validate", "before_submit", "before_cancel", "before_update_after_submit", "on_trash"):
            with self.subTest(action=action), self.assertRaises(Denied):
                getattr(doc, action)()

    def test_ignore_flags_cannot_reactivate_an_archived_document(self):
        doc = self.module.ReadOnlyArchive()
        doc.flags = SimpleNamespace(ignore_validate=True, ignore_permissions=True)
        with self.assertRaises(Denied):
            doc.save(ignore_permissions=True)

    def test_one_workspace_and_no_mobile_or_temporary_ai_endpoints(self):
        root = Path(__file__).parents[1]
        for relative in ("tongjianyun/sidebar/tongjianyun.json", "tongjianyun/workspace/tongjianyun/tongjianyun.json",
                         "www/ione-mobile.html", "public/mobile/index.html", "core_legacy_routes.py",
                         "ephemeral_nutrition.py", "ai_nutrition.py", "onboarding.py"):
            self.assertFalse((root / relative).exists(), relative)

    def test_legacy_schema_and_operational_endpoints_are_absent(self):
        root = Path(__file__).parents[1]
        active = {json.loads(path.read_text(encoding="utf-8"))["name"]
                  for path in (root / "tongjianyun/doctype").rglob("*.json")}
        self.assertTrue(active.isdisjoint(self.module.LEGACY_DOCTYPES))
        for file in ("recipe_storage.py", "recipe_import.py", "meal_scene.py", "meal_chat.py", "daily_meals.py", "mcp_tools.py", "education_integration.py"):
            self.assertFalse((root / file).exists(), file)
        pages = root / "tongjianyun/page"
        self.assertEqual(sorted(path.relative_to(pages).as_posix() for path in pages.rglob("*.json")), [
            "dish_recipe_review/dish_recipe_review.json",
            "meal_menu_rules/meal_menu_rules.json",
            "meal_quote_review/meal_quote_review.json",
        ])

    def test_supervision_is_an_independent_shipped_module(self):
        root = Path(__file__).parents[1]
        modules = (root / "modules.txt").read_text(encoding="utf-8").splitlines()
        self.assertEqual(modules.count("Tongjianyun Supervision"), 1)
        package = root / "tongjianyun_supervision"
        page = json.loads((package / "page/regional_supervision/regional_supervision.json").read_text(encoding="utf-8"))
        self.assertEqual(page["module"], "Tongjianyun Supervision")
        self.assertEqual({row["role"] for row in page["roles"]},
                         {"童健云管理员", "市级监管员", "区县监管员", "集团管理员", "监管检查员"})
        self.assertEqual(page["page_name"], "regional-supervision")
