"""Directory checks never contact DingTalk or change real accounts."""

import json
import unittest
from datetime import datetime, timedelta
from unittest.mock import patch, Mock

import frappe
import requests

from tongjianyun.tongjianyun_integrations import directory as service, dingtalk as dd, matching

NOW = datetime(2026, 12, 24, 8, 0)
LOCAL = {
    "E1": dict(name="陈", version="1", did="", department="厨房", mobile="13900000000"),
    "E2": dict(name="张", version="2", did="d2", department="园务", mobile=""),
}


def directory():
    return matching.snapshot(
        [{"id": "1", "name": "园"}],
        {
            "d1": dict(name="一", mobile="13900000000", title="工作", departments=["1"]),
            "d2": dict(name="张", mobile="", title="园务", departments=["1"]),
        },
        LOCAL,
    )


class DirectoryTransportTest(unittest.TestCase):
    @patch.object(dd, "sleep")
    @patch.object(dd, "_post")
    def test_read_all_and_deduplicate(self, req, sleep):
        req.side_effect = [
            "token",
            dict(name="本园", dept_id=1),
            [dict(name="班", dept_id=2, parent_id=1)],
            dict(list=[dict(name="陈", userid="d1")], has_more=True, next_cursor=10),
            dict(list=[dict(name="张", userid="d2")], has_more=False),
            [],
            dict(list=[dict(name="陈", userid="d1")], has_more=False),
        ]
        deps, users = dd.Client("key", "secret", "1").fetch("本园")
        self.assertEqual([d["count"] for d in deps], [2, 1])
        self.assertEqual(len(users), 2)
        self.assertEqual(users["d1"]["departments"], ["1", "2"])
        self.assertEqual(req.call_args_list[4].args[1]["cursor"], 10)

    @patch.object(dd, "sleep")
    @patch.object(dd, "_post")
    def test_school_directory_is_never_queried(self, req, sleep):
        for special in (-7, "-7"):
            with self.subTest(dept_id=special):
                req.reset_mock()
                req.side_effect = [
                    "token",
                    dict(name="本园", dept_id=1),
                    [
                        dict(name="家校通讯录", dept_id=special, parent_id=1),
                        dict(name="教研组", dept_id="8", parent_id="1"),
                    ],
                    dict(list=[], has_more=False),
                    [],
                    dict(list=[dict(name="陈", userid="d1")], has_more=False),
                ]
                deps, users = dd.Client("key", "secret", "1").fetch("本园")
                self.assertEqual([d["id"] for d in deps], ["1", "8"])
                self.assertEqual(users["d1"]["departments"], ["8"])
                self.assertEqual(
                    [call.args[1]["dept_id"] for call in req.call_args_list[1:]], [1, 1, 1, 8, 8]
                )

    @patch.object(dd, "sleep")
    @patch.object(dd, "_post")
    def test_only_filter_documented_root_placeholder(self, req, sleep):
        for parent, child in (("1", -6), ("1", 0), ("1", None), ("8", -7)):
            with self.subTest(parent=parent, child=child):
                req.side_effect = [
                    "token",
                    dict(name="本园", dept_id=int(parent)),
                    [dict(name="家校通讯录", dept_id=child, parent_id=parent)],
                ]
                with self.assertRaisesRegex(dd.DirectoryError, "内部部门编号"):
                    dd.Client("key", "secret", parent).verify()

    @patch.object(dd, "sleep")
    @patch.object(dd, "_post")
    def test_abort_on_incomplete_or_changed_tree(self, req, sleep):
        for result in ([{"dept_id": 1, "name": "本园"}], None, [], [{"dept_id": 2, "parent_id": 89}]):
            req.side_effect = [
                "t",
                dict(name="本园", dept_id=1),
                result,
                dict(list=[dict(name="陈", userid="d1")], has_more=True, next_cursor=0),
            ]
            with self.assertRaises(dd.DirectoryError):
                dd.Client("key", "secret", "1").fetch("本园")
        req.side_effect = ["t", dict(name="乙园", dept_id=1)]
        with self.assertRaises(dd.DirectoryError):
            dd.Client("key", "secret", "1").fetch("本园")

    @patch.object(dd.requests, "post")
    def test_failures_are_safe_to_display(self, post):
        post.side_effect = requests.Timeout("sensitive")
        with self.assertRaises(dd.DirectoryError) as ctx:
            dd.Client("app", "sensitive", "1")
        self.assertNotIn("sensitive", str(ctx.exception))
        self.assertFalse(post.call_args.kwargs["allow_redirects"])
        post.side_effect = None
        post.return_value.status_code = 200
        post.return_value.json.return_value = {"errcode": 60011, "errmsg": "sensitive"}
        with self.assertRaises(dd.DirectoryError) as ctx:
            dd._post(dd.CONTACT + "user/list", {}, "sensitive")
        self.assertNotIn("sensitive", str(ctx.exception))
        self.assertIn("60011", str(ctx.exception))


class MatchingTest(unittest.TestCase):
    def test_suggest_minimum_data_and_explicit_binding(self):
        snap = directory()
        bindings = {}
        people, employees = matching.display(snap, bindings, LOCAL)
        self.assertEqual([p["suggestion"] for p in people], ["E1", "E2"])
        self.assertFalse(bindings)
        self.assertNotIn("13900000000", json.dumps([snap, employees, people]))
        self.assertNotIn('"d2"', json.dumps([employees, people]))
        key = people[0]["key"]
        matching.change(snap, bindings, LOCAL, key, "E1", "1")
        self.assertEqual(bindings["d1"]["employee"], "E1")
        # Disappearance is not termination. Keep the binding until explicitly removed.
        people, _ = matching.display({}, bindings, LOCAL)
        self.assertTrue(people[0]["absent"])
        matching.change({}, bindings, LOCAL, key, "", "")
        self.assertEqual(bindings, {})

    def test_no_stale_cross_school_or_double_binding(self):
        snap = directory()
        bindings = {}
        first, second = snap["people"].values()
        for emp, v in (("E1", "old"), ("elsewhere", "1"), ("E2", "2")):
            with self.assertRaises(frappe.ValidationError):
                matching.change(snap, bindings, LOCAL, first["key"], emp, v)
        matching.change(snap, bindings, LOCAL, first["key"], "E1", "1")
        with self.assertRaises(frappe.ValidationError):
            matching.change(snap, bindings, LOCAL, second["key"], "E1", "1")

    def test_duplicate_phone_is_not_a_match(self):
        duplicate = {**LOCAL, "E3": LOCAL["E1"]}
        snap = matching.snapshot(
            [], {"d1": dict(name="陈", mobile="13900000000", title="", departments=[])}, duplicate
        )
        people, _ = matching.display(snap, {}, duplicate)
        self.assertEqual(people[0]["suggestion"], "")
        self.assertEqual(people[0]["reason"], "手机号重复")


class DispatchTest(unittest.TestCase):
    def test_default_manual_and_due_slots(self):
        row = frappe._dict(app_key="key", schedule="manual", daily_hour=8)
        self.assertFalse(service._due(row, NOW))
        row.schedule = "daily"
        self.assertFalse(service._due(row, NOW - timedelta(minutes=1)))
        self.assertTrue(service._due(row, NOW))
        row.attempted_at = NOW
        self.assertFalse(service._due(row, NOW))
        row.schedule = "hourly"
        self.assertTrue(service._due(row, NOW + timedelta(hours=1)))
        row.active_run = "pending"
        self.assertFalse(service._due(row, NOW + timedelta(hours=1)))
        self.assertTrue(service._stale(row, NOW + timedelta(hours=1)))

    @patch.object(service.access, "scope")
    def test_writes_blocked_before_network_or_queue(self, scope):
        with patch.object(dd, "Client") as client, patch.object(frappe, "enqueue") as queue:
            for scope.return_value in [(False, ["甲园"]), (True, ["乙园"])]:
                with self.assertRaises(frappe.PermissionError):
                    service.connect("甲园", "", "1", "unit-key", "test-only")
                with self.assertRaises(frappe.PermissionError):
                    service.sync("甲园", "")
                with self.assertRaises(frappe.PermissionError):
                    service.bind("甲园", "", "uid", "E1")
            client.assert_not_called()
            queue.assert_not_called()
        with self.assertRaises(frappe.PermissionError):
            service.view("甲园", False, "people")

    @patch.object(service, "_row")
    def test_expired_job_cannot_publish_to_reconnected_school(self, row):
        row.return_value = frappe._dict(active_run="new")
        with patch.object(service, "_pull") as get, patch.object(service, "_write") as write:
            service.run_pull("甲园", "old")
            get.assert_not_called()
            write.assert_not_called()

    def test_failed_or_disconnected_run_preserves_snapshot(self):
        owner = frappe._dict(active_run="run", attempted_at=service.now_datetime())
        with (
            patch.object(service, "_row", return_value=owner) as row,
            patch.object(service.access, "scope", return_value=(True, ["甲园"])),
            patch.object(service, "_pull", side_effect=dd.DirectoryError("失败")) as read,
            patch.object(service, "_write") as write,
            patch.object(service, "_finish") as finish,
            patch.object(service, "frappe", db=Mock()) as app,
        ):
            app.db.get_value.return_value = "排队中"
            service.run_pull("甲园", "run")
            write.assert_called_once_with(owner, active_run=None)
            finish.assert_called_once_with("run", "失败", "失败")
            read.side_effect = None
            read.return_value = ("{}", 0, 0)
            row.side_effect = [owner, None]
            write.reset_mock()
            service.run_pull("甲园", "run")
            write.assert_not_called()
