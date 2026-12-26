"""Synthetic session and directory only. No live user, provider or personnel changes."""

import json
from unittest import TestCase
from unittest.mock import patch

import frappe

from tongjianyun.tongjianyun_integrations import teacher_self as ts

D = frappe._dict


class TeacherSelfTests(TestCase):
    def setUp(self):
        self.user = "teacher@example.invalid"
        self.company = "演练一园"
        self.batch = ts.SCOPE["classes"]
        self.user_data = D(first_name="甲老师", enabled=1, user_type="System User", last_login="2026-12-21")
        self.rec = dict(name="甲老师", user=self.user, dept="")
        self.pref = dict(deferred={"u": self.rec}, skip={"x": "其他"})
        self.row = D(name="link", app_key="test", synced_at="2026-12-21", active_run=None,
                     snapshot=ts.dd._json(dict(people={"u": dict(name="甲老师")})),
                     provisioning=ts.dd._json(self.pref), bindings="{}")
        self.school_grant = D(allow="Company", for_value=self.company, apply_to_all_doctypes=1)
        self.class_grant = D(allow=self.batch, for_value="一班", apply_to_all_doctypes=1)
        self.tables = {"User Permission": [self.school_grant, self.class_grant],
                       "Has Role": [D(role=ts.TEACHER)], "Role": [D(name=ts.TEACHER)],
                       "Employee": [], self.batch: [D(name="一班")], "Gender": ["Female", "Male"]}
        self.fields = dict(gender="Female", birth="1995-06-08", joined="2020-09-01")
        self.enterContext(patch.object(frappe, "session", D(user=self.user)))
        self.enterContext(patch.object(frappe, "get_roles", return_value=[ts.TEACHER]))
        self.enterContext(patch.object(frappe.db, "get_value", side_effect=self._value))
        self.enterContext(patch.object(frappe.db, "exists", side_effect=lambda dt, g: dt == "Gender" and g == "Female"))
        self.enterContext(patch.object(frappe, "get_all", side_effect=self._rows))
        self.enterContext(patch.object(ts, "locked_rows", side_effect=self._rows))
        self.enterContext(patch.object(ts, "today", return_value="2026-12-21"))
        self.lock = self.enterContext(patch.object(ts, "lock_company"))
        self.write = self.enterContext(patch.object(ts.dd, "_write"))
        self.encrypt = self.enterContext(patch.object(ts, "encrypt", return_value="sealed"))

    def _value(self, dt, filters, fields, **kwargs):
        if dt == "User Permission":
            self.assertEqual(filters, {"user": self.user, "allow": "Company"})
            return self.company
        if dt == "User":
            self.assertEqual(filters, self.user)
            return self.user_data
        self.assertEqual((dt, filters), (ts.dd.LINK, {"company": self.company}))
        self.locked_link = kwargs["for_update"]
        return self.row

    def _rows(self, dt, filters=None, fields=None, **kwargs):
        if dt == self.batch:
            self.assertEqual(filters["company"], self.company)
            self.assertEqual(filters["disabled"], 0)
        return self.tables[dt]

    def test_prompt_then_submit_preserves_other_records_and_seals_fields(self):
        boot = {}
        ts.boot(boot)
        self.assertEqual(set(boot["tjy_teacher_profile"]), {"reminder", "genders"})
        self.assertNotIn(self.user, str(boot))
        self.write.assert_not_called()
        self.assertEqual(ts.submit(**self.fields), {"pending_review": True})
        self.lock.assert_called_once_with(self.company)
        self.assertTrue(self.locked_link)
        self.encrypt.assert_called_once_with(ts.dd._json(self.fields))
        self.write.assert_called_once()
        payload = self.write.call_args.kwargs["provisioning"]
        self.assertNotIn(self.fields["birth"], payload)
        self.rec["submission"] = "sealed"
        self.assertEqual(json.loads(payload), self.pref)
        self.row.provisioning = payload
        self.assertIsNone(ts._pending())
        with patch.object(ts, "decrypt", return_value=ts.dd._json(self.fields)):
            self.assertEqual(ts.submitted(self.rec), self.fields)
        with patch.object(ts, "decrypt", side_effect=frappe.ValidationError):
            self.assertEqual(ts.submitted(self.rec), {})
        self.assertEqual(ts.submitted({}), {})

    def test_changed_identity_submission_or_sync_hides_prompt_and_refuses_post(self):
        cases = [
            dict(provisioning="{}"),
            dict(provisioning=ts.dd._json(dict(deferred={"u": self.rec | {"user": "other"}}))),
            dict(provisioning=ts.dd._json(dict(deferred={"u": self.rec | {"submission": "already"}}))),
            dict(provisioning=ts.dd._json(dict(deferred={"u": self.rec, "v": self.rec}))),
            dict(snapshot="{}"), dict(snapshot=ts.dd._json(dict(people={"u": dict(name="乙老师")}))),
            dict(bindings=ts.dd._json({"u": dict(employee="A")})), dict(active_run="sync"), dict(app_key=None),
        ]
        for override in cases:
            with self.subTest(case=override), patch.dict(self.row, override):
                boot = {}
                ts.boot(boot)
                self.assertNotIn("tjy_teacher_profile", boot)
                with self.assertRaises(frappe.PermissionError):
                    ts.submit(**self.fields)
        self.write.assert_not_called()

    def test_account_and_class_restrictions_are_rechecked(self):
        grants = self.tables["User Permission"]
        for table, rows in [
            ("User Permission", grants + [D(allow="Company", for_value="演练二园", apply_to_all_doctypes=1)]),
            ("User Permission", [self.school_grant]), ("User Permission", [self.class_grant]),
            ("Has Role", [D(role=ts.TEACHER), D(role="其他岗位")]), ("Role", []),
            ("Employee", [D(name="E")]), (self.batch, []), (self.batch, [D(name="一班", end_date="2020-01-01")]),
        ]:
            with self.subTest(table=table), patch.dict(self.tables, {table: rows}):
                self.assertIsNone(ts._pending(lock=True))
        for value in [dict(enabled=0), dict(first_name="其他"), dict(user_type="Website User")]:
            with patch.dict(self.user_data, value):
                self.assertIsNone(ts._pending(lock=True))
        self.write.assert_not_called()

    def test_invalid_input_cannot_enter_review(self):
        for values in [dict(gender="unknown"), dict(birth=""), dict(birth="2024-02-30"),
                       dict(joined="2099-10-12"), dict(joined=self.fields["birth"])]:
            with self.assertRaises(frappe.ValidationError):
                ts.submit(**(self.fields | values))
        self.write.assert_not_called()
