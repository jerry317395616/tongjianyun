"""Private stock journal. A school publishes one ordered stream; readers never write stock."""

import hashlib
import json
import re
import secrets
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal

from werkzeug.exceptions import Unauthorized

from .store import decimal, text

LOCAL = timezone(timedelta(hours=8))
UTC = timezone.utc
GRANTS = {"查看", "金额", "导出"}
INCOMING = {"入库", "领料退库", "调入"}
OUTGOING = {"出库", "采购退货", "调出", "损耗", "耗用"}
KINDS = (
    INCOMING
    | OUTGOING
    | {"期初", "盘点", "盘点调整", "预留", "解除预留", "隔离", "解除隔离", "核价", "补录批次"}
)
SCHEMA = """
CREATE TABLE IF NOT EXISTS stock_sources(
 school TEXT PRIMARY KEY REFERENCES schools, token_hash TEXT UNIQUE,
 cursor INTEGER NOT NULL DEFAULT 0, as_of TEXT, received TEXT, gap INTEGER NOT NULL DEFAULT 0);
CREATE TABLE IF NOT EXISTS stock_grants(
 login TEXT REFERENCES users, school TEXT REFERENCES stock_sources,
 money INTEGER NOT NULL, download INTEGER NOT NULL, PRIMARY KEY(login,school));
CREATE TABLE IF NOT EXISTS stock_lots(
 id INTEGER PRIMARY KEY,school TEXT NOT NULL REFERENCES stock_sources,canteen TEXT NOT NULL,
 warehouse TEXT NOT NULL,code TEXT NOT NULL,lot TEXT NOT NULL,food TEXT NOT NULL,unit TEXT NOT NULL,
 supplier TEXT NOT NULL,expiry TEXT,rate TEXT,qty TEXT NOT NULL,reserved TEXT NOT NULL,
 isolated INTEGER NOT NULL,difference TEXT,counted_at TEXT,updated TEXT NOT NULL,
 UNIQUE(school,canteen,warehouse,code,lot));
CREATE TABLE IF NOT EXISTS stock_events(
 school TEXT NOT NULL REFERENCES stock_sources,seq INTEGER NOT NULL,event_id TEXT NOT NULL,
 lot_id INTEGER NOT NULL REFERENCES stock_lots,stamp TEXT NOT NULL,kind TEXT NOT NULL,
 ref TEXT NOT NULL,operator TEXT NOT NULL,qty TEXT,delta TEXT NOT NULL,balance TEXT NOT NULL,
 difference TEXT, fingerprint TEXT NOT NULL,
 PRIMARY KEY(school,seq), UNIQUE(school,event_id));
CREATE INDEX IF NOT EXISTS stock_history ON stock_events(lot_id,seq);
"""


def register(db, school, title):
    school = text({"school": school}, "school", required=True)
    title = text({"title": title}, "title", required=True)
    with db:
        db.execute("INSERT OR IGNORE INTO schools VALUES(?,?)", (school, title))
        if db.execute("SELECT title FROM schools WHERE code=?", (school,)).fetchone()[0] != title:
            raise ValueError("学校编码和档案名称不一致")
        db.execute("INSERT OR IGNORE INTO stock_sources(school) VALUES(?)", (school,))


def grant(db, login, school, permissions):
    if permissions - GRANTS or (permissions and "查看" not in permissions):
        raise ValueError("请先授予库存查看权限")
    with db:
        db.execute("DELETE FROM stock_grants WHERE login=? AND school=?", (login, school))
        if permissions:
            db.execute(
                "INSERT INTO stock_grants VALUES(?,?,?,?)",
                (login, school, "金额" in permissions, "导出" in permissions),
            )


def token_digest(token):
    return hashlib.sha256(token.encode()).hexdigest()


def rotate_key(db, school):
    key = secrets.token_urlsafe(32)
    with db:
        if not db.execute(
            "UPDATE stock_sources SET token_hash=? WHERE school=?", (token_digest(key), school)
        ).rowcount:
            raise ValueError("请先登记学校")
    return key


def stamp(value):
    try:
        moment = datetime.fromisoformat(value.removesuffix("Z") + ("+00:00" if value.endswith("Z") else ""))
        if moment.tzinfo is None:
            raise ValueError
        return moment.astimezone(UTC).isoformat(timespec="microseconds")
    except (ValueError, OverflowError):
        raise ValueError("时间须包含时区") from None


def number(n):
    if n is None:
        return None
    return format(n.normalize(), "f") if n else "0"


def signed(value):
    if not re.fullmatch(r"-?[0-9]{1,9}(\.[0-9]{1,6})?", str(value)):
        raise ValueError("期初库存数值无效")
    return Decimal(str(value))


def apply_event(db, school, event, fingerprint, as_of):
    if event.get("school", school) != school:
        raise ValueError("单据学校不匹配")
    kind = text(event, "kind", required=True)
    if kind not in KINDS:
        raise ValueError("不支持的库存业务，验收拒收不能入账")
    stamp_at = stamp(text(event, "at", required=True))
    if stamp_at > as_of:
        raise ValueError("流水时间晚于同步截止时间")
    ref = text(event, "ref", required=True)
    identity = (school, *(text(event, k, required=True) for k in ("canteen", "warehouse", "code", "lot")))
    lot = db.execute(
        """SELECT * FROM stock_lots WHERE school=? AND canteen=? AND warehouse=?
                        AND code=? AND lot=?""",
        identity,
    ).fetchone()
    if lot and kind == "期初":
        raise ValueError("已有批次不可再次初始化")
    if lot and stamp_at < lot["updated"]:
        raise ValueError("同批次流水时间倒序")
    food, unit, supplier = (
        text(event, k, required=not lot and k != "supplier") for k in ("food", "unit", "supplier")
    )
    expiry = text(event, "expiry")
    if expiry:
        expiry = date.fromisoformat(expiry).isoformat()
    rate = decimal(event["rate"]) if event.get("rate") is not None else None
    if lot:
        if kind == "补录批次" and not ((supplier and not lot["supplier"]) or (expiry and not lot["expiry"])):
            raise ValueError("仅可补录缺失的供应商或到期日")
        for key, val in (("unit", unit), ("food", food), ("supplier", supplier), ("expiry", expiry)):
            if kind == "补录批次" and key in {"supplier", "expiry"} and not lot[key]:
                continue
            if val and val != lot[key]:
                raise ValueError("同一批次的食材、单位、供应商和效期必须一致")
        if rate is not None and kind != "核价" and lot["rate"] is not None and rate != Decimal(lot["rate"]):
            raise ValueError("单价变更须使用核价流水")
        if rate is None and kind != "核价" and lot["rate"] is not None:
            rate = Decimal(lot["rate"])
    elif kind not in INCOMING | OUTGOING | {"期初", "盘点"}:
        raise ValueError("找不到库存批次")
    if kind == "核价" and rate is None:
        raise ValueError("请提供核价单价")
    if event.get("currency", "CNY") != "CNY":
        raise ValueError("仅支持人民币单价")
    qty = Decimal(lot["qty"]) if lot else Decimal(0)
    before = qty
    reserved = Decimal(lot["reserved"]) if lot else Decimal(0)
    isolated = bool(lot["isolated"]) if lot else False
    diff = Decimal(lot["difference"]) if lot and lot["difference"] is not None else None
    counted = lot["counted_at"] if lot else None
    entered = None
    if kind in INCOMING | OUTGOING | {"预留", "解除预留"}:
        entered = decimal(event.get("qty"), positive=True)
        if kind in INCOMING:
            qty += entered
        elif kind in OUTGOING:
            qty -= entered
        else:
            reserved += entered if kind == "预留" else -entered
            if reserved < 0:
                raise ValueError("解除数量超过预留量")
    elif kind == "期初":
        qty = entered = signed(event.get("qty"))
    elif kind == "盘点":
        entered = decimal(event.get("qty"))
        diff = entered - qty
        counted = stamp_at
    else:
        if "qty" in event:
            raise ValueError("该业务不接受数量")
        if kind == "盘点调整":
            if not diff:
                raise ValueError("没有待处理的盘点差异")
            qty += diff
            diff = Decimal(0)
        elif kind in {"隔离", "解除隔离"}:
            isolated = kind == "隔离"
    if not lot:
        if type(event.get("isolated", False)) is not bool:
            raise ValueError("隔离标识格式错误")
        isolated = event.get("isolated", False)
    elif "isolated" in event:
        raise ValueError("隔离状态须通过隔离或解除隔离流水更新")
    changes = (number(rate), number(qty), number(reserved), isolated, number(diff), counted, stamp_at)
    if lot:
        uid = lot["id"]
        if kind == "补录批次":
            db.execute(
                "UPDATE stock_lots SET supplier=?,expiry=? WHERE id=?",
                (supplier or lot["supplier"], expiry or lot["expiry"], uid),
            )
        db.execute(
            """UPDATE stock_lots SET rate=?,qty=?,reserved=?,isolated=?,difference=?,
                      counted_at=?,updated=? WHERE id=?""",
            (*changes, uid),
        )
    else:
        uid = db.execute(
            """INSERT INTO stock_lots(school,canteen,warehouse,code,lot,food,unit,supplier,
                         expiry,rate,qty,reserved,isolated,difference,counted_at,updated)
                         VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
            (*identity, food, unit, supplier, expiry or None, *changes),
        ).lastrowid
    db.execute(
        "INSERT INTO stock_events VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)",
        (
            school,
            event["seq"],
            event["id"],
            uid,
            stamp_at,
            kind,
            ref,
            text(event, "operator"),
            number(entered),
            number(qty - before),
            number(qty),
            number(diff) if kind == "盘点" else None,
            fingerprint,
        ),
    )
    if kind == "盘点":
        from .counts import capture

        capture(db, school, event["seq"], event)
    from . import losses, issues

    losses.capture(db, school, uid, event["seq"], event)
    issues.capture(db, school, event["seq"], event)


class Gap(ValueError):
    pass


def sync(db, data, *, token=None, now=None):
    """Serialize source validation, replay detection, posting and cursor advancement."""
    if not isinstance(data, dict):
        raise ValueError("同步内容必须为对象")
    school = text(data, "school", required=True)
    with db:
        db.execute("BEGIN IMMEDIATE")
        source = db.execute("SELECT * FROM stock_sources WHERE school=?", (school,)).fetchone()
        if token is not None and (
            not source
            or not source["token_hash"]
            or not secrets.compare_digest(token_digest(token), source["token_hash"])
        ):
            raise Unauthorized("无效的学校同步凭据")
        if not source:
            raise ValueError("请先登记学校")
        now = now or datetime.now(UTC)
        as_of = stamp(text(data, "as_of", required=True))
        received = now.astimezone(UTC).isoformat(timespec="microseconds")
        if as_of > received:
            raise ValueError("同步截止时间不能晚于当前时间")
        events, through = data.get("events"), data.get("through")
        if (
            not isinstance(events, list)
            or len(events) > 2000
            or type(through) is not int
            or not 0 <= through < 2**63
        ):
            raise ValueError("每次最多同步 2000 行，须指定有效 through")
        cursor = source["cursor"]
        pending = []
        previous = None
        for event in events:
            if (
                not isinstance(event, dict)
                or type(event.get("seq")) is not int
                or not 0 < event["seq"] < 2**63
            ):
                raise ValueError("流水序号必须是正整数")
            seq = event["seq"]
            event_id = text(event, "id", required=True)
            if event_id != event["id"]:
                raise ValueError("流水标识首尾不能包含空格")
            if previous is not None and seq <= previous:
                raise ValueError("请按流水序号递增提交")
            previous = seq
            fingerprint = hashlib.sha256(json.dumps(event, sort_keys=True, default=str).encode()).hexdigest()
            if seq <= cursor:
                old = db.execute(
                    "SELECT fingerprint FROM stock_events WHERE school=? AND seq=?", (school, seq)
                ).fetchone()
                if not old or old[0] != fingerprint:
                    raise ValueError("已接收的流水不可改写")
            else:
                pending.append((event, fingerprint))
        if through < cursor or (source["as_of"] and as_of < source["as_of"]) or (previous or 0) > through:
            raise ValueError("同步截止位置或时间无效")
        if through != cursor + len(pending) or any(
            row["seq"] != cursor + i for i, (row, _) in enumerate(pending, 1)
        ):
            # Persist a gap indicator without committing any business rows from this batch.
            db.execute("UPDATE stock_sources SET gap=max(gap,?) WHERE school=?", (through, school))
        else:
            for event, fingerprint in pending:
                if db.execute(
                    "SELECT 1 FROM stock_events WHERE school=? AND event_id=?", (school, event["id"])
                ).fetchone():
                    raise ValueError("流水标识已使用")
                apply_event(db, school, event, fingerprint, as_of)
            db.execute(
                """UPDATE stock_sources SET cursor=?,as_of=?,received=?,
                          gap=CASE WHEN gap<=? THEN 0 ELSE gap END WHERE school=?""",
                (through, as_of, received, through, school),
            )
            return {"through": through, "added": len(pending), "gap": source["gap"] > through}
    raise Gap(f"流水不连续，请从第 {cursor + 1} 条补传")
