"""Boundaries for delegated accounts and school-specific action restrictions."""
from unittest import TestCase
from unittest.mock import patch

import frappe

from tongjianyun import account_policy as p, business_roles as r, school_accounts as api


class SchoolAccountTests(TestCase):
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
