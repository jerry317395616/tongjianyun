"""Run with pytest after installing requirements.txt. All video is synthetic, no site or camera."""

import importlib.util
from pathlib import Path
from datetime import datetime, timedelta
import base64
from zoneinfo import ZoneInfo
import pytest

cv2 = pytest.importorskip("cv2")
np = pytest.importorskip("numpy")
fernet = pytest.importorskip("cryptography.fernet")


def load(path):
    spec = importlib.util.spec_from_file_location(path.stem, path)
    obj = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(obj)
    return obj


edge = load(Path(__file__).with_name("collector.py"))
rules = load(Path(__file__).parents[2] / "tongjianyun/tongjianyun_patrol/rules.py")
NOW = datetime(2026, 12, 26, 10, 30, 0, tzinfo=ZoneInfo("Asia/Shanghai"))


def test_synthetic_video_and_recheck(tmp_path):
    clip = tmp_path / "synthetic.avi"
    writer = cv2.VideoWriter(str(clip), cv2.VideoWriter_fourcc(*"MJPG"), 5, (320, 240))
    assert writer.isOpened()
    for index in range(55):
        frame = np.zeros((240, 320, 3), np.uint8)
        if index >= 5:
            frame[20:150, 0:175] = (255, 255, 255)
        writer.write(frame)
    writer.release()
    reader = cv2.VideoCapture(str(clip))
    sampler = edge.Sampler()
    data = dict(plan=dict(rules.camera_defaults(), motion=True, motion_gap=10, interval=120))
    packets = []
    for i in range(55):
        ok, frame = reader.read()
        assert ok
        if i == 20:
            data["jobs"] = [dict(id="testid", review=True)]
        if i == 36:
            data["jobs"] = []
        if i == 40:
            data["jobs"] = [dict(id="testid2", review=False)]
        if i == 41:
            data["jobs"] = []
        packets.extend(sampler.packets(frame, NOW + timedelta(seconds=i / 5), data, set()))
    assert [p["kind"] for p in packets] == ["定时", "变化", "复拍", "手动"]
    assert len(packets[2]["frames"]) == 2
    assert len(set(packets[2]["at"])) == 2
    reader.release()


def test_motion_and_static_keepalive():
    conf = dict(rules.camera_defaults(), motion=True, interval=20, motion_gap=10, quiet=3)
    x = edge.Sampler()
    a = np.zeros((180, 320), np.uint8)
    b = np.full_like(a, 255)
    assert x.checkpoint(a, NOW, conf) == "定时"
    assert not x.checkpoint(a, NOW + timedelta(seconds=20), conf)
    assert x.checkpoint(a, NOW + timedelta(seconds=60), conf) == "定时"
    assert x.checkpoint(b, NOW + timedelta(seconds=71), conf) == "变化"
    assert x.checkpoint(a, NOW + timedelta(seconds=73), conf) is None


def test_image_protected_before_storage(tmp_path):
    frame = np.full((300, 400, 3), 255, np.uint8)
    out, _ = edge.protect(frame, dict(crop=[25, 25, 75, 75], masks=[[45, 45, 55, 55]]))
    assert out[0, 0].max() == 0 and out[150, 200].max() == 0 and out[120, 160].min() == 255
    assert frame.min() == 255
    image = edge.jpeg(out)
    restored = cv2.imdecode(np.frombuffer(base64.b64decode(image), dtype=np.uint8), cv2.IMREAD_COLOR)
    assert restored[150, 200].max() <= 2
    bufkey = fernet.Fernet.generate_key()
    buf = edge.Buffer(tmp_path, bufkey)
    packet = dict(id="packet-0001", revision="first", frames=[image])
    assert buf.add(packet) and not buf.add(packet)
    file = next(tmp_path.glob("*.pkt"))
    assert image.encode() not in file.read_bytes() and b"packet-0001" not in file.read_bytes()
    after = edge.Buffer(tmp_path, bufkey)
    assert after.read(after.queued[packet["id"]]) == packet
    after.prune("second", file.stat().st_mtime)
    assert not after.queued and not file.exists()


def test_endpoints_and_time_range():
    for bad in ("http://bad.test", "https://bad.test/x", "https://user:pw@site.test"):
        with pytest.raises(ValueError):
            edge.Client(bad, "point", "id:secret")
    plan = dict(start="18:00", end="06:00")
    for hour in range(24):
        dt = NOW.replace(hour=hour)
        assert edge.active_hour(dt, plan) == rules.in_hours(plan, dt) == (hour >= 18 or hour < 6)
    assert edge.active_hour(NOW, dict(start="00:00", end="00:00"))


def test_pending_buffer_restart_expiry_and_revoke(tmp_path):
    key = fernet.Fernet.generate_key()
    packet = dict(id="test", revision="a", frames=["not-a-real-frame"])
    buf = edge.Buffer(tmp_path, key)
    assert buf.add(packet)
    restarted = edge.Buffer(tmp_path, key)
    stamp = restarted.queued["test"].stat().st_mtime
    restarted.expire(stamp + 1200)
    assert "test" in restarted.queued
    restarted.expire(stamp + edge.MAX_AGE + 1)
    assert not restarted.queued
    assert restarted.add(packet)
    restarted.prune(None, stamp)
    assert not restarted.queued and not list(tmp_path.glob("*.pkt"))


def test_bounded_spool_and_bad_key(tmp_path, monkeypatch):
    monkeypatch.setattr(edge, "MAX_BATCHES", 2)
    buf = edge.Buffer(tmp_path, fernet.Fernet.generate_key())
    assert buf.add(dict(id="a", revision="x"))
    assert buf.add(dict(id="b", revision="x"))
    assert not buf.add(dict(id="c", revision="x"))
    with pytest.raises(ValueError):
        edge.Buffer(tmp_path, fernet.Fernet.generate_key())
    assert len(list(tmp_path.glob("*.pkt"))) == 2


def test_unauthorized_server_is_never_followed(monkeypatch):
    client = edge.Client("https://demo.example", "cam-1", "token:fixture")

    class Rejection:
        status_code = 403

    def denied(url, **kwargs):
        assert kwargs["allow_redirects"] is False
        assert "cam-1" == kwargs["json"]["camera"]
        return Rejection()

    monkeypatch.setattr(client.session, "post", denied)
    with pytest.raises(PermissionError):
        client.post("poll", health="就绪")
    client.session.close()


def test_manual_not_resent_before_next_poll_and_same_id_can_review():
    sampler = edge.Sampler()
    frame = np.zeros((360, 640, 3), np.uint8)
    task = {"id": "one", "review": False}
    poll = dict(plan=rules.camera_defaults(), jobs=[task])

    def check(sec):
        return list(sampler.packets(frame, NOW + timedelta(seconds=sec), poll, set()))

    assert [v["kind"] for v in check(0)] == ["手动"]
    assert not check(0.2) and not check(1)
    task["review"] = True
    assert not check(2)
    assert [v["kind"] for v in check(5.1)] == ["复拍"]
    assert not check(5.3) and not check(9.1)


def test_local_motion_sees_small_shape_but_ignores_private_region():
    sampler = edge.Sampler()
    conf = dict(rules.camera_defaults(), local_motion=True, masks=[[50, 0, 100, 100]])
    raw = np.zeros((270, 480, 3), np.uint8)

    def check(sec):
        _, gray = edge.protect(raw, conf)
        return sampler.checkpoint(gray, NOW + timedelta(seconds=sec), conf)

    assert check(0) == "定时"
    raw[120:148, 260:292] = 255
    assert not check(1)
    raw[100:124, 120:146] = 255
    assert check(2) == "变化"
    raw[100:124, 120:146] = 0
    assert not check(3)
