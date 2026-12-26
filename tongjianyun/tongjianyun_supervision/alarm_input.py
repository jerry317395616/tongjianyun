"""Camera-bound inbound AI events. No remote image fetches or implicit device grants."""

import base64
import hashlib
import io
import json
import re
from datetime import datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

import frappe
from frappe.utils import now_datetime
from frappe.utils.file_manager import save_file
from PIL import Image, ImageOps

from tongjianyun.canteen_ops import common as c
from tongjianyun.tongjianyun_supervision import diet_files, geography, regional_video

DT = "Tongjianyun Video Alarm"
TYPES = {
    "no_hat": ("未佩戴工作帽", "一般"),
    "no_mask": ("未佩戴口罩", "一般"),
    "no_uniform": ("未穿工作服", "一般"),
    "smoking": ("厨房吸烟", "高风险"),
    "rodent": ("鼠患识别", "高风险"),
    "fire_smoke": ("明火、烟雾异常", "高风险"),
    "intrusion": ("非授权人员进入", "重要"),
    "bin_open": ("垃圾桶未盖", "一般"),
}
MAX_BYTES = 4 * 1024 * 1024
EVENT_FIELDS = {
    "event_id",
    "camera",
    "occurred_at",
    "type",
    "confidence",
    "image_base64",
}


def _digest(value):
    return hashlib.sha256(value).hexdigest()


def normalized(raw, preview=False):
    """Decode bounded raster images only and discard metadata and extra payloads."""
    try:
        with Image.open(io.BytesIO(raw), formats=["JPEG", "PNG", "WEBP"]) as img:
            c.require(
                img.width * img.height <= 12000000 and getattr(img, "n_frames", 1) == 1,
                "请提供不超过 1200 万像素的单帧抓拍图片。",
            )
            image = ImageOps.exif_transpose(img).convert("RGB")
            if preview:
                image.thumbnail((1920, 1920))
            image.info.clear()
            out = io.BytesIO()
            image.save(out, "JPEG", quality=89 if preview else 95)
            return out.getvalue()
    except (OSError, ValueError, SyntaxError, Image.DecompressionBombError):
        frappe.throw("请提供有效的 JPEG、PNG 或 WebP 图片。")


def _when(text, now, timezone):
    c.require(
        isinstance(text, str)
        and re.fullmatch(
            r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d(?:\.\d{1,6})?(?:Z|[+-]\d\d:\d\d)", text
        ),
        "请提供带时区的违规时间。",
    )
    try:
        value = (
            datetime.fromisoformat(text.replace("Z", "+00:00"))
            .astimezone(ZoneInfo(timezone))
            .replace(tzinfo=None)
        )
    except (ValueError, OverflowError):
        frappe.throw("违规时间格式错误。")
    c.require(
        value <= now + timedelta(minutes=5) and value.year >= 2000,
        "违规时间超出允许范围。",
    )
    return value


def _sender():
    user = frappe.session.user
    sources = frappe.conf.get("tjy_alarm_sources")
    cameras = sources.get(user) if isinstance(sources, dict) else None
    auth = frappe.get_request_header("Authorization") or ""
    c.permission(
        user not in ("Administrator", "Guest")
        and auth.lower().startswith("token ")
        and isinstance(cameras, list)
        and cameras,
        "请使用已配置的报警平台接口账号。",
    )
    return cameras


def _camera(name, allowed):
    c.permission(isinstance(name, str) and name in allowed)
    point = frappe.db.get_value(
        regional_video.POINT,
        name,
        ["name", "company", "canteen", "point_label", "zone", "disabled"],
        as_dict=True,
        for_update=True,
    )
    c.permission(
        point
        and not point.disabled
        and frappe.db.exists(
            c.CANTEEN, dict(name=point.canteen, company=point.company, disabled=0)
        )
        and not frappe.db.exists(
            geography.PROFILE, dict(company=point.company, disabled=1)
        )
    )
    return point


def _parse(event):
    if isinstance(event, str):
        event = frappe.parse_json(event)
    c.require(
        isinstance(event, dict) and set(event) == EVENT_FIELDS, "请核对报警接口字段。"
    )
    c.require(
        isinstance(event["event_id"], str)
        and re.fullmatch(r"[A-Za-z0-9._:-]{1,128}", event["event_id"]),
        "报警编号无效。",
    )
    c.require(
        isinstance(event["type"], str) and event["type"] in TYPES, "未知报警类型。"
    )
    score = event["confidence"]
    c.require(
        type(score) in (float, int) and 0 <= score <= 100,
        "置信度须为 0 至 100 的数值。",
    )
    return event


@frappe.whitelist(methods=["POST"])
def ingest(event):
    allowed = _sender()
    e = _parse(event)
    c.permission(isinstance(e["camera"], str) and e["camera"] in allowed)
    when = _when(e["occurred_at"], now_datetime(), frappe.utils.get_system_timezone())
    key = _digest((e["camera"] + "\0" + e["event_id"]).encode())
    raw = diet_files.decode(e["image_base64"], MAX_BYTES)
    fingerprint = _digest(
        json.dumps(
            [str(when), e["type"], float(e["confidence"]), _digest(raw)]
        ).encode()
    )
    p = _camera(e["camera"], allowed)
    old = frappe.db.get_value(
        DT, {"event_key": key}, ["name", "payload_hash"], as_dict=True, for_update=True
    )
    if old:
        c.require(
            old.payload_hash == fingerprint,
            "同一报警编号的内容发生变化，请核对平台事件。",
        )
        return dict(id=old.name, duplicate=True)
    content = normalized(raw)
    title, risk = TYPES[e["type"]]
    return _save_alarm(p, key, fingerprint, when, title, risk, str(e["confidence"]), content)


def _save_alarm(p, key, fingerprint, when, title, risk, confidence, content):
    """Caller must validate and lock the camera. Only the internal patrol worker supplies custom titles."""
    doc = frappe.get_doc(
        dict(
            doctype=DT,
            company=p.company,
            canteen=p.canteen,
            camera=p.name,
            point_label=p.point_label,
            zone=p.zone,
            event_key=key,
            payload_hash=fingerprint,
            occurred_at=when,
            alarm_type=title,
            severity=risk,
            confidence=confidence,
            decision="待确认",
            snapshot_hash=_digest(content),
            history="[]",
        )
    )
    doc.insert(ignore_permissions=True)
    photo = save_evidence("alarm", content, DT, doc.name)
    c.require(
        photo.is_private
        and photo.attached_to_doctype == DT
        and photo.attached_to_name == doc.name
        and photo.file_url.startswith("/private/files/"),
        "抓拍图片未成功绑定。",
    )
    doc.db_set("snapshot_id", photo.name)
    frappe.publish_realtime("tjy_cockpit_refresh", {}, after_commit=True)
    return dict(id=doc.name, duplicate=False)


def save_evidence(prefix, content, owner, reference):
    """Legacy save_file may write before the transaction commits. Never remove a reused blob."""
    c.require(prefix in ("alarm", "patrol-fix"), "请核对证据类型。")
    name = prefix + "-" + frappe.generate_hash(length=20) + ".jpg"
    file_url = "/private/files/" + name
    folder = Path(frappe.get_site_path("private", "files")).resolve()
    path = folder / name
    if not path.exists():
        expected = _digest(content)

        def discard_if_unreferenced():
            # Includes a rollback to the patrol_result savepoint followed by a full commit.
            if (path.is_file() and not path.is_symlink() and path.resolve().parent == folder
                    and not frappe.db.exists("File", {"file_url": file_url})
                    and _digest(path.read_bytes()) == expected):
                path.unlink(missing_ok=True)

        frappe.db.after_rollback.add(discard_if_unreferenced)
        frappe.db.after_commit.add(discard_if_unreferenced)
    return save_file(name, content, owner, reference, is_private=1)


def picture(doc, kind, finding=None):
    c.require(kind in ("抓拍", "整改"), "图片类型无效。")
    if kind == "抓拍":
        owner, ref, file = DT, doc.name, doc.snapshot_id
    else:
        c.require(finding and finding.evidence, "暂无整改证据。")
        owner, ref = c.FINDING, finding.name
        file = frappe.db.get_value(
            "File",
            dict(
                attached_to_doctype=owner,
                attached_to_name=ref,
                is_private=1,
                file_url=finding.evidence,
            ),
            "name",
        )
    c.require(file, "未找到对应私有图片。")
    f = frappe.get_doc("File", file)
    c.permission(
        f.attached_to_doctype == owner
        and f.attached_to_name == ref
        and f.is_private
        and (f.file_url or "").startswith("/private/files/")
        and (kind == "抓拍" or f.file_url == finding.evidence)
    )
    c.require((f.file_size or 0) <= 10 * 1024 * 1024, "图片过大。")
    raw = f.get_content()
    c.require(isinstance(raw, bytes) and len(raw) <= 10 * 1024 * 1024, "图片无效。")
    if kind == "抓拍":
        c.require(_digest(raw) == doc.snapshot_hash, "抓拍图片校验失败。")
    return base64.b64encode(normalized(raw, preview=True)).decode("ascii")
