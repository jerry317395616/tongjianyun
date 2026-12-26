"""Bounded snapshots. Original streams and collector credentials stay at the school."""

import base64
import binascii
import datetime as dt
import hashlib
import io
import os
import re
import secrets
from pathlib import Path

import frappe
from frappe.utils import now_datetime
from PIL import Image, ImageDraw, ImageOps

from tongjianyun.canteen_ops import common as c

MAX = 2 * 1024 * 1024


def decode(value):
    c.require(isinstance(value, str) and 0 < len(value) <= (MAX + 2) // 3 * 4, "单张图片限 2 MB。")
    try:
        raw = base64.b64decode(value, validate=True)
    except (binascii.Error, ValueError):
        frappe.throw("图片编码不正确。")
    c.require(0 < len(raw) <= MAX, "单张图片限 2 MB。")
    return raw


def pixels(rect, w, h):
    return (
        int(rect[0] * w / 100),
        int(rect[1] * h / 100),
        min(w, (rect[2] * w + 99) // 100),
        min(h, (rect[3] * h + 99) // 100),
    )


def sanitize(raw, plan=None, thumb=False):
    try:
        with Image.open(io.BytesIO(raw), formats=["JPEG", "PNG", "WEBP"]) as im:
            c.require(
                im.width * im.height <= 12000000 and getattr(im, "n_frames", 1) == 1,
                "请上传 1200 万像素以内的单帧图片。",
            )
            img = ImageOps.exif_transpose(im).convert("RGB")
            if plan:
                draw = ImageDraw.Draw(img)
                for area in plan["masks"]:
                    draw.rectangle(pixels(area, *img.size), fill="black")
                img = img.crop(pixels(plan["crop"], *img.size))
            c.require(min(img.size) >= 32, "检查区域过小。")
            img.thumbnail((300, 200) if thumb else (1600, 1200))
            img.info.clear()
            out = io.BytesIO()
            img.save(out, "JPEG", quality=78 if thumb else 89)
            return out.getvalue()
    except (ValueError, OSError, SyntaxError, Image.DecompressionBombError):
        frappe.throw("请上传有效的 JPEG、PNG 或 WebP 图片。")


def folder():
    # Outside /private/files so that attachment owners and URL copying never bypass our scope.
    return Path(frappe.get_site_path("private", "tjy-patrol"))


def _path(file_id):
    c.require(re.fullmatch("[0-9a-f]{48}", file_id or ""), "图片标识无效。")
    return folder() / file_id[:2] / file_id


def store(images, times, keep):
    result = []
    expires = (now_datetime() + dt.timedelta(days=keep)).isoformat(timespec="seconds")
    for content, when in zip(images, times, strict=True):
        ident = secrets.token_hex(24)
        p = _path(ident)
        p.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        with os.fdopen(os.open(p, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "wb") as f:
            f.write(content)
        frappe.db.after_rollback.add(lambda p=p: p.unlink(missing_ok=True))
        result.append(
            dict(
                file=ident, at=str(when)[:19], expires=expires, digest=hashlib.sha256(content).hexdigest()
            )
        )
    return result


def available(meta):
    return bool(meta.get("file") and meta["expires"] > now_datetime().isoformat(timespec="seconds"))


def read(meta):
    p = _path(meta["file"])
    c.require(available(meta) and p.is_file() and not p.is_symlink(), "巡检图片已到期或不可用。")
    raw = p.read_bytes()
    c.require(hashlib.sha256(raw).hexdigest() == meta["digest"], "抓拍图片校验失败。")
    return raw


def expire(rows, all_frames=False):
    changed = False
    for row in rows:
        if row.get("file") and (all_frames or not available(row)):
            p = _path(row.pop("file"))
            frappe.db.after_commit.add(lambda p=p: p.unlink(missing_ok=True))
            changed = True
    return changed
