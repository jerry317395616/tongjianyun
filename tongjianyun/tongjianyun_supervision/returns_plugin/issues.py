"""Build the issue register in the posting transaction, without changing stock a second time."""

from datetime import date, datetime
from decimal import Decimal

from . import inventory, losses, store
from .journal_notes import append

TYPES = ("领料出库", "调拨出库", "损耗出库", "采购退货", "其他出库")
KINDS = {
    "出库": "其他出库",
    "调出": "调拨出库",
    "损耗": "损耗出库",
    "采购退货": "采购退货",
    "盘点调整": "损耗出库",
}
PERMISSIONS = {"查看", "金额", "附件", "导出"}
NOTES = ("出库凭证", "审核通过", "退回补充", "领用确认", "补充说明")

SCHEMA = """
CREATE TABLE IF NOT EXISTS issue_grants(
 login TEXT REFERENCES users, school TEXT REFERENCES stock_sources, money INTEGER NOT NULL,
 proof INTEGER NOT NULL, download INTEGER NOT NULL, PRIMARY KEY(login,school));
CREATE TABLE IF NOT EXISTS issue_docs(
 id INTEGER PRIMARY KEY,school TEXT NOT NULL REFERENCES stock_sources,day TEXT NOT NULL,
 canteen TEXT NOT NULL,warehouse TEXT NOT NULL,kind TEXT NOT NULL,ref TEXT NOT NULL,
 UNIQUE(school,day,canteen,warehouse,kind,ref));
CREATE TABLE IF NOT EXISTS issue_usage(
 school TEXT NOT NULL,canteen TEXT NOT NULL,menu TEXT NOT NULL,service_day TEXT NOT NULL,meal TEXT NOT NULL,
 code TEXT NOT NULL,unit TEXT NOT NULL,planned TEXT,issued TEXT NOT NULL,
 PRIMARY KEY(school,canteen,menu,service_day,meal,code,unit));
CREATE TABLE IF NOT EXISTS issue_lines(
 school TEXT NOT NULL,seq INTEGER NOT NULL,doc INTEGER NOT NULL REFERENCES issue_docs,
 category TEXT NOT NULL,spec TEXT NOT NULL,rate TEXT,expiry TEXT,receipt INTEGER,
 purpose TEXT NOT NULL,recipient TEXT NOT NULL,menu TEXT NOT NULL,service_day TEXT NOT NULL,meal TEXT NOT NULL,
 planned TEXT,issued TEXT,legacy INTEGER NOT NULL,
 PRIMARY KEY(school,seq),FOREIGN KEY(school,seq) REFERENCES stock_events(school,seq),
 FOREIGN KEY(school,receipt) REFERENCES stock_events(school,seq));
CREATE INDEX IF NOT EXISTS issue_doc_rows ON issue_lines(doc);
CREATE TABLE IF NOT EXISTS issue_notes(
 id INTEGER PRIMARY KEY,school TEXT NOT NULL,entry TEXT NOT NULL,doc INTEGER NOT NULL REFERENCES issue_docs,
 kind TEXT NOT NULL,stamp TEXT NOT NULL,operator TEXT NOT NULL,result TEXT NOT NULL,
 fingerprint TEXT NOT NULL, UNIQUE(school,entry));
CREATE INDEX IF NOT EXISTS issue_note_doc ON issue_notes(doc,stamp);
CREATE TABLE IF NOT EXISTS issue_files(
 id INTEGER PRIMARY KEY,note INTEGER NOT NULL REFERENCES issue_notes,title TEXT NOT NULL,
 mime TEXT NOT NULL,content BLOB NOT NULL);
CREATE INDEX IF NOT EXISTS issue_file_note ON issue_files(note);
"""


def install(db):
    db.executescript(SCHEMA)
    with db:
        db.execute("BEGIN IMMEDIATE")
        # A confirmed count loss already has a loss journal entry. A plain adjustment does not.
        missing = db.execute("""SELECT e.school,e.seq FROM stock_events e
            LEFT JOIN issue_lines i ON i.school=e.school AND i.seq=e.seq
            LEFT JOIN loss_lines l ON l.school=e.school AND l.seq=e.seq
            WHERE i.seq IS NULL AND (e.kind IN ('出库','调出','采购退货','损耗')
                 OR (e.kind='盘点调整' AND l.doc IS NOT NULL)) ORDER BY e.school,e.seq""")
        for row in missing:
            capture(db, row["school"], row["seq"], None)


def grant(db, login, school, permissions):
    if permissions - PERMISSIONS or (permissions and "查看" not in permissions):
        raise ValueError("请先开通出库查看权限")
    with db:
        db.execute("DELETE FROM issue_grants WHERE login=? AND school=?", (login, school))
        if permissions:
            db.execute(
                "INSERT INTO issue_grants VALUES(?,?,?,?,?)",
                (login, school, "金额" in permissions, "附件" in permissions, "导出" in permissions),
            )


def append_note(db, raw, *, token=None, folder=None):
    return append(db, raw, "issue", NOTES, token=token, folder=folder)


def compare(db, row, raw, kind, menu, service_day, meal):
    """Accumulate gross requisitions for one recipe meal, including split lots and warehouses."""
    supplied = raw.get("planned_qty")
    if kind != "领料出库" or not all((menu, service_day, meal)):
        if supplied is not None:
            raise ValueError("计划用量须对应领料出库、周食谱、供餐日期和餐次")
        return None, None
    key = (row["school"], row["canteen"], menu, service_day, meal, row["code"], row["unit"])
    last = db.execute(
        """SELECT planned,issued FROM issue_usage WHERE school=? AND canteen=? AND menu=?
                     AND service_day=? AND meal=? AND code=? AND unit=?""",
        key,
    ).fetchone()
    planned = last["planned"] if last else None
    if supplied is not None:
        value = inventory.number(store.decimal(supplied))
        if planned is not None and value != planned:
            raise ValueError("同一版食谱、供餐日、餐次和食材的计划用量不一致，请核对食谱版本")
        planned = value
    issued = inventory.number((Decimal(last["issued"]) if last else Decimal(0)) - Decimal(row["delta"]))
    db.execute(
        """INSERT INTO issue_usage VALUES(?,?,?,?,?,?,?,?,?)
               ON CONFLICT DO UPDATE SET planned=excluded.planned,issued=excluded.issued""",
        (*key, planned, issued),
    )
    return planned, issued


def capture(db, school, seq, event):
    legacy = event is None
    raw = event or {}
    if not legacy:
        kind = raw["kind"].strip()
        if kind not in KINDS or kind == "盘点调整" and not raw.get("confirmed_loss"):
            if "issue_type" in raw:
                raise ValueError("该流水不属于出库单")
            return
    row = db.execute(
        """SELECT e.*,b.canteen,b.warehouse,b.code,b.unit,b.rate,b.expiry,
        p.category,p.spec,x.category old_category,x.spec old_spec,x.rate old_rate,x.reason,x.receipt
        FROM stock_events e JOIN stock_lots b ON b.school=e.school AND b.id=e.lot_id
        LEFT JOIN loss_products p ON p.lot_id=e.lot_id
        LEFT JOIN loss_lines x ON x.school=e.school AND x.seq=e.seq AND x.doc IS NOT NULL
        WHERE e.school=? AND e.seq=?""",
        (school, seq),
    ).fetchone()
    day = datetime.fromisoformat(row["stamp"]).astimezone(inventory.LOCAL).date().isoformat()
    menu = store.text(raw, "menu")
    meal = store.text(raw, "meal")
    service_day = store.text(raw, "service_day")
    if service_day:
        service_day = date.fromisoformat(service_day).isoformat()
    recipient = store.text(raw, "recipient")
    purpose = store.text(raw, "purpose", limit=500)
    declared = store.text(raw, "issue_type")
    kind = KINDS[row["kind"]]
    if row["kind"] == "出库":
        if declared and declared not in ("领料出库", "其他出库"):
            raise ValueError("调拨、损耗和采购退货请使用对应的库存流水")
        kind = declared or ("领料出库" if menu or recipient else "其他出库")
    elif declared and declared != kind:
        raise ValueError("出库类型与库存流水不一致")
    if kind == "损耗出库" and not purpose:
        purpose = row["reason"] or ""
    if legacy:
        rate, category, spec, expiry = row["old_rate"], row["old_category"], row["old_spec"], None
    else:
        rate, category, spec, expiry = row["rate"], row["category"], row["spec"], row["expiry"]
    receipt = row["receipt"] or losses.source(db, row, raw, "receipt_seq", "入库")
    key = (school, day, row["canteen"], row["warehouse"], kind, row["ref"])
    db.execute(
        "INSERT OR IGNORE INTO issue_docs(school,day,canteen,warehouse,kind,ref) VALUES(?,?,?,?,?,?)", key
    )
    doc = db.execute(
        """SELECT id FROM issue_docs WHERE school=? AND day=? AND canteen=?
                  AND warehouse=? AND kind=? AND ref=?""",
        key,
    ).fetchone()[0]
    if db.execute(
        "SELECT 1 FROM issue_notes WHERE doc=? AND kind IN ('审核通过','领用确认')", (doc,)
    ).fetchone():
        raise ValueError("已审核或确认领用的出库单不能追加明细，请使用新单号")
    planned, issued = compare(db, row, raw, kind, menu, service_day, meal)
    db.execute(
        """INSERT INTO issue_lines VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
        (
            school,
            seq,
            doc,
            category or "未分类",
            spec or "",
            rate,
            expiry,
            receipt,
            purpose,
            recipient,
            menu,
            service_day,
            meal,
            planned,
            issued,
            legacy,
        ),
    )
