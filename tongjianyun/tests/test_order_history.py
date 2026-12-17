"""Simulated multi-company data. No real order, grant or file is created."""

import csv
import io
from datetime import date
from unittest import TestCase
from unittest.mock import patch

import frappe
from tongjianyun.tongjianyun_supervision import order_history as h

D = frappe._dict
DAY = date(2026, 12, 15)


def row(**values):
    return D(values)


def child(dt, name, parent, code="R", **values):
    return row(name=name, parent=parent, parenttype=dt, parentfield="items", item_code=code, **values)


def match(r, key, value):
    actual = r.get(key)
    if not isinstance(value, tuple):
        return actual == value
    op, choice = value
    if op == "is":
        return bool(actual)
    if op == "in":
        return actual in choice
    if op == "between":
        return choice[0] <= actual <= choice[1]
    if op == ">=":
        return actual >= choice
    if op == "<=":
        return actual <= choice
    raise AssertionError(op)


class TestOrderHistory(TestCase):
    def setUp(self):
        self.role = "集团管理员"
        self.rights = ["read", "orders"]
        self.records = [
            dict(
                company=co,
                school_name=co,
                area_label="区",
                disabled=False,
                rights=self.rights if co == "A" else ["read"],
            )
            for co in ("A", "B")
        ]
        self.data = {
            "Company": [row(name=co, default_currency="CNY", is_group=0) for co in ("A", "B")],
            h.c.CANTEEN: [
                row(name="C" + co, company=co, canteen_name=co + "食堂", disabled=0) for co in ("A", "B")
            ],
            h.c.WEEK: [row(name="W" + co, company=co, custom_tjy_canteen="C" + co) for co in ("A", "B")],
            h.PO: [
                row(
                    name="O" + co,
                    company=co,
                    custom_meal_week="W" + co,
                    docstatus=1,
                    transaction_date=DAY,
                    supplier="S",
                    supplier_name="供货方",
                    currency="CNY",
                    grand_total=30,
                    per_received=0,
                    per_billed=0,
                    schedule_date=DAY,
                )
                for co in ("A", "B")
            ],
            h.PO + " Item": [
                child(
                    h.PO,
                    "L" + co,
                    "O" + co,
                    idx=1,
                    item_name="大米",
                    qty=10,
                    uom="kg",
                    received_qty=0,
                    rate=3,
                    amount=30,
                    stock_uom="kg",
                    base_net_rate=3,
                    conversion_factor=1,
                    material_request="MR",
                    material_request_item="MRL",
                    supplier_quotation="SQ",
                    supplier_quotation_item="SQL",
                )
                for co in ("A", "B")
            ],
        }

        def rows(dt, filters, fields):
            return [
                D({field: r[field] for field in fields.split() if field in r})
                for r in self.data.get(dt, [])
                if all(match(r, k, v) for k, v in filters.items())
            ]

        for p in (
            patch.object(h.board, "_scope", return_value=(self.role, {"A", "B"})),
            patch.object(h.directory, "_records", return_value=(self.records, {})),
            patch.object(h.board, "_rows", side_effect=rows),
        ):
            p.start()
            self.addCleanup(p.stop)

    def test_deny_school_forgery_and_recheck_direct_lookup(self):
        result = h.listing()
        self.assertEqual([o["name"] for o in result["rows"]], ["OA"])
        self.assertEqual([s["id"] for s in result["sites"]], ["CA"])
        self.assertNotIn("supplier_quotation", result["rows"][0])
        for query in (dict(company="B"), dict(site="CB")):
            with self.assertRaises(frappe.PermissionError):
                h.listing(query)
        for name in ("OB", ["OA"], "missing"):
            with self.assertRaises(frappe.PermissionError):
                h.detail(name)
        self.records[0]["disabled"] = True
        with self.assertRaises(frappe.PermissionError):
            h.detail("OA")

    def test_no_cross_school_week_or_non_meal_orders(self):
        for ref in ("WB", None, "X"):
            self.data[h.PO][0].custom_meal_week = ref
            self.assertEqual(h.listing()["total"], 0)
            with self.assertRaises(frappe.PermissionError):
                h.detail("OA")

    def test_dates_item_search_and_pagination(self):
        for i in range(12):
            self.data[h.PO].append(
                D(
                    dict(
                        self.data[h.PO][0],
                        name="copy" + str(i),
                        transaction_date=date(2024, 1, 2),
                        docstatus=0,
                    )
                )
            )
        self.assertEqual(h.listing(dict(start="2024-01-01", end="2026-12-31"), page=9, size=10)["page"], 2)
        self.assertEqual(h.listing(dict(start="2025-01-01"))["total"], 1)
        self.assertEqual(h.listing(dict(end="2024-02-01", stage="草稿"))["total"], 12)
        self.assertEqual(h.listing(dict(item="米", supplier="货", order="oa", site="CA"))["total"], 1)
        self.assertFalse(h.listing(dict(item="牛奶"))["total"])
        for query in ({"start": "2026-12-16", "end": "2026-12-01"}, {"start": "x"}, {"company": ["A"]}):
            with self.assertRaises(frappe.ValidationError):
                h.listing(query)

    def test_stage_selection_does_not_erase_other_tile_counts(self):
        self.data[h.PO].append(D(dict(self.data[h.PO][0], name="OLD", docstatus=2)))
        selected = h.listing(dict(stage="已取消"))
        self.assertEqual((selected["total"], selected["population"]), (1, 2))
        self.assertEqual(selected["counts"]["待配送"], 1)
        self.assertEqual(selected["amounts"]["CNY"], 30)
        self.assertEqual(selected["rows"][0]["name"], "OLD")

    def test_draft_cancelled_and_currency_totals(self):
        rows = [dict(state=i, amount=10, currency="CNY", issues=[], stage="草稿") for i in range(3)]
        rows.append(dict(state=1, amount=15, currency="EUR", issues=["退货"], stage="已完成"))
        summary = h._summary_counts(rows)
        self.assertEqual(summary["amounts"], dict(CNY=10, EUR=15))
        self.assertEqual(summary["issues"], 1)

    def test_export_rechecked_for_each_school_and_neutralized(self):
        with self.assertRaises(frappe.PermissionError):
            h.download("lines")
        self.rights.append("order_export")
        self.records[1]["rights"].append("orders")
        with self.assertRaises(frappe.PermissionError):
            h.download("summary")
        self.data[h.PO][0].supplier_name = " =2+2"
        for kind in ("summary", "lines"):
            output = h.download(kind, dict(company="A"))
            rows = list(csv.DictReader(io.StringIO(output)))
            self.assertEqual(len(rows), 1)
            self.assertEqual(rows[0]["供应商"], "' =2+2")
            self.assertEqual(rows[0]["订单编号"], "OA")
            if kind == "lines":
                self.assertEqual(rows[0]["食材"], "大米")
        self.rights.remove("order_export")
        with self.assertRaises(frappe.PermissionError):
            h.download("lines", dict(company="A"))

    def test_export_depends_on_read_and_inspector_never_exports(self):
        grant = row(assigned_role=self.role, actions="read,order_export", jurisdiction="")
        self.assertNotIn("order_export", h.directory._rights(self.role, grant, {}))
        grant.actions += ",orders"
        self.assertIn("order_export", h.directory._rights(self.role, grant, {}))
        grant.assigned_role = "监管检查员"
        self.assertEqual(h.directory._rights("监管检查员", grant, {}), ["read", "orders"])

    def test_price_comparison_requires_additional_school_right(self):
        self.assertNotIn("guide", h.detail("OA")["lines"][0])
        self.rights.append("meal_cost")
        rate = row(
            company="A",
            item_code="R",
            unit_rate=2,
            valid_from=DAY,
            valid_to=DAY,
            stock_uom="kg",
            currency="CNY",
            authority="局",
        )
        with patch.object(h.prices, "guides", return_value=[rate]):
            detail = h.detail("OA")
            self.assertIn("价格预警", detail["issues"])
            self.assertEqual(detail["lines"][0]["delta"], 50)
            self.assertEqual(h.listing({"stage": "异常"})["total"], 1)

    def test_source_chain_requires_matching_school_supplier_and_item(self):
        for dt, name in [
            ("Material Request", "MR"),
            ("Supplier Quotation", "SQ"),
            ("Request for Quotation", "RFQ"),
        ]:
            self.data[dt] = [row(name=name, company="A", supplier="S", docstatus=1)]
            self.data[dt + " Item"] = [
                child(dt, name + "L", name, request_for_quotation="RFQ", request_for_quotation_item="RFQL")
            ]
        self.assertEqual([r["name"] for r in h.detail("OA")["refs"]], ["MR", "RFQ", "SQ"])
        self.data["Supplier Quotation"][0].supplier = "different"
        self.data["Material Request"][0].company = "B"
        self.assertFalse(h.detail("OA")["refs"])
        self.data["Supplier Quotation"][0].supplier = "S"
        self.data["Request for Quotation Item"][0].item_code = "different"
        self.assertEqual([r["name"] for r in h.detail("OA")["refs"]], ["SQ"])

    def test_split_delivery_and_rejection(self):
        batch = h.c.DELIVERY
        receipt = h.c.RECEIVING
        self.data[batch] = [
            row(
                name=name,
                company="A",
                supplier="S",
                canteen="CA",
                purchase_order="OA",
                progress="到货",
                docstatus=1,
            )
            for name in ("D1", "D2", "D3")
        ]
        self.data[batch][2].company = "B"
        self.data[batch + " Item"] = [
            child(batch, k + "I", k, quantity=5, uom="kg", order_item="LA") for k in ("D1", "D2", "D3")
        ]
        self.data[receipt] = [
            row(name="V" + k, company="A", supplier="S", canteen="CA", delivery=k, docstatus=1)
            for k in ("D1", "D2")
        ]
        self.data[receipt][1].canteen = "CB"
        self.data[receipt + " Item"] = [
            child(
                receipt,
                "R",
                "VD1",
                delivery_item="D1I",
                uom="kg",
                accepted_qty=3,
                rejected_qty=2,
                reason="破损",
            )
        ]
        result = h.detail("OA")
        self.assertEqual(result["stage"], "待验收")
        self.assertEqual(len(result["events"]), 2)
        self.assertIsNone(result["events"][1]["receipt"])
        self.assertIn("验收异常", result["issues"])
        self.assertEqual(result["lines"][0]["inspections"][0]["reason"], "破损")
        self.assertEqual(result["lines"][0]["result"], "拒收")

    def test_returns_require_link_to_original_receipt(self):
        dt = "Purchase Receipt"
        self.data[dt] = [
            row(name=n, company="A", supplier="S", is_return=int(n != "IN"), return_against="IN", docstatus=1)
            for n in ("IN", "OUT", "BAD")
        ]
        self.data[dt][-1].company = "B"
        self.data[dt + " Item"] = [
            child(dt, "INL", "IN", purchase_order="OA", purchase_order_item="LA", qty=10),
            child(dt, "OUTL", "OUT", purchase_receipt_item="INL", qty=-2),
            child(dt, "BADL", "BAD", purchase_receipt_item="INL", qty=-3),
        ]
        self.assertEqual([r["qty"] for r in h.detail("OA")["movements"]], [10, -2])
        self.data[dt][1].return_against = "different"
        self.assertEqual(len(h.detail("OA")["movements"]), 1)
