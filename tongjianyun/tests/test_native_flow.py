"""Offline boundaries of the native assistant; no model or live credentials."""

import importlib.util
import sys
from pathlib import Path
from types import SimpleNamespace as Row
from unittest import TestCase
from unittest.mock import Mock, patch


def load(name):
    path = Path(__file__).parents[1] / (name + ".py")
    spec = importlib.util.spec_from_file_location(path.stem, path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


class AccessTests(TestCase):
    def setUp(self):
        f = self.f = Mock(session=Row(user="a"), flags=Row(tjy_portal_flow=False))
        f.whitelist.side_effect = lambda **kw: lambda fn: fn
        f.throw.side_effect = PermissionError
        self.enterContext(patch.dict(sys.modules, {"frappe": f}))
        self.r = load("business_roles")
        sys.modules["tongjianyun"] = Row(business_roles=self.r)
        self.n = load("native_flow")
        f.get_roles.return_value = [self.r.TEACHER, self.n.ROLE]

    def test_separate_audiences(self):
        n, r = self.n, self.r
        for role in (*r.SCHOOL_ROLES, *r.SUPERVISION_ROLES):
            self.assertEqual(n.audience([role, "Suite User", n.ROLE]), n.AGENT)
        for role in r.PORTAL_ROLES:
            self.assertEqual(n.audience([role]), n.PORTAL)
            self.assertIsNone(n.audience([role, r.ADMIN]))
            self.assertIsNone(n.audience([role, n.ROLE]))
        self.assertIsNone(n.audience(r.SUPERVISION_ROLES))
        self.assertIsNone(n.audience([r.TEACHER, "System Manager"]))
        self.assertIsNone(n.audience(["System Manager"]))
        self.assertIsNone(n.audience([n.ROLE]))

    def test_remove_only_derived_roles_and_leave_manual_roles_alone(self):
        n = self.n
        auto = Row(name=n.PREFIX + "123", role=n.ROLE)
        manual = Row(name="manual", role=n.ROLE)
        roles = [auto, manual]
        doc = Row(
            name="a",
            enabled=0,
            user_type="System User",
            roles=roles,
            remove=roles.remove,
        )
        n.before_user(doc)
        self.assertEqual(doc.roles, [manual])

    def test_owner_only_and_no_sharing_or_automatic_triggers(self):
        n = self.n
        self.assertEqual(n._scope("a", "Flow Agent"), ("name", n.AGENT))
        self.assertEqual(n._scope("a", "Flow Model"), ("name", n.MODEL))
        session = Mock(
            doctype="Flow Session",
            agent=n.AGENT,
            owner="a",
            model=n.MODEL,
            source="Manual",
            general_access="Restricted",
        )
        session.get.side_effect = lambda k: getattr(session, k)
        self.assertTrue(n.permitted(session, "read", "a"))
        self.assertFalse(n.permitted(session, "share", "a"))
        self.assertFalse(n.permitted(session, "read", "b"))
        n.protect_session(session)
        self.assertEqual(session.approval_mode, "Ask")
        for k, value in (
            ("agent", "other"),
            ("model", "other"),
            ("owner", "b"),
            ("general_access", "Everyone"),
            ("source", "Trigger"),
        ):
            with patch.object(session, k, value), self.assertRaises(PermissionError):
                n.protect_session(session)
        with self.assertRaises(PermissionError):
            n.prevent_triggers(Mock())
        self.assertEqual(n.find_users(), [])

    def test_extra_desk_grant_not_assigned_to_portal(self):
        n, r = self.n, self.r
        for role in r.PORTAL_ROLES:
            user = Mock(enabled=True, roles=[Row(role=role)], user_type="Website User")
            user.name = "b"
            with patch.object(n, "_portal_access") as permissions:
                n.sync_user(user)
                user.append.assert_not_called()
                permissions.assert_called_once_with("b", True)
            user.user_type = "System User"
            self.assertIsNone(n._target(user))

    def test_only_dedicated_shares_are_revoked_on_deactivation(self):
        n = self.n
        self.f.db.exists.return_value = "managed-share"
        with patch.dict(sys.modules, {"frappe.share": Mock()}):
            n._portal_access("b", False)
        self.assertEqual(self.f.delete_doc.call_count, 2)
        self.f.delete_doc.assert_called_with(
            "DocShare",
            "managed-share",
            ignore_permissions=True,
            flags={"ignore_share_permission": True},
        )
        for call, (dt, name) in zip(self.f.db.exists.call_args_list, n.RESOURCES):
            self.assertEqual(
                call.args,
                ("DocShare", dict(share_doctype=dt, share_name=name, user="b")),
            )

    def test_portal_conversations_require_portal_entry_and_cannot_be_shared(self):
        self.assertTrue(self.n._internal("a"))
        self.f.db.get_value.return_value = self.n.PORTAL
        with self.assertRaises(PermissionError):
            self.n.prevent_sharing(Row(share_doctype="Flow Session", share_name="demo"))
        self.f.get_roles.return_value = [self.r.PARENT]
        session = Mock(agent=self.n.PORTAL)
        session.is_new.return_value = True
        with self.assertRaises(PermissionError):
            self.n.protect_session(session)
