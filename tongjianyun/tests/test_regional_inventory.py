"""Posted-quantity semantics, cross-school isolation and full version lifecycle."""

import base64
from datetime import date
import io
from unittest.mock import patch

import frappe
import pytest
from openpyxl import load_workbook

from tongjianyun.tongjianyun_supervision import (
    directory,
    inventory_register as book,
    regional_inventory as api,
)

DAY = date(2026, 1, 12)
D = frappe._dict


def school(co="A", priced=True):
    return dict(
        id=co,
        title="学校" + co,
        currency="CNY",
        sites={"C": "餐厅"},
        areas=["area"],
        amount=priced,
        export=True,
        archive=True,
    )


def sample(s):
    stores = {
        wh: dict(warehouse=wh, site="C", canteen="餐厅", kind="原料仓")
        for wh in ["原料", "厨房"]
    }
    items = {
        "I": D(
            item_name="=1+2", stock_uom="千克", item_group="蔬菜", **{book.MARKER: 1}
        )
    }
    opening = [
        D(
            warehouse="原料",
            item_code="I",
            stock_value=20,
            qty_after_transaction=2,
            posting_date=DAY,
        )
    ]
    entries = []
    docs = {}

    def add(no, wh, n, after, action="", dt="Stock Entry"):
        entries.append(
            D(
                name=s["id"] + str(len(entries)),
                warehouse=wh,
                actual_qty=n,
                qty_after_transaction=after,
                item_code="I",
                stock_value=after * 10,
                stock_value_difference=n * 10,
                voucher_type=dt,
                voucher_no=no,
                posting_date=DAY,
            )
        )
        docs[dt, no] = D(
            company=s["id"],
            purpose="Material Transfer"
            if action in ("领用", "退料")
            else "Material Issue",
            custom_meal_action=action,
            supplier="S" if dt == "Purchase Receipt" else "",
        )

    add("PUR", "原料", 10, 12, dt="Purchase Receipt")
    add("ISSUE", "原料", -6, 6, "领用")
    add("ISSUE", "厨房", 6, 6, "领用")
    add("USE", "厨房", -3, 3, "耗用")
    add("BACK", "厨房", -1, 2, "退料")
    add("BACK", "原料", 1, 7, "退料")
    add("VENDOR", "原料", -2, 5, dt="Purchase Receipt")
    add("LOSS", "厨房", -1, 1, "损耗")
    add("CNT", "原料", 0, 6, dt="Stock Reconciliation")
    entries[-1].stock_value_difference = 10
    add("OTHER", "未授权仓", 99, 99)
    return book.project(s, stores, items, opening, entries, docs, {}, DAY, DAY)


def setup_scope(schools):
    return (
        patch.object(api.funds, "scope", return_value=(schools, [])),
        patch.object(book.source, "warehouses", return_value=({}, [])),
        patch.object(book, "load", side_effect=lambda s, *_: sample(s)),
    )


def test_signed_ledger_totals_and_non_duplicate_transfers():
    rows = sample(school())
    assert len(rows) == 2
    total = book.totals(rows)
    assert (
        total["opening"] == 20 and total["inbound"] == 100 and total["outbound"] == 40
    )
    assert total["transfer"] == 0 and total["purchase_return"] == 20
    assert total["loss"] == 10 and total["adjustment"] == 10 and total["closing"] == 70
    assert total["gap"] == total["gap_qty"] == 0 and total["qty"] == 7
    assert all("数量不平" not in e["flags"] for r in rows for e in r["history"])
    a = book.indicators(rows, True)
    assert (a["inbound"], a["outbound"], a["returned"]) == (1, 3, 2)
    q = D(view="returned_summary", group="food", grain="month")
    assert {t["values"][2] for t in book.render(q, {}, rows, False)["rows"]} == {
        "采购退货",
        "领料退库",
    }
    assert (
        book.totals([next(r for r in rows if r["warehouse"] == "原料")])["transfer_qty"]
        == -5
    )


def test_report_grants_and_no_access_to_other_schools():
    old = D(
        assigned_role="监管检查员",
        actions="read,stock_funds,stock_detail",
        jurisdiction="",
    )
    assert "inv_reports" not in directory._rights("监管检查员", old, {})
    old.actions += ",inv_reports,inv_amount,inv_export,inv_archive"
    rights = set(directory._rights("监管检查员", old, {}))
    assert "inv_reports" in rights and not rights.intersection(
        {"inv_amount", "inv_export", "inv_archive"}
    )
    a, b = school(), school("B", False)
    b["export"] = False
    one, two, three = setup_scope({"A": a, "B": b})
    with one, two, three:
        res = api.dashboard({"view": "outbound"})
        assert (
            not res["priced"]
            and res["stats"]["closing"] is None
            and "金额变化" not in res["headers"]
        )
        assert res["stats"]["outbound"] == 6
        with pytest.raises(frappe.PermissionError):
            api.download({"view": "outbound"}, "xlsx")
        with pytest.raises(frappe.PermissionError):
            api.dashboard({"company": "outside"})
        with pytest.raises(frappe.PermissionError):
            api.dashboard({"company": "A", "site": "outside"})
        with pytest.raises(frappe.PermissionError):
            api.dashboard({"company": "A", "warehouse": "outside"})
        with pytest.raises(frappe.ValidationError):
            api.dashboard({"view": "balance", "supplier": "S"})
        with pytest.raises(frappe.PermissionError):
            api.archive({"view": "outbound"}, "")
        target = {"company": "B", "view": "issues"}
        doc = api.dashboard(target)["rows"][0]
        info = api.detail(target, doc["id"])
        assert "金额变化" not in info["headers"] and "账面金额变化" not in dict(
            info["fields"]
        )
        with pytest.raises(frappe.PermissionError):
            api.detail(dict(target, company="A"), doc["id"])


def test_all_views_grouping_drill_and_filters():
    one, two, three = setup_scope({"A": school()})
    with one, two, three:
        for view in api.VIEWS:
            q = {"company": "A", "view": view}
            res = api.dashboard(q)
            assert res["total"] and res["fingerprint"] and res["can_export"]
            row = res["rows"][0]
            assert len(row["values"]) == len(res["headers"]) and "refs" not in row
            d = api.detail(q, row["id"])
            assert d["total"]
            line = api.detail(q, row["id"], d["rows"][0]["id"])
            assert dict(line["fields"])["食材编码"] == "I"
        for group in book.GROUPS:
            assert (
                api.dashboard(dict(view="inbound_summary", group=group))["total"] == 1
            )
        assert api.dashboard(dict(view="returned", supplier="S"))["total"] == 1
        assert api.dashboard(dict(view="outbound", number="USE"))["total"] == 1
        assert not api.dashboard(dict(view="issues", number="OTHER"))["total"]
        with patch.object(api.flow, "_configured", return_value=True):
            preview = api.preview(dict(view="analysis", company="A"))
            assert all(isinstance(n, int) for n in preview["facts"].values())


def test_real_archive_and_output_on_disposable_site():
    if frappe.local.site != "tjy-demo.test":
        pytest.skip("Disposable installation only")
    frappe.db.savepoint("inv_report")
    try:
        co = frappe.db.get_value("Company", dict(is_group=0), "name")
        s = school(co)
        q = dict(company=co, view="inbound")
        one, two, three = setup_scope({co: s})
        with one, two, three:
            info = api.dashboard(q)
            with pytest.raises(frappe.ValidationError):
                api.archive(q, "stale")
            first = api.archive(q, info["fingerprint"])
            with pytest.raises(frappe.ValidationError):
                api.archive(q, info["fingerprint"])
            archive = api.history(q, first["id"])
            assert archive["total"] == 1 and archive["rows"][0]["values"][6] == "=1+2"
            out = api.download(q, "xlsx", first["id"])
            sheet = load_workbook(io.BytesIO(base64.b64decode(out["content"]))).active
            assert sheet["G5"].data_type == "s" and sheet["I5"].value == 10
            assert "学校" in api.download(q, "print")["html"]
            s["title"] = "学校新名称"
            rev = api.archive(q, api.dashboard(q)["fingerprint"])
            assert rev["revision"] == 2 and api.history(q)["total"] == 2
            s["amount"] = False
            assert api.history(q)["total"] == 0
            with pytest.raises(frappe.PermissionError):
                api.history(q, first["id"])
            with pytest.raises(frappe.PermissionError):
                api.download(q, "xlsx", rev["id"])
            s["archive"] = False
            with pytest.raises(frappe.PermissionError):
                api.archive(q, "")
    finally:
        frappe.db.rollback(save_point="inv_report")


def test_compare_only_actual_consumption_in_the_same_stock_unit():
    first = sample(school("A"))
    second = sample(school("B", False))
    no_consumption = sample(school("C"))
    for r in no_consumption:
        r["history"] = []
    for r in second:
        for e in r["history"]:
            if e["label"] == "耗用":
                e["qty"] *= 2
    g = book.comparison(first + second + no_consumption)
    assert [v["values"][4] for v in g["rows"]] == [6, 3]
    assert all(v["values"][5] == 2 and v["values"][6] == 4.5 for v in g["rows"])
    for r in second:
        r["unit"] = "克"
    assert not book.comparison(first + second)["rows"]
    one, two, three = setup_scope({"A": school("A"), "B": school("B", False)})
    with one, two, three, patch.object(api.flow, "_configured", return_value=True):
        q = dict(view="analysis", group="compare")
        d = api.dashboard(q)
        assert d["total"] == 2 and d["ai"] and not d["priced"]
        info = api.preview(q)
        assert info["facts"]["可比食材组数"] == 1
        assert all(isinstance(v, int) for v in info["facts"].values())
        with pytest.raises(frappe.PermissionError):
            api.preview(dict(q, company="outside"))
