"""On-site acceptance using a transaction that must be rolled back, synthetic shapes and model fixtures.

Use only on an already-installed site in a fresh bench process as Administrator.
No network, business notifications, fixture users or real camera streams are needed.
"""

import base64
import json
import io
from datetime import timedelta
from unittest.mock import patch
from zoneinfo import ZoneInfo

import frappe
from frappe.utils import getdate, now_datetime, get_system_timezone
from PIL import Image, ImageDraw

from tongjianyun.tongjianyun_patrol import (
    access as a,
    api,
    capture,
    alerts,
    jobs,
    budget,
    media,
    provider,
    reports,
    rules as r,
)
from tongjianyun.tongjianyun_supervision import alarm_input, regional_video as video


def shape(color="green", salt=""):
    """Plain calibration card; no photo, text about a real school or personal data."""
    frame = Image.new("RGB", (480, 270), "#fcf9ec")
    draw = ImageDraw.Draw(frame)
    draw.rectangle((30, 30, 165, 170), fill=color)
    draw.ellipse((315, 50, 430, 165), fill="#154caf")
    draw.text((32, 215), "SYNTHETIC TEST " + salt, fill="black")
    stream = io.BytesIO()
    frame.save(stream, format="PNG")
    return base64.b64encode(stream.getvalue()).decode()


def _no_access(func, *args, **kwargs):
    try:
        func(*args, **kwargs)
    except (frappe.PermissionError, frappe.ValidationError):
        frappe.clear_messages()
        return
    raise AssertionError("Expected a rejected request")


def run():
    if frappe.session.user != "Administrator" or frappe.db.transaction_writes:
        raise RuntimeError("Use a fresh Administrator session")
    tracked = (a.POLICY, a.TASK, a.USAGE, a.CHANNEL, a.ALERT, video.POINT, alarm_input.DT)
    before = {dt: frappe.db.count(dt) for dt in tracked}
    result = []
    try:
        with (
            patch.object(frappe.db, "commit", return_value=None),
            patch.object(capture, "queue"),
            patch.object(provider, "credential", return_value="fixture"),
            patch.object(provider, "send") as send,
            patch.object(frappe, "publish_realtime"),
            patch.object(frappe, "enqueue"),
            patch.object(frappe, "sendmail"),
            patch.object(budget, "notify") as notify,
        ):
            _exercise(result, send)
            assert not any(call.args[1]["alert_users"] for call in notify.call_args_list)
    finally:
        frappe.set_user("Administrator")
        frappe.db.rollback()
    assert before == {dt: frappe.db.count(dt) for dt in tracked}
    result.append("rollback")
    return result


def _exercise(result, send):
    ctx = next(iter(a.scoped().values()))
    site = ctx.id
    assert ctx.can["manage"] and ctx.can["patrol"] and ctx.can["live"]
    for view in a.visible_routes():
        response = api.board(site=site, view=view)
        assert response["site"] == site and view in response["tabs"]
    result.append("desk_views")
    _no_access(api.board, site="missing-campus")
    _no_access(capture.poll, "unregistered")
    _no_access(capture.test_image, site, frames=[shape()])
    _no_access(capture.test_image, site, frames=["invalid"], consent=capture.TEST_CONSENT)
    _no_access(reports.compare, site, getdate(), getdate(), "学校之间比较")
    _no_access(reports._question, "请给我电话和姓名", set())
    result.append("scope")
    nonce = frappe.generate_hash(length=12)
    image = shape("green", nonce)
    id0 = capture.test_image(site, [image], capture.TEST_CONSENT)
    assert not api.detail(site, id0)["result"].get("alarms")
    _no_access(api.detail, "other", id0)
    _no_access(api.image, site, id0, "-1")
    point = a.save_camera(site, "合成测试点位", "合成区", "patrol-test-" + nonce)
    doc, config = a.get_policy(ctx.co, True)
    assert doc
    cfg = r.defaults()
    cfg["cameras"][point] = dict(
        r.camera_defaults(),
        start="00:00",
        end="00:00",
        enabled=True,
        masks=[[0, 0, 25, 100]],
        crop=[0, 0, 90, 100],
        motion=True,
        interval=10,
    )
    _no_access(a.save_policy, site, cfg, doc.revision, 1, "")
    current = a.save_policy(site, cfg, doc.revision, 1, "本校同意发送巡检图片至DeepSeek")
    rev = current["revision"]
    _no_access(a.save_policy, site, cfg, "obsolete-revision", 0)
    jobs._run(id0)
    assert api.detail(site, id0)["state"] == "已取消"
    assert send.call_count == 0
    result.append("consent_and_version")
    with patch.object(a, "devices", return_value=[point]):
        assert capture.poll(point)["active"]
        _no_access(capture.poll, point + "x")
        request = capture.request(site, point)
        assert len(request["tasks"]) == 1
        task = request["tasks"][0]
        assert capture.poll(point)["jobs"] == [dict(id=task, review=False)]
        assert not capture.request(site, point)["tasks"]
        now = now_datetime().replace(tzinfo=ZoneInfo(get_system_timezone()))

        def packet(uid, kind, offsets):
            return dict(
                id=uid,
                kind=kind,
                revision=rev,
                at=[(now + timedelta(seconds=n)).isoformat(timespec="milliseconds") for n in offsets],
                frames=[image] * len(offsets),
            )

        def analyze(task_id, statuses=None):
            tests = json.loads(frappe.db.get_value(a.TASK, task_id, "rules"))
            rows = [
                dict(
                    id=x["id"],
                    status=(statuses or {}).get(x["id"], "正常"),
                    frame=2,
                    reason="仅测试合成图卡",
                    advice="测试",
                )
                for x in tests
            ]
            send.return_value = ((200, 10, 20), a.encode(dict(checks=rows)))
            jobs._run(task_id)
            return api.detail(site, task_id)

        photo = packet(task, "手动", [0])
        _no_access(capture.upload, point, dict(photo, revision="old"))
        assert capture.upload(point, photo)["id"] == task
        assert capture.upload(point, photo)["duplicate"]
        raw = base64.b64decode(api.image(site, task, 0))
        clean = Image.open(io.BytesIO(raw))
        assert clean.size == (432, 270) and max(clean.getpixel((24, 90))) < 8
        assert "file" not in api.detail(site, task)["frames"][0]
        result.append("masked_manual_and_idempotency")
        first = analyze(task, {"no_hat": "疑似", "rodent": "疑似"})
        assert first["state"] == "待复拍", first
        link = first["result"]["alarms"]
        assert set(link) == {"rodent"}
        jobs._run(task)
        assert send.call_count == 1
        assert capture.poll(point)["jobs"] == [dict(id=task, review=True)]
        _no_access(capture.upload, point, packet(task, "复拍", [2, 2]))
        review = packet(task, "复拍", [3, 6])
        review["frames"] = [shape("red", nonce), shape("blue", nonce)]
        capture.upload(point, review)
        actual = analyze(task, {"no_hat": "疑似", "rodent": "疑似"})
        assert actual["state"] == "已预警", actual
        assert len(actual["frames"]) == 3 and len(actual["costs"]) == 2
        assert capture.upload(point, review)["duplicate"]
        links = actual["result"]["alarms"]
        assert set(links) == {"rodent", "no_hat"}
        assert api.board(site, "alarms")["total"] >= 2
        result.append("immediate_risk_and_two_rechecks")

        auto = packet("auto-" + nonce, "定时", [7])
        id1 = capture.upload(point, auto)["id"]
        assert capture.upload(point, auto)["duplicate"]
        _no_access(capture.upload, point, dict(auto, frames=[shape("red")]))
        _no_access(capture.upload, point, packet("other-" + nonce, "定时", [8]))
        first = analyze(id1, {"rodent": "疑似"})
        assert first["result"]["alarms"]["rodent"] == links["rodent"]
        assert alerts.detail(site, links["rodent"])["repeated"] == 1
        capture.upload(point, packet(id1, "复拍", [10, 13]))
        unsure = analyze(id1)
        assert unsure["state"] == "待核查"
        _no_access(alerts.resolve, site, id1, unsure["version"], "no_mask", "无效图片", 4)
        alerts.resolve(site, id1, unsure["version"], "no_mask", "已人工核查合成图卡", 3)
        manual = api.detail(site, id1)["result"]
        assert manual["manual_frame"] == 3
        assert alerts.detail(site, manual["alarms"]["no_mask"])["time"] == unsure["frames"][2]["at"]
        assert capture.upload(point, auto)["duplicate"]
        result.append("dedup_and_human_check")
        alarm = links["no_hat"]
        row = alerts.detail(site, alarm)
        assert row["status"] == "待确认"
        assert row["time"][:19] == actual["frames"][1]["at"]
        original = base64.b64decode(api.image(site, task, 1))
        expected = alarm_input.normalized(alarm_input.normalized(original), preview=True)
        assert base64.b64decode(alerts.picture(site, alarm, row["version"])) == expected
        result.append("matched_evidence_frame")
        assert alerts.previews(site, [alarm])[alarm]
        _no_access(alerts.previews, site, [alarm, "invalid-alarm"])
        _no_access(alerts.handle, site, alarm, row["version"], "误报", "")
        assert alerts.handle(site, alarm, row["version"], "误报", "仅测试图卡") == "误报"
        _no_access(alerts.handle, site, alarm, row["version"], "确认")
        assert alerts.detail(site, alarm)["status"] == "误报"
        item = alerts.detail(site, links["rodent"])
        assert alerts.handle(site, links["rodent"], item["version"], "确认") == "待下发"
        result.append("false_alarm_and_confirmation")
        # Exercise native school-side separation with an existing eligible test account when present.
        from tongjianyun.business_roles import SAFETY

        item = alerts.detail(site, links["rodent"])
        assignee = next(
            (u["value"] for u in item["candidates"] if SAFETY in frappe.get_roles(u["value"])), None
        )
        if assignee:
            alarm = links["rodent"]
            assert (
                alerts.handle(
                    site, alarm, item["version"], "下发整改", assignee=assignee, due=str(getdate())
                )
                == "待整改"
            )
            try:
                frappe.set_user(assignee)
                assert "usage" not in api.board(site)
                _no_access(api.board, site, "policy")
                _no_access(api.detail, site, id0)
                assigned = alerts.detail(site, alarm)
                assert assigned["can_submit"]
                assert (
                    alerts.submit(
                        site, alarm, assigned["version"], "合成素材整改演练", shape("blue", nonce)
                    )
                    == "待复核"
                )
                submitted = alerts.detail(site, alarm)
                _no_access(alerts.handle, site, alarm, submitted["version"], "通过", "不能自行复核")
            finally:
                frappe.set_user("Administrator")
            review = alerts.detail(site, alarm)
            assert set(review["actions"]) == {"通过", "退回"}
            compare = alerts.compare(site, alarm, review["version"], capture.TEST_CONSENT)
            assert analyze(compare)["state"] == "已完成"
            assert alerts.detail(site, alarm)["status"] == "待复核"
            assert alerts.handle(site, alarm, review["version"], "通过", "合成图卡复核") == "已闭环"
            result.append("assignment_evidence_separate_review")

        id2 = capture.upload(point, packet("motion-" + nonce, "变化", [12]))["id"]
        send.return_value = ((200, 10, 20), '{"checks":[]}')
        jobs._run(id2)
        detail = api.detail(site, id2)
        assert detail["state"] == "失败" and detail["costs"][0].state == "已计量"
        id3 = capture.upload(point, packet("normal-" + nonce, "定时", [20]))["id"]
        assert analyze(id3)["state"] == "正常"
        result.append("metered_invalid_output_and_normal")
        checks = [x for x in cfg["rules"] if x["enabled"] and x["id"] in r.PERSONAL]
        previous = api.board(site, "stats")["analysis"]["summary"]
        with patch.object(r, "for_point", return_value=checks):
            empty = capture.upload(point, packet("empty-" + nonce, "定时", [30]))["id"]
            assert analyze(empty, {x["id"]: "不适用" for x in checks})["state"] == "不适用"
        current = api.board(site, "stats")["analysis"]["summary"]
        assert current["skipped"] == previous["skipped"] + 1
        assert current["rate"] == previous["rate"] and current["done"] == previous["done"]
        result.append("empty_scene_not_a_pass")
        id4 = capture.test_image(site, [image], capture.TEST_CONSENT)
        test = analyze(id4, {"rodent": "疑似"})
        assert test["state"] == "已完成" and not test["result"].get("alarms")
        before = api.board(site, "stats")["analysis"]["summary"]
        assert before["false"] >= 1 and before["confirmed"] >= 1
        send.return_value = ((500, 0, 100), a.encode(dict(summary="合成测试报告")))
        today = str(getdate())
        report = reports.generate(site, "日报", today, today)
        jobs._run(report)
        assert api.detail(site, report)["result"]["summary"] == "合成测试报告"
        assert report == reports.generate(site, "日报", today, today)
        facts = api.detail(site, report)["result"]["facts"]
        assert ctx.co not in a.encode(facts)
        assert api.board(site, "stats")["analysis"]["summary"] == before
        result.append("report_snapshot_and_test_isolation")
        _exercise_comparison(ctx, today, nonce)
        result.append("anonymous_comparison_and_scope_revocation")

        id5 = capture.test_image(site, [image], capture.TEST_CONSENT)
        send.side_effect = provider.Unavailable("DeepSeek 503")
        jobs._run(id5)
        assert api.detail(site, id5)["costs"][0].state == "待核对"
        rec = frappe.db.get_value(a.USAGE, dict(task=id5), "name")
        budget.reconcile(site, rec, "0.00003", "合成测试")
        _no_access(budget.reconcile, site, rec, "0.12", "重复核对")
        assert budget.summary(ctx.co, cfg)["calls"] >= 7
        id6 = capture.test_image(site, [image], capture.TEST_CONSENT)
        count = send.call_count
        # This row was inserted inside the rollback-only probe. Exercise the real row-locked sum.
        frappe.db.set_value(a.USAGE, rec, "amount", cfg["daily"] * r.UNIT)
        with patch.object(budget, "preflight", side_effect=budget.totals):
            assert capture.poll(point)["paused"] == "预算暂停"
            jobs._run(id6)
        assert api.detail(site, id6)["state"] == "预算暂停" and send.call_count == count
        result.append("reconciliation_and_budget")
        assert a.revoke(site, rev)
        _no_access(a.revoke, site, rev)
        assert not capture.poll(point)["active"]
        _no_access(capture.upload, point, packet("revoked", "定时", [30]))
        meta = json.loads(frappe.db.get_value(a.TASK, id6, "media"))[0]
        assert media.available(meta)
        _no_access(media.read, dict(meta, expires="2000-01-01"))
        result.append("revocation_and_retention")


def _exercise_comparison(ctx, today, nonce):
    """Only simulate a second authorized school. Do not add a school, permission or real partner."""
    mock_school = frappe._dict(id="site-" + nonce, co="合成园-" + nonce, title="合成餐厅", can=ctx.can)
    sites = {ctx.id: ctx, mock_school.id: mock_school}
    grants = [
        frappe._dict(company=v.co, config=a.encode(dict(cross_reports=True)), revision=nonce + str(i))
        for i, v in enumerate(sites.values())
    ]
    real_query = frappe.get_all

    def simulate_participation(doctype, *args, **kwargs):
        if doctype == a.POLICY and kwargs.get("fields") == ["company", "config", "revision"]:
            assert kwargs["filters"]["enabled"] == 1
            assert set(kwargs["filters"]["company"][1]) == {ctx.co, mock_school.co}
            return grants
        return real_query(doctype, *args, **kwargs)

    with (
        patch.object(a, "scoped", return_value=sites),
        patch.object(frappe, "get_all", side_effect=simulate_participation),
    ):
        task = reports.compare(ctx.id, today, today, "比较巡检情况")
        jobs._run(task)
        x = api.detail(ctx.id, task)
        assert x["state"] == "已完成"
        facts = a.encode(x["result"]["facts"])
        assert mock_school.co not in facts and ctx.co not in facts
        assert set(x["result"]["labels"].values()) == {ctx.co, mock_school.co}
        assert "S001" in facts and "S002" in facts
        grants[-1].config = a.encode(dict(cross_reports=False))
        _no_access(api.detail, ctx.id, task)
        _no_access(reports.compare, ctx.id, today, today, "再次比较")
