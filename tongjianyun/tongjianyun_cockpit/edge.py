"""Optional gateway process on the school's edge host. Never runs inside Desk."""

import json
import os
import time
import uuid
import logging
import base64
from datetime import datetime
from zoneinfo import ZoneInfo
from urllib.parse import urlparse


def read(cfg):
    """Read a block of holding registers, converting configured engineering units."""
    from pymodbus.client import ModbusTcpClient

    with ModbusTcpClient(cfg["host"], port=cfg.get("port", 502), timeout=5) as client:
        result = client.read_holding_registers(
            cfg["start"], count=cfg["count"], device_id=cfg.get("unit", 1)
        )
        if result.isError():
            raise ValueError("modbus unavailable")
        row = {}
        for key, item in cfg["fields"].items():
            raw = result.registers[item["offset"]]
            if item.get("signed") and raw > 32767:
                raw -= 65536
            row[key] = raw * item.get("factor", 1) + item.get("bias", 0)
        return row


def publish(cfg, reading):
    """Retry with the same event id, never with new identities."""
    import requests

    url = cfg["site"].rstrip("/")
    if urlparse(url).scheme != "https":
        raise ValueError("HTTPS required")
    now = datetime.now(ZoneInfo(cfg["timezone"]))
    data = dict(reading)
    data.setdefault("at", now.strftime("%Y-%m-%d %H:%M:%S"))
    data.setdefault("event_id", uuid.uuid4().hex)
    body = {"device": cfg["device"], "event": data}
    headers = {
        "Authorization": "token " + os.environ["TJY_GATEWAY_TOKEN"],
        "X-Device-Key": os.environ["TJY_DEVICE_KEY"],
    }
    for i in range(4):
        try:
            r = requests.post(
                url + "/api/method/tongjianyun.tongjianyun_cockpit.devices.ingest",
                headers=headers,
                json=body,
                timeout=12,
                allow_redirects=False,
            )
            if r.status_code == 200 and r.json().get("message", {}).get("id"):
                return
            if r.status_code < 500 and r.status_code != 429:
                raise ValueError("gateway rejected event")
        except requests.RequestException:
            pass
        time.sleep(2**i)
    raise RuntimeError("gateway unavailable")


def mqtt(cfg):
    import paho.mqtt.client as paho

    topic = cfg["topic"]
    if not topic or any(k in topic for k in "+#"):
        raise ValueError("expected one exact sensor topic")
    client = paho.Client(
        paho.CallbackAPIVersion.VERSION2,
        client_id=cfg["device"],
        clean_session=False,
        manual_ack=True,
    )
    client.tls_set(ca_certs=cfg.get("ca"))
    client.username_pw_set(os.environ["MQTT_USER"], os.environ["MQTT_PASSWORD"])

    def subscribe(client, userdata, flags, code, props):
        if not code.is_failure:
            client.subscribe(topic, qos=1)

    def receive(client, userdata, msg):
        if msg.topic != topic or msg.retain or len(msg.payload) > 65536:
            client.ack(msg.mid, msg.qos)
            return
        e = json.loads(msg.payload)
        if not e.get("event_id") or not e.get("at"):
            raise ValueError("missing event identity")
        publish(cfg, e)
        client.ack(msg.mid, msg.qos)

    client.on_connect = subscribe
    client.on_message = receive
    client.connect(cfg["host"], cfg.get("port", 8883), keepalive=120)
    client.loop_forever()


def infer(frame, net, cfg):
    """YOLOv8 detect ONNX, NCHW input, [1, 4 + classes, anchors], no embedded NMS."""
    import cv2
    import numpy as np

    labels = cfg["labels"]
    n = int(cfg.get("size", 640))
    h, w = frame.shape[:2]
    ratio = n / max(h, w)
    image = np.full((n, n, 3), 114, dtype=np.uint8)
    image[: round(h * ratio), : round(w * ratio)] = cv2.resize(
        frame, (round(w * ratio), round(h * ratio))
    )
    net.setInput(cv2.dnn.blobFromImage(image, 1 / 255, (n, n), swapRB=True))
    scores = net.forward()[0].T
    if scores.shape[1] != 4 + len(labels):
        raise ValueError("labels do not match model")
    out = {}
    for box in scores:
        ix = int(np.argmax(box[4:]))
        score = float(box[4 + ix])
        name = labels[ix]
        if (
            name not in cfg["events"]
            or score < cfg["confidence"]
            or score <= out.get(name, (0,))[0]
        ):
            continue
        x, y, bw, bh = box[:4] / ratio
        out[name] = (
            score,
            (max(0, int(x - bw / 2)), max(0, int(y - bh / 2))),
            (min(w, int(x + bw / 2)), min(h, int(y + bh / 2))),
        )
    return out


def vision(cfg):
    import cv2

    net = cv2.dnn.readNetFromONNX(cfg["model"])
    video = cv2.VideoCapture(os.environ["TJY_VIDEO_SOURCE"])
    last = {}
    heartbeat = 0
    try:
        while True:
            ok, frame = video.read()
            if not ok:
                publish(cfg, dict(running=0))
                raise RuntimeError("no camera input")
            now = time.monotonic()
            if now - last.get("_sample", -100) < cfg.get("interval", 1):
                continue
            last["_sample"] = now
            detections = infer(frame, net, cfg)
            if now >= heartbeat:
                publish(cfg, dict(running=1))
                heartbeat = now + 30
            for name, (score, p1, p2) in detections.items():
                if now - last.get(name, -1e8) < cfg.get("cooldown", 60):
                    continue
                picture = frame.copy()
                cv2.rectangle(picture, p1, p2, (20, 80, 255), 3)
                ok, jpg = cv2.imencode(".jpg", picture, [cv2.IMWRITE_JPEG_QUALITY, 84])
                if not ok:
                    continue
                key = uuid.uuid4().hex
                alarm = dict(
                    event_id=key,
                    camera=cfg["camera"],
                    type=name,
                    confidence=round(score * 100, 2),
                    occurred_at=datetime.now().astimezone().isoformat(),
                    image_base64=base64.b64encode(jpg).decode(),
                )
                publish(cfg, dict(event_id=key, running=1, alarm=alarm))
                last[name] = now
    finally:
        video.release()


def main():
    import sys

    with open(sys.argv[1], encoding="utf8") as f:
        cfg = json.load(f)
    if cfg["mode"] == "video":
        return vision(cfg)
    if cfg["mode"] == "mqtt":
        return mqtt(cfg)
    if cfg["mode"] != "modbus":
        raise ValueError("unknown mode")
    while True:
        try:
            publish(cfg, read(cfg))
        except (RuntimeError, ValueError, OSError) as exc:
            logging.warning("read or report failed: %s", type(exc).__name__)
        time.sleep(max(1, cfg["interval"]))


if __name__ == "__main__":
    main()
