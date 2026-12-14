"""Assignment and access boundaries shared by Desk and the school workbench."""
from unittest import TestCase
from unittest.mock import patch

import frappe

from tongjianyun import business_roles as r, role_center as center, role_controls as controls


class RoleCenterTests(TestCase):
    def test_all_positions_have_duties_and_separate_portals(self):
        self.assertEqual(len(set(r.APP_ROLES)), 15)
        self.assertEqual(set(r.APP_ROLES), set(r.DUTIES))
        self.assertEqual(set(r.SCHOOL_ROLES), set(center.CHECKS))
        self.assertFalse(set(r.PORTAL_ROLES) & set(r.SCHOOL_ROLES))
        self.assertTrue(set(r.CORE_ROLES) < set(r.SCHOOL_ROLES))

    def test_prohibited_combinations(self):
        for left, right in (
            (r.DIRECTOR, r.HEALTH), (r.DIRECTOR, r.BUYER),
            (r.BUYER, r.RECEIVER), (r.RECEIVER, r.STOCK),
            (r.KITCHEN, r.STOCK), (r.CASHIER, r.FINANCE),
            (r.DIRECTOR, r.FINANCE), (r.CASHIER, r.DIRECTOR),
            (r.BUYER, "Purchase Manager"), (r.RECEIVER, "Stock Manager"),
            (r.SUPPLIER, r.PARENT), (r.PARENT, r.ACADEMIC),
        ):
            with self.subTest(left=left, right=right):
                self.assertTrue(controls.conflicts([left, right]))

    def test_supported_multi_role_and_unrelated_native_accounts(self):
        for roles in ((r.HEALTH, r.SAFETY), (r.ADMIN, r.DIRECTOR),
                      (r.ACADEMIC, r.OFFICE), ("Stock User", "Stock Manager")):
            self.assertFalse(controls.conflicts(roles))

    @staticmethod
    def user(*roles, enabled=1, before=None, user_type="System User"):
        return frappe._dict(name="staff", user_type=user_type, enabled=enabled,
                            roles=[frappe._dict(role=role) for role in roles],
                            get_doc_before_save=lambda: before)

    def test_native_user_form_blocks_new_conflicts_and_allows_remediation(self):
        prior = self.user(r.BUYER, r.RECEIVER)
        controls.validate_user(self.user(r.BUYER, r.RECEIVER, before=prior))
        controls.validate_user(self.user(r.BUYER, before=prior))
        controls.validate_user(self.user(r.BUYER, r.RECEIVER, enabled=0))
        with self.assertRaises(frappe.ValidationError):
            controls.validate_user(self.user(r.BUYER, r.RECEIVER, before=self.user(r.BUYER)))
        with self.assertRaises(frappe.ValidationError):
            controls.validate_user(self.user(r.PARENT))
        controls.validate_user(self.user(r.PARENT, user_type="Website User"))

    def test_receipt_separation(self):
        with patch.object(r, "is_school_user", return_value=True):
            self.assertTrue(controls.needs_independent_receipt(False))
        with patch.object(r, "is_school_user", return_value=False):
            self.assertTrue(controls.needs_independent_receipt(True))
            self.assertFalse(controls.needs_independent_receipt(False))

    def test_review_requires_authorized_company(self):
        with (patch.object(center, "_system", return_value=False),
              patch.object(center, "is_business_admin", return_value=True),
              patch.object(center, "allowed_companies", return_value={"A"}),
              patch.object(center, "_staff") as staff):
            with self.assertRaises(frappe.PermissionError):
                center.overview("B")
            with self.assertRaises(frappe.PermissionError):
                center.assign("A", "staff", r.BUYER)
            staff.assert_not_called()

    def test_handover_includes_disabled_and_reassigned_staff(self):
        tasks = [frappe._dict(assigned_to=n, task_kind="准备采购", term_project="P")
                 for n in ["gone", "reassigned", "current"]]
        with patch.object(frappe, "get_all", return_value=tasks) as get:
            result = center._pending("A", "C", {
                "reassigned": frappe._dict(assigned={r.TEACHER}),
                "current": frappe._dict(assigned={r.BUYER}),
            })
            self.assertEqual(get.call_args.args[1], dict(company="A", canteen="C", docstatus=0))
            self.assertEqual(result, [{"kind": "准备采购", "project": "P", "count": 2}])
