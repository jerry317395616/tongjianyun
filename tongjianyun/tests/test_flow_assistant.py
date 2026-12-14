"""Offline contract tests with no site, daemon, credentials or provider calls."""
import importlib.util
import sys
from datetime import date
from pathlib import Path
from types import SimpleNamespace as Row
from unittest import TestCase
from unittest.mock import Mock, patch


def load(name):
    path = Path(__file__).parents[1] / (name + ".py")
    spec = importlib.util.spec_from_file_location(path.stem, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def require(ok, message="denied", error=ValueError):
    if not ok:
        raise error(message)


class AssistantTests(TestCase):
    def setUp(self):
        self.site = Row(company="甲园", name="东食堂")
        self.companies = {"甲园"}
        self.user = "teacher@example.invalid"
        self.f = f = Mock(session=Row(user=self.user), conf={}, local=Row(message_log=[]))
        f.whitelist.side_effect = lambda **kw: lambda fn: fn
        f.throw.side_effect = lambda msg: require(False, msg)
        f.db.exists.return_value = f.has_permission.return_value = True
        f.db.get_value.side_effect = lambda dt, name, field: 1 if field == "enabled" else "https://api.deepseek.com"
        f.db.get_single_value.return_value = None
        f.cache.incr.return_value = 1
        self.cache = {}
        f.cache.set_value.side_effect = lambda k, v, **kw: self.cache.update({k: v})
        f.cache.get_value.side_effect = self.cache.get
        self.c = c = Mock(CANTEEN="Tongjianyun Canteen", require=require,
                          permission=lambda ok, *args: require(ok, "denied", PermissionError))
        c.allowed_values.return_value = set()
        self.flow = Mock()
        self.flow.site_for_user.return_value = self.site
        self.new_session = Mock()
        utils = Row(getdate=lambda value=None: date.fromisoformat(value or "2026-12-12"), flt=float, now_datetime=Mock())
        ops = Row(common=c, service_flow=self.flow, home_tasks=Mock(), meal_operations=Mock(), reports=Mock())
        self.enterContext(patch.dict(sys.modules, {
            "frappe": f, "frappe.utils": utils, "frappe.flow.lib.session": Row(new_session=self.new_session),
            "tongjianyun.business_admin": Row(allowed_companies=lambda: self.companies),
            "tongjianyun.canteen_ops": ops, "tongjianyun.canteen_ops.service_flow": self.flow,
        }))
        self.roles = roles = load("business_roles")
        sys.modules["tongjianyun.business_roles"] = roles
        f.get_roles.return_value = [roles.TEACHER]
        c.roles.side_effect = lambda: set(f.get_roles())
        self.brief = ops.briefing = load("canteen_ops/briefing")
        self.a = a = load("canteen_ops/flow_assistant")
        self.report = dict(topic="today", title="我的工作", date="2026-12-12", period="2026-12-12",
                           facts={"待办": 3}, lines=["幼儿甲"], sources=[{"name": "DOC-1"}], note="内部备注")
        self.brief.describe = Mock(side_effect=lambda *args: dict(self.report))
        rows = [Row(role=r) for r in roles.FLOW_ROLES]
        self.agent = Row(public=0, roles=rows, model=a.MODEL, tools=[], sub_agents=[], knowledge_bases=[], skills=[],
                         instructions=a.INSTRUCTIONS, token_budget=6000, max_iterations=2)
        self.model = Row(model_id=a.MODEL_ID, provider=a.PROVIDER, base_url="", embedding=0, roles=rows,
                         model_params=Mock(return_value=a.MODEL_PARAMS))
        self.run = Row(name="run-1", status="Running", owner=self.user, session="session-1", output="建议",
                       reference_doctype=c.CANTEEN, reference_name=self.site.name, reload=Mock())
        self.session = Row(name="session-1", owner=self.user, agent=a.AGENT, model=a.MODEL, approval_mode="Ask",
                           chat=Mock(return_value=self.run), sync=Mock(), abort=Mock(), cancel_pending=Mock())
        self.new_session.return_value = self.session
        docs = {"Flow Agent": self.agent, "Flow Model": self.model, "Flow Session": self.session, "Flow Run": self.run}
        f.get_doc.side_effect = lambda dt, name: docs[dt]

    def launch(self):
        report = self.a.preview(self.site.name, question="今天的敏感提问")
        return self.a.generate(self.site.name, report["topic"], report["date"], report["fingerprint"])

    def test_only_aggregates_leave_and_polling_preserves_run(self):
        started = self.launch()
        prompt = self.session.chat.call_args.args[0]
        for private in ("敏感提问", self.user, self.site.name, self.site.company, "幼儿甲", "DOC-1", "内部备注"):
            self.assertNotIn(private, prompt)
        self.assertIn('"待办": 3', prompt)
        self.assertEqual(self.session.chat.call_args.kwargs["reference_name"], self.site.name)
        self.assertEqual(self.a.result(started["run"]), started)
        self.run.status = "Completed"
        self.assertEqual(self.a.result(started["run"])["text"], "建议")
        self.report["facts"]["待办"] = 5
        with self.assertRaises(ValueError):
            self.a.result(started["run"])

    def test_non_numeric_facts_and_tampered_fingerprint_do_not_start_flow(self):
        with self.assertRaises(ValueError):
            self.a.generate(self.site.name, "today", self.report["date"], "wrong")
        self.report["facts"]["待办"] = "姓名"
        with self.assertRaises(ValueError):
            self.launch()
        self.new_session.assert_not_called()

    def test_new_roles_can_use_local_checks_without_changing_the_private_flow_audience(self):
        r = self.roles
        self.assertEqual(set(r.FLOW_ROLES), {r.ADMIN, r.DIRECTOR, r.HEALTH, r.BUYER, r.RECEIVER,
                                             r.STOCK, r.KITCHEN, r.TEACHER, r.FINANCE})
        self.assertTrue(self.a._restricted())
        for role in (r.ACADEMIC, r.OFFICE, r.SAFETY, r.CASHIER):
            self.f.get_roles.return_value = [role]
            self.assertTrue(self.a._staff())
            self.assertFalse(self.a._eligible([role]))
            self.assertFalse(self.a._configured())
        self.assertFalse(self.a._eligible([r.PARENT, r.TEACHER]))
        self.new_session.assert_not_called()

    def test_disabled_guest_supplier_and_wrong_site_cannot_preview(self):
        for roles in ([], [self.roles.SUPPLIER, self.roles.TEACHER, "System Manager"]):
            self.f.get_roles.return_value = roles
            with self.assertRaises(PermissionError):
                self.a.preview(self.site.name)
        self.f.get_roles.return_value = [self.roles.TEACHER]
        self.f.session.user = "Guest"
        with self.assertRaises(PermissionError):
            self.a.preview(self.site.name)
        self.f.session.user = self.user
        self.f.db.exists.return_value = False
        with self.assertRaises(PermissionError):
            self.a.preview(self.site.name)
        self.f.db.exists.return_value = True
        self.c.allowed_values.return_value = {"另一食堂"}
        with self.assertRaises(PermissionError):
            self.a.preview(self.site.name)
        self.brief.describe.assert_not_called()

    def test_revoked_company_role_ownership_and_cross_user_lookup(self):
        self.launch()
        self.run.status = "Completed"
        for obj, attr, value in ((self, "companies", {"乙园"}), (self.f.session, "user", "another"),
                                 (self.run, "owner", "another"), (self.session, "owner", "another"),
                                 (self.run, "reference_name", "另一食堂"), (self.run, "session", "another"),
                                 (self.f.get_roles, "return_value", []), (self.f.has_permission, "return_value", False)):
            with self.subTest(attr=attr), patch.object(obj, attr, value), self.assertRaises(PermissionError):
                self.a.result(self.run.name)
        with patch.object(self.brief, "check_access", side_effect=PermissionError), self.assertRaises(PermissionError):
            self.a.result(self.run.name)

    def test_school_topic_is_revoked_even_when_user_still_has_another_school_role(self):
        self.report["topic"] = "school"
        self.launch()
        self.f.get_roles.return_value = [self.roles.BUYER]
        with self.assertRaises(PermissionError):
            self.a.result(self.run.name)
        self.session.sync.assert_not_called()

    def test_session_change_during_sync_blocks_output(self):
        self.launch()
        self.session.sync.side_effect = lambda: setattr(self.session, "model", "other")
        self.run.reload.side_effect = lambda: setattr(self.run, "status", "Completed")
        with self.assertRaises(PermissionError):
            self.a.result(self.run.name)

    def test_missing_flow_or_interrupted_install_allows_preview(self):
        self.f.db.exists.side_effect = lambda dt, name: dt != "DocType" or name != "Flow Session"
        report = self.a.preview(self.site.name)
        self.assertFalse(report["available"])
        self.assertEqual(report["facts"], {"待办": 3})
        self.f.get_doc.assert_not_called()

    def test_unsafe_config_keeps_local_preview_and_stops_run(self):
        for obj, attr, value in ((self.agent, "tools", ["tool"]), (self.agent, "instructions", "{{user}}"),
                                 (self.model.model_params, "return_value", {"api_base": "other"}),
                                 (self.f.db.get_single_value, "return_value", "other-model"),
                                 (self.agent, "roles", []), (self.model, "base_url", "other")):
            with self.subTest(attr=attr), patch.object(obj, attr, value):
                self.assertFalse(self.a.preview(self.site.name)["available"])
                with self.assertRaises(ValueError):
                    self.launch()
        self.new_session.assert_not_called()

    def test_timeout_and_failed_reply_never_echo_daemon_details(self):
        with patch.object(self.a, "time", side_effect=[1, 99]):
            self.launch()
            self.assertIn("超时", self.a.result(self.run.name)["message"])
        self.session.abort.assert_called_once()
        self.run.status = "Failed"
        self.run.error = "private failure"
        self.assertNotIn(self.run.error, str(self.a.result(self.run.name)))

    def test_daemon_exceptions_are_sanitized(self):
        def fail(*args, **kwargs):
            self.f.local.message_log.append("private failure")
            raise RuntimeError("private failure")

        self.new_session.side_effect = fail
        with self.assertRaisesRegex(ValueError, self.a.FAILED) as caught:
            self.launch()
        self.assertIsNone(caught.exception.__context__)
        self.assertEqual(self.f.local.message_log, [])

    def test_disabled_limit_and_excess_daily_use_prevent_launch(self):
        self.f.conf["tjy_flow_daily_limit"] = 0
        with self.assertRaises(ValueError):
            self.launch()
        self.f.conf["tjy_flow_daily_limit"] = 2
        self.f.cache.incr.return_value = 3
        with self.assertRaises(ValueError):
            self.launch()
        self.new_session.assert_not_called()

    def test_user_hook_removes_only_dedicated_shares_after_role_loss(self):
        self.f.get_all.side_effect = lambda dt, filters, fields: [Row(name=filters["share_name"], user=self.user,
                                                                     write=0, share=0, everyone=0)]
        self.a.sync_user(Row(name=self.user, enabled=1, user_type="System User", roles=[]))
        self.assertEqual({call.args[1] for call in self.f.delete_doc.call_args_list}, {self.a.MODEL, self.a.AGENT})
        for call in self.f.get_all.call_args_list:
            self.assertEqual(call.kwargs["filters"]["user"], self.user)
