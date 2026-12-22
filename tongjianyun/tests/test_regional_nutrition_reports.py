"""Report scopes, arithmetic and a disposable-site filing/publication lifecycle."""

from datetime import date
from decimal import Decimal
from unittest.mock import patch
import base64
import io

import frappe
from openpyxl import load_workbook
import pytest

from tongjianyun.canteen_ops import common as c
from tongjianyun.tongjianyun_supervision import (
    nutrition_book as book,
    regional_nutrition_reports as api,
)


def test_week_and_month_boundaries_and_non_overlapping_quantities():
    now = date(2026, 12, 21)
    q = book.period("week", "", now)
    assert (q.start, q.end, q.closed) == (date(2026, 12, 14), date(2026, 12, 20), True)
    assert book.period("month", "2024-02-03", now).end == date(2024, 2, 29)
    assert not book.period("month", "2026-12-01", now).closed
    with pytest.raises(frappe.ValidationError):
        book.period("week", "2027-01-05", now)
    row = dict(
        opening_qty=2,
        opening=8,
        qty=6,
        closing=24,
        history=[
            dict(kind=k, label=t, qty=Decimal(n), delta=Decimal(4 * n))
            for k, t, n in [
                ("inbound", "采购入库", 10),
                ("outbound", "采购退货", -1),
                ("outbound", "损耗", -1),
                ("outbound", "耗用", -4),
                ("transfer", "调出", -5),
                ("transfer", "调入", 5),
            ]
        ],
    )
    parts = book.flows(row)
    assert parts["purchase"] == [10, 40] and parts["loss"] == [1, 4]
    assert (
        parts["transfer"] == [0, 0]
        and parts["returned"] == [1, 4]
        and parts["used"] == [4, 16]
    )
    assert parts["closing"] == [6, 24]


def test_report_grants_export_and_source_isolation():
    school = dict(id="A", title="A", area="北区", rights={"nr_week"}, local=False)
    with patch.object(api, "scope", return_value={"A": school}):
        for args in (dict(company="B"), dict(kind="month"), dict(view="monthly")):
            with pytest.raises(frappe.PermissionError):
                api.dashboard(args)
        with pytest.raises(frappe.PermissionError):
            api.download({})
        with pytest.raises(frappe.PermissionError):
            api.detail({}, "B")
    item = dict(history=[["secret"]])
    api._expose(dict(items=[item]), school)
    assert not item["history"]
    assert not api.publication("invalid")
    content = api._xlsx([("表", [["字段", "数字"], ["=1+2", Decimal("1.5")]])])
    sheet = load_workbook(io.BytesIO(base64.b64decode(content))).active
    assert sheet["A2"].data_type == "s" and sheet["B2"].value == 1.5


def test_reporting_before_school_registration():
    from tongjianyun.tongjianyun_supervision import regional_nutrition_reports as reports
    school = dict(id="S", title="School", area="A", currency="CNY", rights=set(), registered=date(2026, 12, 22))
    q = frappe._dict(start=date(2026, 11, 1), end=date(2026, 11, 30), now=date(2026, 12, 22), due=date(2026, 12, 5))
    prior = reports._row(school, q, None)
    assert prior["state"] == "建档前" and not prior["late"]
    assert reports.summary([prior], "month")["count"] == 0
    school["registered"] = q.end
    current = reports._row(school, q, None)
    assert current["late"] and reports.summary([prior, current], "month")["missing"] == 1


def test_report_statistics_and_monthly_cash_separation():
    prototype = dict(
        late=False,
        alerts=[],
        values=dict(income="23.15", expense="13.01"),
        currency="CNY",
        state="已审核",
    )
    rows = [
        prototype,
        dict(prototype, state="待审核"),
        dict(prototype, state="已退回", late=True),
        dict(prototype, currency="USD"),
    ]
    stats = api.summary(rows, "month")
    assert (
        stats["rate"] == 75
        and stats["missing"] == stats["late"] == stats["alerts"] == 1
    )
    assert stats["approved"]["CNY"]["values"]["income"] == "23.15"
    assert stats["approved"]["USD"]["count"] == 1
    now = date(2026, 12, 21)
    q = book.period("month", "", now)
    result = dict(
        income=50,
        expense=42,
        balance=8,
        opening=10,
        closing=18,
        people=5,
        per_expense=8.4,
        reported=True,
        flags=[],
        issues_text=[],
    )
    entries = [
        dict(field="income", key="a", value=50),
        dict(field="expense", key="b", value=42),
    ]
    categories = {("income", "a"): "财政补助", ("expense", "b"): "食材采购"}
    with (
        patch.object(book.balance_basis, "rules", return_value={"S": {}}),
        patch.object(
            book.regional_meal_balance,
            "_load",
            return_value=(result, entries, categories),
        ),
        patch.object(book, "service", return_value=(3, 10, [])),
    ):
        notes = []
        values, groups = book.monthly(
            {"id": "S"},
            q,
            now,
            dict(purchase=40, returned=1, used=36, back=1),
            [1],
            notes,
            [],
        )
        assert (
            not notes
            and len(groups) == 2
            and values["per_meal"] == "3.50"
            and values["per_grant"] == "10.00"
        )
        assert values["closing"] == "18.00" and values["purchase"] == "39.00"
        categories["income", "a"] = "教职工餐费"
        book.monthly(
            {"id": "S"},
            q,
            now,
            dict(purchase=40, returned=1, used=36, back=1),
            [1],
            notes,
            [],
        )
        assert any("分账" in note for note in notes)


def test_nutrition_pages_and_readonly_projections():
    for key in ("school", "regional"):
        p = frappe.get_doc("Page", key + "-nutrition-reports")
        p.load_assets()
        assert "月结算公示表" in p.script and "{% include" not in p.script
    assert not any(r.create or r.write for r in frappe.get_meta(api.DT).permissions)
    if frappe.local.site != "tjy-demo.test":
        return
    count = frappe.db.count(api.DT)
    for v in api.VIEWS:
        d = api.dashboard(dict(view=v))
        assert d["filters"]["view"] == v
        if v in ("weekly", "monthly"):
            args = dict(view=v, day=api.today())
            a = api.detail(args, d["schools"][0]["id"])
            assert a["data"]["issues"] and not a["actions"]
    assert frappe.db.count(api.DT) == count


def test_disposable_nutrition_review_and_withdrawal():
    if frappe.local.site != "tjy-demo.test":
        pytest.skip("Isolated CI site only")
    frappe.db.savepoint("nutrition_report_test")
    initial = frappe.session.user
    try:
        co = frappe.db.get_value(c.CANTEEN, {"disabled": 0}, "company")
        s = dict(
            id=co,
            title="学校",
            area="北区",
            currency="CNY",
            local=True,
            lead=True,
            rights={"nr_week", "nr_month", "nr_export"},
            sites={"canteen": "食堂"},
        )
        args = dict(mode="school", kind="month", day="2024-02-03")
        data = dict(
            school=s["title"],
            kind="month",
            start="2024-02-01",
            end="2024-02-29",
            until="2024-02-29",
            currency="CNY",
            values={"income": "80.00"},
            flags=[],
            issues=[],
            items=[],
            groups=[],
            canteens=["食堂"],
        )
        with (
            patch.object(api, "scope", return_value={co: s}),
            patch.object(book, "build", return_value=data),
        ):

            def submit(action, confirm="", note=""):
                row = api.detail(args, co)
                return api.act(
                    args, co, action, row["version"], row["fingerprint"], note, confirm
                )

            submit("提交审核", "exclusive", "专项001")
            with pytest.raises(frappe.PermissionError):
                submit("审核通过", "review")
            frappe.set_user("canteen-reader@example.com")
            data["values"]["income"] = "81.00"
            with pytest.raises(frappe.ValidationError):
                submit("审核通过", "review")
            submit("退回", note="请核对")
            frappe.set_user(initial)
            submit("提交审核", "exclusive", "专项002")
            frappe.set_user("canteen-reader@example.com")
            assert api.dashboard(args)["rows"][0]["revision"] == 2
            assert submit("审核通过", "review")["state"] == "已审核"
            assert not api.detail(args, co)["link"]
            key = submit("确认公示", "public")["link"].split("=")[1]
            p = api.publication(key)
            assert "evidence" not in p and "reviewer" not in p and p["revision"] == 2
            assert submit("撤下更正", note="重新核算")["state"] == "已撤下"
            assert not api.publication(key)
            prior = api.detail(args, co, 1)
            assert not prior["actions"] and prior["data"]["values"]["income"] == "80.00"
    finally:
        frappe.set_user(initial)
        frappe.db.rollback(save_point="nutrition_report_test")


def test_monthly_cohort_only_compares_authorized_same_currency_approved_schools():
    rows = [
        dict(currency=currency, values={"per_meal": cost}, state=state, alerts=[])
        for currency, cost, state in [
            ("CNY", "5", "已审核"),
            ("CNY", "5.2", "已公示"),
            ("CNY", "9", "已审核"),
            ("USD", "25", "已审核"),
            ("CNY", "11", "待审核"),
        ]
    ]
    api.compare_costs(rows)
    assert [len(row["alerts"]) for row in rows] == [0, 0, 1, 0, 0]


def test_stock_specs_and_partial_month_do_not_invent_missing_values():
    co = {"id": "A"}
    q = frappe._dict(start=date(2026, 12, 1), until=date(2026, 12, 5), kind="week")
    source = dict(
        canteen="第一食堂",
        warehouse="原料仓",
        food="白菜",
        code="B",
        unit="kg",
        opening_qty=Decimal(1),
        opening=Decimal(2),
        qty=Decimal(1),
        closing=Decimal(2),
        history=[],
        flags=[],
    )
    with (
        patch.object(
            book.stock_fund_sources, "load", return_value=([source], [], True)
        ),
        patch.object(
            book.food_library,
            "_settings",
            return_value={("A", "B"): frappe._dict(details='{"spec":"散装"}')},
        ),
    ):
        items, _, _, _, seen = book.stock(co, q)
        assert seen and items[0]["spec"] == "散装"
        q.kind = "month"
        items, totals, _, _, seen = book.stock(co, q)
        assert seen and totals["closing"] == 2 and not items
