"""Video separation, playback tickets, revocation and audit storage."""

from datetime import timedelta
from unittest.mock import patch

import frappe
import pytest

from tongjianyun.tongjianyun_supervision import (
    directory,
    regional_video as api,
    video_gateway as gw,
)

D = frappe._dict
S = dict(
    id="A",
    sites={"K": "食堂"},
    video_live=True,
    video_manage=True,
    video_audit=True,
    video_patrol=True,
)
P = D(
    name="cam1",
    company="A",
    canteen="K",
    point_label="东门",
    zone="备餐",
    channel_id="id001",
    modified="v1",
    disabled=0,
)
CHOICE = [dict(id=P.name, version="v1")]
CFG = ("https://api.example.invalid", "https://media.example.invalid", "s" * 32)
ANSWER = dict(gw.binding(P), ticket="X" * 32, mode="whep", ttl=90)


def test_video_requires_direct_school_grants():
    def rights(role, actions):
        return directory._rights(
            role,
            D(assigned_role=role, jurisdiction="", actions="read," + actions),
            None,
        )

    keys = "video_live,video_manage,video_audit,video_patrol"
    assert rights("集团管理员", keys) == ["read"]
    assert rights("集团管理员", "video,video_patrol") == ["read", "video"]
    assert rights("监管检查员", "video," + keys) == ["read", "video", "video_live"]
    assert "video_patrol" in rights("集团管理员", "video," + keys)


def test_missing_gateway_is_off_not_online_and_channel_is_private():
    with (
        patch.object(api, "_scope", return_value={"A": dict(S, video_manage=False)}),
        patch.object(
            api.board,
            "_rows",
            return_value=[
                P,
                D(P, name="other", company="B"),
                D(P, name="wrong", canteen="no"),
            ],
        ),
        patch.object(gw, "config", return_value=None),
        patch.object(gw, "_post") as post,
    ):
        data = api.dashboard()
        assert len(data["points"]) == 1
        assert (
            data["points"][0]["state"] == "unbound"
            and data["points"][0]["channel"] is None
        )
        with pytest.raises(frappe.ValidationError):
            api.play(CHOICE)
        post.assert_not_called()


def test_reject_mixed_batch_stale_disabled_and_ungranted():
    with patch.object(api.board, "_rows", return_value=[P]) as rows:
        for selection in (
            CHOICE + [dict(id="other", version="1")],
            [dict(id="cam1", version="expired")],
        ):
            with pytest.raises(frappe.PermissionError):
                api._selection(selection, {"A": S})
        with pytest.raises(frappe.PermissionError):
            api._selection(CHOICE, {"A": dict(S, video_live=False)})
        with pytest.raises(frappe.ValidationError):
            api._selection(CHOICE * 2, {"A": S})
        with pytest.raises(frappe.ValidationError):
            api._selection(CHOICE * 17, {"A": S})
        rows.return_value = [D(P, disabled=1)]
        with pytest.raises(frappe.PermissionError):
            api._selection(CHOICE, {"A": S})


def test_gateway_strict_ownership_ttl_and_host():
    with patch.object(gw, "_post", return_value=[ANSWER]) as post:
        stream = gw.open_streams({"cam1": P}, CFG)["cam1"]
        assert stream["url"] == CFG[1] + "/live/whep/" + "X" * 32
        assert set(stream) == {"url", "ttl", "mode"}
        for change in (
            dict(school="B"),
            dict(canteen="no"),
            dict(channel="unbound"),
            dict(mode="iframe"),
            dict(ticket="https://other.example.invalid/live"),
            dict(ttl=400),
            dict(ttl=0),
        ):
            post.return_value = [dict(ANSWER, **change)]
            assert not gw.open_streams({"cam1": P}, CFG)
        post.return_value = [ANSWER, ANSWER]
        assert not gw.open_streams({"cam1": P}, CFG)
        post.return_value = [dict(ANSWER, status="online")]
        assert gw.status({"cam1": P}, CFG) == {"cam1": "online"}


def test_gateway_never_follows_redirects_or_returns_untrusted_errors():
    with patch.object(gw.requests, "Session") as factory:
        session = factory.return_value.__enter__.return_value
        response = session.post.return_value.__enter__.return_value
        response.status_code = 302
        assert gw._post(CFG, "live", [gw.binding(P)]) == []
        assert session.post.call_args.kwargs["allow_redirects"] is False
        response.status_code = 200
        response.iter_content.return_value = [b'{"channels":[]}']
        assert gw._post(CFG, "live", []) == []
        response.iter_content.return_value = [b"a" * (gw.MAX_BYTES + 1)]
        assert gw._post(CFG, "status", []) == []


def test_registration_does_not_accept_urls_or_unowned_canteens():
    with (
        patch.object(directory, "_locked"),
        patch.object(api, "_scope", return_value={"A": S}),
    ):
        with pytest.raises(frappe.PermissionError):
            api.save_point("A", "unrelated", "name", "area", "abc")
        with pytest.raises(frappe.ValidationError):
            api.save_point("A", "K", "name", "area", "rtsp://invalid")
        with pytest.raises(frappe.PermissionError):
            api.records(company="B")
        with pytest.raises(frappe.ValidationError):
            api.records(start="2025-01-01", end="2025-10-01")


def test_patrol_needs_playback_confirmation():
    with patch.object(api, "_session", return_value=(P, D(result="已签发"))) as session:
        with pytest.raises(frappe.ValidationError):
            api.patrol("id", "未见异常")
        session.return_value = P, D(result="开始播放", confirmed_at=api.now_datetime())
        with pytest.raises(frappe.ValidationError):
            api.patrol("id", "发现异常", " ")
        with pytest.raises(frappe.ValidationError):
            api.patrol("id", "未见异常", "https://test.invalid")


def test_real_metadata_and_new_install():
    with (
        patch.object(api.board, "_scope", return_value=("系统管理员", None)),
        patch.object(gw, "config", return_value=None),
    ):
        assert api.dashboard()["configured"] is False
    page = frappe.get_doc("Page", "regional-video")
    page.load_assets()
    assert "自动轮巡" in page.script
    for dt in (api.POINT, api.LOG):
        assert frappe.db.table_exists(dt)
        assert not any(r.write or r.create for r in frappe.get_meta(dt).permissions)


def test_real_device_ticket_and_patrol_lifecycle():
    if frappe.local.site != "tjy-demo.test":
        pytest.skip("Use only the disposable installation")
    frappe.db.savepoint("video_test")
    try:
        site = frappe.db.get_value(
            api.c.CANTEEN, {"disabled": 0}, ["name", "company"], as_dict=True
        )
        assert site
        co = site.company
        scope = {co: dict(S, id=co, sites={site.name: "test"})}
        with (
            patch.object(api, "_scope", return_value=scope),
            patch.object(gw, "config", return_value=CFG),
            patch.object(
                gw,
                "_post",
                side_effect=lambda cfg, op, items: [
                    dict(r, ticket="x" * 36, mode="whep", ttl=60, status="online")
                    for r in items
                ],
            ),
        ):
            camera = api.save_point(co, site.name, "测试点位", "示例区域", "ci001")
            with pytest.raises(frappe.ValidationError):
                api.save_point(co, site.name, "重复", "示例区域", "ci001")
            row = next(r for r in api.dashboard()["points"] if r["id"] == camera)
            assert row["state"] == "online"
            selection = [{"id": camera, "version": row["version"]}]
            log = api.play(selection)[0]["log"]
            assert api.playback(log, "开始播放")
            note = api.patrol(log, "发现异常", "示例")
            assert api.records(camera=camera)["rows"][0].name == note
            with pytest.raises(frappe.ValidationError):
                api.patrol(log, "未见异常")
            assert "x" * 36 not in frappe.as_json(api.records(kind="实时调阅"))
            scope[co]["video_live"] = False
            with pytest.raises(frappe.PermissionError):
                api.play(selection)
            scope[co]["video_live"] = True
            expired = api.play(selection)[0]["log"]
            frappe.db.set_value(
                api.LOG,
                expired,
                "expires_at",
                api.now_datetime() - timedelta(seconds=2),
            )
            with pytest.raises(frappe.ValidationError):
                api.playback(expired, "开始播放")
            api.save_point(
                co,
                site.name,
                "测试点位",
                "示例区域",
                "ci001",
                1,
                camera,
                row["version"],
            )
            with pytest.raises(frappe.PermissionError):
                api.play(selection)
            with pytest.raises(frappe.ValidationError):
                api.save_point(
                    co,
                    site.name,
                    "旧版",
                    "示例区域",
                    "ci001",
                    0,
                    camera,
                    row["version"],
                )
    finally:
        frappe.db.rollback(save_point="video_test")
