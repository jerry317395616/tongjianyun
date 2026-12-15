"""Check a public Tongjianyun URL from outside the bench. No login or business writes."""
import argparse
import json
from time import monotonic
from urllib.parse import urlsplit

import requests


def probe(base, path, *, large_post=False):
    start = monotonic()
    try:
        # Exercise proxy request-body buffering without sending a business document.
        if large_post:
            reply = requests.post(base + path, data={"probe": "x" * 65536}, timeout=(5, 30), allow_redirects=False)
        else:
            reply = requests.get(base + path, timeout=(5, 10), allow_redirects=False)
        if reply.status_code == 530 and "1033" in reply.text[:2048]:
            state = "Cloudflare 隧道不可用（1033）"
        elif reply.status_code != 200:
            state = f"HTTP {reply.status_code}"
        elif path == "/api/method/ping":
            state = "正常" if reply.json().get("message") == "pong" else "健康检查响应异常"
        else:
            state = "正常" if "login" in reply.text.lower() else "登录页面响应异常"
    except (ValueError, AttributeError, requests.RequestException) as err:
        state = type(err).__name__
    return {"path": path, "method": "POST" if large_post else "GET", "state": state, "ms": round((monotonic() - start) * 1000)}


def main():
    parser = argparse.ArgumentParser(description="检查童健云站点的外网可用性")
    parser.add_argument("origin", help="https://站点域名")
    args = parser.parse_args()
    target = urlsplit(args.origin)
    if (target.scheme != "https" or not target.hostname or target.path not in ("", "/")
            or target.query or target.fragment or target.username is not None):
        parser.error("请填写不带路径、参数及账号的 HTTPS 站点地址。")
    base = args.origin.rstrip("/")
    results = [probe(base, "/api/method/ping"), probe(base, "/login"),
               probe(base, "/api/method/ping", large_post=True)]
    ok = all(r["state"] == "正常" for r in results)
    print(json.dumps({"ok": ok, "checks": results}, ensure_ascii=False))
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
