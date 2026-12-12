from unittest import TestCase
from unittest.mock import Mock, patch

import frappe

from tongjianyun.canteen_ops import request_board as board


class RequestDispatchTest(TestCase):
    def setUp(self):
        self.week = frappe._dict(name="week", material_request="request", docstatus=1)
        self.doc = frappe._dict(name="request", company="company", submit=Mock(), add_comment=Mock())
        self.dispatch = frappe._dict(material_request="request", docstatus=0, assigned_to="buyer", submit=Mock())
        self.patch(board.common, "lock_company")
        self.patch(frappe, "throw", side_effect=lambda msg, exc=frappe.ValidationError: self.fail_request(msg, exc))
        self.patch(frappe.utils, "get_fullname", return_value="采购经办人")
        self.prepare = self.patch(board.purchasing, "prepare_dispatch", return_value={"dispatch": "dispatch"})
        self.open_dispatch = self.patch(board, "linked", return_value=self.dispatch)

    @staticmethod
    def fail_request(msg, exc):
        raise exc(msg)

    def patch(self, obj, attr, **kwargs):
        p = patch.object(obj, attr, **kwargs)
        self.addCleanup(p.stop)
        return p.start()

    def test_adjustment_keeps_its_own_dispatch_source(self):
        self.doc.custom_meal_adjustment = "adjustment"
        self.patch(board, "_dispatch_target", return_value="buyer")
        board._approve_and_dispatch(self.doc, self.week, "buyer")
        self.doc.submit.assert_called_once_with()
        self.prepare.assert_called_once_with("week", "adjustment")
        self.open_dispatch.assert_called_once_with(board.common.DISPATCH, "dispatch", lock=True)
        self.dispatch.submit.assert_called_once_with()
        self.assertIn("采购下发｜", self.doc.add_comment.call_args.args[1])

    def test_policy_changed_after_confirmation(self):
        self.patch(board, "_dispatch_target", return_value="another")
        with self.assertRaises(frappe.ValidationError):
            board._approve_and_dispatch(self.doc, self.week, "buyer")
        self.doc.submit.assert_not_called()
        self.prepare.assert_not_called()

    def test_cannot_submit_unrelated_or_already_submitted_dispatch(self):
        self.patch(board, "_dispatch_target", return_value="buyer")
        for changes in (dict(material_request="other"), dict(docstatus=1)):
            with self.subTest(changes=changes), patch.dict(self.dispatch, changes), self.assertRaises(frappe.ValidationError):
                board._approve_and_dispatch(self.doc, self.week, "buyer")
        self.dispatch.submit.assert_not_called()

    def test_dispatch_error_propagates_to_the_post_transaction(self):
        self.patch(board, "_dispatch_target", return_value="buyer")
        self.dispatch.submit.side_effect = frappe.PermissionError
        with self.assertRaises(frappe.PermissionError):
            board._approve_and_dispatch(self.doc, self.week, "buyer")
        self.doc.add_comment.assert_not_called()

    def test_dispatch_submit_permission_is_required_before_approval(self):
        self.patch(frappe, "has_permission", side_effect=lambda dt, action: action == "create")
        with self.assertRaises(frappe.PermissionError):
            board._approve_and_dispatch(self.doc, self.week, "buyer")
        self.doc.submit.assert_not_called()

    def test_mismatched_adjustment_cannot_dispatch_weekly_request(self):
        self.patch(frappe, "has_permission", return_value=True)
        self.doc.custom_meal_adjustment = "adjustment"
        self.open_dispatch.return_value = frappe._dict(docstatus=1, meal_week="another", material_request=self.doc.name)
        with self.assertRaises(frappe.ValidationError):
            board._dispatch_target(self.doc, self.week)
        self.doc.submit.assert_not_called()
