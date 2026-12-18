"""Permission, effective date, cost and purchase tests for regional food pricing."""

from datetime import date, timedelta
from decimal import Decimal
import json
from types import SimpleNamespace
from unittest.mock import patch

import frappe
import pytest

from tongjianyun.canteen_ops import purchasing
from tongjianyun.tongjianyun_supervision import (
    directory,
    meal_prices,
    pricing_rules as rules,
    regional_pricing as api,
    supply_pricing,
)

D = frappe._dict
DAY = date(2027, 5, 6)
ITEM = dict(code="FOOD", title="大米", unit="Kg", category="谷类", rate="4")
FULL = {
    "A": dict(review=True, write=True, orders=True),
    "B": dict(review=True, write=True, orders=False),
}


def sheet(**kw):
    return D(
        dict(
            name="P1",
            currency="CNY",
            stage="已发布",
            mode=rules.CAP,
            valid_from=DAY,
            valid_to=DAY,
            recipients='["A","B"]',
            owner="maker",
            prices=json.dumps([ITEM]),
            reason="A 和 B",
            history="[]",
            modified="v1",
        )
        | kw
    )


def rule(mode=rules.CAP):
    return dict(
        source="P1", currency="CNY", start=DAY, end=DAY, unit="Kg", rate="4", mode=mode
    )


def order(value=10):
    return SimpleNamespace(
        name="PO-1",
        owner="buyer",
        supplier="S",
        company="A",
        transaction_date=DAY,
        items=[
            D(
                idx=1,
                name="LINE",
                item_code="FOOD",
                item_name="米",
                conversion_factor=2,
                base_net_rate=value,
                stock_uom="Kg",
                stock_qty=10,
            )
        ],
    )


def assess(doc, mode=rules.CAP):
    with (
        patch.object(rules, "index", return_value={"FOOD": [rule(mode)]}),
        patch.object(frappe, "get_cached_value", return_value="CNY"),
    ):
        return rules.assessment(doc)


def test_native_request_remains_inactive_and_checks_scope_and_version():
    frappe.db.savepoint("tjy_pricing_request")
    try:
        school = "test-" + frappe.generate_hash(length=12)
        schools = {
            school: dict(
                id=school,
                write=True,
                review=True,
                currency="CNY",
                areas=[],
                orders=False,
            )
        }
        start = str(frappe.utils.getdate() + timedelta(days=2))
        item = {k: v for k, v in ITEM.items() if k != "rate"}
        payload = dict(
            schools=[school], start=start, end=start, items=[ITEM], reason="单元测试"
        )
        with (
            patch.object(api, "scope", return_value=schools),
            patch.object(api, "catalog", return_value=[item]),
        ):
            with pytest.raises(frappe.PermissionError):
                api.submit(dict(payload, schools=[school, "not-authorized"]))
            name = api.submit(payload)
            doc = next(r for r in api.dashboard()["sheets"] if r["id"] == name)
            assert doc["mode"] == rules.GUIDE and doc["actions"] == ["撤回"]
            day = frappe.utils.getdate(start)
            assert not rules.index(school, day, day)
            with pytest.raises(frappe.PermissionError):
                api.decide(name, doc["version"], "审核通过")
            with pytest.raises(frappe.ValidationError):
                api.decide(name, "stale", "撤回")
            with pytest.raises(frappe.ValidationError):
                api.submit(payload)
            api.decide(name, doc["version"], "撤回")
            assert frappe.db.get_value(rules.SHEET, name, "stage") == "已撤回"
    finally:
        frappe.db.rollback(save_point="tjy_pricing_request")


def test_native_sheet_and_order_snapshot_round_trip():
    # Run on the disposable Frappe test site. Roll back even if the mapping fails.
    frappe.db.savepoint("tjy_regional_rate")
    try:
        school = "test-" + frappe.generate_hash(length=12)
        values = sheet(recipients=json.dumps([school]))
        for key in ("name", "owner", "modified"):
            values.pop(key)
        doc = frappe.get_doc(dict(values, doctype=rules.SHEET)).insert(
            ignore_permissions=True
        )
        rows = rules.index(school, DAY, DAY, lock=True)
        assert rules.match(rows, "FOOD", DAY)["source"] == doc.name
        po = order()
        po.name = "test-" + frappe.generate_hash(length=12)
        po.company = school
        with patch.object(frappe, "get_cached_value", return_value="CNY"):
            entries = rules.assessment(po)
        assert entries[0]["status"] == "超最高限价"
        rules.save_snapshot(po, entries, D(name="test-review"))
        assert rules.frozen(po) == entries
    finally:
        frappe.db.rollback(save_point="tjy_regional_rate")


def test_rights_do_not_follow_guide_or_supplier_grants():
    location = dict(codes=["p", "c", "d"])
    grant = D(
        assigned_role="市级监管员",
        jurisdiction="p/c",
        actions="read,meal_cost,guide_editor,rates,vendors",
    )
    assert "pricing" not in directory._rights(grant.assigned_role, grant, location)
    grant.actions = "read,pricing_review,pricing_write"
    assert directory._rights(grant.assigned_role, grant, location) == ["read"]
    grant.actions += ",pricing"
    assert "pricing_review" in directory._rights(grant.assigned_role, grant, location)
    grant.assigned_role, grant.jurisdiction = "监管检查员", ""
    assert directory._rights(grant.assigned_role, grant, location) == [
        "read",
        "pricing",
    ]


def test_scope_and_separation():
    pending = sheet(stage="待审核")
    targets = {"A", "B"}
    assert not api._actions(pending, targets, {"A": FULL["A"]}, "other", DAY)
    assert api._actions(pending, targets, FULL, "maker", DAY) == ["撤回"]
    assert "审核通过" in api._actions(pending, targets, FULL, "other", DAY)
    ready = sheet(stage="已审核", reviewer="other")
    assert not api._actions(ready, targets, FULL, "other", DAY)
    assert "发布" in api._actions(ready, targets, FULL, "maker", DAY)
    assert "发布" not in api._actions(
        ready, targets, FULL, "maker", DAY + timedelta(days=1)
    )
    assert api._card(pending, {"A": FULL["A"]}, DAY) is None
    card = api._card(sheet(), {"A": FULL["A"]}, DAY)
    assert card["schools"] == ["A"] and not any(
        card[k] for k in ("actions", "history", "reason")
    )
    assert api._card(sheet(), {"Z": {}}, DAY) is None


def test_period_and_conflicts():
    with patch.object(rules, "sheets", return_value=[sheet()]):
        api._conflicts({"C"}, [ITEM], DAY, DAY)
        api._conflicts({"A"}, [ITEM], DAY, DAY, "P1")
        with pytest.raises(frappe.ValidationError):
            api._conflicts({"C", "B"}, [ITEM], DAY, DAY)
        index = rules.index("B", DAY, DAY)
        assert not rules.index("C", DAY, DAY)
        assert rules.match(index, "FOOD", DAY)["rate"] == "4"
        assert not rules.match(index, "FOOD", DAY + timedelta(days=1))
        with pytest.raises(frappe.ValidationError):
            rules.match({"FOOD": [rule(), rule()]}, "FOOD", DAY)
    assert api._state(sheet(stop_before=DAY), DAY - timedelta(days=1)) == "已停用"


def test_catalog_validation_refuses_stale_or_missing_units_and_prices():
    with patch.object(
        api, "catalog", return_value=[{k: v for k, v in ITEM.items() if k != "rate"}]
    ):
        assert api._validate([ITEM]) == [ITEM]
        for values in (
            [ITEM, ITEM],
            [dict(ITEM, unit="g")],
            [dict(ITEM, rate="NaN")],
            [dict(ITEM, rate="0")],
            [dict(ITEM, rate="0.0000007")],
        ):
            with pytest.raises(frappe.ValidationError):
                api._validate(values)


def test_price_estimates_respect_sources_and_units():
    supplier = D(name="SUP", unit_rate="6")
    assert rules.estimate(rule(), supplier) == (Decimal(4), "P1")
    assert rules.estimate(rule(), supplier, True) == (Decimal(6), "SUP")
    assert rules.estimate(rule(rules.GUIDE), None, True) == (None, None)
    assert rules.estimate(rule(rules.GUIDE), None) == (Decimal(4), "P1")
    doc = order()
    doc.currency, doc.get, doc.calculate_taxes_and_totals = (
        "CNY",
        lambda *_: [],
        lambda: None,
    )
    doc.items.append(D(item_code="FOOD", supplier_quotation="Q", rate=19))
    with (
        patch.object(rules, "index", return_value={"FOOD": [rule(rules.FIXED)]}),
        patch.object(frappe, "get_cached_value", return_value="CNY"),
        patch.object(supply_pricing, "candidates", return_value={}),
        patch.object(frappe.db, "table_exists", return_value=True),
    ):
        supply_pricing.fill(doc, D(company="A"), order=True)
    assert doc.items[0].rate == 8 and doc.items[1].rate == 19


def test_three_modes_and_currency():
    doc = order()
    assert assess(doc, rules.GUIDE)[0]["status"] == "高于指导价"
    rules.enforce(assess(doc, rules.GUIDE), None, doc)
    assert assess(doc)[0]["status"] == "超最高限价"
    assert assess(order(8))[0]["status"] == "符合"
    assert assess(order(7), rules.FIXED)[0]["status"] == "执行价不符"
    with pytest.raises(frappe.ValidationError):
        rules.enforce(assess(doc, rules.FIXED), None, doc)
    doc.items[0].stock_uom = "g"
    assert assess(doc)[0]["status"] == "无法核价"
    assert rules.compare(rule(), Decimal("4"), "Kg", "USD") == "无法核价"
    assert rules.compare(rule(), Decimal("4.0000004"), "Kg", "CNY") == "符合"


def test_exception_cannot_be_reused_or_self_approved():
    doc = order()
    entries = assess(doc)
    policy = D(min_quotations=0, price_deviation=0)
    basis = purchasing.price_basis(doc, policy, regional_rows=entries)
    approved = D(
        company="A",
        owner="applicant",
        docstatus=1,
        purchase_order="PO-1",
        modified_by="approver",
        basis=json.dumps(dict(rows=basis)),
        decision_reason="保供",
    )
    rules.enforce(entries, approved, doc)
    for invalid in [
        None,
        D(approved, modified_by="applicant"),
        D(approved, modified_by="buyer"),
        D(approved, decision_reason="  "),
        D(approved, purchase_order="PO-2"),
    ]:
        with pytest.raises(frappe.ValidationError):
            rules.enforce(entries, invalid, doc)
    for key in ("supplier", "qty", "actual", "sheet", "line", "day"):
        with pytest.raises(frappe.ValidationError):
            rules.enforce([dict(entries[0], **{key: "changed"})], approved, doc)


def test_frozen_history_does_not_reload_current_prices():
    doc = order()
    entries = assess(doc)
    with (
        patch.object(frappe.db, "table_exists", return_value=True),
        patch.object(frappe.db, "get_value", return_value=json.dumps(entries)),
        patch.object(rules, "index", side_effect=AssertionError),
    ):
        assert rules.frozen(doc) == entries
        doc.items[0].base_net_rate = 12
        with pytest.raises(frappe.ValidationError):
            rules.frozen(doc)


def test_quote_and_cost_do_not_override_existing_orders():
    doc = order()
    rows = [dict(code="FOOD", rate=5, unit="Kg", alerts=[])]
    with (
        patch.object(rules, "index", return_value={"FOOD": [rule(rules.FIXED)]}),
        patch.object(frappe, "get_cached_value", return_value="CNY"),
        patch.object(meal_prices, "orders", return_value=([], 0)),
        patch.object(meal_prices, "contracts", return_value=[]),
        patch.object(meal_prices, "guides", return_value=[]),
        patch.object(supply_pricing, "candidates", return_value={}),
    ):
        rules.quote_lines(doc, rows)
        assert rows[0]["alerts"] == ["执行价不符"]
        book = meal_prices.PriceBook("A", "W", "CNY", DAY, DAY, DAY)
        assert book.lookup("FOOD", "Kg", DAY, "P")["kind"] == "统一执行价"
        book.by_item["FOOD", "Kg"] = [dict(week="W", plan="P", rate=Decimal(7))]
        with patch.object(meal_prices, "_weight", return_value="actual"):
            assert book.lookup("FOOD", "Kg", DAY, "P") == "actual"


def test_exceptions_require_order_permission_and_ignore_cancelled_documents():
    rows = [
        D(company="A", purchase_order="PO-1", entries=json.dumps(assess(order()))),
        D(company="B", purchase_order="PO-2", entries=json.dumps(assess(order()))),
    ]
    assert not api._exceptions({"B": FULL["B"]}, DAY, DAY)
    with patch.object(
        api.board, "_rows", side_effect=[rows, [D(company="A", name="PO-1")]]
    ):
        assert [r["school"] for r in api._exceptions(FULL, DAY, DAY)] == ["A"]
    with patch.object(api.board, "_rows", side_effect=[rows, []]):
        assert not api._exceptions(FULL, DAY, DAY)
