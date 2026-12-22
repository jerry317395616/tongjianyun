"""Offline financial checks using the row shapes of the two canteen reports."""
import sys
from datetime import date
from importlib.util import module_from_spec, spec_from_file_location
from pathlib import Path
from types import SimpleNamespace as NS
from unittest import TestCase
from unittest.mock import Mock, patch


def closed(persons, used, loss=0):
    return dict(stage="已日结", actual=persons, used_value=used, loss_value=loss)


def invoice(name, due, outstanding, currency="CNY"):
    return dict(reconciliation="statement-1", stage="部分结算", source_type="Purchase Invoice",
                source=name, settlement_currency=currency, due=due, outstanding=outstanding,
                paid=due - outstanding)


class DeskFinanceTests(TestCase):
    def setUp(self):
        self.reports = Mock()
        self.reports.Context.side_effect = lambda filters: filters
        ops = Mock(reports=self.reports)
        modules = {"frappe": Mock(), "frappe.utils": NS(flt=float, getdate=date.today, now_datetime=None),
                   "tongjianyun": NS(business_roles=Mock()), "tongjianyun.canteen_ops": ops}
        path = Path(__file__).parents[1] / "canteen_ops" / "briefing.py"
        spec = spec_from_file_location("desk_briefing", path)
        self.brief = module_from_spec(spec)
        with patch.dict(sys.modules, modules):
            spec.loader.exec_module(self.brief)

    def test_cost_uses_total_person_meals_and_only_closed_days(self):
        rows = [closed(1, 10, 2), closed(9, 42.34, 0), {"stage": "日结依据待核对"}, {"stage": "待日结"}]
        self.assertEqual(self.brief.cost_totals(rows, "上月"), {
            "上月已日结天数": 2, "上月待核对天数": 2, "上月就餐人次": 10,
            "上月食材耗用": 52.34, "上月损耗金额": 2, "上月每餐成本": 5.23,
        })

    def test_incomplete_amounts_do_not_turn_into_zero_or_partial_sums(self):
        facts = self.brief.cost_totals([closed(2, 5), closed(1, None)], "")
        self.assertEqual(facts["就餐人次"], 3)
        self.assertEqual(facts["损耗金额"], 0)
        self.assertNotIn("食材耗用", facts)
        self.assertNotIn("每餐成本", facts)
        facts = self.brief.cost_totals([closed(0, 0, None)], "")
        self.assertEqual(facts["食材耗用"], 0)
        self.assertNotIn("损耗金额", facts)
        self.assertNotIn("每餐成本", facts)
        self.assertEqual(self.brief.cost_totals([], ""), {"已日结天数": 0, "待核对天数": 0})

    def test_monthly_change_requires_two_supported_months_and_crosses_year_boundary(self):
        for previous, change in (([closed(4, 14)], -1.5), ([closed(4, None)], None), ([], None)):
            with self.subTest(previous=previous):
                board = self.brief.Brief(NS(company="school", name="kitchen"), "cost", date(2026, 1, 6))
                board.report = Mock()
                self.reports.operations_report.side_effect = [((), [closed(2, 4)]), ((), previous)]
                board.cost()
                filters = [call.args[0] for call in self.reports.operations_report.call_args_list[-2:]]
                self.assertEqual(filters, [
                    dict(board.scope, from_date=date(2026, 1, 1), to_date=date(2026, 1, 31)),
                    dict(board.scope, from_date=date(2025, 12, 1), to_date=date(2025, 12, 31)),
                ])
                if change is None:
                    self.assertNotIn("每餐成本变化", board.facts)
                    self.assertTrue(board.lines)
                else:
                    self.assertEqual(board.facts["每餐成本变化"], change)

    def test_invoices_are_unique_and_workflow_counts_are_per_line(self):
        first = invoice("inv-1", 100, 20)
        # The report prints amounts only on the first line of a shared invoice.
        repeated = {k: first[k] for k in ("source", "source_type", "reconciliation", "stage")}
        rows = [first, first.copy(), repeated, invoice("inv-2", 50, 0)]
        rows.extend(dict(reconciliation="statement-2", stage=stage, source_type="Purchase Receipt", due=999)
                    for stage in ("本单暂缓", "待开票", "待开票", "待供应商确认", "供应商已确认，待园方复核", "发票待审核"))
        self.assertEqual(self.brief.account_totals(rows), {
            "涉及对账单": 2, "暂缓对账明细": 1, "待开票明细": 2, "待供应商确认明细": 1, "供应商已确认待园方复核明细": 1,
            "可见已提交发票": 2, "发票结算币种数": 1, "应付金额": 150, "应付未结": 20, "累计已结": 130,
        })

    def test_no_amounts_for_mixed_or_unknown_currencies_or_no_visible_invoice(self):
        for rows in ([invoice("a", 10, 1), invoice("b", 20, 2, "USD")],
                     [invoice("a", 10, 1, None)], [dict(reconciliation="s", stage="发票进度由财务核对")], []):
            with self.subTest(rows=rows):
                facts = self.brief.account_totals(rows)
                self.assertTrue({"应付金额", "应付未结", "累计已结"}.isdisjoint(facts))

    def test_missing_settlement_field_suppresses_only_that_metric(self):
        rows = [invoice("a", 10, 0), invoice("b", 20, 0)]
        rows[1]["paid"] = None
        facts = self.brief.account_totals(rows)
        self.assertNotIn("累计已结", facts)
        self.assertEqual(facts["应付未结"], 0)
        self.assertEqual(facts["应付金额"], 30)
