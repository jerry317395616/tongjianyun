"""Assertions for native canteen stock, temporal cut-offs and school grant isolation."""

from datetime import date, timedelta
from decimal import Decimal
from unittest.mock import patch

import frappe
import pytest

from tongjianyun.tongjianyun_supervision import (
    directory,
)
from tongjianyun.tongjianyun_supervision import (
    regional_stock_funds as api,
)
from tongjianyun.tongjianyun_supervision import (
    stock_fund_book as book,
)
from tongjianyun.tongjianyun_supervision import (
    stock_fund_sources as src,
)

D = frappe._dict
START = date(2026, 12, 1)
END = date(2026, 12, 20)
Q = dict(start=str(START), end=str(END))
A = dict(
    id="A",
    title="甲校",
    sites={"C": "中心食堂"},
    areas=["01"],
    detail=True,
    export=True,
    currency="CNY",
)
B = dict(A, id="B", title="乙校", detail=False, export=False)
RICE = D(name="rice", item_name="大米", item_group="谷类", stock_uom="千克")
RAW = dict(warehouse="W1", site="C", canteen="中心食堂", kind="原料仓")
KITCHEN = dict(RAW, warehouse="W2", kind="厨房仓")
OPEN = D(
    posting_date=START - timedelta(days=40),
    qty_after_transaction=20,
    stock_value=100,
    valuation_rate=5,
    last_move=None,
)


def movement(no, qty, delta, after, cost, kind="Stock Entry", warehouse="W1", rate=5):
    return D(
        warehouse=warehouse,
        item_code="rice",
        posting_date=END,
        posting_time="08:30:00",
        voucher_type=kind,
        voucher_no=no,
        actual_qty=qty,
        stock_value_difference=delta,
        qty_after_transaction=after,
        stock_value=cost,
        valuation_rate=rate,
    )


def lot(qty, offset):
    return dict(
        number="LOT", qty=Decimal(qty), expiry=str(END + timedelta(days=offset))
    )


def sample():
    raw = [
        movement("PUR", 10, 50, 30, 150, "Purchase Receipt"),
        movement("RETURN", -2, -10, 28, 140, "Purchase Receipt"),
        movement("T", -8, -40, 20, 100),
    ]
    kitchen = [
        movement("T", 8, 40, 8, 40, warehouse="W2"),
        movement("L", -1, -5, 7, 35, warehouse="W2"),
        movement("U", -3, -15, 4, 20, warehouse="W2"),
    ]
    stocks = {
        "T": D(purpose="Material Transfer"),
        "L": D(purpose="Material Issue", custom_meal_action="损耗"),
        "U": D(purpose="Material Issue", custom_meal_action="耗用"),
    }
    pairs = book.paired(raw + kitchen, stocks)
    return [
        book.project(
            "A",
            RAW,
            RICE,
            OPEN,
            raw,
            stocks,
            pairs,
            [lot(12, 10), lot(8, 5)],
            START,
            END,
            7,
        ),
        book.project(
            "A",
            KITCHEN,
            RICE,
            None,
            kitchen,
            stocks,
            pairs,
            [lot(1, -1), lot(3, 9)],
            START,
            END,
            7,
        ),
    ]


def test_balances_transfer_loss_and_expiry():
    rows = sample()
    totals = book.total(rows, 20)
    assert (
        totals["opening"],
        totals["inbound"],
        totals["outbound"],
        totals["closing"],
    ) == (100, 50, 30, 120)
    assert totals["variance"] == totals["transfer"] == 0
    assert rows[0]["transfer"] == -40 and rows[1]["transfer"] == 40
    assert rows[0]["history"][1]["label"] == "采购退货"
    assert totals["used"] == 15 and totals["loss"] == 5
    assert totals["expiring"] == 40 and totals["expired"] == 5
    assert totals["turnover"] == Decimal(15) / 110
    assert totals["foods"] == 1 and totals["records"] == 2
    for grain in ("day", "week", "month"):
        trend = book.series(rows, START, END, grain)
        assert trend[0]["opening"] == 100 and trend[-1]["closing"] == 120
        assert sum(x["loss"] for x in trend) == 5


def test_revaluation_reconciliation_and_mismatch():
    rows = [
        movement("REVAL", 0, 20, 20, 120, rate=6),
        movement("COUNT", 0, -6, 19, 114, "Stock Reconciliation", rate=6),
    ]
    result = book.project(
        "A", RAW, RICE, OPEN, rows, {}, set(), [lot(19, 8)], START, END, 7
    )
    assert (
        result["adjustment"] == 14
        and result["outbound"] == 0
        and result["variance"] == 0
    )
    assert result["history"][-1]["qty"] == -1 and "盘亏" in result["flags"]
    rows[-1].stock_value = 120
    result = book.project(
        "A", RAW, RICE, OPEN, rows, {}, set(), [lot(20, 8)], START, END, 7
    )
    assert (
        result["variance"] == 6
        and result["closing"] == 120
        and result["turnover"] is None
    )
    assert set(result["flags"]) >= {"估值异常", "金额不平", "批次账存不符"}
    assert result["expiring"] is None and result["lots"][0]["estimate"] is None


def test_aged_negative_missing_and_zero_are_distinct():
    assert book.total([], 10)["closing"] is None
    assert book.total([], 10, seen=True)["closing"] == 0
    assert not book.series([], START, END, "day")
    assert book.series([], START, END, "month", seen=True)[0]["closing"] == 0
    existing = book.project("A", RAW, RICE, OPEN, [], {}, set(), [], START, END, 7)
    assert (
        existing["closing"] == 100
        and existing["expired"] is None
        and "长期未动" in existing["flags"]
    )
    negative = book.project(
        "A",
        RAW,
        RICE,
        None,
        [movement("OUT", -1, -5, -1, -5)],
        {},
        set(),
        [],
        START,
        END,
        7,
    )
    assert "负库存" in negative["flags"]
    zero = book.project(
        "A",
        RAW,
        RICE,
        None,
        [movement("FREE", 1, 0, 1, 0, rate=0)],
        {},
        set(),
        [lot(1, 2)],
        START,
        END,
        7,
    )
    assert "零成本" in zero["flags"] and zero["expiring"] is None
    assert book.total([negative, existing], 20)["turnover"] is None


def test_mapping_excludes_foreign_invalid_and_duplicate_warehouses():
    sites = [
        D(
            company="A",
            name="C",
            raw_warehouse="duplicate",
            kitchen_warehouse="W2",
            quarantine_warehouse="Z",
        ),
        D(company="A", name="C2", raw_warehouse="duplicate", kitchen_warehouse="W4"),
    ]
    stores = [D(name=w, company="A") for w in ("duplicate", "W2", "W4")] + [
        D(name="Z", company="B")
    ]
    with (
        patch.object(src.board, "_rows", return_value=sites),
        patch.object(src.src, "indexed", return_value=stores),
    ):
        mapping, issues = src.warehouses(dict(A, sites={"C": "食堂", "C2": "食堂二"}))
        assert issues and set(mapping) == {"W2", "W4"}


def test_sensitive_grants_require_summary():
    def rights(role, actions):
        return directory._rights(
            role,
            D(assigned_role=role, jurisdiction="", actions="read," + actions),
            None,
        )

    assert rights("集团管理员", "stock_detail,stock_export") == ["read"]
    assert rights("集团管理员", "stock_funds,stock_export") == ["read", "stock_funds"]
    assert rights("监管检查员", "stock_funds,stock_detail,stock_export") == [
        "read",
        "stock_funds",
    ]


def test_school_isolation_filtering_exports_and_date_cutoff():
    rows = sample()
    private = dict(
        rows[0],
        company="B",
        key="secret",
        food="private",
        warehouse="private",
        history=[],
    )

    def fake(school, *args):
        return (rows if school["id"] == "A" else [private]), [], True

    with (
        patch.object(api, "today", return_value=str(END)),
        patch.object(api.funds, "scope", return_value=({"A": A, "B": B}, [])),
        patch.object(api.funds, "_terms", return_value=[]),
        patch.object(api.board, "_enrollment"),
        patch.object(api.sources, "load", side_effect=fake),
    ):
        result = api.dashboard(Q)
        assert (
            result["total"] == 2
            and result["detailed"] == 1
            and not result["can_export"]
        )
        assert "private" not in str(result) and "secret" not in str(result)
        assert (
            "history" not in result["records"][0] and "lots" not in result["records"][0]
        )
        assert api.dashboard(dict(Q, exception="过期"))["total"] == 1
        assert api.dashboard(dict(Q, warehouse="W1"))["total"] == 1
        assert api.dashboard({"current": "1"})["filters"].end == END
        assert api.detail("A", rows[0]["key"], Q)["total"] == 3
        rows[0]["history"] = rows[0]["history"] * 17
        assert len(api.detail("A", rows[0]["key"], Q, page=2)["history"]) == 1
        for school in ("A", "B", "Z"):
            with pytest.raises(frappe.PermissionError):
                api.detail(school, "secret", Q)
        with pytest.raises(frappe.PermissionError):
            api.download(Q)
        with pytest.raises(frappe.ValidationError):
            api.dashboard(dict(Q, end=str(END + timedelta(days=1))))
        assert "大米" in api.download(dict(Q, company="A"))
        assert "private" not in api.download(dict(Q, company="A"), "summary")


def test_real_schema_and_page():
    with patch.object(api.board, "_scope", return_value=("系统管理员", None)):
        data = api.dashboard()
        assert "summary" in data and "timeline" in data
    opening, lines = src.ledger("unavailable-test", {"test-store": {}}, START, END)
    assert not opening and not lines
    page = frappe.get_doc("Page", "regional-stock-funds")
    page.load_assets()
    assert "function tjyFinanceUI()" in page.script and "库存周转分析" in page.script
