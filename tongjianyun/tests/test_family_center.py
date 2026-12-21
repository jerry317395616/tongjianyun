import base64
import io
import json
import frappe
import pytest
from PIL import Image
from frappe.utils import today
from tongjianyun.business_roles import DIRECTOR, PARENT
from tongjianyun.tests.test_cockpit import kitchen as kitchen
from tongjianyun.tests.test_regional_complaints import _account
from tongjianyun.tongjianyun_family import access as a, portal, publishing as p
from tongjianyun.tongjianyun_school import registers


def seed(dt, **fields):
    doc = frappe.get_doc(dict(doctype=dt, **fields))
    doc.name = fields.get("name") or frappe.generate_hash(length=16)
    doc.db_insert()
    return doc.name


def family(co, name="学生甲"):
    account = "guardian-" + frappe.generate_hash(length=10) + "@example.invalid"
    seed(
        "User",
        name=account,
        email=account,
        enabled=1,
        user_type="Website User",
        first_name="学生家长",
    )
    seed(
        "Has Role", parent=account, parenttype="User", parentfield="roles", role=PARENT
    )
    guardian = seed("Guardian", user=account, guardian_name="家长测试")
    batch = seed(
        "Student Batch Name",
        company=co,
        batch_name="二班" + frappe.generate_hash(length=8),
        disabled=0,
    )
    pupil = seed("Student", student_name=name, custom_student_batch=batch, enabled=1)
    seed(
        "Student Guardian",
        parent=pupil,
        parenttype="Student",
        parentfield="guardians",
        guardian=guardian,
    )
    return account, pupil


def send(kitchen, kind, form, scope="本校家长", attachments="[]"):
    x = p.preview(*kitchen, kind, today(), today(), form)
    assert x["rows"]
    return p.submit(
        *kitchen, kind, today(), today(), form, scope, x["stamp"], attachments, 1
    )


def approve(kitchen, key, action="审核发布"):
    version = str(frappe.get_doc(a.DT, key).modified)
    return p.decide(*kitchen, key, version, action)


def picture():
    f = io.BytesIO()
    Image.new("RGB", (128, 128), "orange").save(f, format="PNG")
    return base64.b64encode(f.getvalue()).decode()


def test_sources(kitchen):
    co, site = kitchen
    desk = p.desk(co, site)
    assert len(desk["kinds"]) >= 17 and desk["total"] == 0
    for k in desk["kinds"]:
        if k in ("committee", "child", "market", "notice", "live"):
            p.choices(co, site, k)
            continue
        v = p.preview(co, site, k, today(), today(), {})
        assert "rows" in v
    with pytest.raises(frappe.PermissionError):
        portal.options()
    with pytest.raises(frappe.PermissionError):
        p.desk(co, "unassigned")


def test_consent(kitchen):
    co, site = kitchen
    parent, pupil = family(co)
    reviewer = _account(co, DIRECTOR)
    key = send(kitchen, "notice", {"title": "本周提示", "body": "请核对食谱"})
    with pytest.raises(frappe.PermissionError):
        approve(kitchen, key)
    frappe.set_user(parent)
    assert [v["site"] for v in portal.options()["sites"]] == [site]
    assert not portal.feed(site, today())["items"]
    with pytest.raises(frappe.PermissionError):
        p.desk(*kitchen)
    frappe.set_user(reviewer)
    assert approve(kitchen, key) == "已发布"
    with pytest.raises(frappe.ValidationError):
        p.decide(*kitchen, key, "old", "撤回")
    frappe.set_user(parent)
    feed = portal.feed(site, today())
    assert feed["items"][0]["rows"][0][
        "title"
    ] == "本周提示" and reviewer not in json.dumps(feed)
    frappe.set_user(reviewer)
    approve(kitchen, key, "撤回")
    frappe.set_user(parent)
    assert not portal.feed(site, today())["items"]
    frappe.db.set_value("Student", pupil, "enabled", 0)
    with pytest.raises(frappe.PermissionError):
        portal.feed(site, today())


def test_children_and_membership(kitchen):
    co, site = kitchen
    guardian, student = family(co)
    other, _ = family(co, "学生乙")
    foreign, not_mine = family("elsewhere")
    reviewer = _account(co, DIRECTOR)
    with pytest.raises(frappe.ValidationError):
        p.preview(*kitchen, "child", today(), today(), {"subject": not_mine})
    grant = send(kitchen, "committee", {"subject": guardian})
    note = send(
        kitchen, "notice", {"title": "受限可见", "body": "仅限家委会"}, "家委会"
    )
    record = send(
        kitchen,
        "child",
        dict(subject=student, title="营养午餐", slot="午餐", body="学期内供餐"),
    )
    frappe.set_user(reviewer)
    for key in (grant, note, record):
        approve(kitchen, key)
    frappe.set_user(other)
    assert not portal.feed(site, today())["items"]
    assert not portal.mine(site)["children"][0]["meals"]
    frappe.set_user(foreign)
    with pytest.raises(frappe.PermissionError):
        portal.mine(site)
    frappe.set_user(guardian)
    assert len(portal.feed(site, today())["items"]) == 1
    assert portal.mine(site)["children"][0]["meals"][0]["title"] == "营养午餐"
    frappe.set_user(reviewer)
    approve(kitchen, grant, "撤回")
    frappe.set_user(guardian)
    assert not portal.feed(site, today())["items"]


def test_reviewed_media(kitchen):
    co, site = kitchen
    parent, _ = family(co)
    reviewer = _account(co, DIRECTOR)
    raw = picture()
    ref = registers.save(
        co,
        site,
        "mealphoto",
        today(),
        {"餐次": "午餐", "菜品名称": "青菜", "拍摄时间": "11:30", "记录人": "校内人员"},
        image=raw,
    )
    content = p.original(co, site, "food", today(), ref)
    key = send(
        kitchen,
        "food",
        {},
        attachments=json.dumps([dict(label="菜品照片", ref=ref, body=raw)]),
    )
    frappe.set_user(parent)
    with pytest.raises(frappe.PermissionError):
        portal.media(site, today(), key, 0)
    frappe.set_user(reviewer)
    assert p.proof(co, site, key, 0)["body"] == content
    approve(kitchen, key)
    frappe.set_user(parent)
    assert portal.media(site, today(), key, 0)["body"] == content
    data = portal.feed(site, today())
    assert ref not in json.dumps(data) and "校内人员" not in str(data)
    frappe.set_user(reviewer)
    approve(kitchen, key, "撤回")
    frappe.set_user(parent)
    with pytest.raises(frappe.PermissionError):
        portal.media(site, today(), key, 0)


def test_comparison():
    r = dict(code="A", unit="kg", currency="CNY", rate="4", meta="采价")
    good = dict(r, rate="5")
    assert not portal._compare(
        r, dict(guide=[dict(good, unit="g")], market=[dict(good, code="B")])
    )
    assert "-20.0%" in portal._compare(r, dict(guide=[good], market=[]))["教育局指导价"]
    assert not portal._compare(r, dict(guide=[good, good], market=[]))


def test_complaints_and_qr(kitchen):
    co, site = kitchen
    one, _ = family(co)
    two, _ = family(co)
    qr = p.qr(co, site)
    assert qr["link"].endswith("/family_center") and len(qr["matrix"]) > 12
    frappe.set_user(one)
    with pytest.raises(frappe.PermissionError):
        p.qr(*kitchen)
    portal.complain(site, "供餐服务", "今天午餐供餐较晚，请核查。")
    assert portal.mine(site)["cases"][0]["status"] == "待受理"
    frappe.set_user(two)
    assert not portal.mine(site)["cases"]
    frappe.set_user("Administrator")
    assert len(p.logs(*kitchen)) >= 2
    assert one not in str(p.logs(*kitchen))


def test_live(kitchen, monkeypatch):
    from datetime import datetime

    co, site = kitchen
    parent, _ = family(co)
    reviewer = _account(co, DIRECTOR)
    camera = frappe._dict(
        name="camera-1", zone="洗消区", point_label="东侧", modified="a"
    )
    monkeypatch.setattr(p.sources, "points", lambda ctx: {camera.name: camera})
    monkeypatch.setattr(portal.video_gateway, "config", lambda: True)
    monkeypatch.setattr(
        portal.video_gateway,
        "open_streams",
        lambda points, cfg: {
            camera.name: dict(
                mode="hls", url="https://stream.example.invalid/temporary", ttl=60
            )
        },
    )
    now = datetime.fromisoformat(today() + " 11:30")
    monkeypatch.setattr(a, "now_datetime", lambda: now)
    key = send(
        kitchen, "live", dict(subject=camera.name, opens="11:10", closes="12:10")
    )
    frappe.set_user(reviewer)
    approve(kitchen, key)
    frappe.set_user(parent)
    info = portal.feed(site, today())["items"][0]
    assert (
        info["playable"] and camera.name not in str(info) and "https" not in str(info)
    )
    assert portal.watch(site, key)["ttl"] == 60 and portal.still_open(site, key)
    camera.modified = "b"
    with pytest.raises(frappe.PermissionError):
        portal.watch(site, key)
    camera.modified = "a"
    now = now.replace(hour=13)
    with pytest.raises(frappe.PermissionError):
        portal.still_open(site, key)
    assert not portal.feed(site, today())["items"][0]["playable"]


def test_trace(monkeypatch):
    ctx = frappe._dict(co="学校甲", currency="CNY", filters={"canteen": "canteen"})
    raw = dict(
        id="PR-1",
        reference="PO-1",
        kind="入库",
        vendor="vendor",
        supplier="供应商甲",
        title="土豆",
        code="a",
        unit="kg",
        qty=5,
        amount=15,
        time=today(),
        person="内部验收人",
    )
    monkeypatch.setattr(p.sources.business, "trace", lambda *_: {"rows": [raw]})
    data = {
        "Purchase Order": [
            frappe._dict(name="PO-1", supplier="vendor", transaction_date=today())
        ],
        p.c.DELIVERY: [
            frappe._dict(
                name="D-1", supplier="vendor", purchase_order="PO-1", progress="已送达"
            )
        ],
        p.c.RECEIVING: [
            frappe._dict(
                purchase_receipt="PR-1",
                supplier="vendor",
                delivery="D-1",
                arrived_at=today(),
                received_at=today(),
            )
        ],
    }
    monkeypatch.setattr(p.sources.board, "_rows", lambda dt, filters, cols: data[dt])
    result = p.sources.trace(ctx, None, "receipt")
    assert "内部验收人" not in str(result)
    fields = result[0]["fields"]
    assert (
        fields["配送批次"] == "D-1"
        and fields["关联采购单"] == "PO-1"
        and fields["收货数量"] == "5 kg"
    )


def test_page(kitchen):
    from frappe.utils.jinja import get_jenv
    from tongjianyun.www import family_center
    from tongjianyun.meal_supplier_portal import website_home
    from tongjianyun.tongjianyun_school import api

    co, site = kitchen
    assert api.dashboard(co, site)["publishing"]
    page = frappe.get_doc("Page", "family-publishing")
    page.load_assets()
    assert page.is_permitted() and "家长监督中心" in page.script
    parent, _ = family(co)
    frappe.set_user(parent)
    assert not page.is_permitted()
    ctx = frappe._dict()
    family_center.get_context(ctx)
    assert ctx.no_cache and website_home(parent) == "/family_center"
    assert get_jenv().get_template("tongjianyun/www/family_center.html")
    frappe.set_user("Guest")
    with pytest.raises(frappe.PermissionError):
        portal.options()
    with pytest.raises(frappe.Redirect):
        family_center.get_context(frappe._dict())
