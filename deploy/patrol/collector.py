"""Standalone, school-side sampler. Never load a recognition model or a DeepSeek credential here."""

import base64
import hashlib
import json
import os
import re
import sys
import threading
import time
import uuid
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

os.environ.setdefault("OPENCV_LOG_LEVEL", "OFF")
os.environ.setdefault("OPENCV_FFMPEG_LOGLEVEL", "-8")
import cv2
import requests
from cryptography.fernet import Fernet, InvalidToken

API = "/api/method/tongjianyun.tongjianyun_patrol.capture."
MAX_AGE = 12 * 3600
MAX_BATCHES = 64
LEASE = 30 * 60


def rectangle(frame, coords):
    h, w = frame.shape[:2]
    x, y, xx, yy = coords
    if not (0 <= x < xx <= 100 and 0 <= y < yy <= 100):
        raise ValueError("检查区域无效")
    return w * x // 100, h * y // 100, (w * xx + 99) // 100, (h * yy + 99) // 100


def protect(frame, plan):
    """Black out everything outside crop and all private areas before JPEG, motion, disk or wire."""
    x, y, xx, yy = rectangle(frame, plan["crop"])
    out = frame.copy()
    out[:y] = out[yy:] = 0
    out[:, :x] = out[:, xx:] = 0
    for box in plan["masks"]:
        left, top, right, bottom = rectangle(out, box)
        out[top:bottom, left:right] = 0
    gray = cv2.cvtColor(
        cv2.resize(out[y:yy, x:xx], (240, 135), interpolation=cv2.INTER_AREA), cv2.COLOR_BGR2GRAY
    )
    return out, cv2.GaussianBlur(gray, (5, 5), 0)


def jpeg(protected):
    h, w = protected.shape[:2]
    if max(w, h) > 1920:
        scale = 1920 / max(h, w)
        protected = cv2.resize(protected, None, fx=scale, fy=scale, interpolation=cv2.INTER_AREA)
    ok, enc = cv2.imencode(".jpg", protected, [cv2.IMWRITE_JPEG_QUALITY, 84])
    if not ok or len(enc) > 2 * 1024 * 1024:
        raise ValueError("无法压缩图片")
    return base64.b64encode(enc.tobytes()).decode("ascii")


def active_hour(when, plan):
    h = when.strftime("%H:%M")
    first, last = plan["start"], plan["end"]
    return first <= h < last if first < last else h >= first or h < last


class Sampler:
    def __init__(self):
        self.last = None
        self.anchor = None
        self.motion_at = self.periodic_at = float("-inf")
        self.review = {}
        self.sent = set()

    def checkpoint(self, mask, when, plan):
        changed = False
        if plan["motion"] and self.last is not None:
            diff = cv2.threshold(cv2.absdiff(mask, self.last), 22, 255, cv2.THRESH_BINARY)[1]
            changed = 100 * cv2.countNonZero(diff) >= plan["change"] * mask.size
            # A distant object may occupy less than 1% of the entire picture.
            # This measures a 16x16 patch in the reduced frame, never what the object is.
            if not changed and plan.get("local_motion"):
                changed = cv2.minMaxLoc(cv2.blur(diff, (16, 16)))[1] >= 64
        self.last = mask
        stamp = when.timestamp()
        if not active_hour(when, plan):
            self.anchor = None
            return
        if stamp - self.periodic_at >= plan["interval"]:
            drift = cv2.mean(cv2.absdiff(mask, self.anchor))[0] if self.anchor is not None else 255
            if drift >= 3 or stamp - self.periodic_at >= plan["interval"] * plan["quiet"]:
                self.periodic_at = stamp
                self.anchor = mask.copy()
                return "定时"
        if changed and stamp - self.motion_at >= plan["motion_gap"]:
            self.motion_at = stamp
            return "变化"

    def packets(self, frame, when, data, queued):
        plan = data["plan"]
        protected, mask = protect(frame, plan)
        kind = self.checkpoint(mask, when, plan)
        at = when.isoformat(timespec="milliseconds")
        jobs = data.get("jobs", [])
        active = {(item["id"], item["review"]) for item in jobs}
        self.sent.intersection_update(active)
        self.review = {k: v for k, v in self.review.items() if (k, True) in active}
        for job in jobs:
            ident = job["id"]
            key = ident, job["review"]
            if ident in queued or key in self.sent:
                continue
            if job["review"]:
                prev = self.review.get(ident)
                elapsed = when.timestamp() - prev[0].timestamp() if prev else 0
                if prev is None or elapsed > 14:
                    self.review[ident] = (when, jpeg(protected))
                    continue
                if elapsed < 3:
                    continue
                self.sent.add(key)
                yield dict(
                    id=ident,
                    kind="复拍",
                    frames=[prev[1], jpeg(protected)],
                    at=[prev[0].isoformat(timespec="milliseconds"), at],
                )
                self.review.pop(ident, None)
            else:
                self.sent.add(key)
                yield dict(id=ident, kind="手动", frames=[jpeg(protected)], at=[at])
        if kind and not jobs:
            yield dict(id=uuid.uuid4().hex, kind=kind, frames=[jpeg(protected)], at=[at])


class Buffer:
    """Bounded encrypted spool per installation and camera. No URL, API token or raw frame on disk."""

    def __init__(self, folder, key):
        self.folder = folder
        folder.mkdir(mode=0o700, parents=True, exist_ok=True)
        self.cipher = Fernet(key)
        self.queued = {}
        for f in sorted(folder.glob("*.pkt")):
            try:
                data = self.read(f)
                self.queued[data["id"]] = f
            except (InvalidToken, ValueError, KeyError):
                # A lost key must not turn into an unbounded or unreadable upload loop.
                print("缓存密钥不匹配或数据损坏，已保留加密文件，请核实。", file=sys.stderr)
                raise ValueError("缓存校验失败") from None

    def read(self, file):
        return json.loads(self.cipher.decrypt(file.read_bytes()))

    def add(self, data):
        if data["id"] in self.queued or len(self.queued) >= MAX_BATCHES:
            return False
        target = self.folder / (str(time.time_ns()) + "-" + uuid.uuid4().hex + ".pkt")
        tmp = target.with_suffix(".part")
        with os.fdopen(os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "wb") as f:
            f.write(self.cipher.encrypt(json.dumps(data, ensure_ascii=False).encode()))
        tmp.replace(target)
        self.queued[data["id"]] = target
        return True

    def remove(self, ident):
        self.queued.pop(ident).unlink(missing_ok=True)

    def expire(self, now):
        """Loss of connectivity is not revocation. Keep encrypted packets until a new handshake."""
        for ident, file in list(self.queued.items()):
            if now - file.stat().st_mtime > MAX_AGE:
                self.remove(ident)

    def prune(self, revision, now):
        for ident, file in list(self.queued.items()):
            if (
                not revision
                or now - file.stat().st_mtime > MAX_AGE
                or self.read(file)["revision"] != revision
            ):
                self.remove(ident)


class Rejected(Exception):
    pass


class Client:
    def __init__(self, origin, camera, token):
        if not re.fullmatch(r"https://[a-zA-Z0-9.-]+(:[0-9]{1,5})?", origin):
            raise ValueError("请使用 HTTPS 站点根地址")
        if not re.fullmatch("[a-zA-Z0-9_-]{1,140}", camera) or not token or ":" not in token:
            raise ValueError("请核对采集接口配置")
        self.camera = camera
        self.session = requests.Session()
        self.session.trust_env = False
        self.session.headers.update({"Authorization": "token " + token, "Accept": "application/json"})
        self.url = origin + API

    def post(self, method, **kwargs):
        res = self.session.post(
            self.url + method,
            json=dict(camera=self.camera, **kwargs),
            timeout=(3, 8),
            allow_redirects=False,
        )
        if res.status_code in (401, 403, 404):
            raise PermissionError
        if res.status_code in (400, 409, 413, 417, 422):
            raise Rejected
        if res.status_code != 200:
            raise ConnectionError
        return res.json()["message"]


class Reader:
    """Drain live buffers on a dedicated thread to avoid reviewing a stale frame on slow networks."""

    def __init__(self, source):
        self.source = source
        self.current = None
        self.paused = threading.Event()
        self.paused.set()
        self.done = threading.Event()

    def run(self):
        while not self.done.is_set():
            if self.paused.is_set():
                self.current = None
                self.done.wait(0.25)
                continue
            cap = None
            try:
                cap = cv2.VideoCapture(
                    self.source,
                    cv2.CAP_FFMPEG,
                    [cv2.CAP_PROP_OPEN_TIMEOUT_MSEC, 6000, cv2.CAP_PROP_READ_TIMEOUT_MSEC, 6000],
                )
                while cap.isOpened() and not self.paused.is_set() and not self.done.is_set():
                    ok, frame = cap.read()
                    if not ok:
                        break
                    self.current = (time.time(), frame)
            except Exception:
                pass
            finally:
                if cap is not None:
                    cap.release()
                self.current = None
            self.done.wait(2)


def serve(origin, camera, source, token, key, folder):
    if not source or not source.startswith(("rtsp://", "rtsps://", "https://")):
        raise ValueError("需要本地点位授权视频源")
    ident = hashlib.sha256((origin + "|" + camera).encode()).hexdigest()
    buf = Buffer(folder / ident, key)
    api = Client(origin, camera, token)
    sampler = Sampler()
    reader = Reader(source)
    threading.Thread(target=reader.run, daemon=True).start()
    plan = None
    valid_until = poll_at = retry_at = last_frame = expire_at = 0
    try:
        while True:
            time.sleep(0.2)
            now = time.time()
            if now >= expire_at:
                buf.expire(now)
                expire_at = now + 30
            if now >= poll_at:
                frame = reader.current
                health = (
                    "缓存已满"
                    if len(buf.queued) >= MAX_BATCHES
                    else (
                        "启动中"
                        if reader.paused.is_set()
                        else "就绪"
                        if frame is not None and now - frame[0] < 4
                        else "断流"
                    )
                )
                try:
                    new = api.post("poll", health=health)
                    if not new["active"]:
                        reader.paused.set()
                        buf.prune(None, now)
                        plan = None
                        valid_until = 0
                        poll_at = now + 15
                        continue
                    if not plan or new["revision"] != plan["revision"]:
                        buf.prune(new["revision"], now)
                        sampler = Sampler()
                    plan = new
                    if new.get("paused"):
                        reader.paused.set()
                        sampler = Sampler()
                    else:
                        reader.paused.clear()
                    valid_until = now + LEASE
                    poll_at = now + (12 if new.get("paused") else 3)
                except PermissionError:
                    plan = None
                    reader.paused.set()
                    buf.prune(None, now)
                    poll_at = now + 30
                except (ConnectionError, requests.RequestException, ValueError, KeyError, Rejected):
                    poll_at = now + 8
            now = time.time()
            if not plan or now > valid_until or plan.get("paused"):
                reader.paused.set()
                continue
            if not active_hour(datetime.fromtimestamp(now, ZoneInfo(plan["timezone"])), plan["plan"]):
                reader.paused.set()
                continue
            current = reader.current
            if (
                current
                and now - current[0] < 4
                and current[0] > last_frame
                and len(buf.queued) < MAX_BATCHES
            ):
                last_frame = current[0]
                when = datetime.fromtimestamp(last_frame, ZoneInfo(plan["timezone"]))
                for packet in sampler.packets(current[1], when, plan, buf.queued):
                    packet["revision"] = plan["revision"]
                    buf.add(packet)
            if buf.queued and time.time() >= retry_at:
                uid = next(iter(buf.queued))
                packet = buf.read(buf.queued[uid])
                try:
                    answer = api.post("upload", packet=packet)
                    if not answer.get("id"):
                        raise ConnectionError
                    buf.remove(uid)
                except PermissionError:
                    reader.paused.set()
                    buf.prune(None, now)
                    plan = None
                    poll_at = now + 5
                except Rejected:
                    print("采集记录已过期或被拒收，请检查点位时钟、时段和策略。", file=sys.stderr)
                    buf.remove(uid)
                except (ConnectionError, requests.RequestException, ValueError, KeyError):
                    retry_at = now + 8
    finally:
        reader.done.set()
        api.session.close()


def main():
    try:
        serve(
            os.environ["TJY_SITE"].rstrip("/"),
            os.environ["TJY_CAMERA"],
            os.environ["TJY_VIDEO_SOURCE"],
            os.environ["TJY_COLLECTOR_TOKEN"],
            os.environ["TJY_SPOOL_KEY"],
            Path(os.environ["TJY_SPOOL"]),
        )
    except KeyboardInterrupt:
        return 0
    except Exception:
        print("未能启动或继续采集，请核对本地点位配置、私有缓存和依赖。", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
