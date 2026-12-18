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


def _verify_rates(user, co, site, vendor):
    from datetime import timedelta

    from frappe.utils import getdate
    from openpyxl import load_workbook
    from tongjianyun.tongjianyun_supervision import supply_access, supply_pricing, supply_rates as api

    assert frappe.local.site == "tjy-demo.test"
    today = getdate()
    tomorrow = today + timedelta(days=1)
    last = str(today + timedelta(days=30))
    workbook = load_workbook(io.BytesIO(base64.b64decode(api.template(co, vendor))))
    assert workbook.active.max_row > 2
    workbook.active["D2"] = 4
    workbook.active["D3"] = 5
    buf = io.BytesIO()
    workbook.save(buf)
    lines = api.preview(co, vendor, base64.b64encode(buf.getvalue()).decode())
    assert len(lines) == 2
    batch = api.propose(co, vendor, str(today), last, lines, "测试站供货")

    def selected():
        return {r["id"]: r["version"] for r in api.listing()["rows"] if r["batch"] == batch}

    selection = selected()
    assert len(selection) == 2
    try:
        api.decide(selection, "通过")
    except frappe.PermissionError:
        frappe.clear_messages()
    else:
        raise AssertionError("Supply rate maker approved own batch")
    frappe.set_user("Administrator")
    assert api.decide(selection, "通过") == 2
    supply_access.configure(co, "申请", "关闭")
    frappe.set_user("buyer@example.com")
    visible = api.listing("buyer")
    rows = [r for r in visible["rows"] if r["batch"] == batch]
    assert len(rows) == 2 and all(r["status"] == "生效中" and not r["review"] for r in rows)
    assert all(r["company"] == co for r in visible["rows"])
    frappe.set_user(user)
    row = next(r for r in rows if r["code"] == lines[0]["code"])
    assert api.export_rates(selected())
    batch = api.propose(
        co,
        vendor,
        str(tomorrow),
        last,
        [dict(lines[0], rate="6")],
        "换价",
        replaces={row["code"]: row["id"]},
    )
    frappe.set_user("Administrator")
    assert api.decide(selected(), "通过") == 1
    prices = supply_pricing.candidates(co, row["currency"], today, tomorrow, site)[row["code"], row["unit"]]
    assert float(supply_pricing.select(prices, today, vendor).unit_rate) == 4
    assert float(supply_pricing.select(prices, tomorrow, vendor).unit_rate) == 6
    assert supply_pricing.select(prices, today, "other") is None
    assert not supply_pricing.candidates(co, row["currency"], today, tomorrow, "other").get(
        (row["code"], row["unit"])
    )
    frappe.set_user(user)


def _verify_admission(user, co, other, site, vendor, image):
    from datetime import timedelta
    from frappe.utils import getdate
    from tongjianyun.tongjianyun_supervision import admission_rules as rules, admissions as api

    assert frappe.local.site == "tjy-demo.test"
    today = getdate()
    admin = "Administrator"
    buyer = "buyer@example.com"
    director = "director-qht@example.com"

    def select(mode="region", company=co):
        return next(r for r in api.listing(mode)["rows"] if r["company"] == company and r["vendor"] == vendor)

    assert select()["status"] == "待补充准入"
    assert not rules.Gate(co, [vendor]).reason(vendor, today, site)
    api.configure(co, "两级审批", 1, 1, 0)
    assert rules.Gate(co, [vendor]).reason(vendor, today, site) == "待补充准入"
    frappe.set_user(buyer)
    assert frappe.get_doc("Page", "school-admissions").is_permitted()
    ver = select("school")["version"]
    case = api.submit(
        co,
        vendor,
        ver,
        "准入",
        "食材合作",
        mode="school",
        scope="蔬菜",
        last=str(today + timedelta(days=60)),
        attachment=image,
        kind="png",
    )
    pending = select("school")
    assert pending["actions"] == ["撤回"]
    try:
        api.decide(co, vendor, pending["version"], "通过", "本人审核", mode="school")
    except frappe.PermissionError:
        frappe.clear_messages()
    else:
        raise AssertionError("Self approval accepted")
    frappe.set_user(director)
    assert api.original(co, vendor, case, mode="school")["content"] == image
    assert (
        api.decide(co, vendor, select("school")["version"], "通过", "核对资质", mode="school") == "待区域审核"
    )
    frappe.set_user(user)
    assert all(r["company"] == co for r in api.listing()["rows"])
    assert api.decide(co, vendor, select()["version"], "通过", "复审通过") == "已通过"
    assert select()["status"] == "已准入"
    assert not rules.Gate(co, [vendor]).reason(vendor, today, site)
    assert rules.Gate(co, [vendor]).reason(vendor, today, "其他食堂")
    api.submit(co, vendor, select()["version"], "列入黑名单", "测试站隔离")
    frappe.set_user(admin)
    assert api.decide(co, vendor, select()["version"], "通过", "核对完成") == "已通过"
    assert rules.Gate(co, [vendor]).reason(vendor, today, site) == "黑名单"
    assert select(company=other)["status"] == "待补充准入"
    assert not rules.Gate(other, [vendor]).reason(vendor, today)
    api.submit(co, vendor, select()["version"], "解除黑名单", "记录留存")
    frappe.set_user(user)
    api.decide(co, vendor, select()["version"], "通过", "核对解除")
    assert select()["status"] == "已清退"
    frappe.set_user(admin)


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
                    "rates",
                    "rate_write",
                    "rate_review",
                    "rate_export",
                    "admissions",
                    "admit_apply",
                    "admit_review",
                    "admit_block",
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
        _verify_rates(user, co, site, vendor)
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
        _verify_admission(user, co, second, site, vendor, image)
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
    return "Verified regional supplier registration, shared record boundaries, private credentials, supply rates and admission controls"
