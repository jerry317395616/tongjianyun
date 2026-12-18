"""Check actual installed SQL fields and role boundaries only in the disposable two-school test site."""

from datetime import timedelta
import io

from PIL import Image
from frappe.utils.file_manager import save_file

import frappe
from frappe.utils import getdate
from tongjianyun import demo
from tongjianyun.canteen_ops import common as c
from tongjianyun.tongjianyun_supervision import directory, receipts as api, tickets


def verify():
    demo._require_demo()
    if frappe.local.site != "tjy-demo.test" or frappe.session.user != "Administrator":
        raise RuntimeError("Requires the disposable CI site")
    co = demo.COMPANY
    data = demo._existing_data()
    site = data["canteen"]
    warehouse = frappe.db.get_value(c.CANTEEN, site, "raw_warehouse")
    code = frappe.db.get_value("Material Request Item", {"parent": data["purchase_request"]}, "item_code")
    assert warehouse and code
    today = getdate()
    user = "regional-receipt-test@example.com"

    def insert(dt, key, **fields):
        # Read-model fixtures only. Never submit a stock or accounting transaction.
        obj = frappe.get_doc(dict(doctype=dt, name="RX-" + key, **fields))
        obj.db_insert()
        return obj.name

    def line(dt, doc, key, **values):
        return insert(
            dt + " Item",
            key,
            parenttype=dt,
            parent=doc,
            parentfield="items",
            idx=1,
            item_code=code,
            uom="kg",
            **values,
        )

    frappe.flags.mute_emails = True
    try:
        demo._user(co, user, "集团管理员")
        frappe.clear_cache(user=user)
        directory.set_access(
            dict(user=user, company=co, actions=["read", "receipts", "tickets", "receipt_proof"])
        )
        trade = dict(company=co, supplier="RX-Supplier", docstatus=1)
        meal = dict(trade, canteen=site)
        po = insert(api.orders.PO, "PO", **trade, custom_meal_week=data["meal_week"], transaction_date=today)
        pol = line(api.orders.PO, po, "PO-L", base_net_rate=5, conversion_factor=1)
        pr = insert(
            api.trace.PR, "RECEIPT", **trade, posting_date=today, currency="CNY", grand_total=50, is_return=0
        )
        item = line(
            api.trace.PR,
            pr,
            "PR-L",
            purchase_order=po,
            purchase_order_item=pol,
            item_name="模拟食材",
            warehouse=warehouse,
            qty=10,
            stock_qty=10,
            stock_uom="kg",
            rate=5,
            amount=50,
            base_net_amount=50,
        )
        batch = insert(c.DELIVERY, "BATCH", **meal, purchase_order=po, progress="送达")
        lot = line(c.DELIVERY, batch, "BATCH-L", order_item=pol, quantity=10, lot_number="LOT")
        check = insert(
            c.RECEIVING,
            "CHECK",
            **meal,
            delivery=batch,
            purchase_receipt=pr,
            arrived_at=today,
            received_at=today,
            inspector=user,
            reviewer="Administrator",
        )
        line(
            c.RECEIVING,
            check,
            "CHECK-L",
            delivery_item=lot,
            expected_qty=10,
            accepted_qty=10,
            evidence_status="已核对",
        )
        insert(
            c.LOT_MOVEMENT,
            "LOT",
            **meal,
            source=pr,
            source_type=api.trace.PR,
            native_line=item,
            item_code=code,
            receiving=check,
            to_warehouse=warehouse,
            lot_number="LOT",
            quantity=10,
            manufactured_on=today,
            expires_on=today + timedelta(days=15),
        )
        # Isolated test only. Exercise private file ownership and scoped projections through the real DB.
        if not frappe.db.exists(c.POLICY, dict(company=co, canteen=site, docstatus=1)):
            policy = insert(
                c.POLICY,
                "RULE",
                company=co,
                canteen=site,
                docstatus=1,
                from_date=today,
                to_date=today,
                require_photo=0,
            )
            insert(
                tickets.checks.RULE,
                "RULE-L",
                parent=policy,
                parenttype=c.POLICY,
                parentfield="evidence_rules",
                idx=1,
                evidence_type="送货单",
                require_expiry=1,
            )
        buf = io.BytesIO()
        Image.new("RGB", (19, 13), (20, 110, 57)).save(buf, format="PNG")
        original = save_file("test-incoming-receipt.png", buf.getvalue(), c.DELIVERY, batch, is_private=1)
        insert(
            api.trace.TICKET,
            "TICKET",
            parent=batch,
            parenttype=c.DELIVERY,
            parentfield="evidence",
            idx=1,
            attachment=original.file_url,
            evidence_type="送货单",
            reference_no="RX-T01",
            valid_until=today,
            added_at=today,
            added_by=user,
        )
        ledger = tickets.listing({"receipt": pr, "number": "RX-T01"})
        assert ledger["total"] == 1 and ledger["stats"]["count"] == 1
        key = ledger["rows"][0]["id"]
        entry = tickets.detail(pr, key)
        assert entry["file"] == original.name and entry["download"] and entry["lines"][0]["lot"] == "LOT"
        assert api.original(pr, entry["file"], action="tickets")["mime"] == "image/png"
        assert pr in tickets.download({"receipt": pr})
        assert api.listing({"receipt": pr})["submitted"] == 1
        result = api.detail(pr)
        assert result["lines"][0]["lots"][0]["days"] == 15 and result["can_order"]
        assert result["receiving"][0]["delivery"] == batch and result["amount"] == 50
        assert pr in api.download({"receipt": pr}, "lines")
        frappe.set_user(user)
        assert frappe.get_doc("Page", "regional-receipts").is_permitted()
        assert frappe.get_doc("Page", "regional-tickets").is_permitted()
        assert not tickets.detail(pr, key)["download"]
        assert api.preview(pr, original.name, action="tickets")["pages"] == 1
        assert any(e["op"] == "入库票证·预览" for e in tickets.detail(pr, key)["history"])
        try:
            api.original(pr, original.name, action="tickets")
        except frappe.PermissionError:
            frappe.clear_messages()
        else:
            raise AssertionError("Preview-only grant returned raw data")
        summary = api.listing({"receipt": pr})
        assert summary["total"] == 1 and not summary["can_export"] and summary["amounts"] is None
        result = api.detail(pr)
        assert "amount" not in result and "rate" not in result["lines"][0] and not result["can_order"]
        try:
            api.listing({"company": demo.OTHER_COMPANY})
        except frappe.PermissionError:
            frappe.clear_messages()
        else:
            raise AssertionError("Unassigned school accepted")
    finally:
        frappe.set_user("Administrator")
        frappe.db.rollback()
        frappe.clear_cache(user=user)
    return "Verified school receipt scope, installed trace fields, detail, evidence preview, audit and export"
