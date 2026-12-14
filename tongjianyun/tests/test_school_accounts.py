"""Boundaries for delegated accounts and school-specific action restrictions."""
from unittest import TestCase
from unittest.mock import Mock, patch

import frappe

from tongjianyun import account_policy as p, business_roles as r, school_accounts as api


class SchoolAccountTests(TestCase):
    def test_automatic_role_is_removed_only_on_the_delegated_new_document(self):
        for role in (r.SUPPLIER, r.PARENT, r.OFFICE):
            doc = Mock()
            doc.is_new.return_value = True
            rows = [frappe._dict(role=name) for name in (role, "Suite User", "unexpected")]
            doc.get.return_value = rows
            doc.remove.side_effect = rows.remove
            other = Mock()

            def save(**kwargs):
                api.limit_new_account_roles(other)
                api.limit_new_account_roles(doc)
                raise frappe.ValidationError("stop")

            doc.save.side_effect = save
            api.limit_new_account_roles(doc)
            doc.remove.assert_not_called()
            with self.assertRaises(frappe.ValidationError):
                api._save_user(doc)
            self.assertEqual([r.role for r in rows], [role, "unexpected"])
            self.assertIsNone(api._DELEGATED_INSERT.get())
            other.remove.assert_not_called()
            doc.is_new.return_value = False
            rows.append(frappe._dict(role="Suite User"))
            with self.assertRaises(frappe.ValidationError):
                api._save_user(doc)
            self.assertEqual(rows[-1].role, "Suite User")

    def test_portal_binding_is_validated_before_creating_an_identity(self):
        with (patch.object(api, "_choice", return_value=([r.SUPPLIER], {}, [], "")),
              patch.object(api, "_parties", return_value={r.SUPPLIER: {"A": "本园供应商"}}),
              patch.object(api.login, "stand_in") as internal):
            for invalid in ({}, {"association": []}, {"association": "B"}, {"association": "A", "employee": "E"}):
                with self.assertRaises(frappe.ValidationError):
                    api._persist("园所", dict(name="供应商", username="vendor", roles=[r.SUPPLIER], **invalid))
            internal.assert_not_called()

    def test_sensitive_and_mixed_roles_cannot_be_delegated(self):
        for selection in ([r.ADMIN], [r.DIRECTOR], ["System Manager"], ["Stock Manager"],
                          [r.KITCHEN, r.STOCK], [r.TEACHER, r.PARENT], [r.PARENT, r.SUPPLIER]):
            with self.subTest(selection=selection), self.assertRaises((frappe.PermissionError, frappe.ValidationError)):
                p.check_roles(selection, portal=True)

    def test_template_cannot_enable_or_hide_other_operations(self):
        allowed = {"Material Request": {"grants": {r.BUYER: ["read", "write"]}}}
        with patch.object(p, "matrix", return_value=allowed):
            self.assertEqual(p.validate_limits(["Material Request.write"], [r.BUYER]), ["Material Request.write"])
            for key in ("Material Request.read", "Material Request.submit", "User.write", "User.export"):
                with self.assertRaises(frappe.ValidationError):
                    p.validate_limits([key], [r.BUYER])

    def test_scope_requires_valid_school_links(self):
        options = {"sites": {"S": "本园"}, "classes": {"B": "本班"}, "warehouses": {"W": "本仓"}}
        with patch.object(api, "_options", return_value=options), patch.object(p, "check_roles", side_effect=lambda values, **kw: values):
            for entry in [dict(roles=[r.STOCK], sites=["S"]), dict(roles=[r.TEACHER]),
                          dict(roles=[r.BUYER], sites=["other"]), dict(roles=[r.TEACHER], classes=["other"])]:
                with self.assertRaises(frappe.ValidationError):
                    api._choice("A", entry)
            self.assertEqual(api._choice("A", dict(roles=[r.TEACHER], classes=["B"]))[1]["classes"], ["B"])

    def test_account_policy_is_also_checked_on_persistence(self):
        with patch.object(frappe, "session", frappe._dict(user="staff")), patch.object(
            p, "blocked", return_value={"Material Request.submit"}
        ):
            doc = frappe._dict(doctype="Material Request", docstatus=0, is_new=lambda: False)
            self.assertTrue(p.document_access(doc, ptype="read"))
            p.enforce(doc)
            doc.docstatus = 1
            with self.assertRaises(frappe.PermissionError):
                p.enforce(doc)
