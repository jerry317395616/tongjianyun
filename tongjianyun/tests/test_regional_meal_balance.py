"""Regional meal balance and evidence tests. All accounting fixtures are synthetic."""

from datetime import date, timedelta
from decimal import Decimal as Dec
from unittest.mock import patch

import frappe
import pytest

from tongjianyun.tongjianyun_supervision import (
    balance_basis as basis,
)
from tongjianyun.tongjianyun_supervision import (
    balance_book as b,
)
from tongjianyun.tongjianyun_supervision import (
    directory,
)
from tongjianyun.tongjianyun_supervision import (
    regional_meal_balance as api,
)

D = frappe._dict
START = date(2026, 12, 1)
END = date(2026, 12, 20)
Q = D(start=START, end=END, currency="CNY")
FILTER = dict(start=str(START), end=str(END))
SCHOOL = dict(
    id="A",
    title="甲校",
    sites={"C": "食堂"},
    areas=["01"],
    detail=True,
    expense_detail=True,
    receipts=True,
    payments=True,
    stock=False,
    proof=True,
    basis=True,
    rule=True,
    export=True,
    currency="CNY",
)
RULE = dict(months=2, limit=Dec("10"), name="r", version="v")
POLICY = D(
    company="A", canteen="C", cost_center="CC", from_date=date(2025, 1, 1), to_date=END
)
CENTERS = {"CC"}


def evidence(kind, amount, start=START, state=b.VERIFIED):
    return D(
        name="basis",
        company="A",
        currency="CNY",
        state=state,
        start_date=start,
        end_date=END if kind == b.PEOPLE else start,
        value_text=str(amount),
        basis_type=kind,
        owner="maker",
        evidence="ref",
        modified="v1",
        reviewed_at="2026-12-20 09:00:00",
    )


def line(field, amount, posted=START):
    return dict(date=posted, field=field, value=Dec(str(amount)), key="K")


def evaluate(rows, records=(), policies=(POLICY,)):
    return b.evaluate(SCHOOL, Q, records, rows, policies, CENTERS, RULE)


def test_accounting_direction_cancelled_closing_and_cross_scope():
    accounts = {"I": D(root_type="Income"), "E": D(root_type="Expense")}
    origin = D(
        company="A",
        account="I",
        credit="100.50",
        debit=0,
        posting_date=START,
        is_cancelled=0,
        voucher_no="V",
        voucher_type="Journal Entry",
        is_opening="No",
        cost_center="CC",
    )
    entries = [
        origin,
        D(origin, account="E", credit=0, debit="60.25"),
        D(origin, is_cancelled=1),
        D(origin, company="B"),
        D(origin, is_opening="Yes"),
        D(origin, voucher_type="Period Closing Voucher"),
        D(origin, cost_center="other"),
    ]
    periods, _ = b.book.coverage(START, END, SCHOOL["sites"], [POLICY, POLICY], CENTERS)
    result = b.figures(b.entry_rows(entries, accounts, periods, "A"))
    assert result["balance"] == Dec("40.25") and result["income"] == Dec("100.50")


def test_verified_opening_and_period_students():
    previous = date(2026, 11, 1)
    raw = [line("income", 8, previous), line("income", 100), line("expense", 75)]
    rec = [
        evidence(b.OPENING, 12, previous),
        evidence(b.PEOPLE, 5),
        evidence(b.OPENING, 900, state=b.PENDING),
    ]
    r = evaluate(raw, rec)
    assert r["opening"] == 20 and r["balance"] == 25 and r["closing"] == 45
    assert r["per_income"] == 20 and r["per_expense"] == 15 and r["per_balance"] == 5
    assert r["rate"] == 25 and "结余率超限" in r["flags"]
    r = evaluate(raw, rec, [D(POLICY, from_date=START)])
    assert r["opening"] is None and r["closing"] is None and r["balance"] == 25
    assert evaluate(raw, [evidence(b.PEOPLE, 40, previous)])["people"] is None
    assert evaluate(raw, [evidence(b.OPENING, 0)])["opening"] == 0


def test_data_gaps_never_become_zero_or_false_full_coverage():
    missing = evaluate([], [], [D(POLICY, cost_center="")])
    assert not missing["reported"] and missing["balance"] is None
    assert (
        missing["income"] is None
        and missing["closing"] is None
        and missing["issues_text"]
    )
    ok = evaluate([line("income", 100), line("expense", 90)], [evidence(b.OPENING, 0)])
    totals = b.summary([ok, missing])
    assert (
        totals["covered"] == 1 and totals["balance"] == 10 and totals["closing"] is None
    )
    other = evaluate(
        [line("income", 50), line("expense", 75)], [evidence(b.OPENING, 10)]
    )
    assert b.summary([ok, other])["rate"] == -10
    partial = evaluate([line("income", 40)], [], [D(POLICY, to_date=START)])
    assert (
        partial["income"] == 40
        and not partial["reported"]
        and partial["balance"] is None
    )
    assert b.figures([line("income", 0)])["rate"] is None


def test_streak_requires_complete_months_and_trend_carries_balances():
    oct_day = date(2026, 10, 10)
    nov_day = date(2026, 11, 5)
    rows = [line("expense", 4, oct_day), line("expense", 6, nov_day), line("income", 3)]
    r = evaluate(rows)
    assert "连续2个月赤字" in r["flags"]
    assert "连续2个月赤字" not in evaluate(rows[1:])["flags"]
    series = b.monthly(rows, oct_day, END, Dec(40))
    assert [m["closing"] for m in series] == [36, 30, 33]
    assert all(x["closing"] is None for x in b.monthly(rows, oct_day, END, None))


def test_rights_version_and_two_person_check():
    def rights(role, actions):
        return directory._rights(
            role,
            D(assigned_role=role, jurisdiction="", actions="read," + actions),
            None,
        )

    assert rights(
        "监管检查员", "meal_balance,balance_basis,balance_export,balance_rule"
    ) == ["read", "meal_balance"]
    assert rights("集团管理员", "balance_export,balance_rule") == ["read"]
    assert rights("集团管理员", "meal_balance,balance_rule") == ["read", "meal_balance"]
    with pytest.raises(frappe.PermissionError):
        basis.save_rule({"A": dict(SCHOOL, rule=False)}, "x", 2, 10)
    with patch.object(basis, "rules", return_value={"A": RULE}):
        with pytest.raises(frappe.ValidationError):
            basis.save_rule({"A": SCHOOL}, "old", 2, 10)
    pending = evidence(b.PEOPLE, 42, state=b.PENDING)
    pending.owner = frappe.session.user
    with patch.object(basis, "evidence", return_value=[pending]):
        with pytest.raises(frappe.PermissionError):
            basis.review(SCHOOL, Q, pending.name, "v1", b.VERIFIED)
        with pytest.raises(frappe.ValidationError):
            basis.propose(SCHOOL, Q, b.PEOPLE, 7, "R01")
        pending.owner = "other"
        pending.save = lambda **kwargs: None
        with (
            patch.object(frappe, "get_doc", return_value=pending),
            patch.object(directory, "_event") as event,
        ):
            assert basis.review(SCHOOL, Q, pending.name, "v1", b.VERIFIED) == b.VERIFIED
            assert pending.reviewer == frappe.session.user and event.called


def test_basis_and_alert_values():
    assert basis.validated(b.OPENING, "-15.5") == "-15.50"
    for kind, value in [
        (b.OPENING, "NaN"),
        (b.OPENING, "12.345"),
        (b.PEOPLE, "0"),
        (b.PEOPLE, "2.5"),
    ]:
        with pytest.raises(frappe.ValidationError):
            basis.validated(kind, value)
    for month, rate in [(1, ""), (2, "120"), (2, "0"), (2, "NaN")]:
        with pytest.raises(frappe.ValidationError):
            basis.rule_values(month, rate)
    assert basis.rule_values(2, "") == (2, "")


def test_report_scope_export_and_privacy():
    school = dict(
        SCHOOL,
        detail=False,
        expense_detail=False,
        receipts=False,
        payments=False,
        basis=False,
    )
    rows = [line("income", 100), line("expense", 25)]
    with (
        patch.object(api.funds, "scope", return_value=({"A": school}, [])),
        patch.object(api.funds, "_terms", return_value=[]),
        patch.object(api, "today", return_value=str(END)),
        patch.object(api.basis, "rules", return_value={"A": RULE}),
        patch.object(api.basis, "evidence", return_value=[evidence(b.OPENING, 3)]),
        patch.object(api, "_ledger", return_value=rows),
        patch.object(api.sources, "policy_records", return_value=([POLICY], CENTERS)),
        patch.object(api.sources, "load", return_value=([], [])),
        patch.object(api.expenses, "load", return_value=([], [])),
        patch.object(api.flow, "_configured", return_value=False),
    ):
        d = api.dashboard(FILTER)
        assert (
            d["summary"]["balance"] == 75
            and d["summary"]["closing"] == 78
            and d["structure"]
        )
        detail = api.detail("A", FILTER)
        assert (
            not detail["links"]
            and detail["stock"] is None
            and detail["ai"] is None
            and not detail["basis_records"]
        )
        _, report = api._projection(SCHOOL, Q, detail)
        assert SCHOOL["title"] not in str(report["facts"]) and "ref" not in str(
            report["facts"]
        )
        assert "膳食经费收支平衡专报" in api.download(FILTER)
        school["export"] = False
        with pytest.raises(frappe.PermissionError):
            api.download(FILTER)
        with pytest.raises(frappe.PermissionError):
            api.detail("B", FILTER)
        with pytest.raises(frappe.ValidationError):
            api.analyze("A", "stale", "", FILTER)
        with pytest.raises(frappe.ValidationError):
            api.dashboard(dict(FILTER, end=str(END + timedelta(days=1))))


def test_real_dashboard_schema():
    with patch.object(api.board, "_scope", return_value=("系统管理员", None)):
        d = api.dashboard()
        assert "covered" in d["summary"]
    page = frappe.get_doc("Page", "regional-meal-balance")
    page.load_assets()
    assert "function tjyFinanceUI()" in page.script and "生均经费分析" in page.script
    assert all(frappe.db.table_exists(dt) for dt in (basis.BASIS, basis.RULE))


def test_real_persistence_with_rollback():
    if frappe.local.site != "tjy-demo.test":
        pytest.skip("Only exercise test records on the disposable CI site")
    frappe.db.savepoint("tjy_meal_balance")
    try:
        company = frappe.db.get_value(
            "Company", {"is_group": 0}, ["name", "default_currency"], as_dict=True
        )
        assert company
        school = dict(SCHOOL, id=company.name, currency=company.default_currency)
        selected = {company.name: school}
        token = basis.version(basis.rules(selected))
        assert basis.save_rule(selected, token, 3, "5.5") == 1
        assert basis.rules(selected)[company.name]["limit"] == Dec("5.50")
        name = basis.propose(school, Q, b.OPENING, "-12.50", "TEST-01")
        row = next(r for r in basis.evidence(school, Q) if r.name == name)
        assert row.state == b.PENDING
        with pytest.raises(frappe.PermissionError):
            basis.review(school, Q, name, str(row.modified), b.VERIFIED)
        frappe.db.set_value(
            basis.BASIS, name, "owner", "other-test-user", update_modified=False
        )
        assert (
            basis.review(school, Q, name, str(row.modified), b.VERIFIED) == b.VERIFIED
        )
        approved = b.latest(basis.evidence(school, Q), b.OPENING, START, END)
        assert approved.name == name
    finally:
        frappe.db.rollback(save_point="tjy_meal_balance")
