"""Synthetic tickets and rules. Does not change any receiving record or create a real audit event."""

import base64
import io
from datetime import timedelta
from unittest import TestCase
from unittest.mock import patch

import frappe
from PIL import Image
from tongjianyun.tests import test_regional_receipts as fixture
from tongjianyun.tests.test_order_history import DAY, child, row
from tongjianyun.tongjianyun_supervision import ticket_checks as checks, ticket_preview, tickets as api

c = api.c
DAY2 = DAY + timedelta(days=10)


class TestTickets(TestCase):
    def setUp(self):
        fixture.TestReceipts.setUp(self)
        self.rights[:] = ["read", "tickets"]
        self.db[c.RECEIVING][0].update(arrived_at=DAY, received_at=DAY, verified_delivery_note="T")
        self.db[c.POLICY] = [
            row(name="P", company="A", canteen="CA", docstatus=1, from_date=DAY, to_date=DAY, require_photo=1)
        ]
        self.db["Item"] = [row(name="R", item_group="rice")]
        self.db["Item Group"] = [row(name="rice", lft=2, rgt=3), row(name="grain", lft=1, rgt=4)]
        self.db[checks.RULE] = []
        self.rule("送货单", group="grain", batch=1)
        self.ticket = self.db[api.receipts.trace.TICKET][0]
        self.ticket.update(valid_until=DAY, added_by="I", added_at=DAY)
        clock = patch.object(api, "getdate", return_value=DAY2)
        clock.start()
        self.addCleanup(clock.stop)

    def rule(self, kind, group="", expiry=0, batch=0):
        self.db[checks.RULE].append(
            row(
                parenttype=c.POLICY,
                parentfield="evidence_rules",
                parent="P",
                evidence_type=kind,
                item_group=group,
                require_expiry=expiry,
                require_matching_batch=batch,
            )
        )

    def test_count_once_across_lots_and_do_not_rewrite_past_validity(self):
        self.db[c.DELIVERY + " Item"].append(
            child(c.DELIVERY, "DI2", "D", order_item="LA", lot_number="米02", uom="kg")
        )
        self.db[c.RECEIVING + " Item"].append(
            child(
                c.RECEIVING,
                "EI2",
                "E",
                idx=2,
                delivery_item="DI2",
                expected_qty=5,
                accepted_qty=5,
                rejected_qty=0,
                uom="kg",
                evidence_status="已核对",
            )
        )
        self.rule("送货单", group="rice", expiry=1)
        listing = api.listing()
        s = listing["stats"]
        self.assertEqual(
            (s["count"], s["photos"], s["required"], s["met"], s["expired"], s["rate"]), (1, 1, 2, 2, 1, 100)
        )
        self.assertEqual(listing["school_totals"][0]["rate"], 100)
        self.assertEqual(listing["vendor_totals"][0]["required"], 2)
        summary = api.listing({"state": "已过期", "number": "sec", "item": "米"})["rows"][0]
        doc = api.detail("PA", summary["id"])
        self.assertEqual(doc["state"], "已满足")
        self.assertFalse(doc["can_receipt"])
        self.assertIsNone(doc["file"])
        self.assertNotIn("/private/", str(doc))
        self.assertNotIn("I@", str(doc))
        self.assertEqual(len(doc["lines"]), 2)
        self.assertIn("李老师", {item.get("person") for item in doc["history"]})

    def test_rule_changes_expiry_and_missing_documents(self):
        self.rule("检疫证明")
        self.rule("产品合格证明", group="unrelated")
        self.ticket.valid_until = DAY - timedelta(days=1)
        result = api.listing()
        s = result["stats"]
        self.assertEqual((s["required"], s["met"], s["rate"], s["alerts"], s["missing"]), (2, 0, 0, 1, 1))
        self.assertEqual(api.listing({"state": "缺失"})["rows"][0]["kind"], "检疫证明")
        self.ticket.valid_until = DAY2 + timedelta(days=30)
        self.assertEqual(api.listing({"state": "即将到期"})["total"], 1)
        self.assertEqual(api.listing()["stats"]["rate"], 50)
        self.db[c.RECEIVING][0].photo = ""
        self.assertEqual(api.listing()["stats"]["missing"], 2)

    def test_no_verified_rule_never_becomes_compliant(self):
        self.db[c.POLICY].clear()
        self.assertIsNone(api.listing()["stats"]["rate"])
        self.assertEqual(api.listing({"state": "待核对"})["total"], 1)
        self.db[c.RECEIVING][0].delivery = "BAD"
        result = api.listing()
        self.assertEqual(result["total"], 1)
        self.assertEqual(result["rows"][0]["state"], "待核对")
        self.assertNotIn("SECRET", str(result))

    def test_wrong_batch_private_file_and_checked_delivery_note(self):
        self.ticket.update(lot_number="other", item_code="R")
        self.assertEqual(api.listing()["stats"]["met"], 0)
        self.assertEqual(api.listing()["stats"]["alerts"], 1)
        self.ticket.update(lot_number="", item_code="")
        self.db[c.RECEIVING][0].verified_delivery_note = "other"
        self.assertEqual(api.listing()["stats"]["met"], 0)
        self.db[c.RECEIVING][0].verified_delivery_note = "T"
        self.db["File"][0].is_private = 0
        self.assertEqual(api.listing()["stats"]["met"], 0)
        self.assertEqual(api.listing()["stats"]["missing"], 1)

    def test_separate_download_preview_and_export_scopes(self):
        with self.assertRaises(frappe.PermissionError):
            api.download()
        with self.assertRaises(frappe.PermissionError):
            api.receipts.preview("PA", "F", action="tickets")
        self.rights.append("receipt_proof")
        with patch.object(api.receipts.trace, "preview", return_value="view"):
            self.assertEqual(api.receipts.preview("PA", "F", action="tickets"), "view")
        with self.assertRaises(frappe.PermissionError):
            api.receipts.original("PA", "F", action="tickets")
        self.rights.extend(["ticket_export", "ticket_download"])
        with patch.object(api.receipts.trace, "original", return_value="file"):
            self.assertEqual(api.receipts.original("PA", "F", action="tickets"), "file")
            with self.assertRaises(frappe.PermissionError):
                api.receipts.original("PB", "F", action="tickets")
            with self.assertRaises(frappe.PermissionError):
                api.receipts.original("PA", "F")
        self.ticket.reference_no = "=SUM(0)"
        text = api.download({"kind": "送货单"})
        self.assertIn("'=SUM(0)", text)
        self.assertNotIn("private/files", text)
        self.assertNotIn("现场照片", text)
        with self.assertRaises(frappe.PermissionError):
            api.listing({"company": "B"})
        with self.assertRaises(frappe.PermissionError):
            api.detail("PB", api.listing()["rows"][0]["id"])

    def test_inspector_cannot_download_or_export(self):
        role = "监管检查员"
        grant = row(
            assigned_role=role,
            actions="read,tickets,receipt_proof,ticket_download,ticket_export",
            jurisdiction="",
        )
        self.assertEqual(set(api.directory._rights(role, grant, {})), {"read", "tickets", "receipt_proof"})

    def test_server_preview_only_renders_one_page(self):
        picture = Image.new("RGB", (56, 40), (12, 76, 55))
        for fmt, mime in (("PDF", "application/pdf"), ("PNG", "image/png")):
            stream = io.BytesIO()
            if fmt == "PDF":
                picture.save(stream, format=fmt, save_all=True, append_images=[picture.copy()])
            else:
                picture.save(stream, format=fmt)
            raw = stream.getvalue()
            last = 2 if fmt == "PDF" else 1
            result = ticket_preview.render(raw, mime, last)
            self.assertEqual((result["page"], result["pages"]), (last, last))
            self.assertTrue(base64.b64decode(result["content"]).startswith(b"\xff\xd8\xff"))
            with self.assertRaises(frappe.ValidationError):
                ticket_preview.render(raw, mime, last + 1)
