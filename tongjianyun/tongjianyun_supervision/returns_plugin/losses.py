"""Immutable projections of posted loss and consumption. Never post a second stock deduction."""

from datetime import date, datetime
from decimal import Decimal

from . import inventory, store
from .journal_notes import append

PERMISSIONS = {"查看", "金额", "附件", "导出"}
REASONS = ("过期变质", "储存不当", "运输损坏", "加工损耗", "意外损坏", "盘亏确认", "其他")
NOTES = ("现场记录", "审核通过", "退回补充", "处理结果", "补充说明")
DEFAULT = {"threshold": "5", "frequency": 3, "days": 7}
SCHEMA = """
CREATE TABLE IF NOT EXISTS loss_grants(
 login TEXT REFERENCES users, school TEXT REFERENCES stock_sources, money INTEGER NOT NULL,
 proof INTEGER NOT NULL, download INTEGER NOT NULL, PRIMARY KEY(login,school));
CREATE TABLE IF NOT EXISTS loss_rules(
 school TEXT REFERENCES stock_sources, category TEXT NOT NULL, start TEXT NOT NULL,
 threshold TEXT NOT NULL, frequency INTEGER NOT NULL, days INTEGER NOT NULL,
 PRIMARY KEY(school,category,start));
CREATE TABLE IF NOT EXISTS loss_products(
 lot_id INTEGER PRIMARY KEY REFERENCES stock_lots, category TEXT NOT NULL,spec TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS loss_docs(
 id INTEGER PRIMARY KEY, school TEXT NOT NULL REFERENCES stock_sources, day TEXT NOT NULL,
 canteen TEXT NOT NULL, warehouse TEXT NOT NULL, ref TEXT NOT NULL,
 UNIQUE(school,day,canteen,warehouse,ref));
CREATE TABLE IF NOT EXISTS loss_lines(
 school TEXT NOT NULL,seq INTEGER NOT NULL,doc INTEGER REFERENCES loss_docs, day TEXT NOT NULL,
 category TEXT NOT NULL,spec TEXT NOT NULL,rate TEXT,reason TEXT NOT NULL,remarks TEXT NOT NULL,
 method TEXT NOT NULL,receipt INTEGER,issue INTEGER,count_seq INTEGER,legacy INTEGER NOT NULL,
 PRIMARY KEY(school,seq),FOREIGN KEY(school,seq) REFERENCES stock_events(school,seq));
CREATE INDEX IF NOT EXISTS loss_period ON loss_lines(school,day);
CREATE INDEX IF NOT EXISTS loss_doc_rows ON loss_lines(doc);
CREATE TABLE IF NOT EXISTS loss_notes(
 id INTEGER PRIMARY KEY, school TEXT NOT NULL, entry TEXT NOT NULL, doc INTEGER NOT NULL REFERENCES loss_docs,
 kind TEXT NOT NULL, stamp TEXT NOT NULL, operator TEXT NOT NULL, result TEXT NOT NULL,
 fingerprint TEXT NOT NULL, UNIQUE(school,entry));
CREATE INDEX IF NOT EXISTS loss_note_doc ON loss_notes(doc,stamp);
CREATE TABLE IF NOT EXISTS loss_files(
 id INTEGER PRIMARY KEY,note INTEGER NOT NULL REFERENCES loss_notes,title TEXT NOT NULL,
 mime TEXT NOT NULL,content BLOB NOT NULL);
CREATE INDEX IF NOT EXISTS loss_file_note ON loss_files(note);
"""


def install(db):
    db.executescript(SCHEMA)
    with db:
        db.execute("BEGIN IMMEDIATE")
        missing = db.execute("""SELECT e.school,e.seq,e.lot_id FROM stock_events e LEFT JOIN loss_lines l
            ON e.school=l.school AND e.seq=l.seq WHERE e.kind IN ('损耗','耗用') AND l.seq IS NULL
            ORDER BY e.school,e.seq""")
        for row in missing:
            capture(db, row["school"], row["lot_id"], row["seq"], None)


def grant(db, login, school, permissions):
    if permissions - PERMISSIONS or (permissions and "查看" not in permissions):
        raise ValueError("请先开通损耗查看权限")
    with db:
        db.execute("DELETE FROM loss_grants WHERE login=? AND school=?", (login, school))
        if permissions:
            db.execute(
                "INSERT INTO loss_grants VALUES(?,?,?,?,?)",
                (login, school, "金额" in permissions, "附件" in permissions, "导出" in permissions),
            )


def policy(db, school, category, start, threshold="5", frequency=3, days=7):
    category = store.text({"category": category}, "category", required=True)
    start = date.fromisoformat(start).isoformat()
    threshold = store.decimal(threshold, positive=True)
    if (
        threshold > 100
        or type(frequency) is not int
        or type(days) is not int
        or not 2 <= frequency <= 10000
        or not 1 <= days <= 365
    ):
        raise ValueError("阈值须在 0 至 100% 之间，频次为 2 至 10000 单，观察期为 1 至 365 天")
    rule = (school, category, start, inventory.number(threshold), frequency, days)
    with db:
        db.execute("BEGIN IMMEDIATE")
        old = db.execute(
            """SELECT * FROM loss_rules WHERE school=? AND category=? ORDER BY start DESC LIMIT 1""",
            (school, category),
        ).fetchone()
        if old and tuple(old) == rule:
            return
        if old and old["start"] >= start:
            raise ValueError("不可覆盖历史规则，请设置新的生效日期")
        db.execute("INSERT INTO loss_rules VALUES(?,?,?,?,?,?)", rule)


def append_note(db, raw, *, token=None, folder=None):
    return append(db, raw, "loss", NOTES, token=token, folder=folder)


def source(db, row, raw, key, kind, *, latest=False):
    value = raw.get(key)
    if value is not None and (type(value) is not int or not 0 < value < row["seq"]):
        raise ValueError(f"{key} 必须引用此前的库存流水")
    if value is None and key == "issue_seq":
        return None
    candidates = db.execute(
        """SELECT seq FROM stock_events WHERE school=? AND lot_id=? AND kind=? AND seq<?
             ORDER BY seq DESC LIMIT 2""",
        (row["school"], row["lot_id"], kind, row["seq"]),
    ).fetchall()
    if value is not None:
        if not db.execute(
            """SELECT 1 FROM stock_events WHERE school=? AND lot_id=? AND kind=? AND seq=?""",
            (row["school"], row["lot_id"], kind, value),
        ).fetchone():
            raise ValueError(f"{key} 必须属于同校、同批次的{kind}流水")
        if latest and candidates[0][0] != value:
            raise ValueError("确认盘亏必须关联本次调整对应的最近盘点")
        return value
    if candidates and (latest or len(candidates) == 1):
        return candidates[0][0]
    return None


def capture(db, school, uid, seq, event):
    legacy = event is None
    raw = event or {}
    kind = raw.get("kind", "").strip()
    if not legacy:
        if "category" in raw or "spec" in raw:
            category = store.text(raw, "category")
            spec = store.text(raw, "spec")
            if category == "*":
                raise ValueError("食材类别不可使用通配符")
            if category or spec:
                db.execute(
                    """INSERT INTO loss_products VALUES(?,?,?) ON CONFLICT(lot_id) DO UPDATE SET
                    category=coalesce(nullif(excluded.category,''),category),
                    spec=coalesce(nullif(excluded.spec,''),spec)""",
                    (uid, category, spec),
                )
        if type(raw.get("confirmed_loss", False)) is not bool:
            raise ValueError("confirmed_loss 须为布尔值")
        if raw.get("confirmed_loss") and kind != "盘点调整":
            raise ValueError("仅负向盘点调整可以标记为确认盘亏")
        if kind not in {"损耗", "耗用"} and not raw.get("confirmed_loss"):
            if raw.get("loss_reason"):
                raise ValueError("损耗原因须随损耗或确认盘亏流水提交")
            return
    row = db.execute(
        """SELECT e.*,l.rate,l.canteen,l.warehouse,p.category,p.spec FROM stock_events e
        JOIN stock_lots l ON e.lot_id=l.id AND l.school=e.school
        LEFT JOIN loss_products p ON p.lot_id=l.id WHERE e.school=? AND e.seq=?""",
        (school, seq),
    ).fetchone()
    day = datetime.fromisoformat(row["stamp"]).astimezone(inventory.LOCAL).date().isoformat()
    doc = receipt = issue = count_seq = None
    reason = remarks = method = ""
    if row["kind"] != "耗用":
        reason = store.text(raw, "loss_reason")
        remarks = store.text(raw, "reason", limit=500)
        method = store.text(raw, "method", limit=500)
        if not reason and remarks:
            reason = remarks if remarks in REASONS else "其他"
        if reason and reason not in REASONS:
            raise ValueError("请选择有效的损耗原因，其他情况可在 reason 中补充说明")
        if row["kind"] == "盘点调整":
            if Decimal(row["delta"]) >= 0 or reason not in ("", "盘亏确认", "其他"):
                raise ValueError("只有负向调整可计入盘亏确认")
            reason = "盘亏确认"
            count_seq = source(db, row, raw, "count_seq", "盘点", latest=True)
        elif reason == "盘亏确认" or raw.get("count_seq") is not None:
            raise ValueError("盘亏确认请标记原盘点调整，不要另记损耗")
        receipt = source(db, row, raw, "receipt_seq", "入库")
        issue = source(db, row, raw, "issue_seq", "出库")
        key = (school, day, row["canteen"], row["warehouse"], row["ref"])
        db.execute("INSERT OR IGNORE INTO loss_docs(school,day,canteen,warehouse,ref) VALUES(?,?,?,?,?)", key)
        doc = db.execute(
            """SELECT id FROM loss_docs WHERE school=? AND day=? AND canteen=? AND warehouse=? AND ref=?""",
            key,
        ).fetchone()[0]
        if db.execute(
            "SELECT 1 FROM loss_notes WHERE doc=? AND kind IN ('审核通过','处理结果')", (doc,)
        ).fetchone():
            raise ValueError("已审核或处理的损耗单不能追加明细，请使用新单号")
    elif raw.get("loss_reason"):
        raise ValueError("正常耗用不可标记损耗原因")
    db.execute(
        """INSERT INTO loss_lines VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
        (
            school,
            seq,
            doc,
            day,
            "未分类" if legacy else row["category"] or "未分类",
            "" if legacy else row["spec"] or "",
            None if legacy else row["rate"],
            reason,
            remarks,
            method,
            receipt,
            issue,
            count_seq,
            legacy,
        ),
    )
