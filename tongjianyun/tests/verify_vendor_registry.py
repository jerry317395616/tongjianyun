"""Exercise actual writes on the two-school CI site only. Do not send invitations."""

import base64
import io

import frappe
from PIL import Image

from tongjianyun import demo
from tongjianyun.canteen_ops import common as c
from tongjianyun.tongjianyun_supervision import (
    directory,
    vendor_registry as registry,
    vendor_certificates as certs,
)


def verify():
    demo._require_demo()
    assert frappe.local.site == "tjy-demo.test"
    initial = frappe.session.user
    assert initial == "Administrator"
    frappe.flags.mute_emails = True
    co = demo.COMPANY
    second = demo.OTHER_COMPANY
    site = frappe.db.get_value(c.CANTEEN, dict(company=co), "name")
    user = "regional-vendor-test@example.com"
    try:
        demo._user(co, user, "集团管理员")
        frappe.clear_cache(user=user)
        directory.set_access(
            dict(
                user=user,
                company=co,
                actions=[
                    "read",
                    "vendors",
                    "vendor_add",
                    "vendor_edit",
                    "vendor_cert",
                    "vendor_proof",
                    "vendor_cert_edit",
                ],
            )
        )
        frappe.set_user(user)
        assert not frappe.has_permission("Supplier", "write")
        assert frappe.get_doc("Page", "regional-vendors").is_permitted()
        info = dict(
            title="验收用供应企业", kind="Company", credit_code="913000000000000021", categories="蔬菜"
        )
        agreement = dict(company=co, sites=[site], stage="合作中")
        vendor = registry.create(info, agreement)
        row = registry.detail(vendor)
        assert row["editable"] and row["restricted"]
        registry.edit(vendor, row["version"], dict(info, title="验收用供应企业甲", phone="12345678"))
        row = registry.detail(vendor)
        assert any(
            log["event_type"] == "供应商·更新档案" and log["summary"] == "名称、电话" for log in row["logs"]
        )
        assert row["title"] == "验收用供应企业甲" and row["profile"]["phone"] == "12345678"
        registry.cooperate(
            vendor, row["cooperation"][0]["version"], dict(agreement, contract="合同01"), "update"
        )
        payload = dict(
            company=co,
            site=site,
            kind="食品经营许可证",
            number="CI-01",
            issuer="演示",
            start="2026-01-01",
            end="2029-12-31",
        )
        key = certs.register(vendor, payload)
        draft = registry.detail(vendor)["certificates"][0]
        assert draft["editable"] and draft["id"] == key
        buf = io.BytesIO()
        Image.new("RGB", (6, 3), (241, 245, 243)).save(buf, format="PNG")
        image = base64.b64encode(buf.getvalue()).decode()
        certs.register(
            vendor, payload, cert=key, version=draft["version"], attachment=image, kind="png", action="submit"
        )
        assert frappe.db.get_value(c.CREDENTIAL, key, "docstatus") == 1
        assert certs.original(vendor, key)["mime"] == "image/png"
        frappe.set_user(initial)
        row = registry.detail(vendor)
        registry.cooperate(
            vendor, row["version"], dict(company=second, stage="合作中", contract="另一学校合同"), "link"
        )
        assert {a.company for a in frappe.get_doc("Supplier", vendor).allowed_companies} == {co, second}
        assert len(registry.detail(vendor)["cooperation"]) == 2
        frappe.set_user(user)
        row = registry.detail(vendor)
        assert (
            not row["editable"]
            and len(row["cooperation"]) == 1
            and row["cooperation"][0]["contract"] == "合同01"
        )
        try:
            registry.edit(vendor, row["version"], info)
        except frappe.PermissionError:
            frappe.clear_messages()
        else:
            raise AssertionError("A scoped user edited a shared company")
        visible = registry.listing()
        assert len([r for r in visible["rows"] if r["id"] == vendor]) == 1
    finally:
        frappe.set_user(initial)
        frappe.db.rollback()
        frappe.clear_cache(user=user)
    return "Verified regional supplier registration, shared record boundaries and private credentials"
