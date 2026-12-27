"""Validate bounded silent image sequences and seal individual pieces of evidence in memory."""

import base64
import io
import os

from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.hkdf import HKDF

from . import rules as r, vision

FRAMES = 24
FPS = 8


def video_available():
    try:
        import av

        av.Codec("libx264", "w")
        return True
    except (ImportError, ValueError, RuntimeError, OSError):
        return False


def check_clip(frames):
    r.check(
        isinstance(frames, list)
        and len(frames) == FRAMES
        and all(isinstance(f, str) and 0 < len(f) <= 72000 for f in frames),
        "请重新采集完整的 3 秒无声片段。",
    )


def movie(frames, plan):
    """Only accept JPEG frames. The client cannot supply audio, a container or file paths."""
    check_clip(frames)
    import av

    buf = io.BytesIO()
    with av.open(buf, "w", format="mp4") as out:
        stream = out.add_stream("libx264", rate=FPS)
        stream.pix_fmt = "yuv420p"
        stream.options = {"preset": "veryfast", "crf": "24", "threads": "1"}
        shape = None
        for i, raw in enumerate(frames):
            pic = vision._photo(raw)
            r.check(
                max(pic.size) <= 480 and (shape is None or pic.size == shape), "片段尺寸变化，请重新采集。"
            )
            shape = pic.size
            pic = vision._protect(pic, plan)
            if not i:
                stream.width, stream.height = (x - x % 2 for x in pic.size)
                r.check(min(stream.width, stream.height) >= 32, "请扩大采集范围。")
            frame = av.VideoFrame.from_image(pic.crop((0, 0, stream.width, stream.height)))
            frame.pts = i
            for packet in stream.encode(frame):
                out.mux(packet)
        for packet in stream.encode():
            out.mux(packet)
    return buf.getvalue()


def _cipher(secret):
    key = HKDF(algorithm=hashes.SHA256(), length=32, salt=None, info=b"tongjianyun.visual.staff.v1").derive(
        secret
    )
    return AESGCM(key)


def seal(data, secret, context):
    nonce = os.urandom(12)
    return base64.b64encode(nonce + _cipher(secret).encrypt(nonce, data, context)).decode("ascii")


def unseal(value, secret, context):
    raw = base64.b64decode(value, validate=True)
    return _cipher(secret).decrypt(raw[:12], raw[12:], context)
