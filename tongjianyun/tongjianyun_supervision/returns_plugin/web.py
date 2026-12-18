"""Same-origin WSGI application with its own sessions. No host identity is trusted."""

import hashlib
import logging
import re
import secrets
import time
from collections import defaultdict, deque
from contextlib import closing
from pathlib import Path
from threading import Lock

from werkzeug.exceptions import BadRequest, Conflict, HTTPException, NotFound, TooManyRequests, Unauthorized
from werkzeug.security import check_password_hash, generate_password_hash
from werkzeug.wrappers import Request, Response

from . import (
    inventory,
    ledger,
    stock_report,
    store,
    counts,
    count_report,
    losses,
    loss_report,
    issues,
    issue_report,
)

ROOT = "/regional-returns/"
COOKIE = "tjy_returns"
ASSETS = {
    "": ("index.html", "text/html"),
    "app.js": ("app.js", "text/javascript"),
    "app.css": ("app.css", "text/css"),
    "journal.js": ("journal.js", "text/javascript"),
    "stock/": ("stock.html", "text/html"),
    "stock/stock.css": ("stock.css", "text/css"),
    "stock/stock.js": ("stock.js", "text/javascript"),
    "counts/": ("counts.html", "text/html"),
    "counts/counts.css": ("counts.css", "text/css"),
    "counts/counts.js": ("counts.js", "text/javascript"),
    "losses/": ("losses.html", "text/html"),
    "losses/losses.css": ("losses.css", "text/css"),
    "losses/losses.js": ("losses.js", "text/javascript"),
    "issues/": ("issues.html", "text/html"),
    "issues/issues.css": ("issues.css", "text/css"),
    "issues/issues.js": ("issues.js", "text/javascript"),
}
FILE_TYPES = {"application/pdf": "pdf", "image/jpeg": "jpg", "image/png": "png"}


def digest(token):
    return hashlib.sha256(token.encode()).hexdigest()


class App:
    def __init__(self, home, *, secure=True):
        self.home = home
        self.secure = secure
        self.dummy = generate_password_hash(secrets.token_urlsafe(24))
        self.attempts = defaultdict(deque)
        self.lock = Lock()

    def login(self, request, db):
        obj = request.get_json()
        if not isinstance(obj, dict):
            raise BadRequest
        login, password = obj.get("login"), obj.get("password")
        if (
            not isinstance(login, str)
            or not isinstance(password, str)
            or len(login) > 80
            or len(password) > 128
        ):
            raise BadRequest
        now = int(time.time())
        with self.lock:
            # The reverse proxy can also rate-limit this path. Do not trust client forwarding headers.
            address = request.remote_addr
            for key in (address, (address, login)):
                attempts = self.attempts[key]
                while attempts and attempts[0] <= now - 60:
                    attempts.popleft()
                if len(attempts) >= (60 if key == address else 8):
                    raise TooManyRequests("尝试过于频繁，请稍后再试")
                attempts.append(now)
            if len(self.attempts) > 1000:
                self.attempts = defaultdict(
                    deque, {k: v for k, v in self.attempts.items() if v and v[-1] > now - 60}
                )
        row = db.execute("SELECT password FROM users WHERE login=?", (login,)).fetchone()
        if not check_password_hash(row[0] if row else self.dummy, password) or not row:
            raise Unauthorized("用户名或密码不正确")
        token = secrets.token_urlsafe(32)
        with db:
            db.execute(
                "DELETE FROM sessions WHERE expires<=? OR digest=?",
                (now, digest(request.cookies.get(COOKIE, ""))),
            )
            cursor = db.execute(
                """INSERT INTO sessions SELECT ?,login,? FROM users WHERE login=? AND password=?""",
                (digest(token), now + 8 * 3600, login, row[0]),
            )
            if not cursor.rowcount:
                raise Unauthorized
        response = Response(status=204)
        response.set_cookie(COOKIE, token, path=ROOT, httponly=True, secure=self.secure, samesite="Strict")
        return response

    def handle(self, request):
        request.max_content_length = 4096
        if not request.path.startswith(ROOT):
            raise NotFound
        path = request.path[len(ROOT) :]
        if request.method == "HEAD" and path == "":
            return Response(
                status=204,
                headers={
                    "X-TJY-Plugin": "regional-returns",
                    "X-TJY-Stock": "1",
                    "X-TJY-Counts": "1",
                    "X-TJY-Losses": "1",
                    "X-TJY-Issues": "1",
                },
            )
        if request.method == "GET" and path in ASSETS:
            name, mime = ASSETS[path]
            return Response(Path(__file__).with_name(name).read_bytes(), mimetype=mime)
        with closing(store.connect(self.home)) as db:
            if (path, request.method) in {
                ("api/stock/sync", "POST"),
                ("api/stock/cursor", "GET"),
                ("api/counts/note", "POST"),
                ("api/losses/note", "POST"),
                ("api/issues/note", "POST"),
            }:
                request.max_content_length = (12 if path.endswith("/note") else 4) * 1024 * 1024
                key = re.fullmatch(r"Bearer ([a-zA-Z0-9_-]{43})", request.headers.get("Authorization", ""))
                if not key:
                    raise Unauthorized("请使用学校同步凭据")
                if path == "api/stock/cursor":
                    src = db.execute(
                        """SELECT school,cursor AS through,as_of,gap AS missing_through
                                    FROM stock_sources WHERE token_hash=?""",
                        (inventory.token_digest(key[1]),),
                    ).fetchone()
                    if not src:
                        raise Unauthorized("无效的学校同步凭据")
                    return json_response(dict(src))
                try:
                    if path.endswith("/note"):
                        service = {
                            "api/counts/note": counts,
                            "api/losses/note": losses,
                            "api/issues/note": issues,
                        }[path]
                        return json_response(service.append_note(db, request.get_json(), token=key[1]))
                    return json_response(inventory.sync(db, request.get_json(), token=key[1]))
                except inventory.Gap as exc:
                    raise Conflict(str(exc)) from None
                except ValueError as exc:
                    raise BadRequest(str(exc)) from None
            if request.method == "POST" and request.headers.get("X-Returns") == "1":
                if path == "api/login":
                    return self.login(request, db)
                if path == "api/logout":
                    with db:
                        db.execute(
                            "DELETE FROM sessions WHERE digest=?", (digest(request.cookies.get(COOKIE, "")),)
                        )
                    response = Response(status=204)
                    response.delete_cookie(
                        COOKIE, path=ROOT, secure=self.secure, httponly=True, samesite="Strict"
                    )
                    return response
            if request.method != "GET":
                raise BadRequest
            # A single snapshot ties checks, totals, rows and downloads to the same grants.
            db.execute("BEGIN")
            session = db.execute(
                "SELECT login FROM sessions WHERE digest=? AND expires>?",
                (digest(request.cookies.get(COOKIE, "")), int(time.time())),
            ).fetchone()
            if not session:
                raise Unauthorized("请使用监管插件账号登录")
            login = session[0]
            if path == "api/issues/list":
                return json_response(issue_report.report(db, login, request.args))
            if path == "api/issues/export":
                return Response(
                    issue_report.export(db, login, request.args),
                    mimetype="text/csv",
                    headers={"Content-Disposition": 'attachment; filename="outbound.csv"'},
                )
            if path == "api/losses/rules":
                return json_response({"defaults": losses.DEFAULT, "rules": loss_report.policies(db, login)})
            if path == "api/losses/list":
                return json_response(loss_report.report(db, login, request.args))
            if path == "api/losses/export":
                return Response(
                    loss_report.export(db, login, request.args),
                    mimetype="text/csv",
                    headers={"Content-Disposition": 'attachment; filename="losses.csv"'},
                )
            if path == "api/counts/plans":
                return json_response(count_report.schedules(db, login))
            if path == "api/counts/list":
                return json_response(count_report.report(db, login, request.args))
            if path == "api/counts/export":
                return Response(
                    count_report.export(db, login, request.args),
                    mimetype="text/csv",
                    headers={"Content-Disposition": 'attachment; filename="stock-counts.csv"'},
                )
            if path == "api/stock/list":
                return json_response(stock_report.report(db, login, request.args))
            if path == "api/stock/export":
                return Response(
                    stock_report.export(db, login, request.args),
                    mimetype="text/csv",
                    headers={"Content-Disposition": 'attachment; filename="inventory.csv"'},
                )
            lot = re.fullmatch(r"api/stock/lot/([1-9]\d{0,17})", path)
            if lot:
                return json_response(stock_report.detail(db, login, lot[1], request.args))
            if path == "api/list":
                return json_response(
                    {
                        "login": login,
                        "options": ledger.options(db, login, request.args),
                        **ledger.report(db, login, request.args),
                    }
                )
            if path == "api/export":
                return Response(
                    ledger.export(db, login, request.args),
                    mimetype="text/csv",
                    headers={"Content-Disposition": 'attachment; filename="returns.csv"'},
                )
            match = re.fullmatch(
                r"api/(?:(counts|losses|issues)/)?doc/([1-9]\d{0,17})(?:/proof/([1-9]\d{0,17}))?", path
            )
            if match:
                name, uid, file_id = match.groups()
                service = {
                    None: ledger,
                    "counts": count_report,
                    "losses": loss_report,
                    "issues": issue_report,
                }[name]
                if not file_id:
                    return json_response(service.detail(db, login, uid))
                row = service.evidence(db, login, uid, file_id)
                filename = f"proof-{file_id}.{FILE_TYPES[row['mime']]}"
                if (
                    name in {"losses", "issues"}
                    and row["mime"] in {"image/jpeg", "image/png"}
                    and request.args.get("preview") == "1"
                ):
                    return Response(
                        row["content"], mimetype=row["mime"], headers={"Content-Disposition": "inline"}
                    )
                return Response(
                    row["content"],
                    mimetype=row["mime"],
                    headers={"Content-Disposition": f'attachment; filename="{filename}"'},
                )
            raise NotFound

    @Request.application
    def __call__(self, request):
        try:
            response = self.handle(request)
        except HTTPException as exc:
            msg = {
                400: "请核对输入",
                401: "请登录",
                403: "未授权",
                404: "记录不存在或无权查看",
                413: "请求过大",
                415: "请求格式无效",
            }.get(exc.code, "请求失败")
            if exc.description != type(exc).description:
                msg = exc.description
            response = json_response({"error": msg}, exc.code)
        except Exception:
            logging.exception("库存监管请求失败")
            response = json_response({"error": "服务暂时不可用，请稍后重试"}, 500)
        response.headers.update(
            {
                "Cache-Control": "private, no-store",
                "Content-Security-Policy": "default-src 'self'; object-src 'none'; base-uri 'none'; frame-ancestors 'none'; form-action 'self'",
                "X-Content-Type-Options": "nosniff",
                "Referrer-Policy": "no-referrer",
                "Cross-Origin-Resource-Policy": "same-origin",
            }
        )
        return response


def json_response(value, status=200):
    import json

    return Response(json.dumps(value, ensure_ascii=False), status=status, mimetype="application/json")
