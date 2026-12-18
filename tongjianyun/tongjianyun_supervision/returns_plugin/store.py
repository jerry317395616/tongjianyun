"""Plugin-owned database, grants and an atomic, revisioned school import."""

import hashlib
import json
import os
import re
import sqlite3
from datetime import date
from decimal import Decimal, ROUND_HALF_UP
from pathlib import Path

from werkzeug.security import generate_password_hash

KINDS = {"采购退货": "receipt", "领料退库": "issue", "验收拒收": "acceptance"}
STATES = ("已提交", "草稿", "已取消")
PERMISSIONS = {"查看", "金额", "凭证", "导出"}
MAX_FILE = 8 * 1024 * 1024
SCHEMA = """
CREATE TABLE IF NOT EXISTS schools(code TEXT PRIMARY KEY, title TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS users(login TEXT PRIMARY KEY, password TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS grants(
    login TEXT REFERENCES users, school TEXT REFERENCES schools,
    money INTEGER NOT NULL, proof INTEGER NOT NULL, download INTEGER NOT NULL,
    PRIMARY KEY(login,school));
CREATE TABLE IF NOT EXISTS sessions(
    digest TEXT PRIMARY KEY, login TEXT REFERENCES users, expires INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS documents(
    id INTEGER PRIMARY KEY, school TEXT NOT NULL REFERENCES schools, kind TEXT NOT NULL,
    number TEXT NOT NULL, revision INTEGER NOT NULL, fingerprint TEXT NOT NULL,
    day TEXT NOT NULL, state TEXT NOT NULL, canteen TEXT NOT NULL, warehouse TEXT NOT NULL,
    supplier TEXT NOT NULL, operator TEXT NOT NULL, reason TEXT NOT NULL,
    receipt TEXT NOT NULL, purchase TEXT NOT NULL, acceptance TEXT NOT NULL, issue TEXT NOT NULL,
    cents INTEGER, items INTEGER NOT NULL, UNIQUE(school,kind,number));
CREATE INDEX IF NOT EXISTS by_school ON documents(school,day,kind);
CREATE TABLE IF NOT EXISTS lines(
    document INTEGER REFERENCES documents, position INTEGER, food TEXT NOT NULL, spec TEXT,
    lot TEXT, qty TEXT, unit TEXT, rate TEXT, cents INTEGER, reason TEXT, source_line TEXT,
    PRIMARY KEY(document,position));
CREATE TABLE IF NOT EXISTS proofs(
    id INTEGER PRIMARY KEY AUTOINCREMENT, document INTEGER REFERENCES documents,
    title TEXT NOT NULL, mime TEXT NOT NULL, content BLOB NOT NULL);
CREATE INDEX IF NOT EXISTS proofs_doc ON proofs(document);
CREATE TABLE IF NOT EXISTS snapshots(
    document INTEGER REFERENCES documents, source TEXT NOT NULL, details TEXT NOT NULL,
    PRIMARY KEY(document,source));
"""


def connect(home):
    db = sqlite3.connect(Path(home) / "returns.sqlite3")
    db.row_factory = sqlite3.Row
    db.execute("PRAGMA foreign_keys=ON")
    return db


def initialize(home):
    home = Path(home).resolve()
    if home == Path(__file__).parent or Path(__file__).parent in home.parents:
        raise ValueError("请把私有数据目录放在插件代码目录以外")
    home.mkdir(mode=0o700, parents=True, exist_ok=True)
    if os.name == "posix" and home.stat().st_mode & 0o077:
        raise ValueError("请使用仅服务账号可访问的私有目录（权限 0700）")
    db = connect(home)
    try:
        db.executescript(SCHEMA)
        from .inventory import SCHEMA as stock_schema

        db.executescript(stock_schema)
        from . import counts, losses, issues

        counts.install(db)
        losses.install(db)
        issues.install(db)
    finally:
        db.close()


def text(obj, key, *, required=False, limit=120):
    value = obj.get(key, "")
    if not isinstance(value, str) or len(value) > limit or any(ord(c) < 32 for c in value):
        raise ValueError(f"{key} 格式不正确")
    if required and not value.strip():
        raise ValueError(f"缺少 {key}")
    return value.strip()


def account(db, login, password):
    if not re.fullmatch(r"[\w@.+-]{1,80}", login) or not 12 <= len(password) <= 128:
        raise ValueError("请使用有效用户名和 12 至 128 位密码")
    with db:
        db.execute(
            "INSERT INTO users VALUES(?,?) ON CONFLICT(login) DO UPDATE SET password=excluded.password",
            (login, generate_password_hash(password)),
        )
        db.execute("DELETE FROM sessions WHERE login=?", (login,))


def grant(db, login, school, permissions):
    if permissions - PERMISSIONS or (permissions and "查看" not in permissions):
        raise ValueError("请先开通该校退库查看权限")
    with db:
        db.execute("DELETE FROM grants WHERE login=? AND school=?", (login, school))
        if permissions:
            db.execute(
                "INSERT INTO grants VALUES(?,?,?,?,?)",
                (login, school, "金额" in permissions, "凭证" in permissions, "导出" in permissions),
            )


def decimal(value, positive=False):
    if not re.fullmatch(r"[0-9]{1,9}(\.[0-9]{1,6})?", str(value)):
        raise ValueError("数量和单价须为非负十进制数，最多六位小数")
    number = Decimal(str(value))
    if positive and not number:
        raise ValueError("数量须大于零，方向由业务类型决定")
    return number


def parse_line(row):
    if not isinstance(row, dict):
        raise ValueError("食材行格式错误")
    qty = decimal(row.get("qty"), positive=True)
    rate = cents = None
    if row.get("rate") is not None:
        price = decimal(row["rate"])
        rate = format(price, "f")
        cents = int((price * qty * 100).quantize(Decimal(1), rounding=ROUND_HALF_UP))
        if cents > 10**12:
            raise ValueError("单行金额超出范围")
    return (
        text(row, "food", required=True),
        text(row, "spec"),
        text(row, "lot"),
        format(qty, "f"),
        text(row, "unit", required=True, limit=16),
        rate,
        cents,
        text(row, "reason", limit=500),
        text(row, "source_line"),
    )


def proof(folder, name):
    # Only direct, ordinary files beside the import manifest. Never serve paths.
    if not isinstance(name, str) or not re.fullmatch(r"[\w .()-]{1,150}", name):
        raise ValueError("凭证文件名无效")
    path = folder / name
    if (
        path.is_symlink()
        or not path.is_file()
        or path.resolve().parent != folder
        or path.stat().st_size > MAX_FILE
    ):
        raise ValueError("凭证须在清单同目录，且不超过 8 MB")
    data = path.read_bytes()
    return validate_proof(name, data)


def validate_proof(name, data):
    formats = {b"\x89PNG\r\n\x1a\n": "image/png", b"\xff\xd8\xff": "image/jpeg", b"%PDF-": "application/pdf"}
    for signature, mime in formats.items():
        if data.startswith(signature) and len(data) <= MAX_FILE:
            return name, mime, data
    raise ValueError("凭证仅支持 PNG、JPEG 和 PDF")


def snapshots(school, doc):
    """Allow only identifiers and quantities from the matched, same-school originals."""
    records = doc.get("sources", {})
    if not isinstance(records, dict):
        raise ValueError("原单快照格式错误")
    for key, record in records.items():
        if key not in ("purchase", "receipt", "issue", "acceptance") or not isinstance(record, dict):
            raise ValueError("未知的原单类型")
        if text(record, "school") != school or text(record, "number", required=True) != text(doc, key):
            raise ValueError("原单快照与当前学校或关联单号不符")
        lines = record.get("lines", [])
        if not isinstance(lines, list) or len(lines) > 1000:
            raise ValueError("原单快照行数有误")
        items = []
        for row in lines:
            if not isinstance(row, dict):
                raise ValueError("原单快照行格式错误")
            items.append(
                dict(
                    food=text(row, "food", required=True),
                    lot=text(row, "lot"),
                    qty=format(decimal(row.get("qty")), "f"),
                    unit=text(row, "unit", required=True),
                    source_line=text(row, "source_line"),
                )
            )
        yield (
            key,
            json.dumps(
                dict(
                    day=date.fromisoformat(text(record, "day")).isoformat(),
                    operator=text(record, "operator"),
                    lines=items,
                ),
                ensure_ascii=False,
            ),
        )


def save_document(db, school, doc, folder):
    if not isinstance(doc, dict):
        raise ValueError("单据格式错误")
    if "school" in doc and text(doc, "school") != school:
        raise ValueError("单据与清单的学校编码不一致")
    kind, state = text(doc, "kind"), text(doc, "state")
    if kind not in KINDS or state not in STATES or doc.get("currency", "CNY") != "CNY":
        raise ValueError("不支持的业务类型、状态或币种")
    number = text(doc, "number", required=True)
    revision = doc.get("revision", 1)
    if type(revision) is not int or not 1 <= revision <= 2**31:
        raise ValueError("版本号须为正整数")
    day = date.fromisoformat(text(doc, "day")).isoformat()
    canteen = text(doc, "canteen", required=True)
    warehouse = text(doc, "warehouse", required=kind != "验收拒收")
    supplier = text(doc, "supplier", required=kind != "领料退库")
    origins = [
        text(doc, k, required=k == KINDS[kind]) for k in ("receipt", "purchase", "acceptance", "issue")
    ]
    rows, files = doc.get("lines"), doc.get("proofs", [])
    if not isinstance(rows, list) or not 1 <= len(rows) <= 1000:
        raise ValueError("每张单须包含 1 至 1000 行食材")
    if not isinstance(files, list) or len(files) > 10:
        raise ValueError("每张单最多十份凭证")
    lines = [parse_line(row) for row in rows]
    sources = list(snapshots(school, doc))
    total = None if any(x[6] is None for x in lines) else sum(x[6] for x in lines)
    attachments = [proof(folder, f) for f in files]
    fingerprint = hashlib.sha256(json.dumps(doc, sort_keys=True, default=str).encode())
    for _, _, data in attachments:
        fingerprint.update(hashlib.sha256(data).digest())
    key = (school, kind, number)
    old = db.execute(
        "SELECT id,revision,fingerprint FROM documents WHERE school=? AND kind=? AND number=?", key
    ).fetchone()
    if old:
        if old["fingerprint"] == fingerprint.hexdigest():
            return 0
        if old["revision"] >= revision:
            raise ValueError(f"{number} 的记录已存在，请核对版本号")
        db.execute("DELETE FROM proofs WHERE document=?", (old["id"],))
        db.execute("DELETE FROM snapshots WHERE document=?", (old["id"],))
        db.execute("DELETE FROM lines WHERE document=?", (old["id"],))
        db.execute("DELETE FROM documents WHERE id=?", (old["id"],))
    values = (
        old["id"] if old else None,
        *key,
        revision,
        fingerprint.hexdigest(),
        day,
        state,
        canteen,
        warehouse,
        supplier,
        text(doc, "operator"),
        text(doc, "reason", limit=500),
        *origins,
        total,
        len(lines),
    )
    uid = db.execute("INSERT INTO documents VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)", values).lastrowid
    db.executemany(
        "INSERT INTO lines VALUES(?,?,?,?,?,?,?,?,?,?,?)", [(uid, i, *row) for i, row in enumerate(lines, 1)]
    )
    db.executemany(
        "INSERT INTO proofs(document,title,mime,content) VALUES(?,?,?,?)",
        [(uid, *record) for record in attachments],
    )
    db.executemany("INSERT INTO snapshots VALUES(?,?,?)", [(uid, *source) for source in sources])
    return 1


def ingest(db, manifest):
    path = Path(manifest).resolve()
    obj = json.loads(path.read_text(encoding="utf-8-sig"), parse_float=Decimal)
    if not isinstance(obj, dict) or not isinstance(obj.get("documents"), list):
        raise ValueError("清单须包含 documents 数组")
    school = text(obj, "school", required=True)
    title = text(obj, "title", required=True)
    with db:
        db.execute("INSERT OR IGNORE INTO schools VALUES(?,?)", (school, title))
        if db.execute("SELECT title FROM schools WHERE code=?", (school,)).fetchone()[0] != title:
            raise ValueError("学校编码与原档案名称不一致")
        return sum(save_document(db, school, doc, path.parent) for doc in obj["documents"])
