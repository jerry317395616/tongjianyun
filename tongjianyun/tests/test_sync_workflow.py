"""Synthetic one-click directory checks. No site data or DingTalk access."""

import json
from contextlib import ExitStack
from time import monotonic
from unittest import TestCase
from unittest.mock import Mock, call, patch

import frappe

from tongjianyun.tongjianyun_integrations import directory as dd
from tongjianyun.tongjianyun_integrations import school_sync as school
from tongjianyun.tongjianyun_integrations import sync_workflow as flow


class WorkflowTest(TestCase):
    def setUp(self):
        stack = ExitStack()
        self.addCleanup(stack.close)

        def mock(module, name, **kwargs):
            return stack.enter_context(patch.object(module, name, **kwargs))

        self.row = frappe._dict(
            name="school-link",
            company="甲园",
            revision="v1",
            root_id="1",
            app_key="key",
            root_title="甲园",
            active_run="run",
            attempted_at=dd.now_datetime(),
        )
        self.snap = dict(people={"teacher-id": dict(name="示例教师")})
        self.staff = {"teacher-id": dict(name="示例教师", adviser=True)}
        self.group = dict(name="示例班", grade="示例年级", path="示例路径")
        self.ctx = frappe._dict(
            company="甲园",
            config={},
            people={},
            local={"本地班": "version"},
            links={"7": dict(**self.group, target="本地班", teachers=self.staff)},
        )
        self.scope = mock(dd.access, "scope", return_value=(True, ["甲园"]))
        self.blocked = {}
        mock(school.menu_access, "restrictions", return_value=(self.blocked, {}))
        mock(frappe, "has_permission", return_value=True)
        mock(flow, "today", return_value="2026-12-25")
        self.years = mock(school, "_years", return_value={"2026-09-01": {"end": "2027-08-31"}})
        self.context = mock(school, "_context", return_value=self.ctx)
        mock(school, "_roster", return_value={})
        mock(dd, "_credentials", return_value="synthetic")
        self.client = mock(school, "SchoolClient").return_value
        self.client.deadline = monotonic() + 450
        self.client.classes.side_effect = lambda: {"7": dict(self.group)}
        self.client.members.side_effect = lambda key, role: (
            self.staff if role == "teacher" else {"student-id": {"name": "示例学生"}}
        )
        self.client.families.return_value = {
            ("parent-id", "student-id"): {"name": "示例家长", "relation": "示例关系"}
        }
        self.forbidden = [
            mock(school, name) for name in ("_save_classes", "_save_people", "_remember", "_student_doc")
        ]

    def tearDown(self):
        for op in self.forbidden:
            op.assert_not_called()

    def inspect(self):
        return flow.inspect_school(self.row, self.snap, monotonic() + 60)

    def test_only_counts_use_new_directory_and_identified_class(self):
        result = self.inspect()
        self.assertEqual(result["state"], "成功")
        self.assertEqual(result["year"], "2026-09-01")
        self.assertEqual([result[k]["pending"] for k in flow.STEPS], [0, 0, 1, 1])
        self.assertEqual(self.client.members.call_args_list, [call("7", "teacher"), call("7", "student")])
        for token in ("示例", "student-id", "teacher-id", "parent-id", "本地班", "synthetic"):
            self.assertNotIn(token, dd._json(result))
        self.snap["people"] = {}
        changed = self.inspect()
        self.assertEqual(changed["classes"]["pending"], 1)
        self.assertEqual(changed["teachers"]["pending"], 1)

    def test_unconfirmed_or_changed_classes_do_not_fetch_children(self):
        self.ctx.links["7"]["path"] = "不同路径"
        changed = self.inspect()
        self.assertEqual(changed["state"], "部分完成")
        self.assertEqual(changed["students"]["state"], "跳过")
        self.ctx.links.clear()
        self.assertEqual(self.inspect()["classes"]["pending"], 1)
        self.assertEqual(self.client.members.call_args_list, [call("7", "teacher")] * 2)
        self.client.families.assert_not_called()

    def test_unmatched_teachers_on_a_previously_empty_class_are_actionable(self):
        self.ctx.links["7"]["teachers"] = {}
        self.snap["people"] = {}
        result = self.inspect()
        self.assertEqual(result["teachers"]["pending"], 1)
        self.assertEqual(result["classes"]["pending"], 1)

    def test_partial_class_coverage_is_not_reported_as_full_success(self):
        self.client.classes.side_effect = lambda: {
            "7": dict(self.group),
            "8": dict(self.group, name="待确认班"),
        }
        result = self.inspect()
        self.assertEqual(result["covered"], 1)
        self.assertEqual(result["state"], "部分完成")
        self.assertEqual(result["students"]["pending"], 1)
        self.client.families.assert_called_once_with("7")
        self.assertNotIn(call("8", "student"), self.client.members.call_args_list)

    def test_no_whole_school_access_or_no_unique_current_year(self):
        self.row.root_id = "9"
        self.assertEqual(self.inspect()["classes"]["state"], "跳过")
        self.row.root_id = "1"
        self.years.return_value = {"2027-09-01": {"end": "2028-08-31"}}
        self.assertEqual(self.inspect()["state"], "部分完成")
        self.years.return_value = {"2026-01-01": {"end": "2026-12-31"}, "2026-09-01": {"end": "2027-08-31"}}
        self.assertEqual(self.inspect()["state"], "部分完成")
        self.context.assert_not_called()
        self.client.classes.assert_not_called()

    def test_permissions_apply_on_fetch_and_display(self):
        self.blocked["DocType:Guardian"] = ["甲园"]
        result = self.inspect()
        self.assertEqual(result["families"]["note"], flow.NO_ACCESS)
        self.client.families.assert_not_called()
        snap = dict(workflow=dict(result, revision="v1"))
        self.blocked["DocType:Student"] = ["甲园"]
        self.assertEqual(flow.summary(self.row, snap)["students"]["pending"], 0)
        self.row.revision = "v2"
        self.assertTrue(flow.summary(self.row, snap)["stale"])
        self.scope.return_value = (True, ["其他园"])
        self.assertEqual(flow.summary(self.row, snap), {})
        self.assertEqual(flow.summary(self.row, {}), {})

    def test_partial_failure_is_retryable_without_discarding_student_check(self):
        self.client.families.side_effect = RuntimeError("示例敏感数据")
        result = self.inspect()
        self.assertEqual(result["state"], "部分完成")
        self.assertEqual(result["students"]["pending"], 1)
        self.assertEqual(result["families"]["state"], "失败")
        self.assertNotIn("示例", dd._json(result) + flow.log_note(result))
        self.client.families.side_effect = None
        self.assertEqual(self.inspect()["state"], "成功")

    def test_start_honors_scope_version_and_existing_job_lock(self):
        with patch.object(dd, "_row", return_value=self.row), patch.object(dd, "_queue") as queue:
            with self.assertRaises(frappe.PermissionError):
                flow.start("其他园", "v1")
            with self.assertRaises(frappe.ValidationError):
                flow.start("甲园", "old")
            with self.assertRaises(frappe.ValidationError):
                flow.start("甲园", "v1")
            queue.assert_not_called()
            self.row.active_run = None
            self.assertEqual(flow.start("甲园", "v1"), {"ok": True})
            queue.assert_called_once_with(self.row, "一键同步")

    def worker(self, action="一键同步", actor="发起人"):
        db = Mock()
        db.get_value.side_effect = ["排队中", action, "发起人"]
        with (
            patch.object(dd, "frappe", db=db, session=frappe._dict(user=actor)),
            patch.object(dd, "_row", return_value=self.row),
            patch.object(dd, "_pull", return_value=(dd._json(self.snap), 1, 1)) as pull,
            patch.object(dd, "_finish") as finish,
        ):
            dd.run_pull("甲园", "run")
            return pull, finish.call_args.args[1]

    def test_worker_keeps_directory_and_binds_counts_to_published_version(self):
        self.client.families.side_effect = RuntimeError("示例敏感数据")
        _, state = self.worker()
        self.assertEqual(state, "部分完成")
        self.assertIsNone(self.row.active_run)
        published = json.loads(self.row.snapshot)
        self.assertEqual(published["people"], self.snap["people"])
        self.assertFalse(flow.summary(self.row, published)["stale"])
        self.assertNotIn("示例学生", self.row.snapshot)

    def test_ordinary_scheduled_job_does_not_read_school_directory(self):
        self.row.snapshot = dd._json(dict(workflow=dict(self.inspect(), revision="v1")))
        self.row.synced_at = dd.now_datetime()
        self.client.classes.reset_mock()
        _, state = self.worker(action="定时同步")
        self.assertEqual(state, "成功")
        self.client.classes.assert_not_called()
        self.assertTrue(flow.summary(self.row, json.loads(self.row.snapshot))["stale"])

    def test_read_limits_expiry_and_task_ownership(self):
        limited = flow.inspect_school(self.row, self.snap, monotonic() - 1)
        self.assertEqual(limited["state"], "部分完成")
        self.client.classes.assert_not_called()
        snap = dict(workflow=dict(self.inspect(), revision="v1"))
        with patch.object(flow, "today", return_value="2027-09-01"):
            self.assertTrue(flow.summary(self.row, snap)["stale"])
        self.row.active_run = "replacement-run"
        with patch.object(dd, "_row", return_value=self.row), patch.object(dd, "_write") as save:
            dd.run_pull("甲园", "run")
            save.assert_not_called()

    def test_cancel_if_background_identity_or_permissions_change(self):
        pull, state = self.worker(actor="其他账号")
        self.assertEqual(state, "已取消")
        pull.assert_not_called()
        self.row.active_run = "run"
        self.scope.side_effect = [(True, ["甲园"]), (False, [])]
        _, state = self.worker()
        self.assertEqual(state, "已取消")
        self.assertIsNone(self.row.snapshot)
