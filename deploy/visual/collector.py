"""Opt-in school edge collector for AI Visual. No local recognition model, APIs for file upload or video archive."""

import base64
from collections import deque
import os
from pathlib import Path
import re
import secrets
import sys
import threading
import time

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from deploy.patrol import collector as patrol
import cv2
import numpy as np

API = "/api/method/tongjianyun.tongjianyun_visual.capture."
MEAL = "班级就餐"
STAFF = "教职工"
SIZE = (128, 96)


class Edge(patrol.Client):
    def __init__(self, origin, camera, token):
        super().__init__(origin, camera, token)
        self.url = origin + API

    def send(self, packet):
        response = self.session.post(
            self.url + "upload",
            json=dict(camera=self.camera, packet=packet),
            timeout=(5, 75),
            allow_redirects=False,
        )
        if response.status_code in (401, 403, 404):
            raise PermissionError
        if response.status_code != 200 or not response.json()["message"].get("accepted"):
            raise ConnectionError


def coords(box):
    x, y, w, h = box
    return [x, y, x + w, y + h]


def protect(frame, plan):
    """Apply every exclusion on premises before motion analysis or resizing."""
    if frame is None or frame.ndim != 3 or min(frame.shape[:2]) < 96:
        raise ValueError("无画面")
    left, top, right, bottom = patrol.rectangle(frame, coords(plan["area"]))
    output = np.zeros_like(frame)
    output[top:bottom, left:right] = frame[top:bottom, left:right]
    for rect in plan["masks"]:
        x, y, xx, yy = patrol.rectangle(frame, coords(rect))
        output[y:yy, x:xx] = 0
    return output


def visible(frame, plan):
    x, y, xx, yy = patrol.rectangle(frame, coords(plan["area"]))
    roi = frame[y:yy, x:xx]
    return float(roi.mean()) > 6 and float(roi.std()) > 3


def _private_file(p):
    if p.is_symlink() or not p.is_file() or p.stat().st_size > 4 * 1024 * 1024:
        raise ValueError("文件错误")
    if os.name == "posix" and p.stat().st_mode & 0o077:
        raise ValueError("文件权限过宽")
    img = cv2.imread(str(p), cv2.IMREAD_COLOR)
    if img is None or img.shape[0] * img.shape[1] > 12000000:
        raise ValueError("图片错误")
    return img


def photo(img, side):
    ratio = min(1, side / max(img.shape[:2]))
    compressed = cv2.resize(img, None, fx=ratio, fy=ratio, interpolation=cv2.INTER_AREA) if ratio < 1 else img
    if min(compressed.shape[:2]) < 48:
        raise ValueError("画面异常")
    ok, data = cv2.imencode(".jpg", compressed, [cv2.IMWRITE_JPEG_QUALITY, 83])
    if not ok or len(data) > (60000 if side <= 224 else 600000):
        raise ValueError("画面异常")
    return base64.b64encode(data.tobytes()).decode("ascii")


def gallery(base, refs):
    if not isinstance(refs, list) or not 0 < len(refs) <= 60 or len(set(refs)) != len(refs):
        raise ValueError("参考缺失")
    out = {}
    for key in refs:
        if not re.fullmatch(r"[a-f0-9]{24}", key):
            raise ValueError("参考缺失")
        out[key] = photo(_private_file(base / (key + ".jpg")), 224)
    return out


def mask_grid(img):
    return cv2.GaussianBlur(cv2.resize(img, SIZE, interpolation=cv2.INTER_AREA), (3, 3), 0)


def foreground(empty, img, plan, threshold):
    """Coarse change relative to an unoccupied baseline. No ability to identify a child."""
    grid = mask_grid(img)
    high = cv2.absdiff(grid, empty).max(axis=2) >= threshold
    mask = cv2.morphologyEx(high.astype(np.uint8), cv2.MORPH_OPEN, np.ones((2, 2), np.uint8))
    mask = cv2.morphologyEx(mask, cv2.MORPH_CLOSE, np.ones((3, 3), np.uint8))
    # Re-mask after interpolation. The server independently enforces the same protection.
    mask = protect(np.repeat(mask[:, :, None], 3, axis=2), plan)[:, :, 0]
    x, y, xx, yy = patrol.rectangle(mask, coords(plan["area"]))
    fraction = float(mask[y:yy, x:xx].mean())
    if fraction >= 0.68:
        raise ValueError("画面异常")
    return mask, fraction


def stencil(masks):
    # Temporal majority removes transient noise. Send exactly 1536 binary bytes, no photo.
    if len(masks) != 3:
        raise ValueError("尚未完成采样")
    stable = np.sum(masks, axis=0) >= 2
    return base64.b64encode(np.packbits(stable, axis=1).tobytes()).decode("ascii")


class Trigger:
    def __init__(self):
        self.buffer = deque(maxlen=3)
        self.present = 0
        self.gone = 0
        self.fired = False

    def step(self, scene, mask, level, due):
        if scene == MEAL:
            self.buffer.append(mask)
            if due and len(self.buffer) == 3:
                data = dict(bits=stencil(self.buffer))
                self.buffer.clear()
                return data
        elif scene == STAFF:
            if level >= 0.045:
                self.gone = 0
                self.present += 1
            else:
                self.gone += 1
                self.present = 0
                if self.gone >= 3:
                    self.fired = False
            if due and self.present >= 2 and not self.fired:
                self.fired = True
                return {}
        return None


def serve(origin, camera, source, token, empty_file, refs, threshold):
    if not source.startswith(("rtsp://", "rtsps://", "https://")) or not 8 <= threshold <= 100:
        raise ValueError("请核对采样参数")
    edge = Edge(origin, camera, token)
    reader = patrol.Reader(source)
    thread = threading.Thread(target=reader.run, daemon=True)
    thread.start()
    plan = None
    due = next_poll = expiry = last_frame = 0
    health = "待机"
    signature = None
    empty = None
    trigger = Trigger()
    try:
        while True:
            try:
                now = time.monotonic()
                if now >= next_poll:
                    received = edge.post("poll", health=health)
                    # Never replay a cached plan. A stale poll or changed authorization stops the lane.
                    if not received["enabled"] or now + received.get("lease", 0) <= time.monotonic() + 2:
                        reader.paused.set()
                        health = "待机"
                        signature = plan = None
                        next_poll = time.monotonic() + 12
                        continue
                    plan = received
                    expiry = now + min(60, plan["lease"])
                    due = time.monotonic() + plan["wait"]
                    next_poll = time.monotonic() + 12
                    sign = (plan["revision"], tuple(plan["refs"]), plan["request"])
                    if signature != sign:
                        try:
                            empty = mask_grid(protect(_private_file(empty_file), plan))
                        except (ValueError, OSError):
                            health = "标定缺失"
                            reader.paused.set()
                            plan = None
                            continue
                        signature = sign
                        trigger = Trigger()
                    reader.paused.clear()
                if not plan or now >= expiry:
                    reader.paused.set()
                    time.sleep(0.5)
                    continue
                time.sleep(0.3)
                current = reader.current
                if not current or not 0 <= time.time() - current[0] <= 2:
                    health = "无画面"
                    continue
                stamp, frame = current
                if stamp <= last_frame or time.monotonic() >= expiry:
                    continue
                last_frame = stamp
                private = protect(frame, plan)
                if not visible(private, plan):
                    health = "画面异常"
                    continue
                mask, level = foreground(empty, private, plan, threshold)
                health = "在线"
                fields = trigger.step(plan["scene"], mask, level, time.monotonic() >= due)
                if fields is None:
                    continue
                if plan["scene"] == STAFF:
                    try:
                        fields.update(gallery=gallery(refs, plan["refs"]), shot=photo(private, 1100))
                    except (ValueError, OSError):
                        health = "参考缺失"
                        signature = plan = None
                        reader.paused.set()
                        next_poll = 0
                        continue
                fields.update(
                    id=secrets.token_hex(16),
                    at=stamp,
                    request=plan["request"],
                    revision=plan["revision"],
                    scene=plan["scene"],
                )
                if time.monotonic() < expiry and time.time() - stamp <= 4:
                    try:
                        edge.send(fields)
                    finally:
                        fields.clear()
                next_poll = 0
            except PermissionError:
                raise
            except ValueError:
                health = "画面异常"
                time.sleep(0.6)
            except Exception:
                reader.paused.set()
                signature = plan = None
                health = "上传失败"
                next_poll = 0
                time.sleep(8)
    finally:
        reader.done.set()
        thread.join(3)


def main():
    try:
        serve(
            os.environ["VISUAL_SITE"],
            os.environ["VISUAL_CAMERA"],
            os.environ["VISUAL_STREAM"],
            os.environ["VISUAL_TOKEN"],
            Path(os.environ["VISUAL_EMPTY"]),
            Path(os.getenv("VISUAL_REFS", "/nonexistent")),
            int(os.getenv("VISUAL_THRESHOLD", "30")),
        )
    except KeyboardInterrupt:
        return
    except Exception:
        # Do not print network exceptions, stream URLs, credentials or reference IDs.
        sys.exit("采集已停止。请检查本站授权、专用通道和本地凭据。")


if __name__ == "__main__":
    main()
