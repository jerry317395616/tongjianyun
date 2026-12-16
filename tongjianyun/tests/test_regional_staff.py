"""Regional assignment safeguards. No real login, user grant, posting or movement is changed."""

from unittest import TestCase
from unittest.mock import Mock, patch

import frappe

from tongjianyun.tongjianyun_supervision import staff as s
from tongjianyun import business_roles as roles


def account(user="A", **kw):
    data = dict(
        name=user,
        full_name="示例人员",
        username=user,
        roles=[roles.BUYER],
        disabled=[],
        enabled=1,
        locked=False,
        portal=False,
        departed=False,
        sites=["one"],
        classes=[],
        warehouses=[],
    )
    return frappe._dict({**data, **kw})


def ref(user="A", company="甲"):
    return dict(user=user, company=company, version="v1", posting_version="")


class StaffTests(TestCase):
    def test_new_delegation_must_be_explicit_and_school_scoped(self):
        records = [
            dict(company=co, school_name=co, school_code="", area_label="", disabled=False, rights=access)
            for co, access in (("甲", ["read", "menus"]), ("乙", ["read", "staff"]))
        ]
        with (
            patch.object(s.directory, "_records", return_value=(records, {})),
            patch.object(s.directory, "_actor", return_value=("区县监管员", {"甲", "乙"})) as actor,
        ):
            self.assertEqual(list(s._schools()), ["乙"])
            actor.return_value = ("监管检查员", {"乙"})
            with self.assertRaises(frappe.PermissionError):
                s._schools()
            actor.return_value = ("区县监管员", {"乙"})
            records[-1]["disabled"] = True
            with self.assertRaises(frappe.PermissionError):
                s._schools()

    def test_no_cross_school_or_repeated_account(self):
        for items in ([ref("X", "乙")], [ref("Administrator")], [ref("Guest")], [ref(), ref()], [ref()] * 51):
            with self.assertRaises((frappe.ValidationError, frappe.PermissionError)):
                s._refs(items, {"甲"})
        s._refs([ref("X"), ref("Y", "乙")], {"甲", "乙"})

    def test_preview_and_failure_never_apply_part_of_a_batch(self):
        payload = dict(mode="add", rows=[ref(), ref("B", "乙")])
        change = dict(row=account(), company="甲", changes=["增加岗位"])
        with (
            patch.object(s, "_lock"),
            patch.object(s, "_plan", return_value=change) as plan,
            patch.object(s, "_save") as save,
        ):
            self.assertEqual(len(s.assign(payload)), 2)
            save.assert_not_called()
            plan.side_effect = [change, frappe.PermissionError("scope changed")]
            with self.assertRaises(frappe.PermissionError):
                s.assign(dict(payload, confirm=True))
            save.assert_not_called()
            with self.assertRaises(frappe.ValidationError):
                s.assign(dict(payload, mode="edit", confirm=True))

    def test_batch_preserves_restrictions_and_checks_combined_roles(self):
        old = account(disabled=["Material Request.write"])
        with (
            patch.object(s, "_target", return_value=(Mock(), old, None)),
            patch.object(s.accounts, "_options", return_value=dict(sites={"one": "A"}, warehouses={}, classes={})),
            patch.object(s, "_check_work"),
            patch.object(s.policy, "validate_limits", side_effect=lambda v, _: v),
            patch.object(frappe, "get_all", return_value=[roles.BUYER, roles.KITCHEN, roles.RECEIVER]),
        ):
            # Use real role conflict logic, emulating an installed role set.
            frappe.get_all.side_effect = lambda *a, **kw: kw["filters"]["name"][1]
            plan = s._plan(dict(ref(), roles=[roles.KITCHEN], sites=["other"], disabled=[]), "add")
            self.assertEqual(set(plan["selected"]), {roles.BUYER, roles.KITCHEN})
            self.assertEqual(plan["disabled"], old.disabled)
            self.assertEqual(plan["scope"]["sites"], ["one"])
            with self.assertRaises(frappe.ValidationError):
                s._plan(dict(ref(), roles=[roles.RECEIVER]), "add")
            for role in (roles.ADMIN, roles.DIRECTOR, roles.PARENT, roles.SUPPLIER, "System Manager"):
                with self.assertRaises(frappe.PermissionError):
                    s._plan(dict(ref(), roles=[role]), "add")
            with self.assertRaises(frappe.ValidationError):
                s._plan(dict(ref(), roles=[roles.KITCHEN], email="unrelated"), "add")

    def test_window_is_inclusive_and_does_not_lock_out_an_administrator(self):
        dates = frappe._dict(valid_from="2026-12-15", valid_until="2026-12-16")
        self.assertEqual(s._dates(dates), ("2026-12-15", "2026-12-16"))
        self.assertEqual(s._period(dates, "2026-12-15"), "有效")
        self.assertEqual(s._period(dates, "2026-12-16"), "有效")
        self.assertEqual(s._period(dates, "2026-12-17"), "已到期")
        self.assertEqual(s._period(dates, "2026-12-14"), "未生效")
        for values in (dict(valid_from="2026-02-30"), dict(valid_from="2026-09-01", valid_until="2026-08-31")):
            with self.assertRaises(frappe.ValidationError):
                s._dates(values)
        with (
            patch.object(frappe.db, "table_exists", return_value=True),
            patch.object(frappe.db, "get_value", return_value=dates),
            patch.object(s, "today", return_value="2027-01-01"),
            patch.object(frappe, "get_roles", return_value=[roles.BUYER]),
        ):
            s._check_window("Administrator")
            with self.assertRaises(frappe.PermissionError):
                s.guard_login(frappe._dict(user="expired"))

    def test_pending_drafts_and_tasks_prevent_offboarding(self):
        with patch.object(s.accounts, "_check_duties"), patch.object(s, "_pending") as pending:
            for key in ("tasks", "drafts"):
                pending.return_value = {"A": s.Counter({key: 1})}
                with self.assertRaises(frappe.ValidationError):
                    s._check_work("甲", account(), [])

    def test_version_and_portal_guard(self):
        doc = frappe._dict(user_type="System User")
        with (
            patch.object(s.accounts, "_target", return_value=(doc, account())) as target,
            patch.object(frappe.db, "get_value", return_value=frappe._dict(company="甲", modified="later")),
        ):
            with self.assertRaises(frappe.ValidationError):
                s._target(ref())
            target.return_value = (doc, account(portal=True))
            with self.assertRaises(frappe.PermissionError):
                s._target(ref())
            target.return_value = (doc, account(roles=[roles.ADMIN]))
            with self.assertRaises(frappe.PermissionError):
                s._target(ref())

    def test_explicit_link_keeps_two_separate_accounts_and_never_merges_groups(self):
        source = dict(company="甲", row=account(), post=None)
        target = dict(company="乙", row=account("B", roles=[roles.RECEIVER]), post=None)
        with patch.object(s, "_posting") as save, patch.object(frappe, "get_all", return_value=[]):
            s._link_postings(source, target)
            self.assertEqual([r.args[:2] for r in save.call_args_list], [("甲", "A"), ("乙", "B")])
            self.assertEqual(len({r.kwargs["person_key"] for r in save.call_args_list}), 1)
            source["post"] = frappe._dict(person_key="first")
            target["post"] = frappe._dict(person_key="second")
            with self.assertRaises(frappe.ValidationError):
                s._link_postings(source, target)
        with self.assertRaises(frappe.ValidationError):
            s._same_person(account(), account("B", full_name="另一人"))

    def test_transfer_needs_both_schools_and_cleared_work(self):
        data = dict(rows=[ref(), ref("B", "乙")], action="transfer", reason="测试调动", verified=True)
        with (
            patch.object(s, "_lock"),
            patch.object(s, "_target", side_effect=lambda i: (Mock(), account(i["user"]), None)),
            patch.object(
                s.accounts, "_options", return_value={"sites": {"one": "甲"}, "classes": {}, "warehouses": {}}
            ),
            patch.object(s, "_check_work", side_effect=frappe.ValidationError("pending")),
            patch.object(s, "_link_postings") as link,
            patch.object(s, "_disable") as disable,
        ):
            with self.assertRaises(frappe.PermissionError):
                s.move(dict(data, verified=False))
            with self.assertRaises(frappe.ValidationError):
                s.move(data)
            link.assert_not_called()
            disable.assert_not_called()

    def test_posting_link_discloses_only_accounts_inside_the_roster(self):
        scoped = [
            dict(user="A", locked=False, related=[]),
            dict(user="B", locked=False, related=[]),
            dict(user="C", locked=True, related=[]),
        ]
        postings = {u: frappe._dict(person_key="same") for u in ("A", "B", "C", "outside")}
        s._relatives(scoped, postings)
        self.assertEqual([r["related"] for r in scoped], [["B"], ["A"], []])

    def test_save_updates_only_the_target_and_verifies_scopes(self):
        doc = Mock(user_type="System User")
        doc.roles = [frappe._dict(role=roles.TEACHER)]
        old = account(limits=[])
        new = account(roles=[roles.TEACHER], sites=[], classes=["C"])
        plan = dict(
            doc=doc,
            row=old,
            selected=new.roles,
            company="甲",
            scope={"sites": [], "classes": ["C"], "warehouses": []},
            previous=("", ""),
            dates=("", "2027-06-01"),
            disabled=[],
            post=None,
            changes=["调整岗位"],
        )
        with (
            patch.object(s.accounts, "_save_user") as save,
            patch.object(s.accounts, "_scope_grants") as grant,
            patch.object(s.accounts, "_policy"),
            patch.object(s, "_posting") as posting,
            patch.object(s.accounts, "_members", return_value={"A": new}) as verify,
            patch.object(s.policy, "audit"),
            patch.object(s.directory, "_event"),
        ):
            s._save(plan)
            save.assert_called_once_with(doc)
            self.assertFalse(doc.send_welcome_email)
            self.assertEqual(grant.call_args.args[1]["Student Batch Name"], ["C"])
            self.assertNotIn("Company", grant.call_args.args[1])
            self.assertEqual(posting.call_args.kwargs["valid_until"], "2027-06-01")
            verify.return_value = {"A": old}
            with self.assertRaises(frappe.ValidationError):
                s._save(plan)

    def test_only_source_account_disabled_by_confirmed_transfer(self):
        data = dict(rows=[ref(), ref("B", "乙")], action="transfer", reason="任职变更", verified=True)
        with (
            patch.object(s, "_lock"),
            patch.object(s, "_target", side_effect=lambda i: (Mock(), account(i["user"]), None)),
            patch.object(
                s.accounts, "_options", return_value={"sites": {"one": "甲"}, "classes": {}, "warehouses": {}}
            ),
            patch.object(s, "_check_work"),
            patch.object(s, "_link_postings") as link,
            patch.object(s, "_disable") as disable,
            patch.object(s.policy, "audit"),
            patch.object(s.directory, "_event"),
            patch.object(frappe.db, "after_commit", Mock()),
        ):
            self.assertEqual(s.move(data), "跨校调动")
            self.assertEqual(link.call_args.args[1]["row"].name, "B")
            disable.assert_called_once()
            self.assertEqual(disable.call_args.args[0]["row"].name, "A")
            disable.reset_mock()
            self.assertEqual(s.move(dict(data, action="link")), "跨校兼岗")
            disable.assert_not_called()
