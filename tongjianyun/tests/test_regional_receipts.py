"""Cross-school receipt boundaries and read-only projections with synthetic fixtures."""

import csv
import io
from datetime import timedelta
from unittest import TestCase
from unittest.mock import patch

import frappe

from tongjianyun.tests.test_order_history import DAY, child, match, row
from tongjianyun.tongjianyun_supervision import receipts as api

PR = api.trace.PR
PO = api.orders.PO
c = api.c


class TestReceipts(TestCase):
    def setUp(self):
        self.rights = ["read", "receipts"]
        self.schools = [
            dict(
                company=co,
                school_name=co,
                area_label=co + "区",
                disabled=False,
                rights=self.rights if co == "A" else ["read"],
            )
            for co in ("A", "B")
        ]
        self.db = {
            "Company": [row(name=co, default_currency="CNY", is_group=0) for co in "AB"],
            "Warehouse": [row(name="Wh" + co, company=co) for co in "AB"],
            c.CANTEEN: [row(name="C" + co, company=co, canteen_name="食堂" + co, disabled=0) for co in "AB"],
            c.WEEK: [row(name="W" + co, company=co, custom_tjy_canteen="C" + co) for co in "AB"],
            PO: [row(name="O" + co, company=co, supplier="V", custom_meal_week="W" + co) for co in "AB"],
            PO + " Item": [
                child(PO, "L" + co, "O" + co, idx=1, uom="kg", base_net_rate=12, conversion_factor=1)
                for co in "AB"
            ],
            PR: [
                row(
                    name="P" + co,
                    company=co,
                    supplier="V",
                    supplier_name="绿蔬",
                    posting_date=DAY,
                    docstatus=1,
                    is_return=0,
                    currency="CNY",
                    grand_total=120,
                )
                for co in "AB"
            ],
            PR + " Item": [
                child(
                    PR,
                    "I" + co,
                    "P" + co,
                    purchase_order="O" + co,
                    purchase_order_item="L" + co,
                    idx=1,
                    item_name="大米",
                    qty=10,
                    uom="kg",
                    stock_qty=10,
                    stock_uom="kg",
                    amount=120,
                    base_net_amount=120,
                    rate=12,
                    warehouse="Wh" + co,
                )
                for co in "AB"
            ],
            c.DELIVERY: [
                row(
                    name="D",
                    company="A",
                    canteen="CA",
                    supplier="V",
                    purchase_order="OA",
                    docstatus=1,
                    progress="送达",
                )
            ],
            c.DELIVERY + " Item": [
                child(c.DELIVERY, "DI", "D", order_item="LA", lot_number="米01", uom="kg")
            ],
            c.RECEIVING: [
                row(
                    name="E",
                    company="A",
                    canteen="CA",
                    supplier="V",
                    delivery="D",
                    purchase_receipt="PA",
                    docstatus=1,
                    photo="/private/files/p.png",
                    inspector="I",
                )
            ],
            c.RECEIVING + " Item": [
                child(
                    c.RECEIVING,
                    "EI",
                    "E",
                    idx=1,
                    delivery_item="DI",
                    expected_qty=10,
                    accepted_qty=10,
                    rejected_qty=0,
                    uom="kg",
                    evidence_status="已核对",
                )
            ],
            c.LOT_MOVEMENT: [
                row(
                    name="M",
                    company="A",
                    supplier="V",
                    canteen="CA",
                    source_type=PR,
                    source="PA",
                    native_line="IA",
                    item_code="R",
                    receiving="E",
                    to_warehouse="WhA",
                    quantity=10,
                    lot_number="米01",
                    manufactured_on=DAY,
                    expires_on=DAY + timedelta(days=30),
                )
            ],
            api.trace.TICKET: [
                row(
                    name="T",
                    parenttype=c.DELIVERY,
                    parentfield="evidence",
                    parent="D",
                    reference_no="SECRET",
                    evidence_type="送货单",
                    attachment="/private/files/d.pdf",
                )
            ],
            "User": [row(name="I", full_name="李老师")],
            "File": [
                row(
                    name="F",
                    is_private=1,
                    is_folder=0,
                    attached_to_doctype=c.DELIVERY,
                    attached_to_name="D",
                    file_url="/private/files/d.pdf",
                ),
                row(
                    name="IMG",
                    is_private=1,
                    is_folder=0,
                    attached_to_doctype=c.RECEIVING,
                    attached_to_name="E",
                    file_url="/private/files/p.png",
                ),
            ],
        }

        def rows(dt, filters, fields):
            return [
                frappe._dict({k: r.get(k) for k in fields.split()})
                for r in self.db.get(dt, [])
                if all(match(r, k, v) for k, v in filters.items())
            ]

        for p in (
            patch.object(api.board, "_scope", return_value=("集团管理员", {"A", "B"})),
            patch.object(api.orders.directory, "_records", return_value=(self.schools, {})),
            patch.object(api.board, "_rows", side_effect=rows),
        ):
            p.start()
            self.addCleanup(p.stop)

    def test_roots_filters_and_roles(self):
        d = api.listing(
            dict(
                start=str(DAY),
                end=str(DAY),
                site="CA",
                area="A区",
                warehouse="WhA",
                item="大米",
                order="OA",
                supplier="绿",
                stage="已入库",
            )
        )
        self.assertEqual(
            (d["total"], d["submitted"], d["companies"], d["items"], d["issues"]), (1, 1, 1, 1, 0)
        )
        self.assertIsNone(d["amounts"])
        self.assertFalse(d["can_export"])
        self.assertEqual(api.listing({"receipt": "PB"})["total"], 0)
        for bad in ({"company": "B"}, {"site": "CB"}):
            with self.assertRaises(frappe.PermissionError):
                api.listing(bad)
        with self.assertRaises(frappe.PermissionError):
            api.detail("PB")
        self.rights.remove("receipts")
        with self.assertRaises(frappe.PermissionError):
            api.detail("PA")

    def test_rights_do_not_leak_amount_or_originals(self):
        doc = api.detail("PA")
        self.assertFalse(doc["can_order"])
        self.assertNotIn("amount", doc)
        self.assertNotIn("rate", doc["lines"][0])
        self.assertNotIn("SECRET", str(doc))
        self.assertNotIn("/private/", str(doc))
        self.assertTrue(all("file" not in i for i in doc["files"]))
        with self.assertRaises(frappe.PermissionError):
            api.original("PA", "F")
        self.rights.extend(["receipt_amount", "receipt_proof", "orders"])
        doc = api.detail("PA")
        self.assertTrue(doc["can_order"])
        self.assertEqual(doc["amount"], 120)
        self.assertEqual(doc["lines"][0]["rate"], 12)
        self.assertEqual(doc["lines"][0]["lots"][0]["days"], 30)
        self.assertEqual(doc["receiving"][0]["inspector"], "李老师")
        self.assertEqual({i["file"] for i in doc["files"]}, {"IMG", "F"})
        with self.assertRaises(frappe.PermissionError):
            api.original("PA", "F")
        self.rights.append("ticket_download")
        with patch.object(api.trace, "original", return_value="ok") as op:
            self.assertEqual(api.original("PA", "F"), "ok")
            self.assertEqual(op.call_args.args[1], (c.DELIVERY, "D", "/private/files/d.pdf"))
            self.db["File"][0].attached_to_name = "other"
            with self.assertRaises(frappe.PermissionError):
                api.original("PA", "F")
            with self.assertRaises(frappe.PermissionError):
                api.original("PB", "IMG")

    def test_price_check_requires_amount_grant(self):
        self.db[PR + " Item"][0].base_net_amount = 155
        self.assertEqual(api.listing({"stage": "异常"})["total"], 0)
        self.rights.append("receipt_amount")
        self.assertIn("订单价差", api.detail("PA")["issues"])
        self.assertEqual(api.listing({"stage": "异常"})["total"], 1)

    def test_returns_are_signed_and_do_not_inflate_totals(self):
        self.rights.append("receipt_amount")
        self.db[PR].append(
            row(
                name="RET",
                company="A",
                supplier="V",
                posting_date=DAY,
                is_return=1,
                docstatus=1,
                return_against="PA",
            )
        )
        self.db[PR + " Item"].append(
            child(PR, "RL", "RET", purchase_receipt_item="IA", qty=-3, uom="kg", stock_qty=-3, stock_uom="kg")
        )
        r = api.detail("PA")
        self.assertEqual(r["stage"], "部分退货")
        self.assertEqual(r["returns"][0]["qty"], -3)
        self.assertEqual(r["lines"][0]["returned"], 3)
        self.assertEqual(api.listing()["amounts"], {"CNY": 120})
        self.db[PR][-1].company = "B"
        self.assertEqual(api.detail("PA")["returns"], [])
        self.db[PR][0].docstatus = 2
        r = api.listing()
        self.assertEqual((r["submitted"], r["amounts"]), (0, {}))

    def test_mixed_order_warehouse_and_receiving_boundaries(self):
        self.db[PR + " Item"][0].warehouse = "WhB"
        self.assertFalse(api.listing()["rows"])
        self.db[PR + " Item"][0].warehouse = "WhA"
        self.db[c.RECEIVING][0].company = "B"
        doc = api.detail("PA")
        self.assertEqual((doc["files"], doc["receiving"], doc["lines"][0]["lots"]), ([], [], []))
        self.db[PR + " Item"].append(
            child(PR, "other", "PA", purchase_order="OB", purchase_order_item="LB", idx=2)
        )
        with self.assertRaises(frappe.PermissionError):
            api.detail("PA")

    def test_broken_trace_does_not_attach_similar_item(self):
        self.db[c.LOT_MOVEMENT][0].native_line = "IB"
        self.db[c.RECEIVING + " Item"][0].rejected_qty = 1
        doc = api.detail("PA")
        self.assertEqual(doc["lines"][0]["lots"], [])
        self.assertIn("批次待核对", doc["issues"])
        self.assertIn("验收数量差异", doc["issues"])

    def test_export_requires_separate_rights_and_escapes_cells(self):
        with self.assertRaises(frappe.PermissionError):
            api.download()
        self.rights.append("receipt_export")
        self.db[PR + " Item"][0].item_name = "=1+1"
        text = api.download(kind="lines")
        self.assertIn("'=1+1", text)
        self.assertNotIn("行金额", text)
        self.rights.append("receipt_amount")
        self.assertIn("行金额", api.download(kind="lines"))
        self.schools[1]["rights"].append("receipts")
        self.assertIsNone(api.listing()["amounts"])
        with self.assertRaises(frappe.PermissionError):
            api.download()
        records = list(csv.reader(io.StringIO(api.download({"company": "A"}))))
        self.assertEqual(len(records), 2)

    def test_inspector_never_exports_and_dependencies_are_required(self):
        role = "监管检查员"
        grant = row(
            assigned_role=role, actions="read,receipt_amount,receipt_export,receipt_proof", jurisdiction=""
        )
        rights = api.orders.directory._rights
        self.assertEqual(rights(role, grant, {}), ["read"])
        grant.actions += ",receipts"
        self.assertNotIn("receipt_export", rights(role, grant, {}))
        self.assertIn("receipts", rights(role, grant, {}))
