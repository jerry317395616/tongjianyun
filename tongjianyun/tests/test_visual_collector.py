"""Edge-only tests with synthetic backgrounds. Run with the dependencies in deploy/visual."""

import base64
import importlib
from pathlib import Path
import sys

import pytest

np = pytest.importorskip("numpy")
cv = pytest.importorskip("cv2")
sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
edge = importlib.import_module("deploy.visual.collector")


def test_mask_is_applied_before_sampler():
    plan = dict(area=[10, 10, 80, 80], masks=[[30, 30, 10, 10]])
    frame = np.full((400, 600, 3), 127, np.uint8)
    protected = edge.protect(frame, plan)
    assert protected[120, 180].sum() == 0 and protected[0].sum() == 0
    assert protected[220, 300].min() == 127
    assert frame.min() == 127
    assert edge.visible(protected, plan)


def test_no_image_bytes_in_meal_packet_and_single_motion_trigger():
    plan = dict(area=[0, 0, 100, 100], masks=[])
    bg = np.full((480, 640, 3), 225, np.uint8)
    fg = bg.copy()
    cv.circle(fg, (200, 140), 70, (100, 40, 40), -1)
    cv.circle(fg, (460, 140), 70, (100, 40, 40), -1)
    mask, level = edge.foreground(edge.mask_grid(bg), fg, plan, 25)
    assert 0.045 < level < 0.4
    trigger = edge.Trigger()
    assert trigger.step(edge.MEAL, mask, level, True) is None
    assert trigger.step(edge.MEAL, mask, level, True) is None
    packet = trigger.step(edge.MEAL, np.zeros_like(mask), 0, True)
    assert list(packet) == ["bits"]
    raw = base64.b64decode(packet["bits"])
    assert len(raw) == 1536 and np.array_equal(
        np.unpackbits(np.frombuffer(raw, np.uint8)).reshape(96, 128), mask
    )
    trigger = edge.Trigger()
    records = [
        trigger.step(edge.STAFF, mask, amount, True) for amount in [level] * 10 + [0] * 4 + [level] * 4
    ]
    assert sum(x is not None for x in records) == 2
    with pytest.raises(ValueError):
        edge.foreground(edge.mask_grid(bg), np.zeros_like(bg), plan, 12)


def test_no_cleartext_source_or_arbitrary_reference_paths(tmp_path):
    for site in ("http://127.0.0.1", "https://host/path", "https://example.org@other"):
        with pytest.raises(ValueError):
            edge.Edge(site, "point", "test:fixture")
    for refs in ([], ["../../sample"], ["A" * 24], ["a" * 24] * 2):
        with pytest.raises(ValueError):
            edge.gallery(tmp_path, refs)
    key = "abc123" * 4
    file = tmp_path / (key + ".jpg")
    cv.imwrite(str(file), np.full((180, 140, 3), 128, np.uint8))
    file.chmod(0o600)
    assert list(edge.gallery(tmp_path, [key])) == [key]
    file.chmod(0o644)
