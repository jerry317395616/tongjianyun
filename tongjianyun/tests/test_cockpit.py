"""Transactional tests. No real identities, gateway calls or stock postings."""

import base64
import io
import json
from unittest.mock import patch

import frappe
import pytest
from frappe.utils import today, now_datetime
from PIL import Image
from tongjianyun.tongjianyun_cockpit import access as ac, api, devices, registry
from tongjianyun.tests.test_regional_complaints import _account


@pytest.fixture
def kitchen():
    user = frappe.session.user
    frappe.set_user("Administrator")
    frappe.db.savepoint("cockpit")

    def insert(dt, **fields):
        doc = frappe.get_doc(dict(doctype=dt, **fields))
        doc.name = "cockpit-" + frappe.generate_hash(length=10)
        doc.db_insert()
        return doc.name

    try:
        co = insert("Company", is_group=0, default_currency="CNY")
        site = insert(
            ac.c.CANTEEN,
            company=co,
            canteen_name="测试食堂",
            service_mode="自主经营",
            disabled=0,
        )
        yield co, site
    finally:
        frappe.set_user(user)
        frappe.db.rollback(save_point="cockpit")


def test_installed(kitchen):
    co, site = kitchen
    page = frappe.get_doc("Page", ac.PAGE)
    page.load_assets()
    assert "智慧食堂驾驶舱" in page.script
    assert page.is_permitted()
    assert len(frappe.get_doc("Sidebar", "智慧食堂驾驶舱").items) == 9
    for (
        tab
    ) in "home teams notices records trace meals alerts environment devices".split():
        assert api.dashboard(site, tab)["checked"]
    assert api.dashboard(site)["menus"]["actual"] is None
    assert len(api.options()["ledgers"]) >= 16
    assert api.options()["standards"]["6–8 岁 · 女"]["energy"] == 1550


def test_boundary(kitchen):
    co, site = kitchen
    user = _account(co, "集团管理员", "read,cockpit,edit")
    unassigned = _account(co, "集团管理员", "read")
    director = _account(co, "园务负责人")
    outside = _account("other-school", "园务负责人")
    frappe.set_user(user)
    assert ac.context(site).id == site
    for fn in [
        lambda: api.dashboard(site, "records"),
        lambda: api.dashboard(site, "meals"),
        lambda: api.export(site),
        lambda: registry.save(site, {}),
        lambda: devices.configure(site, {}),
    ]:
        with pytest.raises(frappe.PermissionError):
            fn()
    for u in (unassigned, outside, "Guest"):
        frappe.set_user(u)
        with pytest.raises(frappe.PermissionError):
            api.dashboard(site)
    frappe.set_user(director)
    assert api.dashboard(site)["checked"]


def test_audited_releases(kitchen):
    co, site = kitchen
    author = _account(co, "食品安全员")
    reviewer = _account(co, "园务负责人")
    frappe.set_user(author)
    info = dict(
        day=today(),
        kind="营业执照",
        title="测试登记",
        cleared=1,
        note="仅展示已确认内容",
        person="内部",
    )
    buf = io.BytesIO()
    Image.new("RGB", (24, 24), (50, 78, 120)).save(buf, format="PNG")
    key = registry.save(site, info, image=base64.b64encode(buf.getvalue()).decode())
    assert registry.public_rows(site) == []
    first = api.dashboard(site, "notices")["rows"][0]["version"]
    with pytest.raises(frappe.PermissionError):
        registry.save(site, info, "公示", key, first)
    frappe.set_user(reviewer)
    registry.save(site, info, "公示", key, first)
    frappe.set_user("Guest")
    rows = registry.public_rows(site)
    assert len(rows) == 1 and "内部" not in str(rows) and "history" not in rows[0]
    assert registry.public_image(site, key)
    frappe.set_user(reviewer)
    version = api.dashboard(site, "notices")["rows"][0]["version"]
    registry.save(site, info, "撤下", key, version)
    with pytest.raises(frappe.PermissionError):
        registry.public_image(site, key)


def test_controls_and_export(kitchen):
    co, site = kitchen
    registry.save(
        site,
        dict(
            kind="监督检查",
            day=today(),
            title="=1+1",
            person="甲",
            slot="午餐",
            unit="某单位",
        ),
    )
    registry.save(
        site,
        dict(
            kind="反食品浪费登记", day=today(), title="早餐", amount="10", waste="1.2"
        ),
    )
    assert api.dashboard(site, "notices")["ratio"] == 12
    assert "'=1+1" in api.export(site, dict(slot="午餐", person="甲"))
    assert "1+1" not in api.export(site, dict(person="乙"))
    assert api.dashboard(site, "records")["counts"] == [2, 2, 2]


def test_devices(kitchen, monkeypatch):
    co, site = kitchen
    camera = devices.camera(site, "测试", "热加工间", "channel1")
    gateway = _account(co, "食品安全员")
    monkeypatch.setitem(frappe.conf, "tjy_cockpit_gateway_user", gateway)
    for kind, values in zip(
        ac.DEVICES,
        [
            dict(minutes=30),
            dict(minutes=50),
            dict(temp=15, rh=66),
            dict(gas=25),
            dict(count=1),
            dict(closed=99),
            dict(kg=3.25, reference="delivery"),
            dict(grams=150, temp=3),
            dict(running=1),
        ],
        strict=True,
    ):
        frappe.set_user("Administrator")
        info = dict(title=kind, kind=kind, zone=ac.ZONES[0], max=20, camera=camera)
        result = devices.configure(site, info)
        frappe.set_user(gateway)
        e = dict(
            **values,
            event_id="ev1",
            at=str(now_datetime()),
            title="测试",
            slot="午餐",
            person="测试员",
        )
        headers = {"Authorization": "token gateway", "X-Device-Key": "x" * 32}
        with patch.object(frappe, "get_request_header", side_effect=headers.get):
            with pytest.raises(frappe.PermissionError):
                devices.ingest(result["id"], e)
            headers["X-Device-Key"] = result["token"]
            assert not devices.ingest(result["id"], e)["duplicate"]
            assert devices.ingest(result["id"], e)["duplicate"]
            with pytest.raises(frappe.ValidationError):
                devices.ingest(result["id"], dict(e, title="修改"))
    frappe.set_user("Administrator")
    home = api.dashboard(site)
    assert len(home["devices"]) == 9
    assert home["samples"][0]["grams"] == 150
    assert len(api.dashboard(site, "environment")["rows"]) == 6
    assert api.dashboard(site, "trace")["weights"][0]["kg"] == 3.25
    assert all("secret" not in d for d in home["devices"])
    assert (
        json.loads(
            frappe.db.get_value(
                ac.DEVICE, dict(canteen=site, kind="可燃气体"), "last_reading"
            )
        )["state"]
        == "告警"
    )


def test_camera_ingestion(kitchen, monkeypatch):
    from datetime import datetime, timezone

    co, site = kitchen
    camera = devices.camera(site, "取样间", "留样区", "sample-cam")
    d = devices.configure(
        site, dict(title="分析终端", kind="AI分析盒", zone="留样区", camera=camera)
    )
    gateway = _account(co, "食品安全员")
    monkeypatch.setitem(frappe.conf, "tjy_cockpit_gateway_user", gateway)
    monkeypatch.setitem(frappe.conf, "tjy_alarm_sources", {gateway: [camera]})
    buf = io.BytesIO()
    Image.new("RGB", (80, 60), (70, 33, 81)).save(buf, format="JPEG")
    event = dict(
        event_id="alarm1",
        running=1,
        at=str(now_datetime()),
        alarm=dict(
            event_id="no_hat-1",
            type="no_hat",
            camera=camera,
            occurred_at=datetime.now(timezone.utc).isoformat(),
            confidence=91.3,
            image_base64=base64.b64encode(buf.getvalue()).decode(),
        ),
    )
    frappe.set_user(gateway)
    with patch.object(
        frappe,
        "get_request_header",
        side_effect={"Authorization": "token gateway", "X-Device-Key": d["token"]}.get,
    ):
        assert devices.ingest(d["id"], event)["state"] == "告警"
    frappe.set_user("Administrator")
    a = api.dashboard(site, "alerts")["alarms"][0]
    assert a["title"] == "未佩戴工作帽" and a["device"] == d["id"] and a["uploaded"]
    assert devices.snapshot(site, a["id"])


def test_model_validation(kitchen):
    import struct

    co, site = kitchen

    def pack(body):
        b = json.dumps(body).encode()
        b += b" " * (-len(b) % 4)
        return struct.pack("<4sIII4s", b"glTF", 2, len(b) + 20, len(b), b"JSON") + b

    with pytest.raises(frappe.ValidationError):
        registry._glb(pack({"images": [{"uri": "remote"}]}))
    model = base64.b64encode(pack(dict(asset={"version": "2.0"}, nodes=[]))).decode()
    key = registry.save(
        site, dict(kind="场景模型", day=today(), title="实景"), image=model
    )
    assert api.dashboard(site, "devices")["model"] == key
    assert registry.attachment(site, key) == model
    devices.disable_models(site, key)
    assert api.dashboard(site, "devices")["model"] is None


def test_legacy_supplier_scope(kitchen):
    from tongjianyun.tongjianyun_supervision import vendor_scope
    from tongjianyun.tongjianyun_cockpit import business

    co, site = kitchen
    for company in (co, "other-school"):
        key = "vendor-" + frappe.generate_hash(length=10)
        frappe.get_doc(
            dict(
                doctype="Supplier",
                name=key,
                supplier_name="供应商测试",
                is_internal_supplier=0,
            )
        ).db_insert()
        frappe.get_doc(
            dict(
                doctype="Party Account",
                name=frappe.generate_hash(length=10),
                company=company,
                parent=key,
                parenttype="Supplier",
                parentfield="accounts",
            )
        ).db_insert()
        if company == co:
            mine = key
    ctx = ac.context(site)
    assert set(business.suppliers(ctx)) == {mine}
    assert business.suppliers(ctx)[mine]["contract"] is None
    frappe.get_doc(
        dict(
            doctype=vendor_scope.COOP,
            name=frappe.generate_hash(length=10),
            supplier=mine,
            company=co,
            sites='["another-kitchen"]',
        )
    ).db_insert()
    assert not business.suppliers(ctx)
