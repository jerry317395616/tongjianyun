"""Isolated role, attribution, transitions, media and actual meal coverage checks."""

from collections import defaultdict
from datetime import datetime, timedelta
from unittest import TestCase
from unittest.mock import Mock, patch

import frappe

from tongjianyun import business_roles as roles
from tongjianyun.tongjianyun_supervision import companion_calendar as cal, companions as api

D = frappe._dict
NOW = datetime(2026, 12, 16, 11, 45)
DAY = NOW.date()
ANCHOR = ("s", DAY, "午餐")
SOURCE = (cal.c.DAY, "DAY-A")


def row(**values):
    return D(
        {
            **dict(
                name="booking",
                applicant="family",
                identity="家长",
                stage="待审核",
                company="A",
                canteen="s",
                meal_date=DAY,
                meal_type="午餐",
                modified="v1",
                creation=NOW,
            ),
            **values,
        }
    )


def actor(user="family", manager=False):
    return D(
        user=user,
        mode=cal.SCHOOL if manager else cal.FAMILY,
        visit={"A"},
        manager=manager,
        inspect=manager,
        schools={"A": "甲校"},
        sites={"s": D(name="s", canteen_name="一食堂", company="A")},
        media=set(),
    )


def evidence(**changes):
    return row(**(dict(companion="family", attended_at=NOW, evaluation="满意", meal_day=SOURCE[1]) | changes))


def calendar():
    return D(
        plans={ANCHOR: D(menu="内部菜单", public="公示菜单")},
        slots={ANCHOR: row(capacity=2, allow_parent=1)},
        bookings=[],
        records=[],
        sources=defaultdict(list, {ANCHOR: [SOURCE]}),
        policies=defaultdict(list, {"s": [D(from_date=DAY, to_date=DAY, companion_required=1)]}),
    )


class CompanionTests(TestCase):
    def test_grants_separate_from_other_regional_authority(self):
        role = "监管检查员"
        grant = D(assigned_role=role, actions="read,students,visit,meal_media")
        rights = cal.directory._rights(role, grant, None)
        self.assertEqual(rights, ["read", "students"])
        grant.actions = "read,companion,visit,meal_media,edit"
        self.assertEqual(
            set(cal.directory._rights(role, grant, None)), {"read", "companion", "visit", "meal_media"}
        )
        schools = [
            dict(company="A", school_name="A", disabled=False, rights=["read", "companion"]),
            dict(
                company="B",
                school_name="B",
                disabled=True,
                rights=["read", "companion", "visit", "meal_media"],
            ),
            dict(company="C", school_name="C", disabled=False, rights=["read", "workers"]),
        ]
        with (
            patch.object(cal.directory, "_actor", return_value=(role, {"A", "B", "C"})),
            patch.object(cal.directory, "_records", return_value=(schools, {})),
            patch.object(frappe, "session", D(user="inspector")),
            patch.object(roles, "is_app_admin", return_value=False),
            patch.object(frappe, "get_roles", return_value=[role]),
        ):
            viewer = cal._profile(cal.REGION)
            self.assertEqual(viewer.schools, {"A": "A"})
            self.assertFalse(viewer.media or viewer.visit or viewer.manager)
            with self.assertRaises(frappe.PermissionError):
                cal._profile(cal.SCHOOL)

    def test_unauthorized_school_is_denied_before_read(self):
        user = actor()
        with (
            patch.object(cal, "_profile", return_value=user),
            patch.object(cal, "_rows", return_value=list(user.sites.values())),
        ):
            with self.assertRaises(frappe.PermissionError):
                cal.scope(cal.FAMILY, "foreign")

    def test_pending_booking_and_signed_in_visit_are_not_evidence(self):
        data = calendar()
        data.bookings = [row(), row(stage="已签到")]
        completed, totals = cal._facts(data)
        self.assertFalse(completed)
        self.assertEqual(totals[ANCHOR]["done"], 0)
        self.assertEqual(totals[ANCHOR]["required"], 1)

    def test_actual_meal_counted_once_and_only_for_matching_source(self):
        data = calendar()
        data.records = [evidence(), evidence(name="other", companion="second")]
        self.assertEqual(cal._facts(data)[1][ANCHOR]["done"], 1)
        data.records = [row(meal_day="wrong"), row(meal_day=SOURCE[1], external_handover="outside")]
        self.assertEqual(cal._facts(data)[1][ANCHOR]["done"], 0)
        data.sources[ANCHOR] = [(cal.ops.DELIVERY, "outside")]
        data.records = [row(external_handover="outside")]
        self.assertEqual(cal._facts(data)[1][ANCHOR]["done"], 1)

    def test_missing_policy_not_treated_as_passed(self):
        data = calendar()
        data.policies.clear()
        stats = cal._facts(data)[1][ANCHOR]
        self.assertEqual(stats["unknown"], 1)
        self.assertEqual(stats["required"], 0)

    def test_family_only_sees_own_history_and_public_menu(self):
        data = calendar()
        data.bookings = [row(check_code="secret"), row(name="private", applicant="unrelated")]
        data.records = [evidence(), evidence(name="third", companion="unrelated")]
        with (
            patch.object(cal, "getdate", side_effect=lambda value=None: value.date() if isinstance(value, datetime) else value or DAY),
            patch.object(cal, "_people", return_value={}),
        ):
            result = cal.project(actor(), data, DAY, DAY)
            self.assertEqual(len(result["records"]), 1)
            self.assertEqual(len(result["bookings"]), 1)
            self.assertEqual(result["calendar"][0]["menu"], "公示菜单")
            self.assertFalse(result["calendar"][0]["bookable"])
            self.assertFalse(result["analysis"])
            for private in ("内部菜单", "unrelated", "secret", "private"):
                self.assertNotIn(private, str(result))
            data.slots[ANCHOR].allow_parent = 0
            self.assertFalse(cal.project(actor(), data, DAY, DAY)["calendar"])
            data.slots[ANCHOR].allow_parent = 1
            data.plans[ANCHOR].public = ""
            self.assertFalse(cal.project(actor(), data, DAY, DAY)["calendar"])

    def test_capacity_rechecks_locked_slot_and_duplicate(self):
        data = calendar()
        user = actor()
        with (
            patch.object(api, "_quota", return_value=data.slots[ANCHOR]),
            patch.object(cal, "available", return_value=True),
            patch.object(api.c, "locked_rows", return_value=["overlapping"]) as conflicts,
            patch.object(api, "_reservations", return_value=[row(), row()]),
            patch.object(frappe, "new_doc") as new,
        ):
            for version in ["v1", "stale"]:
                with self.assertRaises(frappe.ValidationError):
                    api._create(user, "A", data, dict(version=version), ANCHOR)
            conflicts.return_value = []
            with self.assertRaises(frappe.ValidationError):
                api._create(user, "A", data, dict(version="v1"), ANCHOR)
            new.assert_not_called()
        self.assertEqual(api._capacity("0", 2), 0)
        for invalid in (-1, 1, 1.5, 101, ""):
            with self.assertRaises(frappe.ValidationError):
                api._capacity(invalid, 2)

    def test_only_an_independent_manager_can_review(self):
        for invalid in (actor(), actor("other"), actor("family", True)):
            with self.assertRaises(frappe.PermissionError):
                api._transition(row(), "approve", invalid, {}, NOW)
        manager = actor("head", True)
        with self.assertRaises(frappe.ValidationError):
            api._transition(row(), "reject", manager, {}, NOW)
        self.assertEqual(
            api._transition(row(), "reject", manager, dict(reason="满员"), NOW)["stage"], "已驳回"
        )
        approved = api._transition(row(), "approve", manager, {}, NOW)
        self.assertEqual(approved["reviewer"], "head")
        self.assertEqual(len(approved["check_code"]), 8)

    def test_sign_in_is_personal_day_bound_and_consumes_code(self):
        doc = row(stage="已通过", check_code="DEADBEEF")
        with self.assertRaises(frappe.PermissionError):
            api._transition(doc, "signin", actor("other"), dict(code=doc.check_code), NOW)
        for when, code in [
            (NOW, "bad"),
            (NOW + timedelta(days=1), doc.check_code),
            (NOW - timedelta(days=1), doc.check_code),
        ]:
            with self.assertRaises(frappe.ValidationError):
                api._transition(doc, "signin", actor(), dict(code=code), when)
        checked = api._transition(doc, "signin", actor(), dict(code="deadbeef"), NOW)
        self.assertEqual(checked["stage"], "已签到")
        self.assertFalse(checked["check_code"])

    def test_cancellation_and_missed_visit(self):
        tomorrow = DAY + timedelta(days=1)
        self.assertEqual(cal.state(row(stage="已通过"), tomorrow, set()), "未到场")
        self.assertEqual(cal.state(row(), tomorrow, set()), "已过期")
        self.assertEqual(cal.state(row(stage="已取消"), tomorrow, set()), "已取消")
        self.assertEqual(cal.state(row(stage="已签到"), tomorrow, set()), "未评价")
        self.assertEqual(cal.state(row(stage="已评价"), tomorrow, set()), "评价已撤销")
        self.assertEqual(cal.state(row(stage="已签到"), tomorrow, {("family", ANCHOR)}), "已完成")
        self.assertEqual(api._transition(row(), "cancel", actor(), {}, NOW)["stage"], "已取消")
        with self.assertRaises(frappe.PermissionError):
            api._transition(row(), "cancel", actor("other"), {}, NOW)
        self.assertEqual(cal.counts(D(bookings=[row(stage="已取消"), row(stage="已驳回")]))[ANCHOR], 0)

    def test_evaluation_rejects_nonparticipants_missing_source_and_duplicates(self):
        data = calendar()
        visitor = actor()
        doc = row(stage="已签到", checked_at=NOW)
        payload = dict(source=cal.key(*SOURCE), evaluation="满意", feedback="良好", attested=1)
        with (
            patch.object(api, "getdate", side_effect=lambda value=None: value.date() if isinstance(value, datetime) else value or DAY),
            patch.object(frappe, "new_doc") as new,
        ):
            with self.assertRaises(frappe.PermissionError):
                api._evaluate(actor("someone"), doc, payload, data, ANCHOR)
            for invalid in (
                dict(source="wrong"),
                dict(attested=0),
                dict(feedback=""),
                dict(evaluation="invalid"),
            ):
                with self.assertRaises(frappe.ValidationError):
                    api._evaluate(visitor, doc, {**payload, **invalid}, data, ANCHOR)
            data.records = [evidence()]
            with self.assertRaises(frappe.ValidationError):
                api._evaluate(visitor, doc, payload, data, ANCHOR)
            new.assert_not_called()

    def test_native_submission_uses_single_scoped_document_and_resets_on_failure(self):
        data = calendar()
        visitor = actor()
        doc = row(stage="已签到", checked_at=NOW)
        payload = dict(source=cal.key(*SOURCE), evaluation="需改进", feedback="反馈", attested=1)
        native = D(name="proof", doctype=cal.c.COMPANION)
        native.insert = Mock()
        native.submit = Mock()

        def submit():
            self.assertTrue(api.validate_visit(native))
            self.assertFalse(api.validate_visit(D(native)))

        native.submit.side_effect = submit
        with (
            patch.object(api, "getdate", side_effect=lambda value=None: value.date() if isinstance(value, datetime) else value or DAY),
            patch.object(frappe, "new_doc", return_value=native),
            patch.object(frappe, "session", D(user="family")),
            patch("tongjianyun.canteen_ops.safety.meal_evidence_date"),
        ):
            result = api._evaluate(visitor, doc, payload, data, ANCHOR)
            self.assertEqual(result["companion_record"], "proof")
            self.assertEqual(native.companion, "family")
            self.assertFalse(api.validate_visit(native))
            native.submit.side_effect = frappe.ValidationError("已归档")
            with self.assertRaises(frappe.ValidationError):
                api._evaluate(visitor, doc, payload, data, ANCHOR)
            self.assertFalse(api.validate_visit(native))

    def test_media_separate_and_private(self):
        with (
            patch.object(api, "_context", return_value=(actor(), "A", calendar())),
            patch.object(api, "_record") as read,
        ):
            with self.assertRaises(frappe.PermissionError):
                api.media(dict(mode=cal.FAMILY, site="s", day=str(DAY), meal="午餐", field="photo"))
            read.assert_not_called()
        self.assertIsNone(api._file(D(photo="/files/public.jpg"), "photo"))
        with patch.object(cal, "_rows", return_value=[D(attached_to_field="other", name="wrong")]):
            self.assertIsNone(api._file(D(name="record", photo="/private/files/private.jpg"), "photo"))
        self.assertEqual(api._mime(b"\xff\xd8\xffjpeg", "photo"), "image/jpeg")
        self.assertEqual(api._mime(b"\x00\x00\x00\x18ftypmp42", "video"), "video/mp4")
        with self.assertRaises(frappe.ValidationError):
            api._mime(b"<script>", "video")
