"""No staff records, originals or grants are written by these tests."""

import unittest
from collections import defaultdict
from datetime import datetime, timedelta
from unittest.mock import patch

import frappe

from tongjianyun.tongjianyun_supervision import workforce as w


D = frappe._dict
NOW = datetime(2026, 12, 16, 10)
DAY = NOW.date()


def cert(name="certificate", **changes):
    data = D(
        name=name,
        employee="A",
        company="school",
        canteen="site",
        docstatus=1,
        has_proof=True,
        file_id="doc",
        evidence="/private/files/a.png",
        credential_type="个人健康证",
        credential_number="0011223344",
        from_date=DAY,
        to_date=DAY + timedelta(days=31),
    )
    data.update(changes)
    return data


class TestWorkforce(unittest.TestCase):
    def setUp(self):
        self.worker = D(
            name="A",
            company="school",
            employee_name="甲员工",
            department="厨房",
            designation="厨师",
            status="Active",
        )
        self.employees = {
            "A": self.worker,
            "B": D(name="B", company="other", department="厨房", designation="厨师"),
        }
        self.sites = {"site": D(company="school"), "other": D(company="other")}
        self.pair = ("site", "A")
        self.reg = dict(
            sites=self.sites,
            employees=self.employees,
            members={self.pair: ["名单登记"]},
            thresholds={"site": 30},
            training=defaultdict(list),
            checks=defaultdict(list),
            windows=defaultdict(list),
            credentials=defaultdict(list),
        )

    def test_inspector_read_is_opt_in_and_proof_is_separate(self):
        role = "监管检查员"
        grant = D(assigned_role=role, actions="read,edit,health_proof")
        self.assertEqual(w.directory._rights(role, grant, {}), ["read"])
        grant.actions = "read,staff,workers,health_proof"
        self.assertEqual(set(w.directory._rights(role, grant, {})), {"read", "workers", "health_proof"})
        grant.assigned_role = "市级监管员"
        grant.jurisdiction = "P/X"
        self.assertEqual(w.directory._rights(grant.assigned_role, grant, dict(codes=["P", "Y"])), [])

    def test_school_grant_required_for_each_read(self):
        def row(s, rights, disabled=False):
            return dict(company=s, school_name=s, disabled=disabled, area_label="区", rights=rights)

        rows = [row("school", ["read", "workers"]), row("other", ["read"]), row("closed", ["workers"], True)]
        with (
            patch.object(w.directory, "_actor", return_value=("监管检查员", {"school", "other"})),
            patch.object(w.directory, "_records", return_value=(rows, {})),
        ):
            self.assertEqual(list(w._scope()[0]), ["school"])
            with self.assertRaises(frappe.PermissionError):
                w.candidates("school", "site")
            with self.assertRaises(frappe.PermissionError):
                w.detail("other", "other", "A")
            with self.assertRaises(frappe.PermissionError):
                w.original("school", "site", "A", "token")
            rows[0]["rights"] = ["read"]
            with self.assertRaises(frappe.PermissionError):
                w.overview()

    def test_no_hr_role_or_account_required_but_employment_and_link_must_match(self):
        self.assertTrue(w._employed(self.worker, DAY))
        self.assertFalse(w._employed(D(status="Active", relieving_date=DAY - timedelta(days=1)), DAY))
        self.assertFalse(w._employed(D(status="Active", date_of_joining=DAY + timedelta(days=1)), DAY))
        rule = D(company="school", department="厨房", designation="厨师")

        def members(links, rules):
            return w._eligible(
                self.employees, self.sites, links, [cert(docstatus=0), cert(employee="B")], [], rules
            )

        self.assertEqual(members([], {}), {})
        self.assertEqual(members([], {"site": [rule]}), {self.pair: ["岗位配置"]})
        self.assertEqual(members([cert(disabled=1)], {"site": [rule]}), {})
        self.assertEqual(members([cert(disabled=0)], {}), {self.pair: ["名单登记"]})
        self.assertEqual(w._scoped([cert(employee="B"), cert(canteen="other")], self.sites, self.employees), [])

    def test_wrong_school_canteen_employee_or_removed_worker(self):
        token = w._key("school", "A")
        self.assertEqual(w._find(self.reg, "school", "site", token), self.pair)
        for other in (
            ("school", "other", token),
            ("school", "site", w._key("school", "B")),
            ("school", "site", "A"),
        ):
            with self.assertRaises(frappe.PermissionError):
                w._find(self.reg, *other)
        self.reg["members"] = {}
        with (
            patch.object(w, "_scope", return_value=({"school": {"proof": True}}, True)),
            patch.object(w, "_register", return_value=self.reg),
        ):
            with self.assertRaises(frappe.PermissionError):
                w.detail("school", "site", token)

    def test_credentials_personal_only_require_matching_private_evidence(self):
        rows = [
            cert(),
            cert("public", evidence="/files/a.png"),
            cert("wrong"),
            cert("draft", docstatus=0),
            cert("food", credential_type="食品经营许可证"),
            cert("outside", employee="B"),
        ]
        files = [
            D(name="f", file_url=rows[0].evidence, attached_to_name=name, attached_to_field=field)
            for name, field in [("certificate", "evidence"), ("wrong", "logo")]
        ]
        with patch.object(w, "_rows", side_effect=[rows, files]) as read:
            result = w._credentials({}, self.sites, self.employees)
            self.assertEqual(read.call_args_list[0].args[1]["subject_kind"], "从业人员")
            self.assertEqual(read.call_args_list[1].args[1]["is_private"], 1)
            self.assertEqual([r.has_proof for r in result], [True, False, False, False])
        view = w._cert_view(result[0], NOW, 30, False)
        self.assertEqual(view["number"], "****3344")
        self.assertFalse(view["original"])
        self.assertNotIn("private", str(view))

    def test_renewals_cannot_hide_a_valid_certificate(self):
        current = cert(to_date=DAY)
        later = cert("later", from_date=DAY + timedelta(days=1))
        expired = cert("expired", from_date=DAY - timedelta(days=5), to_date=DAY - timedelta(days=1))
        self.assertEqual(w._current([later, current, expired, cert(docstatus=0)], DAY, 30), ("即将到期", current))
        self.assertEqual(w._current([later], DAY, 30)[0], "未生效")
        self.assertEqual(w._current([expired], DAY, 30)[0], "已过期")
        self.assertEqual(w._current([cert(has_proof=False)], DAY, 30)[0], "待核对")
        self.assertEqual(w._current([cert()], DAY, 30)[0], "有效")
        self.assertEqual(w._current([cert()], DAY, 31)[0], "即将到期")
        self.assertEqual(w._current([], DAY, 30), ("未登记", None))

    def test_original_rechecks_private_attachment_and_audits_only_success(self):
        self.reg["credentials"][self.pair] = [cert()]
        f = D(
            is_private=1,
            is_folder=0,
            file_size=10,
            file_url=cert().evidence,
            attached_to_doctype=w.c.CREDENTIAL,
            attached_to_field="evidence",
            attached_to_name="unrelated",
            get_content=lambda: b"%PDF-test",
        )
        request = ("school", "site", "token", w._key("certificate", "doc"))
        with (
            patch.object(w, "_authorized", return_value=(self.reg, self.pair, NOW, False, True)) as access,
            patch.object(w.frappe, "get_doc", return_value=f),
            patch.object(w.directory, "_event") as event,
        ):
            with self.assertRaises(frappe.PermissionError):
                w.original(*request)
            access.assert_called_once_with(*request[:3], proof=True)
            event.assert_not_called()
            f.attached_to_name = "certificate"
            with self.assertRaises(frappe.PermissionError):
                w.original(*request[:3], "invalid")
            self.assertEqual(w.original(*request)["mime"], "application/pdf")
            event.assert_called_once()
        with self.assertRaises(frappe.ValidationError):
            w._mime(b"<html></html>")

    def test_checks_only_due_for_elapsed_shift_periods(self):
        self.assertFalse(w._due([], "晨检", NOW))
        self.assertFalse(w._due([(NOW + timedelta(hours=1), NOW + timedelta(hours=2))], "晨检", NOW))
        self.reg["windows"][self.pair] = [(NOW - timedelta(hours=2), NOW + timedelta(hours=4))]
        early = w._summary(self.reg, self.pair, NOW)
        self.assertEqual((early["morning"], early["noon"]), ("缺记录", "—"))
        self.assertIn("排班日无有效证", early["alerts"])
        self.reg["checks"][self.pair] = [D(check_date=DAY, period="晨检", outcome="异常")]
        late = w._summary(self.reg, self.pair, NOW + timedelta(hours=2))
        self.assertIn("晨检异常", late["alerts"])
        self.assertIn("午检缺记录", late["alerts"])
        self.assertNotIn("evidence", late)

    def test_overnight_shift_needs_valid_certificate_through_end(self):
        self.reg["credentials"][self.pair] = [cert(to_date=DAY)]
        for hours, expected in [(14, False), (15, True)]:
            self.reg["windows"][self.pair] = [(NOW + timedelta(hours=12), NOW + timedelta(hours=hours))]
            self.assertEqual("排班日无有效证" in w._summary(self.reg, self.pair, NOW)["alerts"], expected)

    def test_training_latest_per_topic(self):
        records = [
            D(name="1", topic="安全", result="不合格", training_date="2026-12-01"),
            D(name="2", topic="安全", result="合格", training_date="2026-12-02"),
        ]
        self.assertEqual(w._training_state([]), "未登记")
        self.assertEqual(w._training_state(records[::-1]), "已合格")
        records.append(D(name="3", topic="卫生", result="不合格", training_date="2026-12-01"))
        self.assertEqual(w._training_state(records), "待补训")

    def test_today_only_no_free_text_or_stale_updates(self):
        data = dict(day=str(DAY), period="晨检", outcome="异常", handling="已暂停上岗")
        self.assertEqual(w._check_values(data, NOW), ("晨检", "异常", "已暂停上岗"))
        for change in (
            dict(day="2026-12-15"),
            dict(period="晚检"),
            dict(handling=""),
            dict(handling="任意文字"),
            dict(outcome="通过"),
        ):
            with self.assertRaises(frappe.ValidationError):
                w._check_values({**data, **change}, NOW)
        with patch.object(frappe.db, "get_value", return_value=D(modified="new")):
            with self.assertRaises(frappe.ValidationError):
                w._store(w.CHECK, "key", {}, "old")

    def test_schedule_data_is_scoped_and_missing_hrms_is_not_a_shortage(self):
        rules = defaultdict(list)
        rule = D(shift_type="白班", department="厨房", designation="厨师")
        rules["site"].append(rule)
        args = (["school"], self.sites, self.employees, self.reg["members"], rules, NOW)
        with patch.object(w, "_roster_available", return_value=False):
            self.assertFalse(any(w._schedules(*args)))
        slot = D(
            assignment=D(name="shift", status="Active", employee="A", shift_type="白班"),
            window=(NOW, NOW + timedelta(hours=5)),
        )
        foreign = D(assignment=D(employee="B"))
        with patch.object(w, "_roster_available", return_value=True), patch.object(w.staffing, "Roster") as roster:
            roster.return_value.slots = {DAY: [slot, foreign]}
            roster.return_value.coverage.return_value.data = dict(
                assignments=["shift"],
                required=2,
                scheduled=1,
                present=None,
                plan_gap=1,
                actual_gap=None,
                status="排班缺口",
            )
            windows, shifts, analysis = w._schedules(*args)
            self.assertEqual(windows[self.pair], [slot.window])
            self.assertEqual(shifts[self.pair][0]["title"], "白班")
            self.assertEqual(analysis[0]["gap"], 1)
            self.assertIsNone(analysis[0]["actual_gap"])
            self.assertEqual(roster.return_value.slots[DAY], [slot])

    def test_admin_cannot_remove_worker_with_shift(self):
        self.reg["windows"][self.pair] = [(NOW, NOW + timedelta(hours=1))]
        with (
            patch.object(w.directory, "_locked"),
            patch.object(w, "_store") as save,
            patch.object(w, "_scope", return_value=({"school": {"proof": True}}, True)) as scope,
            patch.object(w, "_register", return_value=self.reg),
        ):
            with self.assertRaises(frappe.ValidationError):
                w.membership(dict(company="school", site="site", worker=w._key("school", "A"), action="remove"))
            scope.assert_called_once_with("school", edit=True)
            save.assert_not_called()

    def test_check_update_accepts_only_scoped_fields(self):
        data = dict(
            company="school",
            site="site",
            worker="id",
            employee="B",
            period="晨检",
            day=str(DAY),
            outcome="通过",
            version="earlier",
            notes="不得存储自由文本",
        )
        with (
            patch.object(w.directory, "_locked"),
            patch.object(w, "_store") as save,
            patch.object(w.directory, "_event") as event,
            patch.object(w, "_authorized", return_value=(self.reg, self.pair, NOW, True, True)) as auth,
        ):
            self.assertTrue(w.record_check(data))
            auth.assert_called_once_with("school", "site", "id", edit=True)
            saved = save.call_args.args
            self.assertEqual(saved[2]["employee"], "A")
            self.assertNotIn("notes", saved[2])
            self.assertEqual(saved[3], "earlier")
            event.assert_called_once()
