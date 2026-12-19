"""Verify financial attribution and isolation on the disposable Frappe site."""

from datetime import date, timedelta
from decimal import Decimal
from unittest.mock import patch

import frappe
import pytest

from tongjianyun.tongjianyun_supervision import (
    directory,
)
from tongjianyun.tongjianyun_supervision import (
    fund_book as b,
)
from tongjianyun.tongjianyun_supervision import (
    fund_sources as src,
)
from tongjianyun.tongjianyun_supervision import (
    regional_funds as api,
)

D = frappe._dict
DAY = date(2026, 12, 19)
FIRST = date(2026, 12, 1)
CC = "食堂中心"
SITES = {"X": "第一食堂"}
RULE = D(
    company="A", canteen="X", cost_center=CC, from_date=date(2025, 1, 1), to_date=DAY
)
A = dict(
    id="A",
    title="甲校",
    sites=SITES,
    areas=["22"],
    detail=True,
    export=True,
    currency="CNY",
)
B = dict(A, id="B", title="乙校", detail=False, export=False)
Q = {"start": str(FIRST), "end": str(DAY)}


def test_coverage_and_empty_values():
    assert b.coverage(FIRST, DAY, SITES, [], {CC})[1]
    rows, problems = src.load(A, FIRST, DAY, DAY, [D(RULE, cost_center="")], {CC})
    assert rows == [] and b.GAP in problems[0]
    assert b.summarize(rows)["income"] is None
    spans, issues = b.coverage(FIRST, DAY, SITES, [D(RULE, from_date=DAY)], {CC})
    assert issues and not b.match(spans, CC, FIRST) and b.match(spans, CC, DAY)
    assert not b.coverage(FIRST, DAY, SITES, [RULE], {"other"})[0]


def test_dates_classification_and_ratio():
    assert api.comparisons(date(2024, 2, 1), date(2024, 2, 29)) == [
        (date(2024, 1, 1), date(2024, 1, 31)),
        (date(2023, 2, 1), date(2023, 2, 28)),
    ]
    assert api.comparisons(FIRST, DAY)[0] == (date(2026, 11, 1), date(2026, 11, 19))
    assert b.category(["A · 幼儿伙食费"], "A") == b.MEAL
    assert b.category(["B · 幼儿伙食费"], "A") == b.UNKNOWN
    assert b.category(["伙食费", "学费"], "A") == b.MIXED
    assert b.category(["政府补助"], "A") == b.GRANT
    assert b.ratio(Decimal("2"), Decimal("0")) is None
    assert b.ratio(Decimal("2"), Decimal("1.60")) == 25
    assert b.bucket(DAY, "week") == "2026-12-14"
    assert b.bucket(DAY, "month") == "2026-12"
    assert b.timeline([], DAY, DAY, "day")[0]["received"] is None


def test_role_dependencies_and_scope():
    def rights(role, actions):
        return directory._rights(
            role,
            D(assigned_role=role, jurisdiction="", actions="read," + actions),
            None,
        )

    assert rights("监管检查员", "funds,fund_detail,fund_export") == ["read", "funds"]
    assert rights("集团管理员", "fund_detail,fund_export") == ["read"]
    assert rights("集团管理员", "funds,fund_export") == ["read", "funds"]
    schools = {"A": A, "B": dict(B, currency="USD")}
    assert set(api._query(dict(Q, currency="USD"), schools, DAY)[1]) == {"B"}
    with pytest.raises(frappe.PermissionError):
        api._query(dict(Q, company="Z"), schools, DAY)
    with pytest.raises(frappe.PermissionError):
        api._query(dict(Q, area="33"), schools, DAY)
    with pytest.raises(frappe.ValidationError):
        api._query(dict(Q, start="2024-01-01"), schools, DAY)


def line(typ, no, acct, dr, cr, center=CC):
    return D(
        voucher_type=typ,
        voucher_no=no,
        company="A",
        account=acct,
        cost_center=center,
        posting_date=DAY,
        debit=dr,
        credit=cr,
    )


def fixture():
    base = D(posting_date=DAY, company="A", cost_center=CC, creation=DAY, modified=DAY)
    pay = D(
        base,
        party_type="Student",
        payment_type="Receive",
        reference_no="sensitive",
        cost_center="",
        base_received_amount=80,
        mode_of_payment="转账",
        paid_to="bank",
        paid_from="ar",
        clearance_date=DAY,
    )
    return {
        "Account": [
            D(
                company="A",
                name=account,
                account_name=label,
                root_type=root,
                account_type=kind,
            )
            for account, label, root, kind in [
                ("income", "伙食费", "Income", "Income Account"),
                ("bank", "银行", "Asset", "Bank"),
                ("ar", "应收", "Asset", "Receivable"),
                ("cost", "原材料", "Expense", ""),
            ]
        ],
        "GL Entry": [
            line(b.FEE, "F1", "income", 0, "100.10"),
            line(b.PAY, "R1", "bank", 80, 0, ""),
            line(b.PAY, "R1", "ar", 0, 80),
            line(b.PAY, "P1", "bank", 0, 10, ""),
            line(b.JOURNAL, "J1", "cost", 42, 0),
            line(b.JOURNAL, "J2", "income", 0, 99999, "其他部门"),
            D(line(b.JOURNAL, "J3", "income", 0, 9999), company="B"),
        ],
        b.FEE: [
            D(
                base,
                name="F1",
                due_date=FIRST,
                grand_total="100.10",
                currency="CNY",
                outstanding_amount="20.10",
            )
        ],
        "Fee Component": [D(parent="F1", fees_category="A · 幼儿伙食费")],
        b.PAY: [
            D(pay, name="R1"),
            D(
                pay,
                name="P1",
                payment_type="Pay",
                base_paid_amount=10,
                paid_from="bank",
                paid_to="ar",
            ),
        ],
        "Payment Entry Reference": [
            D(parent=n, reference_doctype=b.FEE, reference_name="F1")
            for n in ["R1", "P1"]
        ],
    }


def project(entries):
    def fake(dt, filters, fields):
        rows = entries.get(dt, [])
        for name, value in filters.items():
            if name in (
                "company",
                "cost_center",
                "docstatus",
                "is_cancelled",
                "posting_date",
                "parenttype",
                "parentfield",
            ):
                continue
            if isinstance(value, tuple) and value[0] == "in":
                rows = [r for r in rows if r.get(name) in value[1]]
        return rows

    with (
        patch.object(src, "query", side_effect=fake),
        patch.object(frappe.db, "table_exists", return_value=True),
    ):
        return src.load(A, FIRST, DAY, DAY, [RULE, RULE], {CC})


def test_income_is_not_sum_of_ledger_bill_and_payment():
    rows, issues = project(fixture())
    assert not issues
    total = b.summarize(rows)
    assert total["income"] == total["billed"] == Decimal("100.10")
    assert total["received"] == 80 and total["refund"] == 10 and total["net"] == 70
    assert total["open"] == Decimal("20.10") and total["balance"] == Decimal("58.10")
    assert total["issues"] == 1 and len(rows) == 4
    bill = next(r for r in rows if r["number"] == "F1")
    assert bill["category"] == b.MEAL and "逾期待收" in bill["flags"]
    assert {r["type"] for r in bill["links"]} == {"收款单", "退款单"}
    assert "sensitive" not in str(rows)
    assert "gl" not in api._public(bill) and api._public(bill, True)["gl"]


def test_prior_period_bills_and_unrelated_references():
    entries = fixture()
    entries[b.FEE][0].posting_date = FIRST - timedelta(days=1)
    entries["GL Entry"] = entries["GL Entry"][1:]
    rows, _ = project(entries)
    assert b.summarize(rows)["billed"] is None and b.summarize(rows)["received"] == 80
    entries["Payment Entry Reference"].append(
        D(parent="R1", reference_doctype=b.SALES, reference_name="other")
    )
    rows, issues = project(entries)
    assert issues and b.summarize(rows)["received"] is None
    assert b.summarize(rows)["refund"] == 10
    assert (
        src._bill_center(
            D(cost_center=CC), [D(cost_center=CC), D(cost_center="office")]
        )
        is None
    )


def test_mismatch_duplicate_and_missing_cash_evidence():
    entries = fixture()
    entries[b.PAY].append(
        D(
            entries[b.PAY][0],
            name="R2",
            cost_center=CC,
            base_received_amount=90,
            clearance_date=None,
        )
    )
    entries["GL Entry"].append(line(b.PAY, "R2", "bank", 80, 0))
    entries[b.PAY].append(D(entries[b.PAY][0], name="R3", cost_center=CC))
    rows, _ = project(entries)
    flags = {r["number"]: r["flags"] for r in rows}
    assert all("疑似重复收款" in flags[n] for n in ["R1", "R2"])
    assert "银行未勾兑" in flags["R2"] and "单据与账面金额不符" in flags["R2"]
    assert "缺少到账凭证" in flags["R3"]


def test_detail_export_and_summary_boundaries():
    rows, _ = project(fixture())
    hidden = dict(rows[0], key="forbidden", company="B", number="private-no")
    summary = [
        dict(
            id=x,
            title=x,
            previous=None,
            year_ago=None,
            issues_text=[],
            **b.summarize(rs),
        )
        for x, rs in [("A", rows), ("B", [hidden])]
    ]
    with (
        patch.object(api, "scope", return_value=({"A": A, "B": B}, [])),
        patch.object(api, "_terms", return_value=[]),
        patch.object(api, "_collect", return_value=(rows + [hidden], summary)),
    ):
        data = api.dashboard(Q)
        assert data["total"] == 3 and not data["can_export"] and data["detailed"] == 1
        assert "private-no" not in str(data)
        assert api.dashboard(dict(Q, exception="全部异常"))["total"] == 1
        with pytest.raises(frappe.PermissionError):
            api.download(Q)
        with pytest.raises(frappe.PermissionError):
            api.detail("forbidden", "B", Q)
        with pytest.raises(frappe.PermissionError):
            api.detail("forbidden", "A", Q)
    with (
        patch.object(api, "scope", return_value=({"A": A}, [])),
        patch.object(api, "_collect", return_value=(rows, summary[:1])),
    ):
        csv = api.download(dict(Q, search="F1"))
        assert "F1" in csv and "R1" not in csv and "sensitive" not in csv
        assert "收支差额" in api.download(Q, "summary")
    assert api._safe(" =1+1").startswith("'") and api._safe(Decimal("-1")) == -1


def test_real_schema_empty_query():
    with patch.object(api.board, "_scope", return_value=("系统管理员", None)):
        result = api.dashboard(Q)
        assert "summary" in result and "timeline" in result
        assert "sites" not in str(result["schools"])
    # Exercise the real finance field list even if no canteen policy is installed.
    with patch.object(src, "policy_records", return_value=([RULE], {CC})):
        rows, issues = src.load(
            dict(A, id="nonexistent-tjy-test-company"), FIRST, DAY, DAY, [RULE], {CC}
        )
        assert rows == [] and issues == []
