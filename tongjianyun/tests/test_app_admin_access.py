"""App capabilities, application-only scope supplements and independent sign-off."""
from unittest import TestCase
from unittest.mock import Mock, patch

import frappe

from tongjianyun import app_admin_scope as scope, business_admin as admin, business_roles as roles
from tongjianyun import meal_planning, meal_purchasing, role_controls


class AdminAccessTests(TestCase):
    def test_grants_cover_all_school_positions_but_no_system_or_direct_log_grants(self):
        grants = admin.app_admin_grants()
        for _, position in admin._operating_grants():
            for dt, rights in position.items():
                self.assertTrue(set(rights.split()) <= set(grants[dt].split()), dt)
        for dt in admin.CANTEEN_FORMS:
            self.assertTrue({"read", "write", "create", "submit", "cancel", "export"} <= set(grants[dt].split()), dt)
        self.assertTrue({"Role", "User", "User Permission", "DocType", "Workflow", "System Settings",
                         "Tongjianyun Account Log", "Tongjianyun Supplier Quote Draft"}.isdisjoint(grants))
        self.assertNotIn("write", grants[admin.STOCK_MOVEMENT])

    def test_admin_role_all_schools_director_remains_local(self):
        def select(dt, **kwargs):
            return ["甲", "乙"] if dt == "Company" else ["甲"]
        with (patch.object(frappe, "get_roles", return_value=[roles.ADMIN]) as assigned,
              patch.object(frappe, "get_all", side_effect=select)):
            self.assertEqual(admin.allowed_companies("admin"), {"甲", "乙"})
            assigned.return_value = [roles.DIRECTOR]
            self.assertEqual(admin.allowed_companies("director"), {"甲"})
            assigned.return_value = [roles.ADMIN, roles.SUPPLIER]
            self.assertFalse(roles.is_app_admin("supplier"))

    def test_only_add_missing_applicable_records_and_keep_original_scope(self):
        original = [frappe._dict(allow="Company", for_value="A"),
                    frappe._dict(allow="Company", for_value="B", applicable_for="Purchase Order")]
        targets = {"Company": {"Purchase Order", "Meal Kitchen Day"}}
        with (patch.object(scope, "_targets", return_value=targets),
              patch.object(frappe, "get_all", return_value=["A", "B"])):
            result = scope._required("admin", original)
            self.assertEqual(list(result.values()), [("Company", "B", "Meal Kitchen Day")])
            self.assertEqual(result, scope._required("admin", original))
            self.assertEqual(scope._required("admin", []), {})

    def test_revocation_removes_only_managed_supplements(self):
        generated = scope._key("u", "Company", "乙", "Meal Kitchen Day")
        rows = [frappe._dict(name="original"), frappe._dict(name=generated)]
        with (patch.object(frappe, "get_all", side_effect=[[roles.DIRECTOR], rows]),
              patch.object(frappe.db, "exists", return_value=True), patch.object(frappe, "clear_cache"),
              patch.object(frappe, "delete_doc") as remove):
            scope._sync("u")
            remove.assert_called_once_with("User Permission", generated, ignore_permissions=True)

    def test_actions_do_not_grant_self_review(self):
        with (patch.object(frappe, "session", frappe._dict(user="admin")),
              patch.object(frappe, "get_roles", return_value=[roles.ADMIN]),
              patch.object(meal_purchasing, "can_manage", return_value=True)):
            meal_planning._planner(Mock())
            self.assertTrue(meal_purchasing._can_review("甲"))
            self.assertTrue(role_controls.needs_independent_receipt(False))
            payment = frappe._dict(payment_type="Pay", party_type="Supplier", is_new=lambda: True)
            with self.assertRaises(frappe.PermissionError):
                role_controls.independent_payment(payment)
