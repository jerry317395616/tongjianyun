"""Offline tests for authorized periods and independently missing sources."""
from datetime import date, timedelta
from importlib.util import module_from_spec, spec_from_file_location
from pathlib import Path
import sys
from types import SimpleNamespace as NS
from unittest import TestCase
from unittest.mock import Mock, patch


DAY = date(2024, 2, 29)
MONDAY = date(2024, 2, 26)


def check(ok, msg=""):
    if not ok:
        raise PermissionError(msg)


def load(name):
    path = Path(__file__).parents[1] / "canteen_ops" / (name + ".py")
    spec = spec_from_file_location(name, path)
    module = module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def section(data, key):
    return next(s for s in data["sections"] if s["id"] == key)


def metrics(data, key):
    return {m["label"]: m["value"] for m in section(data, key)["metrics"]}


class DirectorBoardTests(TestCase):
    def setUp(self):
        self.site = NS(company="school", name="site", service_mode="自营", canteen_name="小厨房", raw_warehouse="raw")
        self.denied = {"Employee"}
        self.rows = {}
        self.c = c = Mock(permission=check, require=check, TERM="project", WEEK="week", DAY="day",
                          DISPATCH="dispatch", DELIVERY="delivery", RECEIVING="receipt", SAMPLE="sample",
                          STATEMENT="statement", FINDING="finding")
        self.oc = NS(scope=Mock(return_value=self.site), period_date=lambda d: DAY, can_analyze=Mock(return_value=True))
        self.reports = Mock()
        self.reports.Context.side_effect = lambda filters: filters
        for method in ("income_expense", "supplier_accounts", "operations_report",
                       "ingredient_purchases", "inventory_batches"):
            getattr(self.reports, method).return_value = ([], [])
        self.school = Mock()
        self.school._roster.return_value = ({"class": "一班"}, {"private-student": "class"})

        def visible(dt, filters, *args):
            self.assertNotIn(dt, self.denied)
            if dt != "Student Attendance":
                self.assertEqual(filters["company"], "school")
                self.assertEqual(filters.get("canteen") or filters.get("custom_tjy_canteen"), "site")
            return self.rows.get(dt, [])

        f = NS(db=NS(exists=lambda dt, name: False),
               has_permission=lambda dt, action, doc=None: dt not in self.denied and doc not in self.denied,
               get_doc=lambda *a: NS(is_permitted=lambda: True), whitelist=lambda: lambda fn: fn, _dict=NS,
               session=NS(user="Administrator"), PermissionError=PermissionError, ValidationError=ValueError)
        flow = NS(monday_of=lambda d: d - timedelta(days=d.weekday()))
        ops = NS(common=c, service_flow=flow, meal_operations=NS(DELIVERY="external", SAFETY="safety", PUBLIC="public"),
                 reports=self.reports, home_tasks=NS(visible=visible, form=lambda dt, name, label:
                 dict(kind="form", doctype=dt, name=name, label=label)), operations_center=self.oc,
                 school_briefing=self.school)
        modules = {"frappe": f, "frappe.utils": NS(flt=float, now_datetime=None,
                   getdate=lambda d=None: date.fromisoformat(str(d or DAY))),
                   "tongjianyun": NS(business_roles=Mock()), "tongjianyun.canteen_ops": ops}
        with patch.dict(sys.modules, modules):
            ops.briefing = load("briefing")
            self.d = load("director_board")

    def test_scope_and_role_precede_any_report_or_roster(self):
        self.oc.can_analyze.return_value = False
        with self.assertRaises(PermissionError):
            self.d.board("site")
        self.oc.scope.assert_called_once_with("site")
        self.reports.Context.assert_not_called()
        self.school._roster.assert_not_called()

    def test_dates_cover_leap_day_and_term_requires_a_unique_project_period(self):
        self.assertEqual(self.d.board("site")["end"], "2024-02-29")
        week = self.d.board("site", period="week")
        self.assertEqual((week["start"], week["end"]), ("2024-02-26", "2024-03-03"))
        self.assertIn("notice", self.d.board("site", period="term"))
        self.rows["project"] = [NS(from_date=date(2024, 1, 15), to_date=date(2024, 6, 30))]
        term = self.d.board("site", period="term")
        self.assertEqual((term["start"], term["end"]), ("2024-01-15", "2024-06-30"))
        self.assertEqual(len(term["trend"]), 0)
        self.rows["project"].append(NS(from_date=date(2024, 2, 1), to_date=date(2024, 6, 30)))
        self.assertEqual(self.d.board("site", period="term")["sections"], [])

    def test_trend_uses_closed_proofs_only_and_never_fills_blank_dates_with_zero(self):
        self.reports.operations_report.return_value = ([], [
            dict(date=MONDAY, stage="已日结", planned=30, actual=20, used_value=120, loss_value=0, currency="CNY",
                 source_type="day", source="day-doc"),
            dict(date=DAY, stage="已日结", planned=40, actual=0, used_value=None, loss_value=1, currency="CNY"),
            dict(date=DAY - timedelta(days=1), stage="待日结")])
        data = self.d.board("site", period="week")
        self.assertEqual([p["actual"] for p in data["trend"]], [20, None, None, 0, None, None, None])
        self.assertEqual(data["trend"][2]["pending"], 1)
        self.assertEqual(data["trend"][0]["source"], "day-doc")
        self.assertIsNone(metrics(data, "service")["每餐成本"])
        self.assertEqual(metrics(data, "service")["损耗金额"], 1)
        self.assertEqual(metrics(data, "service")["计划人次"], 70)
        self.assertEqual(section(data, "service")["actions"][0]["filters"]["canteen"], "site")

    def test_attendance_deduplicates_matches_and_does_not_expose_private_identifiers(self):
        self.rows["Student Attendance"] = [
            NS(student="private-student", student_batch=group, date=day, status=status)
            for group, day, status in (("class", DAY, "Present"), ("class", DAY, "Present"),
                                       ("other", DAY, "Absent"), ("class", MONDAY, "Leave"),
                                       ("class", MONDAY, "Absent"))]
        data = self.d.board("site")
        result = metrics(data, "school")
        self.assertEqual((result["出勤人日"], result["状态待核人日"], result["缺勤人日"]), (1, 1, 0))
        self.assertNotIn("private-student", str(data))
        self.denied.add("Student Attendance")
        self.assertIsNone(metrics(self.d.board("site"), "school")["出勤人日"])

    def test_known_late_and_unverified_deliveries_are_separate(self):
        self.rows["delivery"] = [NS(supplier="A", name="d1", expected_on=MONDAY),
                                 NS(supplier="B", name="d2", expected_on=MONDAY)]
        self.rows["receipt"] = [NS(delivery="d1", arrived_at=DAY)]
        result = metrics(self.d.board("site"), "suppliers")
        self.assertEqual(result["确认迟到"], 1)
        self.assertEqual(result["逾期未核实到货"], 1)

    def test_orders_deduplicate_by_document_and_receipts_and_returns_stay_separate(self):
        self.reports.ingredient_purchases.return_value = ([], [
            dict(stage="已下单", source="o1", pending_qty=2),
            dict(stage="已下单", source="o1", pending_qty=0),
            dict(stage="已验收", source="receipt1"), dict(stage="采购退货", source="return1")])
        self.reports.inventory_batches.return_value = ([], [
            dict(stage="隔离 · 临期", item_code="rice"), dict(stage="已过期", item_code="rice")])
        data = self.d.board("site")
        self.assertEqual(metrics(data, "purchases"),
                         {"采购订单": 1, "仍待收货行": 1, "验收入库单": 1, "采购退货单": 1})
        self.assertEqual(metrics(data, "inventory"),
                         {"库存食材": 1, "临期批次": 1, "已过期批次": 1, "隔离仓记录": 1})

    def test_menu_does_not_infer_monthly_nutrition_from_one_week(self):
        self.rows["week"] = [NS(week_start=MONDAY, docstatus=1), NS(week_start=date(2024, 2, 12), docstatus=0)]
        with patch.object(self.d.briefing.Brief, "menu",
                          lambda b: b.facts.update({"周营养达标率（%）": 84.2, "含估算指标": 3})):
            data = self.d.board("site")
        self.assertEqual(metrics(data, "menu")["当周营养达标率"], 84.2)
        self.assertEqual(metrics(data, "menu")["已审食谱"], 1)
        self.assertEqual(metrics(data, "menu")["食谱草稿"], 1)
        self.assertIn("2024-02-26", section(data, "menu")["note"])

    def test_repeated_invoice_lines_mixed_currency_and_denied_ledger(self):
        def invoice(name, currency):
            return dict(source_type="Purchase Invoice", source=name, settlement_currency=currency,
                        due=30, paid=10, outstanding=20, reconciliation="rec-1", stage="部分结算")

        first = invoice("A", "CNY")
        self.reports.supplier_accounts.return_value = ([], [first, first, invoice("B", "USD")])
        self.denied.add("Tongjianyun Canteen Income Expense")
        data = self.d.board("site")
        self.reports.income_expense.assert_not_called()
        self.assertEqual(metrics(data, "finance")["可见已提交发票"], 2)
        self.assertIsNone(metrics(data, "finance")["应付金额"])
        self.assertIn("币种不一致", section(data, "finance")["note"])

    def test_denied_or_inconsistent_source_does_not_disable_unrelated_sections(self):
        self.denied.update({"Student", "day", "sample", "delivery", "Purchase Order"})
        self.reports.inventory_batches.side_effect = ValueError("private-error")
        data = self.d.board("site")
        self.school._roster.assert_not_called()
        self.reports.operations_report.assert_not_called()
        self.reports.ingredient_purchases.assert_not_called()
        self.assertEqual(len(data["sections"]), 8)
        self.assertNotIn("private-error", str(data))
        self.assertNotIn("留样已提交", metrics(data, "safety"))
        self.assertIsNone(section(data, "school")["topic"])

    def test_external_service_only_counts_accepted_portions(self):
        self.site.service_mode = "园外供餐"
        self.rows["external"] = [NS(service_date=DAY, result="接收", portions=17),
                                 NS(service_date=DAY, result="拒收", portions=100)]
        data = self.d.board("site", period="day")
        self.assertEqual(metrics(data, "service")["已接收份数"], 17)
        self.assertNotIn("实际人次", metrics(data, "service"))
        self.reports.operations_report.assert_not_called()

    def test_school_charges_do_not_net_currencies_refunds_or_unknowns(self):
        values = self.d._fee_metrics([
            {"currency": "CNY", "outstanding_amount": 30},
            {"currency": "CNY", "outstanding_amount": -12},
            {"currency": "USD", "outstanding_amount": 9},
        ])
        self.assertEqual([(m["unit"], m["value"]) for m in values if m["label"] == "当前未收余额"],
                         [("CNY", 30), ("USD", 9)])
        self.assertIsNone(self.d._fee_metrics([{"currency": "CNY"}])[-1]["value"])
