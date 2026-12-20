"""Online settlements: from independent review to regional totals and disclosure."""

from datetime import date
from decimal import Decimal as Dec
from unittest.mock import patch

import frappe
import pytest
from frappe.utils import getdate, today

from tongjianyun.canteen_ops import meal_settlement as app
from tongjianyun.tongjianyun_supervision import directory, fund_sources as src
from tongjianyun.tongjianyun_supervision import (
    regional_settlements as api,
    settlement_book as b,
)

D = frappe._dict
NOW = date(2026, 12, 20)
Q = dict(start="2026-12-01", end="2026-12-20")
S = dict(
    id="A",
    title="甲校",
    currency="CNY",
    sites={"K": "第一食堂"},
    areas=[],
    detail=True,
    proof=True,
    export=True,
)
REQ = D(
    name="JS-1",
    invoice_id="I1",
    statement_id="R1",
    company="A",
    canteen="K",
    supplier="s1",
    currency="CNY",
    applied_on=NOW,
    creation="2026-12-20 09:12",
    state="已通过",
    reviewed_at="2026-12-20 10:00",
    amount_text="100",
    baseline_paid="10",
)
INV = D(
    name="I1",
    supplier="s1",
    company="A",
    currency="CNY",
    docstatus=1,
    is_return=0,
    outstanding_amount=60,
    on_hold=0,
    due_date="2026-12-19",
)
PAY = dict(
    number="P1", amount=Dec("50"), bank=True, cash=False, duplicate=False, cleared=""
)


def test_partial_prior_and_non_cash_difference():
    row = b.project(REQ, INV, True, [PAY], NOW)
    assert (row["stage"], row["paid"], row["pending"]) == ("部分结算", 40, 60)
    assert set(row["flags"]) == {"银行未勾兑", "逾期未结算"}
    changed = b.project(REQ, D(INV, outstanding_amount=0), True, [PAY], NOW)
    assert (
        changed["stage"] == "待核对"
        and "账款差异" in changed["flags"]
        and changed["amount"] is None
    )
    complete = b.project(
        REQ,
        D(INV, outstanding_amount=0),
        True,
        [dict(PAY, amount=110, cleared=str(NOW))],
        NOW,
    )
    assert (
        complete["stage"] == "已结算"
        and complete["bank"] == "银行已勾兑"
        and not complete["flags"]
    )
    excess = b.project(REQ, INV, True, [dict(PAY, amount=120)], NOW)
    assert "疑似超额付款" in excess["flags"]
    for invoice in (
        None,
        D(INV, docstatus=2),
        D(INV, currency="USD"),
        D(INV, supplier="other"),
    ):
        assert b.project(REQ, invoice, True, [PAY], NOW)["amount"] is None


def test_reviewed_and_returned_rows_are_not_double_counted():
    row = b.project(REQ, INV, True, [PAY], NOW)
    waiting = b.project(
        D(REQ, state="待审核", baseline_paid="0"),
        D(INV, outstanding_amount=100),
        True,
        [],
        NOW,
    )
    rows = [row, waiting] + [
        b.project(D(REQ, state=x), INV, True, [PAY], NOW) for x in ("已驳回", "已撤回")
    ]
    totals = b.summary(rows)
    assert (
        totals["amount"] == 200 and totals["rate"] == 20 and totals["reviewing"] == 100
    )
    assert totals["paid"] + totals["pending"] + totals["reviewing"] == totals["amount"]
    assert b.summary([])["rate"] is None and totals["closed"] == 2
    assert b.supplier_totals(rows)[0]["valid"] == 2
    for grain in ("week", "month", "day"):
        timeline = b.timeline(rows, D(start=date(2026, 12, 1), end=NOW, grain=grain))
        assert timeline[-1]["paid"] == 40


def test_payment_references_are_split_per_invoice_and_grouped_per_term():
    pay = D(
        name="p",
        party="s1",
        company="A",
        paid_to_account_currency="CNY",
        paid_from="bank",
        reference_no="123",
        base_paid_amount=120,
        posting_date=NOW,
        clearance_date=NOW,
    )
    rows = {
        app.PAY: [pay, D(pay, name="p2"), D(pay, name="p3", company="B")],
        app.REF: [
            D(parent=p, reference_name=n, allocated_amount=v)
            for p, n, v in [
                ("p", "I1", 15),
                ("p", "I1", 35),
                ("p", "I2", 70),
                ("p2", "I2", 120),
                ("p3", "I2", 12),
            ]
        ],
        "Account": [D(name="bank", company="A", account_type="Bank")],
    }
    with patch.object(src, "indexed", side_effect=lambda dt, *args: rows[dt]):
        refs = b._references(S, {"I1": INV, "I2": INV})
    assert len(refs["I1"]) == 1 and refs["I1"][0]["amount"] == 50
    assert refs["I1"][0]["duplicate"] and refs["I2"][-1] is None
    assert "123" not in str(refs)


def test_application_permissions_and_payment_guard():
    x = D(
        active=D(REQ, state="待审核", owner=frappe.session.user),
        can_apply=True,
        can_review=True,
    )
    assert app._actions(x) == ["撤回"]
    with patch.object(app, "_snapshot", return_value=x):
        with pytest.raises(frappe.PermissionError):
            app.decide("I1", None, "审核通过")
        with pytest.raises(frappe.ValidationError):
            app.decide("I1", "expired", "撤回", "changed")
    x.active.owner = "someone-else"
    assert app._actions(x) == ["审核通过", "驳回"]
    x.blocked = "暂缓付款"
    assert app._actions(x) == ["驳回"]
    app.ensure_authorized(INV, [])
    app.ensure_authorized(INV, [REQ], 60)
    for req in (
        D(REQ, state="已驳回"),
        D(REQ, state="待审核"),
        D(REQ, state="已撤回"),
        D(REQ, company="B"),
    ):
        with pytest.raises(frappe.ValidationError):
            app.ensure_authorized(INV, [req], 10)
    with pytest.raises(frappe.ValidationError):
        app.ensure_authorized(INV, [REQ], 61)
    with pytest.raises(frappe.ValidationError):
        app.ensure_authorized(D(INV, on_hold=1), [REQ], 1)


def test_grants_depend_on_summary_and_detail():
    def rights(role, actions):
        return directory._rights(
            role,
            D(assigned_role=role, jurisdiction="", actions="read," + actions),
            None,
        )

    assert rights(
        "监管检查员", "settlements,settle_detail,settle_export,settle_proof"
    ) == ["read", "settlements"]
    assert rights("集团管理员", "settle_detail,settle_proof,settle_export") == ["read"]
    assert rights("集团管理员", "settlements,settle_export") == ["read", "settlements"]


def test_mixed_school_permissions_search_and_download():
    schools = {
        "A": dict(S, proof=False),
        "B": dict(S, id="B", title="乙校", detail=False, proof=False, export=False),
    }

    def load(s, *args, **kwargs):
        record = b.project(REQ, INV, True, [PAY], NOW)
        return [
            dict(
                record,
                canteen="食堂",
                company=s["id"],
                supplier="隐藏" if s["id"] == "B" else "=甲供货商",
            )
        ]

    with (
        patch.object(api.funds, "scope", return_value=(schools, [])),
        patch.object(api, "today", return_value=str(NOW)),
        patch.object(api.funds, "_terms", return_value=[]),
        patch.object(b, "load", side_effect=load),
    ):
        d = api.dashboard(Q)
        assert (
            d["total"] == 1 and d["summary"]["amount"] == 200 and "隐藏" not in str(d)
        )
        assert api.dashboard(dict(Q, search="not-in-report"))["total"] == 0
        with pytest.raises(frappe.PermissionError):
            api.download(Q)
        with pytest.raises(frappe.PermissionError):
            api.detail("B", "JS-1", Q)
        with pytest.raises(frappe.PermissionError):
            api.dashboard(dict(Q, company="C"))
        assert "payments" not in api.detail("A", "JS-1", Q)
        schools["A"]["proof"] = True
        assert api.detail("A", "JS-1", Q)["payments"] == [PAY]
        one = dict(Q, company="A")
        csv = api.download(one, "details")
        assert "'=甲供货商" in csv and "P1" not in csv
        for kind in ("by_school", "suppliers", "alerts", "details", "timeline"):
            assert len(api.download(one, kind, "print")) > 1


def test_anonymous_projection_and_explicit_consent():
    row = b.project(REQ, INV, True, [PAY], NOW)
    _, report = api._projection(S, D(Q, currency="CNY"), b.summary([row]))
    assert not any(
        v in str(report["facts"]) for v in ("甲校", "s1", "I1", "JS-1", "R1", "K", "P1")
    )
    with pytest.raises(frappe.ValidationError):
        api.analyze("A", "token", "", Q)


def test_real_schema_and_query_columns():
    from tongjianyun.tongjianyun_supervision import regional_board

    with patch.object(regional_board, "_scope", return_value=("系统管理员", None)):
        assert "summary" in api.dashboard()
    page = frappe.get_doc("Page", "regional-settlements")
    page.load_assets()
    assert "function tjyFinanceUI()" in page.script and "学校结算汇总" in page.script
    assert frappe.db.table_exists(app.DT)
    assert not app.applications(["NO-SUCH-INVOICE"])["NO-SUCH-INVOICE"]
    assert not b._references(S, {"NO-SUCH-INVOICE": INV})
    for dt, fields in [
        (
            app.PAY,
            "party posting_date paid_from paid_to_account_currency mode_of_payment reference_no clearance_date base_paid_amount",
        ),
        (app.REF, "allocated_amount reference_name reference_doctype"),
        (app.c.RECEIVING, "canteen supplier purchase_receipt"),
    ]:
        assert all(frappe.get_meta(dt).has_field(f) for f in fields.split())


def test_real_record_with_independent_approval_and_rollback():
    if frappe.local.site != "tjy-demo.test":
        pytest.skip("Use only the disposable installation")
    frappe.db.savepoint("meal_settle_test")
    try:
        site = frappe.db.get_value(
            app.c.CANTEEN, {"disabled": 0}, ["name", "company"], as_dict=True
        )
        assert site
        currency = frappe.get_cached_value("Company", site.company, "default_currency")
        supplier = frappe.db.get_value("Supplier", {}, "name")
        if not supplier:
            supplier = frappe.new_doc("Supplier")
            supplier.update(
                dict(
                    supplier_name="Settlement Test Supplier",
                    supplier_type="Company",
                    supplier_group=frappe.db.get_value(
                        "Supplier Group", {"is_group": 0}, "name"
                    ),
                )
            )
            supplier.insert(ignore_permissions=True)
            supplier = supplier.name
        snapshot = D(
            company=site.company,
            canteen=site.name,
            supplier=supplier,
            invoice_id="test-tjy-invoice",
            statement_id="test-tjy-statement",
            currency=currency,
            amount_text="100.00",
            baseline_paid="0",
            token="v",
            can_review=True,
            can_apply=True,
        )
        current = getdate(today())
        with patch.object(app, "_snapshot", return_value=snapshot):
            no = app.decide(snapshot.invoice_id, "v", "发起结算")
            snapshot.active = app.applications([snapshot.invoice_id], True)[
                snapshot.invoice_id
            ][0]
            assert snapshot.active.name == no
            with pytest.raises(frappe.PermissionError):
                app.decide(snapshot.invoice_id, "v", "审核通过")
            frappe.db.set_value(
                app.DT, no, "owner", "another-user", update_modified=False
            )
            snapshot.active.owner = "another-user"
            app.decide(snapshot.invoice_id, "v", "审核通过")
            assert frappe.db.get_value(app.DT, no, "state") == "已通过"
            assert (
                b.load(
                    dict(S, id=site.company, currency=currency),
                    D(start=current, end=current, currency=currency),
                    current,
                )[0]["stage"]
                == "待核对"
            )
    finally:
        frappe.db.rollback(save_point="meal_settle_test")


def test_native_payment_boundary_rechecks_amount_and_pending_approval():
    ref = D(
        reference_doctype="Purchase Invoice", reference_name="I1", allocated_amount=30
    )
    payment = D(
        payment_type="Pay",
        party_type="Supplier",
        company="A",
        party="s1",
        name="new",
        references=[ref, ref],
    )
    with (
        patch.object(frappe.db, "table_exists", return_value=True),
        patch.object(frappe.db, "get_value", return_value=INV),
        patch.object(app, "applications", return_value={"I1": [REQ]}) as requests,
        patch.object(frappe.qb, "get_query") as query,
    ):
        query.return_value.run.return_value = [D(allocated_amount=50)]
        app.check_payment(payment)
        requests.assert_called_once_with(["I1"], lock=True)
        query.return_value.run.return_value = [D(allocated_amount=51)]
        with pytest.raises(frappe.ValidationError):
            app.check_payment(payment)
        requests.return_value = {"I1": [D(REQ, state="待审核")]}
        with pytest.raises(frappe.ValidationError):
            app.check_payment(payment)


def test_verified_source_requires_matching_receipt_and_prevents_replay():
    from types import SimpleNamespace

    inv = SimpleNamespace(
        **INV,
        party_account_currency="CNY",
        modified=NOW,
        items=[D(purchase_receipt="receipt", pr_detail="row")],
    )
    statement = SimpleNamespace(
        docstatus=1,
        name="R1",
        company="A",
        supplier="s1",
        canteen="K",
        items=[
            D(purchase_invoice="I1", purchase_receipt="receipt", receipt_item="row")
        ],
    )
    site = D(name="K", company="A")
    mapping = {
        app.finance.INVOICE: inv,
        app.c.STATEMENT: statement,
        app.c.CANTEEN: site,
    }
    with (
        patch.object(app.c, "linked", side_effect=lambda dt, *a, **kw: mapping[dt]),
        patch.object(app, "authority", return_value=(True, False, False)),
        patch.object(frappe, "get_all", return_value=["R1"]),
        patch.object(app, "applications", return_value={"I1": []}),
        patch.object(frappe, "get_cached_value", return_value="CNY"),
        patch.object(frappe.qb, "get_query") as query,
    ):
        query.return_value.run.return_value = []
        result = app.preview("I1")
        assert result["amount"] == "60" and result["actions"] == ["发起结算"]
        inv.outstanding_amount = 40
        with pytest.raises(frappe.ValidationError):
            app.decide("I1", result["token"], "发起结算")
        inv.items[0].pr_detail = "other"
        with pytest.raises(frappe.PermissionError):
            app.preview("I1")
