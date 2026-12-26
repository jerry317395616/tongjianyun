"""Boundaries for delegated accounts and school-specific action restrictions."""
import base64
from io import BytesIO
from unittest import TestCase
from unittest.mock import Mock, patch

import frappe
from openpyxl import load_workbook

from tongjianyun import account_policy as p, business_roles as r, school_accounts as api


class SchoolAccountTests(TestCase):
    def test_local_teacher_preview_handles_unavailable_records_without_side_effects(self):
        records = [dict(name=name, classes=["A"]) for name in ("周丽", "周莉", "同名", "同名", "已建档", "越界", "未定班")]
        records[0]["classes"] = ["B", "A", "B"]
        records[-2]["classes"] = ["C"]
        records[-1]["classes"] = []
        with (patch.object(api, "_options", return_value={"classes": {"A": "一班", "B": "二班"}}),
              patch.object(api, "_school_identities", return_value={"已建档"}),
              patch.object(api.login, "suggest", return_value="zhouli"),
              patch.object(api.login, "base_name", return_value="zhouli"),
              patch.object(api.login, "available", return_value=True), patch.object(api, "_new_teacher") as create):
            rows = api._teacher_rows("园", records, False)
            self.assertEqual([r["username"] for r in rows[:2]], ["zhouli", "zhouli02"])
            self.assertEqual(rows[0]["classes"], ["A", "B"])
            self.assertTrue(all(row.get("error") for row in rows[2:]))
            create.assert_not_called()

    def test_local_teacher_confirmation_rechecks_scope_and_only_creates_scoped_logins(self):
        row = dict(name="教师", classes=["A", "B"], username="teacher")
        with (patch.object(p, "authorize") as auth, patch.object(p, "check_roles"),
              patch.object(api, "_options", return_value={"classes": {"A": "一班", "B": "二班"}}),
              patch.object(api, "_school_identities", return_value=set()) as known,
              patch.object(api.login, "methods", return_value={"password": True, "username": True}),
              patch.object(frappe, "get_system_settings", return_value=600),
              patch.object(api.login, "available", return_value=True), patch.object(api, "_new_teacher") as create):
            self.assertEqual(api.teacher_accounts("园", [row]), [row])
            auth.assert_called_once_with("园", lock=False)
            for invalid in (dict(row, classes=["C"]), dict(row, username=""), dict(row, classes=[]),
                            dict(row, roles=[r.ADMIN]), dict(row, employee="e"), dict(row, user="u")):
                with self.assertRaises(frappe.ValidationError):
                    api.teacher_accounts("园", [invalid], confirmed=1)
            known.return_value = {"教师"}
            with self.assertRaises(frappe.ValidationError):
                api.teacher_accounts("园", [row], confirmed=1)
            create.assert_not_called()
            known.return_value = set()
            api.teacher_accounts("园", [row], confirmed=1)
            auth.assert_called_with("园", lock=True)
            create.assert_called_once_with("园", row)

    def test_local_teacher_template_roundtrip_and_formula_rejection(self):
        with (patch.object(p, "authorize"), patch.object(p, "check_roles"),
              patch.object(api, "_options", return_value={"classes": {"A": "A", "=B": "=B"}})):
            book = load_workbook(BytesIO(base64.b64decode(api.teacher_sheet("园"))))
            self.assertEqual(book["本园班级"]["A3"].data_type, "s")
            book.active.append(["演练教师", "A、B"])
            output = BytesIO()
            book.save(output)
            self.assertEqual(api.teacher_sheet("园", base64.b64encode(output.getvalue()).decode()),
                             [["演练教师", "A、B"]])
            book.active.append(["=2+2", "A"])
            output = BytesIO()
            book.save(output)
            with self.assertRaises(frappe.ValidationError):
                api.teacher_sheet("园", base64.b64encode(output.getvalue()).decode())

    def test_local_teacher_marker_and_pending_state_are_school_specific(self):
        user = "sample" + api.login.INTERNAL
        row = dict(name="教师", username="sample", classes=["A"])
        member = frappe._dict(roles=[r.TEACHER], classes=["A"], enabled=1, limits=[])
        opening = frappe._dict(operation="开通本园教师", target_account=user)
        linked = frappe._dict(operation="关联员工档案", target_account=user)
        with (patch.object(api, "create_account", return_value={"username": "sample"}) as create,
              patch.object(frappe.db, "get_value", return_value=user), patch.object(p, "audit") as audit,
              patch.object(frappe, "get_all", return_value=[opening]) as events):
            api._new_teacher("园", row)
            create.assert_called_once_with("园", dict(row, roles=[r.TEACHER]), delivery="setup")
            self.assertEqual(audit.call_args.args[:3], ("园", user, "开通本园教师"))
            self.assertEqual(api._local_pending("园", {user: member}), {user})
            self.assertEqual(events.call_args.kwargs["filters"]["company"], "园")
            events.return_value = []
            self.assertFalse(api._local_pending("园", {user: member}))
            events.return_value = [opening, linked]
            self.assertFalse(api._local_pending("园", {user: member}))
            member.locked = True
            events.return_value = [opening]
            self.assertFalse(api._local_pending("园", {user: member}))

    def test_local_teacher_profile_requires_identity_and_employee_checks(self):
        from tongjianyun.tongjianyun_integrations import provisioning
        from tongjianyun.tongjianyun_school import organization

        member = frappe._dict(first_name="老师", classes=["A"])
        data = dict(confirmed=True, dept="D", gender="Female", birth="1990-01-01", joined="2021-03-01")
        caps = frappe._dict(staff=True, hire=True, transfer=True)
        with (patch.object(p, "authorize"), patch.object(organization, "_context", return_value=caps),
              patch.object(api, "_target", return_value=(None, member)),
              patch.object(api, "_local_pending", return_value={"u"}) as pending,
              patch.object(api, "_options", return_value={"classes": {"A": "A"}}),
              patch.object(frappe.db, "exists", return_value=False), patch.object(frappe.db, "get_value", return_value="v"),
              patch.object(api, "_records", return_value=[]) as existing,
              patch.object(organization, "staffing", return_value="e") as hire,
              patch.object(provisioning, "_attach") as attach):
            for invalid in (dict(data, confirmed=False), dict(data, name="冒用"), dict(data, roles=[r.ADMIN])):
                with self.assertRaises(frappe.ValidationError):
                    api.teacher_profile("园", "u", "v1", invalid)
            hire.assert_not_called()
            api.teacher_profile("园", "u", "v1", data)
            self.assertEqual(hire.call_args.args[1]["name"], "老师")
            attach.assert_called_once_with("园", "e", "u", "v")
            existing.return_value = [frappe._dict(name="existing", modified="v2")]
            with self.assertRaises(frappe.ValidationError):
                api.teacher_profile("园", "u", "v1", data)
            api.teacher_profile("园", "u", "v1", dict(confirmed=True, employee="existing", stamp="v2"))
            attach.assert_called_with("园", "existing", "u", "v2")
            pending.return_value = set()
            with self.assertRaises(frappe.ValidationError):
                api.teacher_profile("园", "u", "v1", data)
            self.assertEqual(hire.call_count, 1)
            self.assertEqual(attach.call_count, 2)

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
