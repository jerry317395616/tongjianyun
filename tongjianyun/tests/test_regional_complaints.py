"""Complaint workflow, data minimisation and scope tests. All fixtures roll back."""

from datetime import date, timedelta
from unittest.mock import patch

import frappe
import pytest
from frappe.utils import getdate, today

from tongjianyun.canteen_ops import family_menu
from tongjianyun.tongjianyun_supervision import (
    directory,
    regional_complaints as api,
    warning_rules,
    warning_sources,
)


def test_complaint_authority_and_access():
    grant = frappe._dict(
        assigned_role="监管检查员",
        jurisdiction="",
        actions="read,complaints,complaint_contact,complaint_media,complaint_export,complaint_follow,complaint_review",
    )
    assert directory._rights("监管检查员", grant, None) == ["read", "complaints"]
    grant.assigned_role = "集团管理员"
    grant.actions = "read,complaint_follow,complaint_media"
    assert directory._rights("集团管理员", grant, None) == ["read"]
    assert not warning_rules.permitted("complaint", {"warnings"})
    assert warning_rules.permitted("complaint", {"warnings", "complaints"})
    scope = {
        "A": dict(
            id="A", title="甲", area="东", sites={"one": "一"}, rights={"complaints"}
        )
    }
    with patch.object(api, "_schools", return_value=scope):
        for data in [dict(company="B"), dict(company="A", site="two"), dict(area="西")]:
            with pytest.raises(frappe.PermissionError):
                api.dashboard(data)
        with patch.object(
            api.board,
            "_rows",
            return_value=[
                frappe._dict(company="B", canteen="one"),
                frappe._dict(company="A", canteen="two"),
            ],
        ):
            assert api.dashboard({})["rows"] == []
            with pytest.raises(frappe.PermissionError):
                api.export_register(dict(mode="regional"))
        with patch.object(
            frappe.db,
            "get_value",
            return_value=frappe._dict(company="B", canteen="one"),
        ):
            with pytest.raises(frappe.PermissionError):
                api.detail("regional", "wrong")
    with patch.object(
        api, "_one", return_value=(frappe._dict(assignee="else"), scope["A"])
    ):
        for key in ("contact", "proof", "evidence"):
            with pytest.raises(frappe.PermissionError):
                api.sensitive("regional", "one", key)


def test_reporting_and_review_separation():
    d = date(2026, 12, 21)
    r = frappe._dict(
        company="A",
        canteen="site",
        stage="处理中",
        received_on=d,
        due_date=d,
        assignee=frappe.session.user,
    )
    s = dict(title="甲", sites={"site": "食堂"})
    on_time = api._row(r, s, d)
    late = api._row(r, s, d + timedelta(days=1))
    r.stage = "待复核"
    assert "复核办结" not in api._actions(r, "regional", {"complaint_review"})
    r.assignee = "independent"
    r.escalated = 1
    assert "复核办结" not in api._actions(r, "school", set())
    assert "复核办结" in api._actions(r, "regional", {"complaint_review"})
    r.stage = "已办结"
    r.closed_on = d + timedelta(days=2)
    closed = api._row(r, s, d + timedelta(days=5))
    assert closed["days"] == 2 and not closed["late"]
    assert api._actions(r, "regional", {"complaint_follow"}) == []
    assert api._match(late, "逾期未结") and not api._match(late, "期限内未结")
    assert api._match(on_time, "期限内未结") and not api._match(closed, "未办结")
    assert api._stats([late, closed]) == dict(
        total=2, closed=1, pending=1, late=1, rate=50, late_rate=50
    )
    assert api._stats([])["rate"] is None
    assert api._csv_cell(" =CMD").startswith("'")
    assert "138" not in api._mask("王某 138 1234 5678", "王某")


def test_pages_and_private_schema():
    for name in ("regional-complaints", "school-complaints"):
        page = frappe.get_doc("Page", name)
        page.load_assets()
        assert "\nfunction tjyComplaintUI(" in page.script
        assert "投诉办理" in page.script and "{% include" not in page.script
    assert not any(
        p.write or p.create or p.role != "System Manager"
        for p in frappe.get_meta(api.DT).permissions
    )
    assert frappe.get_meta(api.ops.OPINION).has_field("complaint_id")


@pytest.fixture
def case_site():
    user = frappe.session.user
    frappe.set_user("Administrator")
    frappe.db.savepoint("case_site")

    def seed(dt, **fields):
        doc = frappe.get_doc(dict(doctype=dt, **fields))
        doc.name = "case-" + frappe.generate_hash(length=10)
        doc.db_insert()
        return doc.name

    try:
        co = seed("Company", is_group=0, default_currency="CNY")
        site = seed(
            api.c.CANTEEN,
            company=co,
            canteen_name="测试食堂",
            service_mode="自主经营",
            disabled=0,
        )
        key = frappe.generate_hash(length=40)
        seed(
            api.ops.PUBLIC,
            company=co,
            canteen=site,
            docstatus=1,
            public_key=key,
            week_start=today(),
            operator_name="测试",
        )
        yield co, site, key
    finally:
        frappe.set_user(user)
        frappe.db.rollback(save_point="case_site")


def _account(co, role, actions=None):
    """Transaction-only identities, no email, passwords or commits."""

    def seed(dt, **fields):
        doc = frappe.get_doc(dict(doctype=dt, **fields))
        doc.db_insert()

    user = "case-" + frappe.generate_hash(length=10) + "@example.invalid"
    seed(
        "User",
        name=user,
        email=user,
        full_name="测试",
        first_name="测试",
        enabled=1,
        user_type="System User",
    )
    seed("Has Role", parent=user, parenttype="User", parentfield="roles", role=role)
    seed(
        "User Permission",
        user=user,
        allow="Company",
        for_value=co,
        apply_to_all_doctypes=1,
    )
    if actions:
        seed(
            directory.ACCESS,
            access_id=directory._grant_key(user, co),
            subject=user,
            company=co,
            assigned_role=role,
            actions=actions,
        )
    return user


def test_manual_complaint_flow(case_site):
    co, site, _ = case_site
    yesterday = str(getdate(today()) - timedelta(days=1))
    data = dict(
        company=co,
        site=site,
        date=yesterday,
        due=yesterday,
        category="供餐服务",
        channel="电话",
        content="测试人 13812345678 供餐晚",
        contact="测试人",
        phone="13812345678",
    )
    with pytest.raises(frappe.PermissionError):
        api.register(dict(data, company="wrong"))
    uid = api.register(data)
    q = dict(mode="regional", view="analysis", company=co, site=site, status="逾期未结")
    row = api.dashboard(q)
    assert row["stats"]["late"] == 1 and row["analysis"]["ranking"][0]["late"] == 1
    assert "138" not in api.export_register(q)
    v = api.detail("regional", uid)
    assert "测试人" not in v["content"] and "138" not in v["content"]
    assert api.sensitive("regional", uid, "contact")["phone"] == data["phone"]
    api.process("regional", uid, "督办", v["version"], dict(note="请核查"))
    with pytest.raises(frappe.ValidationError):
        api.process("regional", uid, "督办", v["version"], dict(note="重复"))
    v = api.detail("school", uid)
    assert (
        api.process(
            "school",
            uid,
            "受理分派",
            v["version"],
            dict(assignee="self", due=yesterday),
        )
        == "处理中"
    )
    v = api.detail("school", uid)
    assert (
        api.process(
            "school",
            uid,
            "答复并提请复核",
            v["version"],
            dict(result="已调查", reply="已说明"),
        )
        == "待复核"
    )
    with pytest.raises(frappe.PermissionError):
        api.process(
            "regional",
            uid,
            "复核办结",
            api.detail("regional", uid)["version"],
            dict(note="同人"),
        )
    s = dict(id=co, sites={site: "食堂"}, currency="CNY", kinds={"complaint"})
    assert len(warning_sources.collect(s, getdate(today()), {}, {})[0]) == 1
    reviewer = _account(co, "集团管理员", "read,complaints,complaint_review")
    frappe.set_user(reviewer)
    assert not api.local_sites()
    assert frappe.get_doc("Page", "regional-complaints").is_permitted()
    with pytest.raises(frappe.PermissionError):
        api.sensitive("regional", uid, "contact")
    with pytest.raises(frappe.PermissionError):
        api.export_register(q)
    assert (
        api.process(
            "regional",
            uid,
            "退回处理",
            api.detail("regional", uid)["version"],
            dict(note="请补充调查"),
        )
        == "处理中"
    )
    frappe.set_user("Administrator")
    api.process(
        "school",
        uid,
        "答复并提请复核",
        api.detail("school", uid)["version"],
        dict(result="调查完毕", reply="再次说明"),
    )
    frappe.set_user(reviewer)
    assert (
        api.process(
            "regional",
            uid,
            "复核办结",
            api.detail("regional", uid)["version"],
            dict(note="通过"),
        )
        == "已办结"
    )
    assert api.dashboard(q)["stats"]["total"] == 0
    assert not warning_sources.collect(s, getdate(today()), {}, {})[0]


def test_family_receipt_and_safety_link(case_site):
    co, site, key = case_site
    frappe.set_user("Guest")
    for kind in ("建议", "一般反馈"):
        family_menu.send_opinion(key, "供餐服务", "意见", feedback_kind=kind)
    assert not frappe.db.count(api.DT, dict(company=co))
    receipt = family_menu.send_opinion(
        key, "供餐服务", "投诉内容", feedback_kind="投诉"
    )
    safe = family_menu.send_opinion(
        key, "食品安全", "投诉安全问题", feedback_kind="投诉"
    )
    assert "待受理" in family_menu.read_reply(key, receipt)
    frappe.set_user("Administrator")
    for category in ("供餐服务", "食品安全"):
        row = api.dashboard(
            dict(mode="school", company=co, site=site, category=category)
        )["rows"][0]
        uid = row["id"]
        v = api.detail("school", uid)
        api.process(
            "school", uid, "受理分派", v["version"], dict(assignee="self", due=today())
        )
        v = api.detail("school", uid)
        args = (
            "school",
            uid,
            "答复并提请复核",
            v["version"],
            dict(result="仅供内部核查", reply="答复内容"),
        )
        if category == "食品安全":
            assert v["finding"] == "待整改"
            with pytest.raises(frappe.ValidationError):
                api.process(*args)
            assert "处理中" in family_menu.read_reply(key, safe)
        else:
            assert api.process(*args) == "待复核"
            response = family_menu.read_reply(key, receipt)
            assert "答复内容" in response and "内部" not in response


def test_director_assignment_private_picture_and_two_school_scope(case_site):
    import base64
    from io import BytesIO
    from PIL import Image

    co, site, key = case_site
    director = _account(co, api.roles.DIRECTOR)
    # The second school's account and access row confer no access to the first.
    other = _account("another-school", "集团管理员", "read,complaints")
    img = BytesIO()
    Image.new("RGB", (32, 32), "green").save(img, format="PNG")
    picture = base64.b64encode(img.getvalue()).decode()
    frappe.set_user(director)
    assert frappe.get_doc("Page", "school-complaints").is_permitted()
    assert set(api.local_sites()) == {site}
    uid = api.register(
        dict(
            company=co,
            site=site,
            channel="现场",
            date=today(),
            due=today(),
            category="供餐服务",
            content="服务反馈",
        ),
        picture,
    )
    assert api.sensitive("school", uid, "evidence").startswith("/9j/")
    with pytest.raises(frappe.PermissionError):
        api.detail("regional", uid)
    frappe.set_user(other)
    with pytest.raises(frappe.PermissionError):
        api.sensitive("regional", uid, "evidence")
    with pytest.raises(frappe.PermissionError):
        api.detail("regional", uid)
    frappe.set_user("Guest")
    receipt = family_menu.send_opinion(
        key, "供餐服务", "请求进一步核查", feedback_kind="建议"
    )
    frappe.set_user(director)
    src = frappe.db.get_value(api.ops.OPINION, {"company": co})
    uid = api.convert(src)
    with pytest.raises(frappe.ValidationError):
        api.convert(src)
    v = api.detail("school", uid)
    assert len(v["candidates"]) == 1
    api.process(
        "school",
        uid,
        "受理分派",
        v["version"],
        dict(assignee=v["candidates"][0]["value"], due=today()),
    )
    api.process(
        "school",
        uid,
        "答复并提请复核",
        api.detail("school", uid)["version"],
        dict(result="已调查", reply="已处理"),
    )
    assert "已处理" in family_menu.read_reply(key, receipt)
    frappe.set_user("Administrator")
    api.process(
        "school",
        uid,
        "复核办结",
        api.detail("school", uid)["version"],
        dict(note="通过"),
    )
    assert "已办结" in family_menu.read_reply(key, receipt)
