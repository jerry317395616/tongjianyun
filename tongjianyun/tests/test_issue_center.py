"""Issue visibility, native finding creation and idempotent reassignment."""
from datetime import date
from unittest import TestCase
from unittest.mock import Mock, patch

import frappe
from frappe.utils import getdate

from tongjianyun import business_roles as roles
from tongjianyun.canteen_ops import briefing, common as c, issue_center as ic, operations_center as oc, settlement_preview


TODAY = date(2026, 12, 14)
SITE = frappe._dict(company="A", name="A1")
KEY = ic.safety.finding_key("库存待核对", SITE.name)


def problem(**changes):
    fields = dict(category="库存", rule="库存待核对", source_type=c.CANTEEN, source=SITE.name,
                  finding_key=KEY, date=TODAY, fact="食材批次缺少凭据")
    return {**fields, **changes}


def finding(name, **changes):
    fields = dict(name=name, finding_key=name, finding_title="库存待核对", category="库存",
                  assigned_to="colleague", due_date=TODAY, progress="待整改", creation=TODAY, modified=TODAY)
    return frappe._dict({**fields, **changes})


class IssueTests(TestCase):
    def setUp(self):
        for module in (ic, oc):
            self.enterContext(patch.object(module, "getdate", side_effect=lambda d=None: getdate(d or TODAY)))
        self.enterContext(patch.object(frappe, "session", frappe._dict(user="operator")))
        self.scope = self.enterContext(patch.object(oc, "scope", return_value=SITE))
        self.context = self.enterContext(patch.object(ic.reports, "Context"))
        self.audit = self.context.return_value.can_audit
        self.audit.return_value = True
        self.quality = self.enterContext(patch.object(ic.reports, "data_quality", return_value=([], [], "")))
        self.cards = self.enterContext(patch.object(oc, "checks", return_value=[]))
        self.analyze = self.enterContext(patch.object(oc, "can_analyze", return_value=False))
        self.tracked = self.enterContext(patch.object(ic.home_tasks, "visible", return_value=[]))
        self.roles = self.enterContext(patch.object(c, "roles", return_value={roles.DIRECTOR}))
        self.perms = self.enterContext(patch.object(frappe, "has_permission", return_value=True))
        self.users = self.enterContext(patch.object(frappe, "get_all", return_value=[]))
        self.doc = self.enterContext(patch.object(frappe, "get_doc"))
        self.db = self.enterContext(patch.object(frappe, "db", Mock()))
        self.db.get_value.return_value = None
        self.lock = self.enterContext(patch.object(c, "lock_company"))

    def assign(self, **changes):
        request = dict(canteen=SITE.name, date=str(TODAY), key=KEY, assigned_to="colleague", due_date=str(TODAY))
        return ic.assign(**{**request, **changes})

    def test_scope_denial_precedes_candidate_lookup_and_all_record_access(self):
        self.scope.side_effect = frappe.PermissionError
        with self.assertRaises(frappe.PermissionError):
            ic.issues("other")
        with self.assertRaises(frappe.PermissionError):
            ic.snapshot("other")
        with self.assertRaises(frappe.PermissionError):
            self.assign(canteen="other")
        for fn in (self.users, self.lock, self.cards, self.context, self.quality, self.tracked, self.doc):
            fn.assert_not_called()

    def test_snapshot_matches_readiness_and_visible_open_issues_without_rechecking_or_candidates(self):
        self.cards.return_value = [
            oc.check("health", "健康证", oc.READY, "有效", roles.HEALTH),
            oc.check("stock", "备料", oc.REVIEW, "需确认", roles.STOCK),
            oc.check("delivery", "配送", oc.LATER, "未到期", roles.BUYER),
            oc.check("diet", "特殊膳食", oc.SKIP, "无需办理", roles.HEALTH),
            oc.check("menu", "食谱", oc.BLOCKED, "缺少菜单", roles.HEALTH),
        ]
        self.audit.side_effect = lambda category: category == "库存"
        self.quality.return_value = ([], [problem(), problem(), problem(finding_key="new")], "")
        self.tracked.return_value = [
            finding("resolved", finding_key=KEY, progress="已销项"),
            finding("hidden", category="财务"),
            finding("own", category="财务", assigned_to="operator", progress="待复核"),
        ]
        with patch.object(ic, "_candidates") as candidates:
            data = ic.snapshot(SITE.name, str(TODAY))
            candidates.assert_not_called()
        self.scope.assert_called_once_with(SITE.name)
        self.cards.assert_called_once_with(SITE, TODAY)
        self.quality.assert_called_once()
        self.tracked.assert_called_once()
        self.users.assert_not_called()
        active = data.pop("active_issues")
        self.assertEqual(active, 3)  # Untracked source, stock check and own finding.
        self.assertEqual(data, oc.readiness(SITE.name, str(TODAY)))
        rows = ic.issues(SITE.name, str(TODAY))["rows"]
        self.assertEqual(active, sum(row["state"] != "已销项" for row in rows))

    def test_snapshot_reuses_empty_tomorrow_checklist_and_does_not_hide_date_errors(self):
        with self.assertRaises(frappe.ValidationError):
            ic.snapshot(SITE.name, str(TODAY + 3661 * oc.DAY))
        self.context.assert_not_called()
        self.cards.assert_not_called()
        result = ic.snapshot(SITE.name)
        self.cards.assert_called_once_with(SITE, TODAY + oc.DAY)
        self.assertEqual(result, dict(date=str(TODAY + oc.DAY), rows=[], counts=oc.summarize([]), active_issues=0))

    def test_unclosed_day_matches_issue_count_assistant_and_scope(self):
        action = ic.home_tasks.form(c.DAY, "day-24", "核对日结", view="close")
        self.cards.return_value = [
            oc.check("execution", "厨房日结与领用", oc.BLOCKED, "上一日未结", roles.KITCHEN, action)
        ]
        for allowed in (True, False):
            self.audit.side_effect = lambda category: category == "供餐" and allowed
            with self.subTest(allowed=allowed), patch.object(ic, "_candidates", return_value=[]):
                rows = ic.issues(SITE.name, str(TODAY))["rows"]
                self.assertEqual(len(rows), int(allowed))
                self.assertEqual(ic.snapshot(SITE.name, str(TODAY))["active_issues"], len(rows))
                board = briefing.Brief(SITE, "issues", TODAY)
                board.issues()
                self.assertEqual(board.facts["需跟进事项"], len(rows))
                self.assertEqual(board.facts["供餐待跟进"], len(rows))
                if allowed:
                    self.assertEqual(rows[0]["action"], action)
                    self.assertEqual(rows[0]["role"], roles.KITCHEN)
                    self.assertEqual(rows[0]["key"], ic.safety.finding_key("供餐准备", SITE.name, f"{TODAY}-execution"))

    def test_unknown_check_keeps_readiness_and_other_issues_without_guessing_audit_scope(self):
        self.cards.return_value = [
            oc.check("next", "新检查", oc.REVIEW, "受限明细", roles.KITCHEN),
            oc.check("stock", "库存", oc.BLOCKED, "库存待复核", roles.STOCK),
        ]
        with patch.object(frappe, "logger") as logger, patch.object(ic, "_candidates", return_value=[]):
            data = ic.snapshot(SITE.name, str(TODAY))
            self.assertEqual(len(data["rows"]), 2)
            self.assertEqual(data["active_issues"], 1)
            issue, = ic.issues(SITE.name, str(TODAY))["rows"]
            self.assertEqual(issue["category"], "库存")
            self.assertIn("next", str(logger.return_value.warning.call_args))
            self.assertNotIn("受限明细", str(logger.return_value.warning.call_args))

    def test_snapshot_keeps_readiness_without_returning_partial_counts_or_issue_errors(self):
        self.cards.return_value = [oc.check("stock", "备料", oc.REVIEW, "需确认", roles.STOCK)]
        messages = ["已有消息"]

        def failed_report(*args):
            messages.append("仅供整改经办核对")
            raise frappe.ValidationError

        self.tracked.side_effect = failed_report
        # Frappe.local proxies request state. patch.object would remove the previous log.
        previous = frappe.local.message_log
        frappe.local.message_log = messages
        try:
            data = ic.snapshot(SITE.name, str(TODAY))
        finally:
            frappe.local.message_log = previous
        self.assertIsNone(data.pop("active_issues"))
        self.assertEqual(data, oc.readiness(SITE.name, str(TODAY)))
        self.assertEqual(messages, ["已有消息"])
        self.context.side_effect = frappe.PermissionError
        self.assertIsNone(ic.snapshot(SITE.name, str(TODAY))["active_issues"])
        self.cards.side_effect = frappe.PermissionError
        with self.assertRaises(frappe.PermissionError):
            ic.snapshot(SITE.name, str(TODAY))

    def test_candidates_only_include_active_in_scope_school_staff_with_write_access(self):
        names = ["Administrator", "Guest", "supplier", "other", "unrelated", "no-write", "worker"]
        self.users.side_effect = [names, [frappe._dict(name=n, full_name=n) for n in names]]
        self.roles.side_effect = lambda user=None: {
            None: {roles.SAFETY}, "supplier": {roles.SUPPLIER, roles.KITCHEN}, "unrelated": {"Desk User"},
        }.get(user, {roles.KITCHEN})
        self.perms.side_effect = lambda dt, mode, user=None: user != "no-write"
        with patch.object(c, "allowed_values", side_effect=lambda dt, user: {"A2"} if user == "other" else {"A1"}):
            self.assertEqual([r["value"] for r in ic._candidates(SITE)], ["worker"])
        self.assertEqual(self.users.call_args_list[0].kwargs["filters"],
                         dict(allow="Company", for_value="A", apply_to_all_doctypes=1))
        self.assertEqual(self.users.call_args_list[1].kwargs["filters"],
                         dict(name=["in", names], enabled=1, user_type="System User"))

    def test_only_untracked_visible_sources_and_auditable_risks_are_assignable(self):
        self.audit.side_effect = lambda category: category == "库存"
        self.quality.return_value = ([], [problem(), problem(), problem(source=None, finding_key="private"),
                                          problem(finding="old", finding_key="old"),
                                          problem(source_type="User", finding_key="unsupported")], "")
        self.cards.return_value = [
            oc.check("stock", "食材备料", oc.REVIEW, "需确认", roles.STOCK),
            oc.check("menu", "食谱", oc.BLOCKED, "缺少菜单", roles.HEALTH),
            oc.check("delivery", "配送", oc.LATER, "未到期", roles.BUYER),
            oc.check("health", "健康证", oc.READY, "有效", roles.HEALTH),
        ]
        for choices in ([], [dict(value="worker")]):
            with patch.object(ic, "_candidates", return_value=choices):
                rows = {r["key"]: r for r in ic.issues(SITE.name)["rows"]}
            risk = ic.safety.finding_key("供餐准备", SITE.name, f"{TODAY}-stock")
            self.assertEqual(set(rows), {KEY, risk, "unsupported"})
            self.assertEqual(rows[KEY]["assignable"], bool(choices))
            self.assertEqual(rows[risk]["assignable"], bool(choices))
            self.assertFalse(rows["unsupported"]["assignable"])
            self.assertEqual(rows[risk]["action"]["view"], "readiness")
            for row in rows.values():
                self.assertTrue({"source", "source_type"}.isdisjoint(row))
        self.context.assert_called_with(dict(company="A", canteen="A1", from_date="2026-11-15", to_date="2026-12-14"))
        self.tracked.assert_called_with(c.FINDING, dict(company="A", canteen="A1", docstatus=["<", 2]),
                                        self.tracked.call_args.args[2])
        self.doc.assert_not_called()
        self.lock.assert_not_called()

    def test_tracked_findings_are_scoped_with_exception_for_current_assignee_and_real_overdue_date(self):
        self.audit.side_effect = lambda category: category == "库存"
        self.quality.return_value = ([], [problem()], "")
        self.tracked.return_value = [
            finding("tracked", finding_key=KEY),
            finding("private", category="财务"),
            finding("own", category="财务", assigned_to="operator", due_date=TODAY - oc.DAY),
            finding("closed", progress="已销项", creation=TODAY - 100 * oc.DAY,
                    modified=TODAY - 90 * oc.DAY, due_date=TODAY - 99 * oc.DAY),
            finding("old", progress="已销项", creation=TODAY - 100 * oc.DAY, modified=TODAY - 91 * oc.DAY),
        ]
        result = ic.issues(SITE.name, str(TODAY + 100 * oc.DAY))
        self.assertEqual([r["finding"] for r in result["rows"]], ["own", "tracked", "closed"])
        self.assertEqual([r["overdue"] for r in result["rows"]], [True, False, False])
        self.assertEqual(result["recurring"], [dict(title="库存待核对", count=3)])
        self.users.assert_not_called()

    def test_archived_readiness_issue_never_reappears_as_new(self):
        day = TODAY - 120 * oc.DAY
        self.cards.return_value = [oc.check("stock", "备料", oc.BLOCKED, "历史问题", roles.STOCK)]
        key = ic.safety.finding_key("供餐准备", SITE.name, f"{day}-stock")
        self.tracked.return_value = [finding("done", finding_key=key, progress="已销项", creation=day, modified=day)]
        self.assertEqual(ic.issues(SITE.name, str(day))["rows"], [])
        self.users.assert_not_called()

    def test_assignment_requires_live_permissions_future_or_current_due_date_and_valid_key(self):
        self.roles.return_value = {roles.KITCHEN}
        with self.assertRaises(frappe.PermissionError):
            self.assign()
        self.roles.return_value = {roles.HEALTH}
        with self.assertRaises(frappe.PermissionError):
            self.assign()
        self.roles.return_value = {roles.SAFETY}
        self.perms.side_effect = lambda dt, mode: mode != "create"
        with self.assertRaises(frappe.PermissionError):
            self.assign()
        self.perms.side_effect = None
        for change in (dict(key=["a"] * 64), dict(key="forged"), dict(due_date=""), dict(due_date="2026-12-13")):
            with self.assertRaises(frappe.ValidationError):
                self.assign(**change)
        self.lock.assert_not_called()
        self.doc.assert_not_called()

    def test_assignment_rechecks_assignee_evidence_and_source_before_insert(self):
        with patch.object(ic, "_candidates", return_value=[]) as candidates:
            with self.assertRaises(frappe.PermissionError):
                self.assign()
            self.quality.assert_not_called()
            candidates.return_value = [dict(value="colleague")]
            for records in ([], [problem(source=None)], [problem(source_type="User")], [problem(finding="filed")]):
                self.quality.return_value = ([], records, "")
                with self.assertRaises(frappe.ValidationError):
                    self.assign()
        self.doc.assert_not_called()

    def test_assignment_under_lock_uses_authoritative_evidence_and_returns_existing_on_retry(self):
        self.quality.return_value = ([], [problem()], "")
        doc = self.doc.return_value
        doc.name = "F-1"
        def lookup(*args, **kwargs):
            self.assertEqual(self.lock.call_count, self.db.get_value.call_count)
            self.assertTrue(kwargs["for_update"])
            return doc.name if doc.insert.called else None
        self.db.get_value.side_effect = lookup
        with (patch.object(ic, "_candidates", return_value=[dict(value="colleague")]) as candidates,
              patch.object(c, "linked", return_value=finding("F-1")) as linked):
            self.assertEqual(self.assign(), dict(name="F-1", created=True))
            self.lock.assert_called_once_with(SITE.company)
            self.assertEqual(self.assign(), dict(name="F-1", created=False))
            linked.assert_called_once_with(c.FINDING, "F-1", lock=True)
            candidates.assert_called_once_with(SITE)
        self.assertEqual(self.db.get_value.call_args.args[1], dict(company="A", canteen="A1", finding_key=KEY))
        self.doc.assert_called_once_with(dict(doctype=c.FINDING, company="A", canteen="A1", finding_key=KEY,
                                              due_date=TODAY, assigned_to="colleague", finding_title="库存待核对",
                                              category="库存", description="2026-12-14 · 食材批次缺少凭据",
                                              source_type=c.CANTEEN, source="A1"))
        self.assertIs(doc.flags.generated_finding, True)
        doc.insert.assert_called_once_with()
        self.perms.assert_any_call(c.FINDING, "write", doc=doc, user="colleague")

    def test_cannot_fetch_existing_finding_outside_audit_scope_or_assign_unwritable_record(self):
        self.db.get_value.return_value = "private"
        self.audit.return_value = False
        with patch.object(c, "linked", return_value=finding("private", category="财务")):
            with self.assertRaises(frappe.PermissionError):
                self.assign()
        self.doc.assert_not_called()
        self.db.get_value.return_value = None
        self.audit.return_value = True
        self.quality.return_value = ([], [problem()], "")
        self.perms.side_effect = lambda dt, mode, **kw: mode != "write"
        with patch.object(ic, "_candidates", return_value=[dict(value="colleague")]):
            with self.assertRaises(frappe.PermissionError):
                self.assign()
        self.doc.return_value.insert.assert_called_once_with()

    def test_monthly_alert_only_for_authorized_viewers_and_finding_omits_financial_values(self):
        alert = dict(actual=12.34, limit=10.22, currency="CNY")
        with (patch.object(settlement_preview, "cost_alert", return_value=alert) as cost,
              patch.object(ic, "_candidates", return_value=[dict(value="colleague")])):
            self.assertFalse(ic.issues(SITE.name)["rows"])
            self.assertEqual(ic.snapshot(SITE.name, str(TODAY))["active_issues"], 0)
            cost.assert_not_called()
            self.analyze.return_value = True
            self.assertEqual(ic.snapshot(SITE.name, str(TODAY))["active_issues"], 1)
            row, = ic.issues(SITE.name)["rows"]
            self.assertIn("12.34", row["note"])
            self.assertEqual(row["key"], ic.issues(SITE.name, "2026-12-01")["rows"][0]["key"])
            self.assertNotEqual(row["key"], ic.issues(SITE.name, "2026-11-30")["rows"][0]["key"])
            self.assign(key=row["key"])
            finding_data = self.doc.call_args.args[0]
            self.assertEqual(finding_data["category"], "财务")
            for value in alert.values():
                self.assertNotIn(str(value), str(finding_data))
