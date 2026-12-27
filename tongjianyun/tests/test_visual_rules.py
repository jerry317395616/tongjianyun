"""No site or real image required. Exercise the same boundaries used on the gateway and the desk."""

import base64
from datetime import date, datetime, timedelta
from io import BytesIO
import json

import pytest
from PIL import Image

from tongjianyun.tongjianyun_visual import rules as r, reports as stats, vision as v


def test_covered_view_is_invalid():
    assert r.visible_area([0, 0, 100, 100], [[0, 0, 40, 100], [20, 0, 40, 100]]) == 0.4
    assert r.visible_area([15, 20, 50, 50], [[0, 0, 100, 100]]) == 0


def test_safe_defaults_and_scoped_assignments():
    cfg = r.defaults()
    assert not any(cfg[k] for k in ("staff", "meal", "fallback", "roster", "cameras"))
    assert r.policy(cfg, {}, {}) == cfg
    cfg["meal"] = True
    with pytest.raises(ValueError):
        r.policy(cfg, {}, {})
    cfg["cameras"]["A"] = dict(
        enabled=True, scene=r.MEAL, batch="B", area=[0, 0, 100, 100], masks=[[2, 0, 4, 20]]
    )
    for cameras, groups in (({}, {"B"}), ({"A"}, {"C"})):
        with pytest.raises(ValueError):
            r.policy(cfg, cameras, groups)
    valid = r.policy(cfg, {"A"}, {"B"})
    assert valid["meal"]
    valid["cameras"]["A"]["masks"][0][0] = 98
    with pytest.raises(ValueError):
        r.policy(valid, {"A"}, {"B"})
    cfg["roster"] = {"malicious": {"until": "2099-12-31"}}
    assert not r.policy(cfg, {"A"}, {"B"})["roster"]


@pytest.mark.parametrize(
    "field,val",
    [
        ("daily", 0),
        ("monthly", 3),
        ("records", 366),
        ("keep", 8),
        ("samples", 1),
        ("staff", 1),
        ("monthly", True),
        ("interval", 12),
        ("debounce", 0),
        ("min_score", 20),
        ("start", "24:00"),
        ("end", "08:00"),
        ("weekdays", []),
        ("service_days", [8]),
    ],
)
def test_invalid_policy(field, val):
    with pytest.raises(ValueError):
        r.policy({**r.defaults(), field: val}, {}, {})


def test_school_clock_and_slots():
    cfg = r.defaults()
    d = datetime(2026, 12, 25, 8, 5)
    assert r.slot_at(cfg, d) == "早餐"
    assert not r.slot_at(cfg, d - timedelta(seconds=1))
    assert not r.slot_at(cfg, d + timedelta(minutes=15))
    assert not r.slot_at(cfg, d + timedelta(days=1))
    assert r.in_window("23:50", "01:10", d.replace(hour=0))
    assert not r.in_window("23:50", "01:10", d)
    cfg["times"]["早点"]["start"] = "08:10"
    with pytest.raises(ValueError):
        r.policy(cfg, {}, {})


def test_attendance_belongs_to_shift_day_and_not_a_payroll_rule():
    d = date(2026, 12, 25)
    a, b = w = r.shift_window(d, "21:00", "06:00")
    assert b.date() == d + timedelta(days=1)
    assert r.staff_day(b, "离岗", w, None) == d
    assert r.staff_day(b, "入岗", w, None) == b.date()
    assert r.staff_day(b + timedelta(hours=4), "离岗", w, None) == b.date()
    assert r.attendance(w, [], False, a, 5)["status"] == "待到岗"
    assert r.attendance(w, [], False, b, 5)["status"] == "未见到岗"
    assert r.attendance(None, [], False, b, 5)["status"] == "未排班"
    assert r.attendance(w, [], True, b, 5)["status"] == "已请假"
    marks = [
        (a + timedelta(minutes=5), "入岗"),
        (a + timedelta(hours=2), "离岗"),
        (b - timedelta(minutes=10), "入岗"),
        (b, "离岗"),
    ]
    assert r.attendance(w, marks, False, b, 5)["status"] == "进出齐全"
    assert r.attendance(w, marks[:-1], False, b + timedelta(hours=1), 5)["status"] == "未见离岗"
    assert r.attendance(w, marks, True, b, 5)["issue"]
    assert r.attendance(w, marks, False, b, 5, True)["status"] == "排班冲突"
    assert r.attendance(w, [(b, "离岗")], False, b, 5)["issue"]
    assert r.attendance(w, [(a + timedelta(minutes=6), "入岗")], False, b, 5)["status"] == "迟到待核"
    assert r.attendance(w, marks[:2], False, b + timedelta(minutes=6), 5)["status"] == "早退待核"
    both = [(a + timedelta(minutes=6), "入岗"), (b - timedelta(minutes=6), "离岗")]
    assert r.attendance(w, both, False, b + timedelta(minutes=6), 5)["status"] == "迟到且早退待核"


def samples(*counts, cam="A"):
    return [dict(camera=cam, count=n, usable=n is not None) for n in counts]


def test_counts_never_add_cameras_or_guess_missing():
    cfg = r.defaults()
    frames = samples(19, 20, 20, None)
    assert r.meal_state(frames, cfg, None)["status"] == "待教师填报"
    assert r.meal_state(frames, cfg, 20)["status"] == r.MATCH
    assert r.meal_state(frames, cfg, 21)["difference"] == -1
    assert r.meal_state(frames, cfg, 20, True)["issue"]
    assert r.meal_state([], cfg, 0)["detected"] is None
    assert r.meal_state(samples(0, 0, 0), cfg, 0)["difference"] == 0
    assert r.consensus(frames + samples(20, 20, 20, cam="B"), cfg) == (20, "")
    assert r.consensus(frames + samples(19, 19, 19, cam="B"), cfg) == (None, "点位冲突")
    assert r.consensus(samples(19, 21, 21), cfg) == (None, "人数波动")
    for rows in (
        samples(None, None, None),
        samples(3, 3),
        samples(3, 4, 4, 3),
        samples(8, 6, 6),
        frames + samples(18, cam="B"),
        frames + samples(19, 19, 19, cam="B"),
    ):
        assert r.consensus(rows, cfg)[0] is None


@pytest.mark.parametrize(
    "obj",
    [
        "",
        "[]",
        '{"quality":"清晰","count":true}',
        '{"quality":"清晰","count":-1}',
        '{"quality":"清晰","count":201}',
        '{"quality":"清晰","count":3.5}',
        '{"quality":"清晰"}',
    ],
)
def test_strict_structured_count(obj):
    with pytest.raises(ValueError):
        r.answer(obj, r.MEAL)


def test_uncertain_identity_results_are_never_used():
    for quality in ("多人", "不确定", "遮挡", "模糊"):
        obj = json.dumps(dict(quality=quality, index=1, score=100, count=29))
        assert r.answer(obj, r.STAFF, 3)["index"] == 0
        assert r.answer(obj, r.MEAL)["count"] is None
    with pytest.raises(ValueError):
        r.answer('{"quality":"清晰","index":6,"score":100}', r.STAFF, 4)
    good = r.answer('{"quality":"清晰","index":1,"score":80,"name":"do not persist"}', r.STAFF, 1)
    assert good == {"quality": "清晰", "index": 1, "score": 80}


def test_meals_only_accept_binary_grid_and_server_masks():
    plan = dict(scene=r.MEAL, area=[0, 0, 100, 100], masks=[[0, 0, 30, 100]])
    raw = Image.new("1", v.STENCIL, 0)
    raw.paste(1, (0, 0, 30, 96))
    raw.paste(1, (90, 0, 120, 96))
    packet = dict(bits=v.image64(raw.tobytes()))
    for bad in (
        {**packet, "shot": "extra"},
        dict(bits="A" * 2048 + "="),
        dict(bits="abc?"),
        dict(bits=v.image64(bytes(1535))),
        dict(bits=v.image64(b"\xff" * 1536)),
    ):
        with pytest.raises(ValueError):
            v.prepare(bad, plan, {})
    prompt, images, evidence = v.prepare(packet, plan, {})
    assert prompt == v.COUNT and images == [base64.b64decode(evidence)]
    img = Image.open(BytesIO(images[0]))
    assert img.size == (640, 480)
    assert min(img.getpixel((50, 100))) > 245 and max(img.getpixel((520, 100))) < 90


def test_gallery_is_bounded_and_has_no_metadata():
    plan = dict(scene=r.STAFF, area=[0, 0, 90, 100], masks=[])
    img = v.image64(v.jpeg(Image.new("RGB", (135, 150), "green")))
    another = v.image64(v.jpeg(Image.new("RGB", (135, 150), "blue")))
    refs = {"r1": "not-in-prompt", "r2": "also-private"}
    for g in ({"r1": img}, {"r1": img, "r2": img}, {"r1": img, "r2": another, "r3": img}):
        with pytest.raises(ValueError):
            v.prepare(dict(shot=img, gallery=g), plan, refs)
    prompt, pics, evidence = v.prepare(dict(shot=img, gallery=dict(r1=img, r2=another)), plan, refs)
    assert len(pics) == 2 and evidence == ""
    assert not any(name in prompt for name in refs.values())
    assert all(not Image.open(BytesIO(p)).getexif() for p in pics)
    for kind, n in ((r.STAFF, 2), (r.MEAL, 1)):
        assert len(v.artificial(kind)[1]) == n


def test_reports_require_complete_denominators():
    d = date(2026, 12, 25)
    meal = dict(
        day=d,
        batch="a",
        meal="午餐",
        label="一班",
        detected=15,
        reported=15,
        difference=0,
        verified=False,
        issue=False,
        base=r.MATCH,
        action="",
        final=None,
    )
    other = dict(meal, batch="b", reported=None, detected=0, difference=None, issue=True, base="待教师填报")
    s = stats.meal_groups([meal, other], "slots", {(d, "午餐"): dict(plan=39, actual=37)})[0]
    assert s["total"] == 2 and s["actual"] == 37 and s["rate"] == 100 and s["compared"] == 1
    assert s["accepted"] is None and s["reported"] is None and s["detected"] == 15
    acc = stats.accuracy([], [], [meal, other], False, True)
    assert acc[0]["rate"] is None and acc[1]["rate"] == 100
    assert stats.ratio(0, 0) is None
    event = {"verified": True, "base": "候选通行", "original": "e", "action": "排除记录", "final": None}
    assert stats.accuracy([], [event], [], True, False)[0]["rate"] == 0
    manual = dict(event, manual=True)
    assert all(row["rate"] is None for row in stats.accuracy([manual], [manual], [], True, False))
