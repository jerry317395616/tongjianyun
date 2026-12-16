"""Synthetic school, leave and meal cases. No user grants or Education documents are modified."""

from datetime import date, timedelta
from unittest import TestCase
from unittest.mock import patch

import frappe

from tongjianyun import education_teacher_privacy as privacy
from tongjianyun import meal_planning as planning, meal_population as population, student_presence as p
from tongjianyun.tongjianyun_supervision import students as api

D = frappe._dict
DAY = date(2026, 12, 16)


def leave(**changes):
    return D(
        {
            **dict(
                name="L",
                student="kid-00001",
                student_batch="a",
                from_date=DAY,
                to_date=DAY,
                docstatus=1,
                attendance_based_on="Student Batch",
                course=False,
            ),
            **changes,
        }
    )


def school(company, *rights):
    return dict(company=company, school_name=company, area_label="区域", disabled=False, rights=list(rights))


class StudentTests(TestCase):
    def setUp(self):
        self.batch = D(name="a", company="A", batch_name="一班")
        self.kid = D(
            name="kid-00001",
            student_name="甲同学",
            enabled=1,
            custom_student_batch="a",
            joining_date=DAY - timedelta(days=10),
            student_mobile_number="never-visible",
        )
        self.roster = {"a": self.batch}, {self.kid.name: self.kid}
        self.key = api._key("A", "a", self.kid.name)
        self.args = ("leaves", str(DAY), "A", "a", self.key)
        self.rights = ["read", "students", "leaves", "attendance", "leave_reason"]

    def test_grants_independent_and_inspector_read_only(self):
        grant = D(assigned_role="监管检查员", actions="read,edit,staff,students,leave_reason")
        self.assertEqual(api.directory._rights("监管检查员", grant, None), ["read", "students"])
        grant.actions = "read,leaves,leave_reason"
        self.assertEqual(api.directory._rights("监管检查员", grant, None), ["read", "leaves", "leave_reason"])
        grant.jurisdiction = "01/02"
        grant.assigned_role = "市级监管员"
        self.assertFalse(api.directory._rights(grant.assigned_role, grant, dict(codes=["01", "03"])))

    def test_scope_does_not_combine_rights_across_schools(self):
        records = [
            school("A", "students"),
            school("B", "leaves"),
            school("C", "read"),
            dict(school("D", "attendance"), disabled=True),
        ]
        with (
            patch.object(api.directory, "_actor", return_value=("监管检查员", {"A", "B", "C", "D"})),
            patch.object(api.directory, "_records", return_value=(records, {})),
        ):
            self.assertEqual(list(api._scope("")[0]), ["A"])
            self.assertEqual(list(api._scope("leaves")[0]), ["B"])
            with self.assertRaises(frappe.PermissionError):
                api.detail(*self.args)
            with self.assertRaises(frappe.PermissionError):
                api.overview("analysis")
            with self.assertRaises(frappe.PermissionError):
                api.overview("", company="C")
        with patch.object(api.directory, "_actor", return_value=(api.roles.DIRECTOR, {"A"})):
            with self.assertRaises(frappe.PermissionError):
                api.overview()

    def test_no_student_details_outside_current_authorized_batch(self):
        with (
            patch.object(api, "_scope", return_value=({"A": school("A", "leaves")}, ["leaves"])),
            patch.object(p, "roster", return_value=self.roster),
        ):
            for key in [self.kid.name, api._key("B", "a", self.kid.name), api._key("A", "b", self.kid.name)]:
                with self.assertRaises(frappe.PermissionError):
                    api.detail(*self.args[:-1], key)
            with self.assertRaises(frappe.PermissionError):
                api.detail("analysis", str(DAY), "A", "a", self.key)
            with self.assertRaises(frappe.PermissionError):
                api.reason(*self.args, "any")

    def test_lists_mask_student_id_and_do_not_return_reason_or_details(self):
        with (
            patch.object(api, "_scope", return_value=({"A": school("A", "leaves")}, ["leaves"])),
            patch.object(p, "roster", return_value=self.roster),
            patch.object(p, "leaves", return_value=[leave(reason="sensitive")]),
        ):
            listing = api.overview(view="leaves", day=str(DAY))
            self.assertEqual(listing["rows"][0]["number"], "****0001")
            self.assertIsNone(listing["stats"]["present"])
            self.assertEqual(listing["stats"]["expected"], 0)
            detail = api.detail(*self.args)
            self.assertIsNone(detail["attendance"])
            self.assertNotIn("joined", detail["person"])
            self.assertFalse(detail["leaves"][0]["token"])
            for value in ("sensitive", "never-visible", "kid-00001"):
                self.assertNotIn(value, str(listing) + str(detail))
            with self.assertRaises(frappe.PermissionError):
                api.overview(view="leaves", batch="cross-school")

    def test_reason_requires_current_leave_grant_and_exact_record_then_audit(self):
        matching = leave()
        token = api._ticket(self.key, matching)
        with (
            patch.object(api, "_scope", return_value=({"A": school("A", *self.rights)}, ["leaves"])),
            patch.object(p, "roster", return_value=self.roster),
            patch.object(p, "leaves", return_value=[matching]) as records,
            patch.object(frappe.db, "get_value", return_value=D(name="L", reason="sensitive")) as read,
            patch.object(api.directory, "_event") as event,
        ):
            with self.assertRaises(frappe.PermissionError):
                api.reason(*self.args, "wrong")
            event.assert_not_called()
            read.assert_not_called()
            self.assertEqual(api.reason(*self.args, token), {"text": "sensitive"})
            self.assertNotIn("sensitive", str(event.call_args))
            self.assertEqual(read.call_args.args[1]["docstatus"], 1)
            records.return_value = []
            with self.assertRaises(frappe.PermissionError):
                api.reason(*self.args, token)
            event.assert_called_once()

    def test_day_level_record_must_match_student_batch_and_schedule(self):
        raw = [
            leave(),
            leave(student_batch="other"),
            leave(student="other"),
            leave(docstatus=0),
            leave(docstatus=2),
            leave(from_date=DAY - timedelta(days=2), to_date=DAY - timedelta(days=1)),
            leave(
                name="course",
                attendance_based_on="Subject Schedule",
                student_batch=None,
                subject_schedule="period",
            ),
            leave(
                name="other",
                attendance_based_on="Subject Schedule",
                student_batch=None,
                subject_schedule="foreign",
            ),
        ]
        with patch.object(
            p,
            "rows",
            side_effect=[
                raw,
                [
                    D(name="period", schedule_date=DAY, student_batch="a"),
                    D(name="foreign", schedule_date=DAY, student_batch="b"),
                ],
            ],
        ) as read:
            result = p.leaves({self.kid.name: "a"}, DAY, DAY)
            self.assertEqual([r.name for r in result], ["L", "course"])
            self.assertFalse(p.deducts(result[-1]))
            self.assertNotIn("reason", read.call_args_list[0].args[2])

    def test_duplicates_course_and_marked_present_do_not_reduce_twice(self):
        rows = [
            leave(),
            leave(name="L2"),
            leave(student="B", mark_as_present=1),
            leave(student="C", course=True),
            leave(student="D", docstatus=2),
        ]
        with (
            patch.object(frappe.db, "exists", return_value=True),
            patch.object(p, "leaves", return_value=rows),
        ):
            self.assertEqual(
                p.excluded({self.kid.name: "a", "B": "a", "C": "a", "D": "a"}, DAY), {self.kid.name}
            )

    def test_absence_changes_snapshot_and_cancellation_restores_it(self):
        entries = [self.kid, D(name="kid-00002", enabled=1, custom_student_batch="a")]

        def snapshot():
            return population._build_snapshot("A", DAY, {"name": "Y"}, {"name": "T"}, entries, [self.batch])

        with patch.object(p, "excluded", side_effect=[set(), {self.kid.name}, set()]):
            before, during, after = snapshot(), snapshot(), snapshot()
        self.assertEqual([row["total"] for row in (before, during, after)], [2, 1, 2])
        self.assertEqual(during["enrolled"], 2)
        self.assertEqual(during["classes"][0]["count"], 2)
        self.assertNotEqual(before["roster_hash"], during["roster_hash"])
        self.assertEqual(before["roster_hash"], after["roster_hash"])
        self.assertNotIn(self.kid.name, str(during))

    def test_zero_forecast_in_draft_and_manual_suspension_survives_cancellation(self):
        row = D(service_suspended=0, base_student_count=1, excluded_count=0)
        planning._refresh_headcount(row, dict(on_leave=1, enrolled=1, total=0))
        self.assertEqual(row.planned_headcount, 0)
        self.assertEqual(row.suspension_reason, planning.LEAVE_STOP_REASON)
        planning._refresh_headcount(row, dict(total=1, on_leave=0))
        self.assertEqual(row.planned_headcount, 1)
        row.update(service_suspended=1, suspension_reason="校历停供")
        planning._refresh_headcount(row, dict(total=1, on_leave=0))
        self.assertEqual(row.planned_headcount, 0)
        self.assertEqual(row.suspension_reason, "校历停供")

    def test_kitchen_gets_counts_only_without_overwriting_plan_or_actual(self):
        meals = [dict(suspended=False, planned=1, actual=1), dict(suspended=True, planned=0)]
        with (
            patch.object(frappe.db, "exists", return_value=True),
            patch.object(p, "roster", return_value=self.roster),
            patch.object(p, "excluded", return_value={self.kid.name}),
        ):
            p.kitchen_forecast("A", DAY, meals)
        self.assertEqual(meals[0]["forecast"], dict(enrolled=1, leave=1, expected=0, difference=-1))
        self.assertEqual((meals[0]["planned"], meals[0]["actual"]), (1, 1))
        self.assertNotIn("forecast", meals[1])
        self.assertNotIn(self.kid.name, str(meals))

    def test_unmarked_conflicts_and_course_attendance_are_not_absences(self):
        self.assertEqual(p.day_status([]), "未点名")
        self.assertEqual(p.day_status([D(course=True, status="Absent")]), "仅课次")
        self.assertEqual(p.day_status([D(status="Present"), D(status="Absent")]), "待核对")
        self.assertEqual(p.day_status([D(status="Present"), D(status="Present")]), "出勤")
        stats = api._counts([dict(status="出勤", off=False), dict(status="未点名", off=False)], True, True)
        self.assertIsNone(stats["attendance_rate"])
        self.assertEqual(stats["absent"], 0)
        self.assertIsNone(api._counts([], True, True)["leave_rate"])

    def test_counts_compare_feedback_by_meal_not_total_servings(self):
        stats = api._counts([dict(status="出勤", off=False), dict(status="请假", off=True)], True, True)
        meals = [dict(slot="早餐", count=1), dict(slot="午餐", count=1)]
        self.assertEqual(stats["attendance_rate"], 50)
        self.assertFalse(api._analysis(self.batch, stats, meals)["warnings"])
        meals[0]["count"] = 2
        self.assertIn("供餐超过扣假后人数", api._analysis(self.batch, stats, meals)["warnings"])

    def test_teacher_leave_uses_real_batch_for_current_and_stored_records(self):
        doc = D(doctype=p.LEAVE, name="L", student=self.kid.name, student_batch="a", is_new=lambda: False)
        with (
            patch.object(privacy, "is_scoped_teacher", return_value=True),
            patch.object(privacy, "_uses_batches", return_value=True),
            patch.object(privacy, "_meal_batches", return_value=["a"]),
            patch.object(
                frappe.db,
                "get_value",
                side_effect=[
                    "a",
                    D(student=self.kid.name, student_batch="b"),
                    "a",
                    D(student=self.kid.name, student_batch="a"),
                ],
            ) as read,
        ):
            self.assertFalse(privacy.document_permission(doc, user="teacher"))
            self.assertTrue(privacy.document_permission(doc, user="teacher"))
            self.assertEqual(read.call_args.args[0], p.LEAVE)
            doc.student_batch = "other"
            self.assertFalse(privacy.document_permission(doc, user="teacher"))
