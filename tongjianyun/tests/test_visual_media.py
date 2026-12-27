"""Run without a camera, a face, an AI provider or any site data."""

import io

from PIL import Image
from cryptography.exceptions import InvalidTag
import pytest

from tongjianyun.tongjianyun_visual import media_codec as codec, vision


def test_encrypted_media_is_randomized_and_bound_to_site_event_and_kind():
    ctx = b"site/school/canteen/event/person/grant/photo"
    key = b"test key"
    payload = b"synthetic evidence"
    first = codec.seal(payload, key, ctx)
    assert first != codec.seal(payload, key, ctx)
    assert payload not in first.encode()
    assert codec.unseal(first, key, ctx) == payload
    with pytest.raises(InvalidTag):
        codec.unseal(first, key, ctx + b"other")
    with pytest.raises(InvalidTag):
        codec.unseal(first, key + b"x", ctx)


@pytest.mark.parametrize(
    "frames", [[], [None] * 24, ["a" * 72001] * 24, ["frame"] * 23, ["frame"] * 25, "mp4"]
)
def test_clip_gate(frames):
    with pytest.raises(ValueError):
        codec.check_clip(frames)


def test_silent_h264_has_real_motion_masks_and_crop():
    av = pytest.importorskip("av")
    assert codec.video_available()
    frames = [vision.image64(vision.jpeg(Image.new("RGB", (320, 240), (255, i * 10, 10)))) for i in range(24)]
    plan = dict(area=[0, 0, 80, 100], masks=[[0, 0, 25, 100]])
    result = codec.movie(frames, plan)
    with av.open(io.BytesIO(result)) as source:
        assert len(source.streams.video) == 1 and not source.streams.audio
        video = source.streams.video[0]
        assert video.codec_context.name == "h264"
        assert video.duration * video.time_base == 3
        pics = [frame.to_image() for frame in source.decode(video=0)]
        assert len(pics) == 24 and pics[0].size == (256, 240)
        assert all(max(pic.getpixel((30, 40))) < 12 for pic in pics)
        assert pics[-1].getpixel((120, 40))[1] - pics[0].getpixel((120, 40))[1] > 170
    with pytest.raises(ValueError):
        codec.movie(["bogus"] * 24, plan)
    frames[1] = vision.image64(vision.jpeg(Image.new("RGB", (300, 200))))
    with pytest.raises(ValueError):
        codec.movie(frames, plan)
