"""Small outbound contract for the operator's video platform. Never proxy user-supplied URLs."""

import json
import re

import frappe
import requests

# Only site configuration can choose the destination and media origin. An opaque ticket,
# not an upstream URL, is returned by the platform. No IPs or login credentials in Desk.
ORIGIN = re.compile(
    r"https://(?=.{1,253}$)(?:[a-z0-9][a-z0-9-]{0,62}\.)+[a-z][a-z0-9-]{1,62}(?::[1-9][0-9]{0,4})?"
)
TICKET = re.compile(r"[a-zA-Z0-9_-]{24,256}")
MAX_BYTES = 256 * 1024
MODES = ("whep", "mp4", "hls")


def config():
    raw = frappe.conf.get("tjy_video_gateway")
    if not isinstance(raw, dict):
        return None
    url, media, token = (raw.get(k) for k in ("origin", "media_origin", "token"))
    if not all(isinstance(x, str) and ORIGIN.fullmatch(x) for x in (url, media)):
        return None
    if not isinstance(token, str) or not re.fullmatch(r"[!-~]{24,512}", token):
        return None
    return url, media, token


def _post(cfg, endpoint, bindings):
    origin, _, token = cfg
    try:
        with requests.Session() as session:
            session.trust_env = False
            with session.post(
                origin + "/v1/" + endpoint,
                json={"channels": bindings},
                headers={"Authorization": "Bearer " + token},
                stream=True,
                allow_redirects=False,
                timeout=(2, 5),
            ) as res:
                if res.status_code != 200:
                    return []
                data = bytearray()
                for part in res.iter_content(chunk_size=16384):
                    data.extend(part)
                    if len(data) > MAX_BYTES:
                        return []
                rows = json.loads(data)
                if not isinstance(rows, dict):
                    return []
                rows = rows.get("channels")
                if isinstance(rows, list) and len(rows) <= len(bindings):
                    return rows
    except (requests.RequestException, ValueError, RecursionError):
        pass
    return []


def binding(p):
    return dict(id=p.name, school=p.company, canteen=p.canteen, channel=p.channel_id)


def _match(points, rows):
    matches = {}
    for row in rows:
        if not isinstance(row, dict) or not isinstance(row.get("id"), str):
            continue
        key = row["id"]
        if key not in points:
            continue
        if key in matches or not all(
            row.get(k) == v for k, v in binding(points[key]).items()
        ):
            matches[key] = None
        else:
            matches[key] = row
    return {k: v for k, v in matches.items() if v}


def status(points, cfg):
    ids = list(points)
    result = {}
    for i in range(0, len(ids), 128):
        group = {k: points[k] for k in ids[i : i + 128]}
        rows = _post(cfg, "status", [binding(p) for p in group.values()])
        for key, row in _match(group, rows).items():
            state = row.get("status")
            if state in ("online", "offline", "unbound"):
                result[key] = state
    return result


def open_streams(points, cfg):
    rows = _post(cfg, "live", [binding(p) for p in points.values()])
    result = {}
    for key, r in _match(points, rows).items():
        mode, ticket, ttl = r.get("mode"), r.get("ticket"), r.get("ttl")
        if (
            mode not in MODES
            or not isinstance(ticket, str)
            or not TICKET.fullmatch(ticket)
            or type(ttl) is not int
            or not 30 <= ttl <= 300
        ):
            continue
        result[key] = {
            "mode": mode,
            "ttl": ttl,
            "url": f"{cfg[1]}/live/{mode}/{ticket}",
        }
    return result
