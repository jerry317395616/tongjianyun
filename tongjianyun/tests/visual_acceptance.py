"""Child acceptance probe. Run from a fresh CLI session as Administrator after installing the module.

Only transient shapes and a fictitious employee are used. No model requests or changes survive.
"""

import base64
from contextlib import ExitStack
from datetime import datetime, timedelta
import json
import secrets
from unittest.mock import patch
from zoneinfo import ZoneInfo

import frappe
from frappe.utils import getdate, get_system_timezone, now_datetime
from PIL import Image

from tongjianyun.tongjianyun_visual import (
    access as a,
    api,
    capture,
    jobs,
    ledger,
    meter,
    reviews,
    rules as r,
    vision,
)
from tongjianyun.tongjianyun_patrol import provider


def reject(fn, *args, **kw):
    try:
        fn(*args, **kw)
    except (frappe.ValidationError, frappe.PermissionError):
        frappe.clear_messages()
        return
    raise AssertionError("Expected rejection " + fn.__name__)


def run():
    if frappe.session.user != "Administrator" or frappe.db.transaction_writes:
        raise RuntimeError("Fresh Administrator CLI session required")
    tracked = [
        a.POLICY,
        a.EVENT,
        a.DECISION,
        a.CHANNEL,
        a.patrol.video.POINT,
        a.ops.FEEDBACK,
        a.c.DAY,
        "Attendance",
        "Salary Slip",
        "Employee",
        "Student",
        "User",
    ]
    before = {dt: frappe.db.count(dt) for dt in tracked}
    result = []
    try:
        with (
            patch.object(frappe.db, "commit", return_value=None),
            patch.object(frappe, "publish_realtime"),
            patch.object(frappe, "enqueue"),
            patch.object(frappe, "sendmail"),
            patch.object(provider, "credential", return_value="synthetic"),
            patch.object(provider, "send") as send,
        ):
            _suite(result, send)
    finally:
        frappe.set_user("Administrator")
        frappe.db.rollback()
    assert before == {dt: frappe.db.count(dt) for dt in tracked}
    return result + ["rollback and business row counts unchanged"]


def _suite(result, send):
    ctx = next(c for c in a.scope().values() if c.manage and a.groups(c, getdate()))
    site = ctx.id
    today = getdate()
    first = last = str(today)
    tabs = a.visible_routes()
    assert len(tabs) == 20
    for tab in sorted(tabs):
        payload = api.view(site, tab, first, last)
        assert payload["tab"] == tab and payload["site"] == site
        a.encode(payload)
    result.append("20 scoped desk routes")
    reject(api.view, "other-school")
    reject(api.view, site, "nonexistent")
    reject(api.view, site, "", str(today - timedelta(days=35)), last)
    reject(capture.poll, "any")
    reject(reviews.detail, site, r.STAFF, last, "other-id")
    reject(meter.trial, site, r.STAFF, secrets.token_hex(10))
    assert not send.called
    result.append("tenant / route / scope / consent guards")
    groups = a.groups(ctx, today)
    group = next(iter(groups))
    reportday = frappe.db.get_value(
        a.ops.FEEDBACK,
        {
            **ctx.filters,
            "docstatus": 1,
            "student_group": ["in", list(groups)],
            "service_date": ["between", [today - timedelta(days=300), today]],
        },
        "service_date",
    )
    if reportday:
        report = api.view(site, "meals", str(reportday), str(reportday))["rows"]
        assert any(row["reported"] is not None for row in report)
        assert all("student" not in row for row in report)
        restricted = frappe._dict(
            {
                **ctx,
                "allowed": {report[0]["batch"]},
                "staff": False,
                "manage": False,
                "review_meals": False,
                "tabs": a.DASH | a.MEALS,
            }
        )
        with patch.object(a, "scope", return_value={site: restricted}):
            assert api._recent(restricted, getdate(reportday) + timedelta(days=1)) == getdate(reportday)
            invisible = frappe._dict({**restricted, "allowed": {"other-school"}})
            assert api._recent(invisible, today) is None
            visible = api.view(site, "meals", str(reportday), str(reportday))["rows"]
            assert visible and all(
                row["batch"] in restricted.allowed and not row["can_review"] for row in visible
            )
            reject(api.view, site, "staff")
            reject(api.view, site, "privacy")
            reject(
                reviews.review,
                site,
                r.MEAL,
                str(reportday),
                visible[0]["id"],
                visible[0]["stamp"],
                ledger.MANUAL,
                "演练",
                {"count": 20},
            )
        result.append("read existing feedback / class isolation")
    # These points live in this transaction only. The school collector is never contacted.
    camera = a.register_camera(site, "核验测试点", "模拟就餐区", "visual-" + secrets.token_hex(8))
    staffcam = a.register_camera(site, "模拟教职工点", "合成测试区", "visual-" + secrets.token_hex(8))
    assert camera in a.points(ctx)
    name = "test-" + secrets.token_hex(8)
    fake = frappe._dict(
        name=name,
        employee_name="合成演练",
        designation="",
        default_shift="",
        date_of_joining=None,
        relieving_date=None,
        holiday_list="",
        user_id="no-account",
    )
    now = datetime.combine(today, datetime.min.time()).replace(hour=8, minute=1)
    with ExitStack() as stack:
        clock = [now]
        for module in (capture, a, ledger, reviews):
            stack.enter_context(patch.object(module, "now_datetime", side_effect=lambda: clock[0]))
        stack.enter_context(patch.object(a, "employees", return_value={name: fake}))
        stack.enter_context(patch.object(capture, "_source", return_value=ctx))
        stack.enter_context(patch.object(capture.term_schedule, "off_service_day", return_value=False))
        config = a.settings(ctx)
        cfg = r.defaults()
        cfg.update(
            fallback=True,
            staff=True,
            meal=True,
            weekdays=[today.isoweekday()],
            service_days=[today.isoweekday()],
            cameras={
                camera: dict(scene=r.MEAL, enabled=True, batch=group, area=[0, 0, 100, 100], masks=[]),
                staffcam: dict(
                    scene=r.STAFF,
                    enabled=True,
                    direction="入岗",
                    area=[0, 0, 100, 100],
                    masks=[],
                    from_time="06:00",
                    to_time="19:00",
                ),
            },
        )
        consent = dict(approved=True, staff=True, proof="合成演练", until=last)
        reject(a.save, site, config["revision"], cfg, consent)
        reject(a.authorize, site, config["revision"], name, "演练", last)
        auth = a.authorize(
            site, config["revision"], name, "演练", last, confirm="已核实本人单独同意与云端传输授权"
        )
        ref = auth["cfg"]["roster"][name]["ref"]
        reject(a.save, site, config["revision"], cfg, consent)
        reject(a.save, site, auth["revision"], cfg, {**consent, "approved": False})
        config = a.save(site, auth["revision"], cfg, consent)
        revision = config["revision"]
        assert config["cfg"]["roster"][name]["ref"] == ref
        assert not capture.poll(camera)["enabled"]
        result.append("policy version / per-person approval / schedule")
        clock[0] = now.replace(minute=6)
        stack.enter_context(
            patch.object(
                capture, "_refs", side_effect=lambda _, c, d: {ref: name} if name in c["roster"] else {}
            )
        )
        _samples(result, send, site, ctx, group, clock, camera, revision)
        _staff(result, send, site, name, clock, staffcam, revision, ref)
        withdrawn = a.authorize(site, revision, name, withdraw=1)
        assert not withdrawn["cfg"]["staff"] and not capture.poll(staffcam)["enabled"]
        assert not a.disable(site, withdrawn["revision"])["cfg"]["meal"]
        result.append("immediate withdrawal and stop")
    _costs(ctx, send)
    result.append("metering / idempotency / timeouts / retention")


def _packet(clock, revision, scene, **data):
    return dict(
        id=secrets.token_hex(16),
        revision=revision,
        scene=scene,
        at=clock[0].replace(tzinfo=ZoneInfo(get_system_timezone())).timestamp(),
        **data,
    )


def _samples(result, send, site, ctx, group, clock, camera, revision):
    day = str(clock[0].date())
    bits = base64.b64encode(bytes(1536)).decode()
    assert capture.poll(camera, "在线")["enabled"]
    invalid = _packet(clock, revision, r.MEAL, bits="invalid")
    reject(capture.upload, camera, invalid)
    reject(capture.upload, camera, {**invalid, "bits": bits, "shot": "unexpected"})
    reject(capture.upload, camera, {**invalid, "bits": bits, "at": invalid["at"] - 200})
    assert not send.called
    send.return_value = ((600, 20, 16), json.dumps(dict(quality="清晰", count=13)))
    for i in range(3):
        if i:
            clock[0] += timedelta(minutes=3)
        capture.poll(camera, "在线")
        packet = _packet(clock, revision, r.MEAL, bits=bits)
        assert not capture.upload(camera, packet)["repeated"]
        assert capture.upload(camera, packet)["repeated"]
        reject(capture.upload, camera, _packet(clock, revision, r.MEAL, bits=bits))
    assert send.call_count == 3
    rows = api.view(site, "meals", day, day)["rows"]
    selector = next(row for row in rows if row["batch"] == group and row["meal"] == "早餐")
    subject = selector["id"]

    def read():
        return reviews.detail(site, r.MEAL, day, subject)

    row = read()
    assert row["detected"] == 13 and len(row["evidence"]) == 3 and row["evidence"][0]["diagram"]
    reject(reviews.review, site, r.MEAL, day, subject, row["stamp"], ledger.MANUAL, "演练", dict(count=-2))
    reviews.review(site, r.MEAL, day, subject, row["stamp"], ledger.MANUAL, "合成核验", dict(count=14))
    assert read()["final"] == 14
    reject(reviews.review, site, r.MEAL, day, subject, row["stamp"], ledger.MANUAL, "旧记录", dict(count=13))
    assert reviews.resample(site, day, subject, read()["stamp"]) == 1
    reject(reviews.resample, site, day, subject, read()["stamp"])
    clock[0] += timedelta(seconds=30)
    task = capture.poll(camera, "在线")["request"]
    assert task
    capture.upload(camera, _packet(clock, revision, r.MEAL, bits=bits, request=task))
    revised = read()
    assert revised["changed"] and revised["issue"] and not revised["verified"]
    reviews.review(site, r.MEAL, day, subject, revised["stamp"], ledger.NOTE, "演练说明")
    assert len(read()["history"]) == 2
    result.append("binary meals / dedup / supplementation / stale review")


def _staff(result, send, site, employee, clock, camera, revision, ref):
    day = str(clock[0].date())
    plan = capture.poll(camera, "在线")
    assert plan["refs"] == [ref] and employee not in a.encode(plan)
    photo = vision.image64(vision.jpeg(Image.new("RGB", (200, 200), "#408427")))
    packet = _packet(clock, revision, r.STAFF, gallery={ref: photo}, shot=photo)
    reject(capture.upload, camera, {**packet, "gallery": {}})
    send.return_value = ((500, 0, 23), json.dumps(dict(index=1, quality="清晰", score=96)))
    assert capture.upload(camera, packet)["accepted"]
    assert employee not in send.call_args.args[0]
    assert not frappe.db.get_value(a.EVENT, dict(camera=camera), "evidence")
    clock[0] += timedelta(seconds=20)
    capture.upload(camera, {**packet, **_packet(clock, revision, r.STAFF)})
    items = api.view(site, "events", day, day)["rows"]
    test = [x for x in items if x["employee"] == employee]
    assert len(test) == 2 and test[0]["repeat"]
    staff = api.view(site, "staff", day, day)
    work = next(x for x in staff["rows"] if x["employee"] == employee)
    assert work["marks"] == 1 and work["arrival"]
    reviews.review(
        site, r.STAFF, day, work["id"], work["stamp"], ledger.ATTEND, "核实演练", dict(result="其他")
    )
    assert reviews.detail(site, r.STAFF, day, work["id"])["verified"]
    clock[0] += timedelta(seconds=15)
    send.return_value = ((501, 15, 10), json.dumps(dict(index=1, quality="多人", score=100)))
    capture.upload(camera, {**packet, **_packet(clock, revision, r.STAFF)})
    item = api.view(site, "events", day, day)["rows"][0]
    assert not item["employee"] and item["issue"]
    reject(
        reviews.review,
        site,
        ledger.PASS,
        day,
        item["id"],
        item["stamp"],
        ledger.TRACK,
        "合成演练",
        dict(employee="bad"),
    )
    reviews.review(site, ledger.PASS, day, item["id"], item["stamp"], ledger.SKIP, "模拟排除")
    assert reviews.detail(site, ledger.PASS, day, item["id"])["action"] == ledger.SKIP
    clock[0] += timedelta(seconds=20)
    send.return_value = ((501, 15, 10), json.dumps(dict(index=1, quality="清晰", score=35)))
    capture.upload(camera, {**packet, **_packet(clock, revision, r.STAFF)})
    low = api.view(site, "events", day, day)["rows"][0]
    assert low["status"] == "评分偏低" and low["label"] == "未识别" and not low["employee"]
    assert not frappe.db.get_value(a.EVENT, low["source"], "employee")
    assert api.view(site, "month", day, day)["rows"]
    assert api.view(site, "accuracy", day, day)["rows"]
    result.append("candidate / dedup / unknown / independent decisions")


def _costs(ctx, send):
    now = now_datetime()
    nonce = secrets.token_hex(12)
    confirm = "仅发送合成图形并计入用量"
    send.side_effect = provider.Unavailable("合成超时")
    row = meter.trial(ctx.id, r.STAFF, nonce, confirm)
    assert row["accounted"] == meter.CHECK
    assert meter.trial(ctx.id, r.STAFF, nonce, confirm)["name"] == row["name"]
    assert meter.totals(ctx, now)["unknown"] > 0
    meter.reconcile(ctx.id, row["name"], "0", "合成账单")
    reject(meter.reconcile, ctx.id, row["name"], "0", "合成账单")
    assert not meter.available(r.defaults(), dict(daily=5 * 100000000, monthly=0), 1)
    assert meter.usage(ctx, now.date(), now.date())["rows"]
    jobs.tick()
