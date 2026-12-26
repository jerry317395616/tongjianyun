"""Synthetic integration dashboards only. Never read a site or call DingTalk."""

import json
import sqlite3
import unittest
from types import SimpleNamespace as Record
from unittest.mock import patch

from tongjianyun.tongjianyun_integrations import workbench as wb


class WorkbenchTest(unittest.TestCase):
    def stub(self, owner, key, **options):
        patcher = patch.object(owner, key, **options)
        value = patcher.start()
        self.addCleanup(patcher.stop)
        return value

    def setUp(self):
        self.db = self.stub(wb, "frappe")
        self.db.db.exists.return_value = True
        self.db.PermissionError = PermissionError
        self.db.get_all.return_value = []
        self.guard = self.stub(wb.dd, "_guard")
        self.stub(wb, "today", return_value="2026-12-01")
        self.denied = {}
        self.stub(wb.menu_access, "restrictions", return_value=(self.denied,))
        self.row = Record(
            company="甲园",
            revision="v1",
            root_id="1",
            app_key="private-key",
            checked_at="2026-11-01",
            synced_at="2026-11-25",
            snapshot="{}",
        )
        self.source = self.stub(wb.dd, "_row", return_value=self.row)
        self.can_read = self.stub(wb.school_sync, "_can_read", return_value=True)
        self.config = self.stub(wb.school_sync, "_config", return_value={})
        self.stub(wb.dd.access, "scope", return_value=(True, ["甲园"]))
        self.load = self.stub(wb.provisioning, "_load", return_value=None)
        self.stub(wb.provisioning, "available", return_value=True)
        self.directory = dict(manager=True, configured=True, revision="v1")

    def build(self, **updates):
        return wb.build("甲园", dict(self.directory, **updates))

    def test_no_cross_school_or_unconfigured_snapshot(self):
        self.assertEqual(self.build(manager=False), {})
        self.db.get_all.assert_not_called()
        result = self.build(configured=False)
        self.guard.assert_called_once_with("甲园")
        self.source.assert_not_called()
        self.assertEqual(result["todos"][0]["panel"], "dingtalk")
        self.assertEqual(result["counts"]["classes"], 0)
        self.assertIsNone(result["counts"]["linked"])
        self.assertIsNone(result["counts"]["review"])
        self.assertEqual(self.build(revision="changed")["todos"][0]["panel"], "tasks")
        self.load.assert_not_called()

    def test_disconnected_school_still_has_local_counts(self):
        self.db.get_all.side_effect = [[], [Record(name="甲", start_date=None, end_date=None)]]
        self.db.db.count.return_value = 11
        self.db.db.sql.return_value = [[8]]
        counts = self.build(configured=False)["counts"]
        self.assertEqual((counts["classes"], counts["students"], counts["families"]), (1, 11, 8))
        self.assertIsNone(counts["linked"])
        self.source.assert_not_called()
        self.config.assert_not_called()

    def test_no_provisioning_right_does_not_block_overview(self):
        self.row.snapshot = '{"people":{"secret-uid":{}}}'
        self.load.side_effect = PermissionError
        data = self.build()
        self.assertIsNone(data["counts"]["pending"])
        self.assertIsNone(data["counts"]["active"])
        self.assertEqual(data["todos"], [])
        self.db.clear_last_message.assert_called_once()

    def test_school_record_permissions_are_checked_before_querying_classes(self):
        self.can_read.return_value = False
        counts = self.build()["counts"]
        self.can_read.assert_called_once_with("甲园", "classes")
        self.assertEqual(self.db.get_all.call_count, 1)
        self.assertTrue(all(n is None for n in counts.values()))
        self.config.assert_not_called()

    def test_blocked_schools_cannot_read_staff_or_classes(self):
        self.row.snapshot = json.dumps(dict(people={"secret-uid": {}}, departments=[{"id": "hidden"}]))
        self.denied.update({"DocType:Department": {"甲园"}, "DocType:Student Batch Name": {"甲园"}})
        result = self.build()
        self.assertTrue(all(n is None for n in result["counts"].values()))
        self.config.assert_not_called()
        self.load.assert_not_called()
        self.db.db.count.assert_not_called()
        self.db.db.sql.assert_not_called()
        self.assertNotIn("secret-uid", str(result))

    def test_dates_scope_and_distinct_families(self):
        self.db.get_all.side_effect = [
            [],
            [
                Record(name="甲", start_date=None, end_date="2026-12-01"),
                Record(name="乙", start_date="2026-12-01", end_date=None),
                Record(name="已结业", start_date=None, end_date="2026-11-30"),
                Record(name="下学期", start_date="2027-02-01", end_date=None),
            ],
        ]
        self.config.return_value = dict(
            years={
                "2026-09-01": dict(
                    end="2027-08-31", links={"key": dict(target="甲"), "old": dict(target="已结业")}
                ),
                "2025-09-01": dict(end="2026-08-31", links={"old": dict(target="乙")}),
            }
        )
        self.db.db.count.return_value = 2
        local = sqlite3.connect(":memory:")
        self.addCleanup(local.close)
        local.executescript("""
            CREATE TABLE tabStudent(name, custom_student_batch, enabled);
            INSERT INTO tabStudent VALUES('1','甲',1),('2','乙',1),('3','乙',0),('4','外校',1);
            CREATE TABLE tabGuardian(name);
            INSERT INTO tabGuardian VALUES('g1'),('g2'),('g3');
            CREATE TABLE "tabStudent Guardian"(parent,guardian,parenttype,parentfield);
            INSERT INTO "tabStudent Guardian" VALUES
            ('1','g1','Student','guardians'),('2','g1','Student','guardians'),
            ('1','g2','Other','guardians'),('2','missing','Student','guardians'),
            ('3','g2','Student','guardians'),('4','g3','Student','guardians');
        """)
        self.db.db.sql.side_effect = lambda sql, args: local.execute(
            sql.replace("%s", "(?,?)"), args[0]
        ).fetchall()
        data = self.build()
        self.assertEqual(self.db.get_all.call_args.kwargs["filters"], {"company": "甲园", "disabled": 0})
        self.db.db.count.assert_called_once_with(
            "Student", {"enabled": 1, "custom_student_batch": ["in", ["乙", "甲"]]}
        )
        for k, value in dict(classes=2, linked=1, students=2, families=1).items():
            self.assertEqual(data["counts"][k], value)
        self.assertEqual(data["todos"][0]["title"], "关联班级已失效")

    def test_unauthorized_guardians_or_missing_student_column_are_not_zero(self):
        self.db.get_all.side_effect = [[], [Record(name="甲", start_date=None, end_date=None)]] * 2
        self.denied["DocType:Guardian"] = {"甲园"}
        self.db.db.count.return_value = 5
        data = self.build()
        self.assertEqual(data["counts"]["students"], 5)
        self.assertIsNone(data["counts"]["families"])
        self.db.db.has_column.return_value = False
        self.assertIsNone(self.build()["counts"]["students"])
        self.db.db.sql.assert_not_called()

    def test_people_are_disjoint_and_aligned_with_quick_onboarding(self):
        # Use the production status decision, not a second dashboard classifier.
        self.row.snapshot = json.dumps({"people": {"secret-uid": {}, "other": {}}})
        self.load.return_value = Record(
            row=self.row,
            directory={
                "1": dict(key="1", name="private-one", departments=["a", "b"], reason="未找到匹配"),
                "2": dict(key="2", name="private-two", departments=["b"], review=True),
                "3": dict(key="3", name="private-old", absent=True),
            },
            ids={"1": "secret-uid", "2": "other"},
            employees={},
            pref={},
            names={"private-one": 1},
            by_name={},
            by_phone={},
        )
        data = self.build()
        self.assertEqual(data["counts"]["people"], 2)
        self.assertEqual([(t["filter"], t["count"]) for t in data["todos"]], [("review", 2), ("pending", 1)])
        self.assertNotIn("private-", str(data))
        self.assertNotIn("secret-uid", str(data))
        self.load.assert_called_once_with("甲园")

    def test_unmatched_and_invalid_departments_stay_separate(self):
        self.row.snapshot = '{"departments":[{"id":"private-unit"}]}'
        self.stub(wb.organization, "_departments", return_value={})
        comparison = self.stub(
            wb.organization,
            "_comparison",
            return_value={
                "revision": "v1",
                "rows": [{"state": state} for state in ("已关联", "待确认", "待选择", "需复核")],
            },
        )
        data = self.build()
        self.assertEqual([(t["exception"], t["count"]) for t in data["todos"]], [(True, 1), (False, 2)])
        self.assertNotIn("private-unit", str(data))
        comparison.return_value["revision"] = "changed"
        self.assertIsNone(self.build()["counts"]["departments_pending"])

    def test_only_sync_jobs_and_current_failures(self):
        self.db.get_all.side_effect = [[dict(action="一键同步", creation="2026-11-27", state="失败")], []]
        data = self.build(schedule="daily", scheduler=False)
        self.assertEqual([t["panel"] for t in data["todos"]], ["history", "policy"])
        query = self.db.get_all.call_args_list[0].kwargs
        self.assertEqual(
            query["filters"], {"company": "甲园", "action": ["in", ["一键同步", "手动同步", "定时同步"]]}
        )
        self.assertEqual(set(query["fields"]), {"action", "creation", "state", "finished_at"})
        self.assertEqual(query["limit_page_length"], 20)

    def test_timed_out_jobs_are_not_active_or_reported_twice(self):
        self.db.get_all.side_effect = [[dict(action="手动同步", creation="2026-11-27", state="同步中")], []]
        data = self.build(stale=True)
        self.assertEqual(data["tasks"][0]["state"], "超时")
        self.assertEqual([t["panel"] for t in data["todos"]], ["tasks"])

    def test_workflow_failures_and_stale_previews_are_not_current_differences(self):
        workflow = dict(
            revision="v1",
            state="部分完成",
            checked="2026-12-01",
            year="2026-09-01",
            classes=dict(state="成功", total=4, pending=2, note="班级有差异"),
            teachers=dict(state="成功", total=4, pending=2, note="任教有差异"),
            students=dict(state="失败", total=0, pending=0, note="请检查授权"),
            families=dict(state="跳过", total=0, pending=0, note="等待学生名册"),
        )
        self.row.snapshot = json.dumps(dict(workflow=workflow))
        data = self.build()
        self.assertEqual([t["panel"] for t in data["todos"]], ["students", "classes"])
        self.assertIsNone(data["workflow"]["students"]["total"])
        self.assertIsNone(data["workflow"]["families"]["pending"])
        workflow["revision"] = "older"
        self.row.snapshot = json.dumps(dict(workflow=workflow))
        stale = self.build()
        self.assertEqual([t["panel"] for t in stale["todos"]], ["tasks"])
        self.assertIsNone(stale["workflow"]["classes"]["pending"])
        self.assertEqual(self.build(busy=True)["todos"], [])

    def test_workflow_cannot_reveal_previous_users_counts_after_permission_change(self):
        workflow = dict(
            revision="v1",
            state="成功",
            checked="2026-12-01",
            year="2026-09-01",
            classes=dict(state="成功", total=4, pending=0, note=""),
            teachers=dict(state="成功", total=4, pending=0, note=""),
            students=dict(state="成功", total=50, pending=12, note="private-scope"),
            families=dict(state="成功", total=80, pending=20, note="private-scope"),
        )
        self.row.snapshot = json.dumps(dict(workflow=workflow))
        self.can_read.side_effect = lambda company, mode: mode == "classes"
        data = self.build()
        self.assertIsNone(data["workflow"]["students"]["total"])
        self.assertIsNone(data["workflow"]["families"]["pending"])
        self.assertNotIn("private-scope", str(data))
        self.assertEqual(data["todos"], [])
        self.can_read.side_effect = lambda company, mode: False
        self.assertEqual(self.build()["workflow"], {})
