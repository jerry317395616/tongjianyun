"""Regional school alarms, per-camera ingestion, image separation and native finding lifecycle."""

import base64
import io
from datetime import datetime
from unittest.mock import patch

import frappe
import pytest
from PIL import Image

from tongjianyun.canteen_ops import common as c
from tongjianyun.tongjianyun_supervision import (
    alarm_input as source,
    alarm_findings as cases,
    regional_alarms as api,
    directory,
)

D = frappe._dict
NOW = datetime(2026, 12, 20, 10)
S = dict(
    id="A",
    title="甲校",
    area="东区",
    sites={"C": "中心食堂"},
    alarm_image=True,
    alarm_handle=True,
    alarm_review=True,
)
EV = D(
    company="A",
    canteen="C",
    name="alarm",
    camera="camera1",
    point_label="一号镜头",
    zone="备餐区",
    occurred_at=NOW,
    decision="待确认",
    alarm_type="厨房吸烟",
    severity="高风险",
    confidence="90.5",
    modified=NOW,
    history="[]",
)


def jpg(color="green"):
    output = io.BytesIO()
    Image.new("RGB", (32, 24), color).save(output, format="JPEG")
    return output.getvalue()


def event(point="camera1"):
    return dict(
        camera=point,
        event_id="test-01",
        type="smoking",
        confidence=94.5,
        occurred_at="2026-12-20T09:00:00+08:00",
        image_base64=base64.b64encode(jpg()).decode(),
    )


def test_camera_grants_and_event_validation():
    with pytest.raises(frappe.PermissionError):
        source._camera("camera2", ["camera1"])
    with patch.object(source, "_sender", return_value=["other"]):
        with pytest.raises(frappe.PermissionError):
            source.ingest(event())
    for invalid in (
        dict(confidence=101),
        dict(confidence=True),
        dict(type="other"),
        dict(event_id="..//"),
        dict(company="B"),
    ):
        with pytest.raises(frappe.ValidationError):
            source._parse(dict(event(), **invalid))
    assert source._when("2026-12-20T02:00:00Z", NOW, "Asia/Shanghai") == NOW
    for bad in ("2026-12-20 10:00:00", "2026-12-20T19:00:00+08:00"):
        with pytest.raises(frappe.ValidationError):
            source._when(bad, NOW, "Asia/Shanghai")


def test_private_rasters_only_and_detached_image_denied():
    assert source.normalized(jpg()).startswith(b"\xff\xd8")
    for payload in (b"not an image", b"<svg/>", b"\xff\xd8xx"):
        with pytest.raises(frappe.ValidationError):
            source.normalized(payload)
    with patch.object(
        frappe,
        "get_doc",
        return_value=D(
            is_private=1, attached_to_doctype=source.DT, attached_to_name="unrelated"
        ),
    ):
        with pytest.raises(frappe.PermissionError):
            source.picture(D(EV, snapshot_id="F"), "抓拍")


def test_direct_alarm_and_photo_grants_are_separate():
    def rights(user, keys):
        return directory._rights(
            user, D(assigned_role=user, jurisdiction="", actions="read," + keys), None
        )

    assert rights("监管检查员", "alarms,alarm_image,alarm_handle,alarm_review") == [
        "read",
        "alarms",
        "alarm_image",
    ]
    assert rights("集团管理员", "video,alarm_image,alarm_handle,alarm_review") == [
        "read",
        "video",
    ]
    assert rights("集团管理员", "alarms,alarm_handle,alarm_review") == [
        "read",
        "alarms",
    ]
    with (
        patch.object(api, "_one", return_value=(EV, dict(S, alarm_image=False))),
        patch.object(source, "picture") as get,
    ):
        assert not api.detail(EV.name)["actions"]
        with pytest.raises(frappe.PermissionError):
            api.image(EV.name, "抓拍", "v")
        get.assert_not_called()


def test_no_cross_school_drilldown_or_finding_mismatch():
    with (
        patch.object(api, "_scope", return_value={"A": S}),
        patch.object(frappe.db, "get_value", return_value="B"),
    ):
        with pytest.raises(frappe.PermissionError):
            api.detail("alarm")
        with pytest.raises(frappe.PermissionError):
            api.dashboard(dict(company="B"))
    doc = D(EV, decision="已确认", finding_id="task")
    f = D(
        company="B",
        canteen="C",
        source_type=c.CANTEEN,
        source="C",
        name="task",
        finding_key=cases.key(doc),
        assigned_to="x",
        due_date=NOW,
        progress="已销项",
    )
    row = api._row(doc, f, S)
    assert row["status"] == "待核对" and not row["owner"] and not row["finding"]


def test_summary_excludes_unconfirmed_false_alarms_and_splits_cameras():
    records = [
        dict(api._row(EV, None, S), status=stage)
        for stage in ("待确认", "误报", "已闭环", "待整改", "待复核")
    ]
    info = api._summary(records)
    assert (
        info["high"] == 4
        and info["confirmed"] == 3
        and info["rate"] == 33.3
        and info["review"] == 1
    )
    assert api._summary(records[:2])["rate"] is None
    records[-1]["camera"] = "other"
    assert api._stats(records, {"A": S})["repeat"][0]["count"] == 2


def test_version_rejection_review_and_no_external_identifiers():
    doc = D(EV, decision="已确认", finding_id="F")
    f = D(
        company="A",
        canteen="C",
        source="C",
        source_type=c.CANTEEN,
        finding_key=cases.key(doc),
        name="F",
        progress="待复核",
        assigned_to=frappe.session.user,
        modified=NOW,
    )
    with patch.object(cases, "linked", return_value=f):
        with pytest.raises(frappe.PermissionError):
            cases.process(doc, S, cases.version(doc, f), "通过", "ok", "", "")
        with pytest.raises(frappe.ValidationError):
            cases.process(doc, S, "old", "通过", "ok", "", "")
    rows = [dict(api._row(EV, None, S), status="已闭环")]
    q = D(company="A", start="2026-12-15", end="2026-12-20")
    with (
        patch.object(api, "_query", return_value=({}, q, {"A": S})),
        patch.object(api, "_load", return_value=rows),
        patch.object(api.flow, "_configured", return_value=True),
    ):
        _, report = api.ai_report(q)
        assert all(
            value not in str(report["facts"])
            for value in ("甲校", "一号镜头", "camera1", "备餐区")
        )
    with pytest.raises(frappe.ValidationError):
        api.analyze(q, "", "")


def test_native_desk_and_tables():
    with patch.object(api.board, "_scope", return_value=("系统管理员", None)):
        assert "summary" in api.dashboard()
    page = frappe.get_doc("Page", "regional-alarms")
    page.load_assets()
    assert "AI违规报警" in page.script and "复核通过" in page.script
    assert frappe.db.table_exists(source.DT)
    assert not any(r.write or r.create for r in frappe.get_meta(source.DT).permissions)


def test_disposable_camera_to_private_picture_and_school_review():
    if frappe.local.site != "tjy-demo.test":
        pytest.skip("Disposable installation only")
    frappe.db.savepoint("tjy_alarm")
    try:
        site = frappe.db.get_value(
            c.CANTEEN, {"disabled": 0}, ["name", "company"], as_dict=True
        )
        scope = {
            site.company: dict(
                S, id=site.company, sites={site.name: "第一食堂"}, video_manage=True
            )
        }
        with patch.object(api.video, "_scope", return_value=scope):
            cam = api.video.save_point(
                site.company, site.name, "测试点位", "示例", "alarm-only"
            )
            payload = event(cam)
            payload["occurred_at"] = (
                datetime.now().astimezone().isoformat(timespec="seconds")
            )
            with patch.object(source, "_sender", return_value=[cam]):
                record = source.ingest(payload)
                name = record["id"]
                assert source.ingest(payload) == {"id": name, "duplicate": True}
                with pytest.raises(frappe.ValidationError):
                    source.ingest(dict(payload, confidence=1))
                second = source.ingest(dict(payload, event_id="test-02"))["id"]
            row = api.detail(name)
            assert row["status"] == "待确认" and row["kind"] == "厨房吸烟"
            assert api.image(name, "抓拍", row["version"])["content"]
            assert (
                api.act(second, api.detail(second)["version"], "误报", "测试误报")
                == "误报"
            )
            assert api.act(name, row["version"], "确认") == "待下发"
            with pytest.raises(frappe.ValidationError):
                api.act(name, row["version"], "确认")
            with patch.object(
                cases,
                "candidates",
                return_value=[dict(value=frappe.session.user, label="测试人员")],
            ):
                assert (
                    api.act(
                        name,
                        api.detail(name)["version"],
                        "下发整改",
                        assignee=frappe.session.user,
                        due=api.today(),
                    )
                    == "待整改"
                )
            current = api.detail(name)
            f = frappe.get_doc(c.FINDING, current["finding"])
            assert f.source == site.name and f.finding_key == "TJA-" + name
            proof = source.save_file(
                "alarm-fix.jpg",
                jpg("blue"),
                c.FINDING,
                f.name,
                is_private=1,
                df="evidence",
            )
            f.reload()
            f.evidence = proof.file_url
            f.rectification = "完成现场整改"
            f.save()
            assert cases.submit(f, "提交整改") == "待复核"
            r = api.detail(name)
            assert api.image(name, "整改", r["version"])["content"]
            with pytest.raises(frappe.PermissionError):
                api.act(name, r["version"], "通过", "自行审核")
            original_user = frappe.session.user
            try:
                frappe.set_user("canteen-reader@example.com")
                assert api.act(name, r["version"], "通过", "复核属实") == "已闭环"
            finally:
                frappe.set_user(original_user)
            assert (
                api.dashboard(dict(company=site.company, view="analysis"))["summary"][
                    "rate"
                ]
                == 100
            )
    finally:
        frappe.db.rollback(save_point="tjy_alarm")


def test_sender_requires_token_identity_and_explicit_point_mapping():
    with (
        patch.object(frappe, "session", D(user="gateway@example.invalid")),
        patch.object(
            frappe, "conf", D(tjy_alarm_sources={"gateway@example.invalid": ["id1"]})
        ),
        patch.object(frappe, "get_request_header", return_value="") as header,
    ):
        with pytest.raises(frappe.PermissionError):
            source._sender()
        header.return_value = "token sample-only"
        assert source._sender() == ["id1"]
        frappe.session.user = "another-user"
        with pytest.raises(frappe.PermissionError):
            source._sender()
