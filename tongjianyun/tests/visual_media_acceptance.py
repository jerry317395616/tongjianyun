"""Child CLI smoke test. Synthetic frames, no provider traffic and rollback-only records."""

from unittest.mock import patch
import base64
import io
import json
import secrets

import frappe
from frappe.utils import now_datetime
from PIL import Image

from tongjianyun.tongjianyun_visual import access as a, api, capture, media, rules as r, terminal, vision
from tongjianyun.tongjianyun_visual import ledger, reviews
from tongjianyun.tongjianyun_patrol import provider


def run(site):
    import av

    if frappe.session.user != "Administrator" or frappe.db.transaction_writes:
        raise RuntimeError("Use a fresh local CLI session")
    ctx = a.context(site, "storage")
    all_types = [a.EVENT, a.DECISION, media.TABLE, a.POLICY, terminal.DEVICE]
    before = [frappe.db.count(t) for t in all_types]
    doc, cfg = a.policy(ctx)
    rev = doc.revision
    now = now_datetime()
    today = str(now.date())
    emp = next(iter(capture._refs(ctx, cfg, now.date()).values()))
    row = next(
        d
        for d in terminal._devices(ctx)
        if not d["online"]
        and not d["disabled"]
        and cfg["cameras"].get(d["camera"], {}).get("scene") == r.STAFF
    )
    camera = row["camera"]
    direction = cfg["cameras"][camera]["direction"]
    ref = "a" * 24
    cfg["roster"] = {emp: dict(ref=ref, until=today, at=str(now))}
    cfg["cameras"][camera].update(from_time="00:00", to_time="23:59", enabled=True)
    cfg["staff"] = True
    doc.enabled = 1
    doc.approval = a.encode(dict(at=str(now), until=today))

    # Do not write any school or person consents. Replace policy in this process only.
    def policy(*args, **kwargs):
        return doc, cfg

    try:
        with (
            patch.object(frappe.db, "commit", return_value=None),
            patch.object(frappe, "publish_realtime"),
            patch.object(frappe, "enqueue"),
            patch.object(frappe, "sendmail"),
            patch.object(a, "policy", side_effect=policy),
            patch.object(provider, "credential", return_value="synthetic"),
            patch.object(provider, "ready", return_value=True),
            patch.object(provider, "send") as send,
        ):
            cfg["archive"] = dict(mode="video", automatic=True, photo=2, video=1)
            assert media.choices(cfg, [emp], now.date())["mode"] == "off"
            cfg["roster"][emp]["extra"] = dict(**cfg["archive"], id="synthetic", until=today)
            assert media.choices(cfg, [emp], now.date())["mode"] == "video"
            session = terminal.start(site, row["id"], "fixed", direction, consent=1)
            assert session["plan"]["retention"]["automatic"]
            send.return_value = ((500, 0, 23), json.dumps(dict(index=1, quality="清晰", score=97)))
            pic = vision.image64(vision.jpeg(Image.new("RGB", (128, 128), "blue")))
            sample = vision.image64(vision.jpeg(Image.new("RGB", (128, 128), "green")))
            nonce = secrets.token_hex(16)
            frame = dict(
                shot=pic,
                clip=[pic] * 24,
                retain="video",
                automatic=True,
                scene=r.STAFF,
                id=nonce,
                revision=doc.revision,
                at=terminal._clock()["epoch"] / 1000 - 0.05,
                gallery={ref: sample},
            )
            status = terminal.submit(site, row["id"], session["token"], frame)
            assert "照片及视频已保存" in status["status"], status["status"]
            assert send.call_count == 1 and len(send.call_args.args[2]) == 2
            event = frappe.db.get_value(a.EVENT, dict(request_id=a.key(ctx.co, site, camera, nonce)), "name")
            assert event
            assert frappe.db.count(media.TABLE, dict(event_id=event)) == 2
            assert not frappe.db.get_value(a.EVENT, event, "evidence")
            for tab in ("photos", "videos", "events"):
                items = api.view(site, tab, today, today)["rows"]
                item = next(x for x in items if x["source"] == event)
                assert len(item["media"]) == 2 and pic not in a.encode(item)
            assert reviews.detail(site, ledger.PASS, today, item["id"])["media"]
            assert not media._mine(ctx, emp, media._event(ctx, event), cfg)
            photo = media.read(site, event, "photo")
            assert Image.open(io.BytesIO(base64.b64decode(photo["data"]))).size == (128, 128)
            clip = media.read(site, event, "video")
            with av.open(io.BytesIO(base64.b64decode(clip["data"]))) as movie:
                assert not movie.streams.audio and sum(1 for _ in movie.decode(video=0)) == 24
            assert not media._event(frappe._dict(filters={"company": "other", "canteen": site}), event)
            # Limit lifecycle tests to synthetic rows.
            filters = dict(**ctx.filters, event_id=event)
            cfg["archive"]["mode"] = "photo"
            media.prune(filters, cfg, json.loads(doc.approval), now)
            assert frappe.db.count(media.TABLE, filters) == 1
            cfg["roster"][emp].pop("extra")
            media.prune(filters, cfg, json.loads(doc.approval), now)
            assert not frappe.db.count(media.TABLE, filters)
            assert frappe.db.exists(a.EVENT, event)
    finally:
        frappe.db.rollback()
    assert [frappe.db.count(t) for t in all_types] == before
    assert a.policy(ctx)[0].revision == rev
    return "PASS synthetic phone, image and silent video, scoped read, consent withdrawal, rollback"
