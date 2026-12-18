"""Append-only source records and private evidence for inventory supervision."""

import base64
import hashlib
import json
import re
import secrets
from datetime import datetime

from werkzeug.exceptions import Unauthorized

from . import inventory, store


def attachment(value, folder):
    if folder is not None:
        return store.proof(folder, value)
    if not isinstance(value, dict):
        raise ValueError("附件格式错误")
    name = store.text(value, "name", required=True)
    if not re.fullmatch(r"[\w .()-]{1,120}", name):
        raise ValueError("附件名称无效")
    content = value.get("base64")
    if not isinstance(content, str):
        raise ValueError("缺少附件内容")
    return store.validate_proof(name, base64.b64decode(content, validate=True))


def append(db, raw, service, kinds, *, token=None, folder=None):
    if service not in {"count", "loss", "issue"}:
        raise ValueError("未知业务")
    label = {"count": "盘点", "loss": "损耗", "issue": "出库"}[service]
    if not isinstance(raw, dict):
        raise ValueError("记录格式不正确")
    school = store.text(raw, "school", required=True)
    seq = raw.get("seq")
    entry = store.text(raw, "id", required=True)
    kind = store.text(raw, "kind", required=True)
    if type(seq) is not int or not 0 < seq < 2**63 or kind not in kinds:
        raise ValueError(f"请提供有效的{label}流水序号和记录类型")
    stamp = inventory.stamp(store.text(raw, "at", required=True))
    operator = store.text(raw, "operator", required=True)
    result = store.text(raw, "result", required=True, limit=500)
    files = raw.get("files", [])
    if not isinstance(files, list) or len(files) > 5:
        raise ValueError("每条记录最多五份附件")
    with db:
        db.execute("BEGIN IMMEDIATE")
        if token is not None:
            source = db.execute("SELECT token_hash FROM stock_sources WHERE school=?", (school,)).fetchone()
            if (
                not source
                or not source[0]
                or not secrets.compare_digest(source[0], inventory.token_digest(token))
            ):
                raise Unauthorized("学校同步凭据无效")
        line = db.execute(
            f"SELECT doc FROM {service}_lines WHERE school=? AND seq=? AND doc IS NOT NULL", (school, seq)
        ).fetchone()
        if not line:
            raise ValueError(f"找不到该校{label}流水")
        doc = line["doc"]
        last = db.execute(
            f"""SELECT max(e.stamp) FROM {service}_lines l JOIN stock_events e
                  ON e.school=l.school AND e.seq=l.seq WHERE l.doc=?""",
            (doc,),
        ).fetchone()[0]
        if stamp < last or stamp > datetime.now(inventory.UTC).isoformat(timespec="microseconds"):
            raise ValueError(f"记录时间须在{label}后且不能晚于当前时间")
        attachments = [attachment(v, folder) for v in files]
        fingerprint = hashlib.sha256(
            json.dumps(
                [
                    seq,
                    kind,
                    stamp,
                    operator,
                    result,
                    [(name, hashlib.sha256(blob).hexdigest()) for name, _, blob in attachments],
                ]
            ).encode()
        ).hexdigest()
        old = db.execute(
            f"SELECT fingerprint FROM {service}_notes WHERE school=? AND entry=?", (school, "note:" + entry)
        ).fetchone()
        if old:
            if fingerprint != old[0]:
                raise ValueError("不能覆盖历史记录")
            return {"added": 0}
        uid = db.execute(
            f"""INSERT INTO {service}_notes(school,entry,doc,kind,stamp,operator,result,fingerprint)
                       VALUES(?,?,?,?,?,?,?,?)""",
            (school, "note:" + entry, doc, kind, stamp, operator, result, fingerprint),
        ).lastrowid
        db.executemany(
            f"INSERT INTO {service}_files(note,title,mime,content) VALUES(?,?,?,?)",
            [(uid, *file) for file in attachments],
        )
        return {"added": 1}
