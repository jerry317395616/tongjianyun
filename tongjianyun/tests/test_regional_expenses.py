"""Regional school expense isolation, cash attribution and read-only page tests."""

from datetime import date, timedelta
from decimal import Decimal
from unittest.mock import patch

import frappe
import pytest

from tongjianyun.canteen_ops import common as c
from tongjianyun.tongjianyun_supervision import (
    directory,
    fund_sources,
)
from tongjianyun.tongjianyun_supervision import (
    expense_sources as src,
)
from tongjianyun.tongjianyun_supervision import (
    fund_book as b,
)
from tongjianyun.tongjianyun_supervision import (
    regional_expenses as api,
)

D = frappe._dict
DAY = date(2026, 12, 19)
FIRST = date(2026, 12, 1)
CC = "膳食成本"
RULE = D(
    company="A", canteen="C", cost_center=CC, from_date=date(2025, 1, 1), to_date=DAY
)
A = dict(
    id="A",
    title="甲校",
    sites={"C": "第一食堂"},
    areas=["01"],
    detail=True,
    proof=True,
    export=True,
    currency="CNY",
)
B = dict(A, id="B", title="乙校", detail=False, proof=False, export=False)
Q = dict(start=str(FIRST), end=str(DAY))


def entry(kind, no, account, dr, cr, center=CC):
    return D(
        company="A",
        cost_center=center,
        posting_date=DAY,
        account=account,
        voucher_type=kind,
        voucher_no=no,
        debit=dr,
        credit=cr,
        is_cancelled=0,
    )


def example():
    bill = D(
        name="PI",
        company="A",
        cost_center=None,
        supplier="V",
        supplier_name="蔬菜供应商",
        posting_date=DAY,
        due_date=FIRST,
        base_grand_total="100.25",
        outstanding_amount="20.25",
        party_account_currency="CNY",
        bill_no="private-bill",
        docstatus=1,
    )
    pay = D(
        name="P1",
        company="A",
        cost_center="",
        party_type="Supplier",
        party="V",
        party_name=bill.supplier_name,
        payment_type="Pay",
        base_paid_amount=80,
        posting_date=DAY,
        paid_from="bank",
        reference_no="private-id",
        clearance_date=DAY,
        docstatus=1,
    )
    return {
        "Account": [
            D(
                name=key,
                company="A",
                account_name=label,
                root_type=root,
                account_type=kind,
                is_group=0,
            )
            for key, label, root, kind in [
                ("expense", "材料费", "Expense", ""),
                ("bank", "private-bank", "Asset", "Bank"),
                ("payable", "应付账款", "Liability", "Payable"),
                ("inventory", "存货", "Asset", "Stock"),
                ("gas", "燃气费", "Expense", ""),
            ]
        ],
        "GL Entry": [
            entry(src.INVOICE, "PI", "expense", "100.25", 0),
            entry(src.INVOICE, "PI", "payable", 0, "100.25"),
            entry(b.PAY, "P1", "bank", 0, 80, ""),
            entry(b.PAY, "P2", "bank", 5, 0, ""),
            entry(b.JOURNAL, "J", "gas", 6, 0),
            entry(b.JOURNAL, "J", "bank", 0, 6),
            entry(b.JOURNAL, "OUT", "expense", 3333, 0, "office"),
            D(entry(b.JOURNAL, "REV", "expense", 4444, 0), is_cancelled=1),
            D(entry(b.JOURNAL, "OTHER", "expense", 5555, 0), company="B"),
        ],
        src.INVOICE: [bill],
        "Purchase Invoice Item": [
            D(
                parent="PI",
                cost_center=CC,
                purchase_order="PO",
                purchase_receipt="PR",
                pr_detail="PRI",
                expense_account="材料费",
            )
        ],
        b.PAY: [
            pay,
            D(
                pay,
                name="P2",
                payment_type="Receive",
                paid_to="bank",
                base_received_amount=5,
            ),
        ],
        "Payment Entry Reference": [
            D(parent=x, reference_doctype=src.INVOICE, reference_name="PI")
            for x in ("P1", "P2")
        ],
        src.ORDER: [D(name="PO", company="A", supplier="V", docstatus=1)],
        src.RECEIPT: [D(name="PR", company="A", supplier="V", docstatus=1)],
        c.RECEIVING: [
            D(name="AC", company="A", canteen="C", purchase_receipt="PR", docstatus=1)
        ],
        src.STATEMENT_ITEM: [
            D(
                parent="ST",
                purchase_invoice="PI",
                purchase_receipt="PR",
                receipt_item="PRI",
                docstatus=1,
            )
        ],
        c.STATEMENT: [
            D(name="ST", company="A", supplier="V", canteen="C", docstatus=1)
        ],
        c.VOUCHER: [
            D(
                name="FR",
                company="A",
                canteen="C",
                journal_entry="J",
                posting_date=DAY,
                docstatus=1,
            )
        ],
    }


def project(data):
    def fake(dt, filters, fields):
        rows = data.get(dt, [])
        for name, value in filters.items():
            if name in ("parenttype", "parentfield"):
                continue
            if isinstance(value, tuple):
                op, values = value
                if op == "in":
                    rows = [r for r in rows if r[name] in values]
                elif op == "between":
                    rows = [r for r in rows if values[0] <= r[name] <= values[1]]
            else:
                rows = [r for r in rows if r.get(name) == value]
        return rows

    with patch.object(fund_sources, "query", side_effect=fake):
        return src.load(A, FIRST, DAY, DAY, [RULE, RULE], {CC})


def test_cash_is_not_a_second_expense():
    rows, issues = project(example())
    assert not issues and len(rows) == 4
    totals = src.summarize(rows)
    assert totals["expense"] == Decimal("106.25")
    assert totals["paid"] == 86 and totals["returned"] == 5 and totals["net"] == 81
    assert totals["billed"] == Decimal("100.25") and totals["open"] == Decimal("20.25")
    assert totals["issues"] == 1
    mapping = {r["number"]: r for r in rows}
    assert mapping["PI"]["flags"] == ["逾期未付"]
    assert mapping["P1"]["category"] == src.FOOD
    assert mapping["P1"]["chain"] == dict(
        orders=["PO"],
        receipts=["PR"],
        checks=["AC"],
        statements=["ST"],
        invoices=["PI"],
        payments=["P1", "P2"],
    )
    assert mapping["J"]["chain"]["requests"] == ["FR"]
    assert mapping["J"]["category"] == src.UTILITIES
    assert "private-" not in str(rows)


def test_inventory_and_prior_invoice():
    data = example()
    data["GL Entry"][0].account = "inventory"
    rows, _ = project(data)
    assert src.summarize(rows)["expense"] == 6
    data[src.INVOICE][0].posting_date = FIRST - timedelta(days=1)
    data["GL Entry"] = data["GL Entry"][2:]
    rows, _ = project(data)
    assert src.summarize(rows)["billed"] is None
    assert src.summarize(rows)["paid"] == 86


def test_mixed_centers_and_mismatched_supplier():
    data = example()
    data["Purchase Invoice Item"].append(
        D(data["Purchase Invoice Item"][0], cost_center="office")
    )
    rows, issues = project(data)
    assert (
        issues
        and src.summarize(rows)["billed"] is None
        and src.summarize(rows)["paid"] == 6
    )
    data = example()
    data[b.PAY][0].party = "unexpected"
    data[src.ORDER][0].supplier = "other"
    data[c.STATEMENT][0].company = "B"
    rows, _ = project(data)
    assert src.summarize(rows)["paid"] == 6
    assert not any("orders" in r["chain"] or "statements" in r["chain"] for r in rows)
    data = example()
    data["Payment Entry Reference"].append(
        D(parent="P1", reference_doctype=src.INVOICE, reference_name="forbidden")
    )
    rows, issues = project(data)
    assert issues and src.summarize(rows)["paid"] == 6


def test_duplicate_overpayment_missing_and_foreign():
    data = example()
    data[src.INVOICE][0].party_account_currency = "USD"
    for name, amount in [("P3", 80), ("P4", 115), ("P5", None)]:
        data[b.PAY].append(D(data[b.PAY][0], name=name, clearance_date=None))
        data["Payment Entry Reference"].append(
            D(data["Payment Entry Reference"][0], parent=name)
        )
        if amount:
            data["GL Entry"].append(entry(b.PAY, name, "bank", 0, amount, ""))
    rows, _ = project(data)
    flags = {r["number"]: r["flags"] for r in rows}
    assert "疑似超额付款" in flags["P1"]
    assert "疑似重复付款" in flags["P1"] and "疑似重复付款" in flags["P3"]
    assert "疑似超额付款" in flags["P4"] and "单据与付款金额不符" in flags["P4"]
    assert "缺少收付款分录" in flags["P5"] and "银行未勾兑" in flags["P3"]
    assert src.summarize(rows)["open"] is None and "应付币种或余额待核对" in flags["PI"]


def test_spending_grants_are_independent():
    def rights(role, actions):
        return directory._rights(
            role,
            D(assigned_role=role, jurisdiction="", actions="read," + actions),
            None,
        )

    assert rights(
        "监管检查员", "expenses,expense_detail,expense_proof,expense_export"
    ) == ["read", "expenses"]
    assert rights("集团管理员", "expense_detail,expense_proof,expense_export") == [
        "read"
    ]
    assert rights("集团管理员", "funds,fund_detail,fund_export,expense_export") == [
        "read",
        "funds",
        "fund_detail",
        "fund_export",
    ]


def test_filters_proof_export_and_company_isolation():
    rows, _ = project(example())
    private = dict(rows[0], company="B", number="forbidden", key="private")

    def fake(q, schools, now, compare=False):
        data = [r for r in [*rows, private] if r["company"] in schools]
        return data, [
            dict(
                id=k,
                title=k,
                issues_text=[],
                previous=10,
                year_ago=100,
                **src.summarize(r for r in data if r["company"] == k),
            )
            for k in schools
        ]

    with (
        patch.object(
            api.funds, "scope", return_value=({"A": dict(A, proof=False), "B": B}, [])
        ),
        patch.object(api.funds, "_terms", return_value=[]),
        patch.object(api, "_collect", side_effect=fake),
    ):
        d = api.dashboard(Q)
        assert d["total"] == 4 and not d["can_export"]
        assert "forbidden" not in str(d) and "gl" not in d["records"][0]
        assert api.dashboard(dict(Q, exception="全部异常"))["total"] == 1
        assert api.dashboard(dict(Q, category=src.FOOD))["total"] == 3
        assert "gl" not in api.detail(rows[0]["key"], "A", Q)
        for company in ("A", "B", "Z"):
            with pytest.raises(frappe.PermissionError):
                api.detail("private", company, Q)
        with pytest.raises(frappe.PermissionError):
            api.download(Q)
        assert "蔬菜供应商" in api.download(dict(Q, company="A", search="P1"))
        assert "forbidden" not in api.download(dict(Q, company="A"), "summary")
    assert api._public(rows[0], detail=True, proof=True)["gl"]


def test_no_cost_center_or_expense_means_missing():
    rows, issues = src.load(A, FIRST, DAY, DAY, [D(RULE, cost_center="")], {CC})
    assert not rows and b.GAP in issues[0] and src.summarize(rows)["expense"] is None


def test_real_dashboard_schema_and_page_scripts():
    with patch.object(api.board, "_scope", return_value=("系统管理员", None)):
        result = api.dashboard(Q)
        assert len(result["timeline"]) == 19
    rows, issues = src.load(
        dict(A, id="nonexistent-expense-test"), FIRST, DAY, DAY, [RULE], {CC}
    )
    assert not rows and not issues
    for key in ("regional-funds", "regional-expenses"):
        page = frappe.get_doc("Page", key)
        page.load_assets()
        assert (
            "function tjyFinanceUI()" in page.script and "{% include" not in page.script
        )
