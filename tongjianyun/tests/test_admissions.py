"""Read-only tests for effective dates, isolated decisions and transitions."""

import unittest
from datetime import date, timedelta
from unittest.mock import patch
import frappe
from tongjianyun.tongjianyun_supervision import admissions as api, admission_rules as rules

D = frappe._dict
TODAY = date(2026, 12, 18)
DAY = timedelta(days=1)


def event(op, i=0, **extra):
    row = D(
        name=str(i),
        operation=op,
        stage="已通过",
        creation=str(i),
        decided_at=str(i),
        starts_on=TODAY,
        ends_on=TODAY + 90 * DAY,
    )
    row.update(extra)
    return row


def gate(*rows, strict=False):
    g = object.__new__(rules.Gate)
    g.co = "A"
    g.strict = strict
    g.rows = {("A", "V"): list(rows)}
    g.agreements = {}
    g.qualifications = {("A", "V"): [D(canteen="K", from_date=TODAY, to_date=TODAY + 120 * DAY)]}
    return g


class TestAdmissions(unittest.TestCase):
    def test_transition_and_strict(self):
        self.assertEqual(gate().reason("V", TODAY), "")
        self.assertEqual(gate(strict=True).reason("V", TODAY), "待补充准入")
        self.assertEqual(gate(event("准入"), strict=True).reason("V", TODAY, "K"), "")
        self.assertTrue(gate(event("准入")).reason("V", TODAY, "X"))

    def test_term_is_inclusive_and_renewal_extends(self):
        row = event("准入", ends_on=TODAY)
        self.assertEqual(rules.state([row], TODAY).status, "即将到期")
        self.assertEqual(rules.state([row], TODAY + DAY).status, "已过期")
        self.assertEqual(rules.state([row, event("续期", 1)], TODAY).status, "已准入")
        self.assertEqual(rules.state([row], TODAY - DAY).status, "未生效")

    def test_pending_and_denied_not_effective(self):
        for stage in (*rules.PENDING, "已退回", "已驳回", "已撤回"):
            self.assertEqual(gate(event("准入", stage=stage), strict=True).reason("V", TODAY), "待补充准入")

    def test_release_does_not_restore(self):
        states = [event("准入"), event("列入黑名单", 1), event("解除黑名单", 2)]
        self.assertEqual(gate(*states).reason("V", TODAY), "已清退")
        self.assertEqual(gate(*states, event("准入", 3)).reason("V", TODAY), "")

    def test_limit_prioritizes_blacklist_over_order_exception(self):
        rows = [event("准入"), event("暂停", 1), event("存量履约", 2, purchase_order="PO1", ends_on=TODAY)]
        self.assertEqual(gate(*rows).reason("V", TODAY, "K", "PO1"), "")
        self.assertEqual(gate(*rows).reason("V", TODAY + DAY, "K", "PO1"), "已暂停")
        self.assertEqual(gate(*rows).reason("V", TODAY, "K", "PO2"), "已暂停")
        self.assertEqual(gate(*rows, event("列入黑名单", 3)).reason("V", TODAY, "K", "PO1"), "黑名单")
        self.assertEqual(gate(*rows, event("恢复", 3)).reason("V", TODAY, "K"), "")

    def test_canteen_contract_and_proof(self):
        g = gate(event("准入"))
        g.agreements["V"] = D(stage="合作中", sites='["Other"]')
        self.assertTrue(g.reason("V", TODAY, "K"))
        g.agreements["V"].update(stage="已终止", sites='["K"]')
        self.assertEqual(g.reason("V", TODAY, "K"), "合作关系无效")
        g.agreements.clear()
        g.qualifications.clear()
        self.assertTrue(g.reason("V", TODAY, "K"))

    def test_separation_of_duties(self):
        school = dict(first=True, review=True, block=False)
        row = event("准入", stage=rules.PENDING[1], owner="maker", prechecker="checker")
        self.assertEqual(api._actions(row, school, "maker"), ["撤回"])
        self.assertFalse(api._actions(row, school, "checker"))
        self.assertIn("通过", api._actions(row, school, "reviewer"))
        row.operation = "列入黑名单"
        self.assertFalse(api._actions(row, school, "reviewer"))
        self.assertFalse(api._actions(row, dict(school, block=True, review=False), "reviewer"))

    def test_portal_can_only_apply_and_renew(self):
        school = dict(apply=True, block=False)
        self.assertEqual(api._operations(rules.state([], TODAY), school, "portal"), ["准入"])
        self.assertEqual(api._operations(rules.state([event("准入")], TODAY), school, "portal"), ["续期"])
        self.assertFalse(api._operations(rules.state([event("列入黑名单")], TODAY), school, "portal"))

    def test_submission_checks_and_saves_end_date(self):
        day = date.today()
        reg = D(vendors={"V": D(doc=D(disabled=0), agreements={})}, schools={"A": {"flow": "两级审批"}})
        row = {"version": "rev", "options": ["准入"]}
        with (
            patch.object(api.directory, "_locked"),
            patch.object(api.directory, "_event"),
            patch.object(api, "_scope", return_value=reg),
            patch.object(api, "_pair", return_value=(row, rules.state([], day), [])),
            patch.object(api, "getdate", return_value=day),
            patch.object(frappe, "get_doc") as make,
        ):
            api.submit("A", "V", "rev", "准入", "合作", last=str(day + DAY), scope="蔬菜")
            self.assertEqual(make.call_args.args[0]["ends_on"], day + DAY)
            self.assertEqual(make.call_args.args[0]["stage"], "待学校审核")
            make.return_value.insert.assert_called_once()
            with self.assertRaises(frappe.ValidationError):
                api.submit("A", "V", "rev", "准入", "合作", last=str(day - DAY), scope="蔬菜")
            make.return_value.insert.assert_called_once()

    def test_recommendations_exclude_blocked_firms_and_expiring_offers(self):
        g = gate(event("准入", ends_on=TODAY), strict=False)
        with (
            patch.object(rules, "Gate", return_value=g),
            patch.object(rules, "getdate", side_effect=lambda day=None: day or TODAY),
        ):
            self.assertEqual(rules.unavailable("A", ["V", "B"], "K"), {})
            self.assertEqual(rules.unavailable("A", ["V", "B"], "K", TODAY + DAY), {"V": "已过期"})
            g.rows["A", "V"].append(event("列入黑名单", 1))
            self.assertEqual(rules.unavailable("A", ["V", "B"], "K"), {"V": "黑名单"})

    def test_delivery_checks_the_locked_order_after_initialization(self):
        from types import SimpleNamespace
        from tongjianyun.canteen_ops import purchasing

        doc = SimpleNamespace(company="A", canteen="K", get_doc_before_save=lambda: None)
        doc.get = lambda k: getattr(doc, k, None)
        order = D(name="PO", supplier="V")
        with (
            patch.object(purchasing, "lock_company"),
            patch.object(purchasing, "delivery_order", return_value=order),
            patch.object(rules, "check", side_effect=frappe.ValidationError("已暂停")) as check,
        ):
            with self.assertRaisesRegex(frappe.ValidationError, "已暂停"):
                purchasing.Delivery(doc).validate()
            self.assertEqual(doc.progress, "待接单")
            check.assert_called_once_with("A", ["V"], "K", "PO")

    def test_source_specific_gate(self):
        doc = D(company="A", supplier="V", transaction_date=TODAY)
        with patch.object(rules, "sites_for", return_value={"K"}), patch.object(rules, "check") as check:
            rules.purchase(doc)
            check.assert_called_once_with("A", ["V"], "K", on=TODAY)
            check.reset_mock()
            rules.rfq(doc, ["V"])
            check.assert_called_once_with("A", ["V"], "K", on=TODAY)
            check.reset_mock()
            with patch.object(rules, "sites_for", return_value=set()):
                rules.purchase(doc)
                check.assert_not_called()
