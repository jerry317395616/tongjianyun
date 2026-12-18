"""Local administration only. The HTTP interface cannot change grants or business records."""

import argparse
import getpass
import os
import sqlite3
from contextlib import closing
from pathlib import Path

from werkzeug.serving import run_simple

from . import store
from .web import App


def main():
    root = argparse.ArgumentParser(description="童健云 · 退库单监管")
    root.add_argument("--home", type=Path, default=Path.home() / ".tongjianyun" / "regional-returns")
    actions = root.add_subparsers(dest="command", required=True)
    actions.add_parser("import").add_argument("manifest", type=Path)
    actions.add_parser("account").add_argument("login")
    grant = actions.add_parser("grant")
    grant.add_argument("login")
    grant.add_argument("school")
    grant.add_argument("permissions", nargs="+", choices=sorted(store.PERMISSIONS | {"撤销"}))
    serve = actions.add_parser("serve")
    serve.add_argument("--port", type=int, default=8765)
    serve.add_argument("--local-http", action="store_true", help="仅限本机测试，允许非 HTTPS 会话")
    args = root.parse_args()
    os.umask(0o077)
    store.initialize(args.home)
    if args.command == "serve":
        run_simple("127.0.0.1", args.port, App(args.home, secure=not args.local_http), threaded=True)
        return
    with closing(store.connect(args.home)) as db:
        if args.command == "import":
            print(f"新增或更新 {store.ingest(db, args.manifest)} 张单据")
        elif args.command == "account":
            password = getpass.getpass("插件账号密码（已有账号将重设密码） ")
            if password != getpass.getpass("再次输入密码 "):
                raise ValueError("两次输入不一致")
            store.account(db, args.login, password)
            print("账号已保存，原会话已失效")
        elif args.command == "grant":
            rights = set(args.permissions)
            store.grant(db, args.login, args.school, set() if rights == {"撤销"} else rights)
            print("该校权限已更新")


if __name__ == "__main__":
    try:
        main()
    except (ValueError, OSError, sqlite3.Error) as exc:
        raise SystemExit(f"操作未完成，{exc}") from None
