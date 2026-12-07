import unittest
from unittest.mock import patch

from tongjianyun import business_roles, desktop_i18n


class AppVisibilityTests(unittest.TestCase):
    def test_every_tongjianyun_role_sees_only_tongjianyun(self):
        with patch.object(desktop_i18n, "frappe") as api:
            api.session.user = "test@example.com"
            for role in business_roles.APP_ROLES:
                with self.subTest(role=role):
                    api.get_roles.return_value = [role, "Suite User"]
                    self.assertTrue(desktop_i18n.is_tongjianyun_only())

    def test_other_users_keep_their_app_list(self):
        with patch.object(desktop_i18n, "frappe") as api:
            api.session.user = "Administrator"
            api.get_roles.return_value = business_roles.APP_ROLES
            self.assertFalse(desktop_i18n.is_tongjianyun_only())
            api.get_roles.assert_not_called()

            api.session.user = "test@example.com"
            api.get_roles.return_value = ["Suite User"]
            self.assertFalse(desktop_i18n.is_tongjianyun_only())
