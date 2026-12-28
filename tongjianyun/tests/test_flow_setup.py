"""No live provider, secrets or persistent changes."""

import importlib.util
import sys
from pathlib import Path
from unittest import TestCase
from unittest.mock import Mock, patch


class FlowSetupTests(TestCase):
    def setUp(self):
        self.f = f = Mock()
        f.session.user = "Administrator"
        f.whitelist.side_effect = lambda **kw: lambda fn: fn
        f.throw.side_effect = PermissionError
        f.has_permission.return_value = True
        f.flags.in_migrate = f.flags.in_install = False
        self.native = Mock(AGENT="assistant", PORTAL="portal", MODEL="model")
        self.http = Mock(RequestException=OSError)
        self.response = self.http.get.return_value
        self.response.status_code = 200
        self.response.json.return_value = {"data": [{"id": "deepseek-flash"}]}
        self.enterContext(patch.dict(sys.modules, {
            "frappe": f, "requests": self.http, "tongjianyun": Mock(native_flow=self.native),
            "tongjianyun.canteen_ops.flow_assistant": Mock(MODEL_ID="deepseek/deepseek-flash", PROVIDER="deepseek"),
        }))
        spec = importlib.util.spec_from_file_location("setup", Path(__file__).parents[1] / "flow_setup.py")
        self.setup_api = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(self.setup_api)
        f.db.exists.side_effect = lambda dt, name: dt != "Flow Provider"

    def test_rejects_business_administrator_and_user_missing_provider_rights(self):
        self.f.session.user = "business"
        for roles in (["童健云管理员", "Flow User"], ["System Manager"]):
            self.f.get_roles.return_value = roles
            self.f.has_permission.return_value = "System Manager" not in roles
            boot = {}
            self.setup_api.boot(boot)
            self.assertFalse(boot)
            with self.assertRaises(PermissionError):
                self.setup_api.configure("dummy-password")
        self.http.get.assert_not_called()
        self.f.get_doc.assert_not_called()

    def test_first_run_validates_before_inserting_and_returns_no_credentials(self):
        boot = {}
        self.setup_api.boot(boot)
        self.assertEqual(boot, {"tjy_flow_setup": "new"})
        self.http.get.assert_not_called()
        self.assertEqual(self.setup_api.configure("dummy-password"), {"ready": True})
        self.http.get.assert_called_once_with("https://api.deepseek.com/models",
            headers={"Authorization": "Bearer dummy-password"}, timeout=(5, 12), allow_redirects=False)
        self.f.get_doc.return_value.insert.assert_called_once()
        self.native.sync_installed.assert_called_once()

    def test_redirect_auth_error_missing_model_and_network_failure_do_not_save(self):
        for status in (302, 401, 429, 500, 200):
            self.response.status_code = status
            self.response.json.return_value = {"data": []}
            self.assertFalse(self.setup_api.configure("dummy-password")["ready"])
        self.http.get.side_effect = OSError("dummy-password")
        self.assertNotIn("dummy-password", str(self.setup_api.configure("dummy-password")))
        self.f.get_doc.assert_not_called()
        self.native.sync_installed.assert_not_called()

    def test_reuse_never_replaces_existing_key_or_changes_nonstandard_provider(self):
        f = self.f
        f.db.exists.side_effect = lambda dt, name: not (dt == "Flow Model" and isinstance(name, str))
        for pair in [(1,"https://example.org"), (0,self.setup_api.ENDPOINT)]:
            f.db.get_value.return_value = pair
            with self.assertRaises(PermissionError):
                self.setup_api.configure()
        f.db.get_value.return_value = (1, self.setup_api.ENDPOINT)
        with self.assertRaises(PermissionError):
            self.setup_api.configure("dummy-replacement")
        self.http.get.assert_not_called()
        f.get_doc.return_value.get_password.return_value = "dummy-original"
        self.assertTrue(self.setup_api.configure()["ready"])
        f.get_doc.return_value.check_permission.assert_called_once_with("write")
        f.get_doc.return_value.save.assert_not_called()
        f.get_doc.return_value.insert.assert_not_called()
        f.db.exists.side_effect = lambda dt, name: True
        with self.assertRaises(PermissionError):
            self.setup_api.configure()
        self.native.sync_installed.assert_called_once()
