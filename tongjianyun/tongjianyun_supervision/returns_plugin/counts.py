"""Immutable count lines, versioned school schedules and append-only supporting records."""

from datetime import date, datetime
from . import inventory, store
from .journal_notes import append

PERMISSIONS = {"查看", "金额", "附件", "导出"}
CYCLES = ("每周", "每月", "每季度", "暂停")
NOTES = ("盘点完成", "复核通过", "退回复核", "差异处理", "补充说明")
SCHEMA = """
CREATE TABLE IF NOT EXISTS count_grants(
 login TEXT REFERENCES users, school TEXT REFERENCES stock_sources,
 money INTEGER NOT NULL, proof INTEGER NOT NULL, download INTEGER NOT NULL, PRIMARY KEY(login,school));
CREATE TABLE IF NOT EXISTS count_plans(
 school TEXT REFERENCES stock_sources, start TEXT NOT NULL, cycle TEXT NOT NULL, threshold TEXT NOT NULL,
 PRIMARY KEY(school,start));
CREATE TABLE IF NOT EXISTS count_docs(
 id INTEGER PRIMARY KEY, school TEXT NOT NULL REFERENCES stock_sources, day TEXT NOT NULL,
 canteen TEXT NOT NULL, warehouse TEXT NOT NULL, ref TEXT NOT NULL, round INTEGER NOT NULL,
 UNIQUE(school,day,canteen,warehouse,ref,round));
CREATE TABLE IF NOT EXISTS count_lines(
 school TEXT NOT NULL, seq INTEGER NOT NULL, doc INTEGER NOT NULL REFERENCES count_docs,
 lot_id INTEGER NOT NULL REFERENCES stock_lots, code TEXT NOT NULL, food TEXT NOT NULL, spec TEXT NOT NULL,
 unit TEXT NOT NULL, lot TEXT NOT NULL, rate TEXT, reason TEXT NOT NULL, legacy INTEGER NOT NULL,
 PRIMARY KEY(school,seq), FOREIGN KEY(school,seq) REFERENCES stock_events(school,seq), UNIQUE(doc,lot_id));
CREATE INDEX IF NOT EXISTS count_history ON count_lines(lot_id,seq);
CREATE TABLE IF NOT EXISTS count_notes(
 id INTEGER PRIMARY KEY, school TEXT NOT NULL, entry TEXT NOT NULL, doc INTEGER NOT NULL REFERENCES count_docs,
 kind TEXT NOT NULL, stamp TEXT NOT NULL, operator TEXT NOT NULL, result TEXT NOT NULL,
 fingerprint TEXT NOT NULL, UNIQUE(school,entry));
CREATE INDEX IF NOT EXISTS notes_by_doc ON count_notes(doc,stamp);
CREATE TABLE IF NOT EXISTS count_files(
 id INTEGER PRIMARY KEY,note INTEGER NOT NULL REFERENCES count_notes,
 title TEXT NOT NULL, mime TEXT NOT NULL, content BLOB NOT NULL);
CREATE INDEX IF NOT EXISTS files_by_note ON count_files(note);
"""


def install(db):
    db.executescript(SCHEMA)
    # Legacy journal entries contain the historical balance and count, but no historical rate.
    with db:
        db.execute("BEGIN IMMEDIATE")
        missing = db.execute("""SELECT e.school,e.seq FROM stock_events e LEFT JOIN count_lines c
            ON e.school=c.school AND e.seq=c.seq WHERE e.kind='盘点' AND c.seq IS NULL ORDER BY e.school,e.seq""")
        for row in missing:
            capture(db, row["school"], row["seq"], None)


def grant(db, login, school, permissions):
    if permissions - PERMISSIONS or (permissions and "查看" not in permissions):
        raise ValueError("请先开通盘点查看权限")
    with db:
        db.execute("DELETE FROM count_grants WHERE login=? AND school=?", (login, school))
        if permissions:
            db.execute(
                "INSERT INTO count_grants VALUES(?,?,?,?,?)",
                (login, school, "金额" in permissions, "附件" in permissions, "导出" in permissions),
            )


def set_plan(db, school, start, cycle, threshold="10"):
    day = date.fromisoformat(start)
    if (
        cycle not in CYCLES
        or (cycle == "每周" and day.weekday() != 0)
        or (cycle in ("每月", "每季度") and day.day != 1)
        or (cycle == "每季度" and day.month not in (1, 4, 7, 10))
    ):
        raise ValueError("生效日须为周一、月初或季度首日")
    limit = inventory.number(store.decimal(threshold, positive=True))
    with db:
        db.execute("BEGIN IMMEDIATE")
        last = db.execute(
            "SELECT * FROM count_plans WHERE school=? ORDER BY start DESC LIMIT 1", (school,)
        ).fetchone()
        if last and (last["start"], last["cycle"], last["threshold"]) == (day.isoformat(), cycle, limit):
            return
        if last and last["start"] >= day.isoformat():
            raise ValueError("已登记周期不可覆盖，请使用新的生效日期")
        db.execute("INSERT INTO count_plans VALUES(?,?,?,?)", (school, day.isoformat(), cycle, limit))


def capture(db, school, seq, event):
    row = db.execute(
        """SELECT e.stamp,e.ref,e.operator,l.* FROM stock_events e JOIN stock_lots l
        ON l.id=e.lot_id AND l.school=e.school WHERE e.school=? AND e.seq=? AND e.kind='盘点'""",
        (school, seq),
    ).fetchone()
    day = datetime.fromisoformat(row["stamp"]).astimezone(inventory.LOCAL).date().isoformat()
    key = (school, day, row["canteen"], row["warehouse"], row["ref"])
    last = db.execute(
        """SELECT id,round FROM count_docs WHERE school=? AND day=? AND canteen=?
                      AND warehouse=? AND ref=? ORDER BY round DESC LIMIT 1""",
        key,
    ).fetchone()
    # A recount of the same lot, or a closed sheet, starts a new immutable round.
    if (
        last
        and not db.execute(
            """SELECT 1 FROM count_lines WHERE doc=? AND lot_id=?
         UNION ALL SELECT 1 FROM count_notes WHERE doc=? AND kind IN ('盘点完成','复核通过','退回复核','差异处理') LIMIT 1""",
            (last["id"], row["id"], last["id"]),
        ).fetchone()
    ):
        doc = last["id"]
    else:
        doc = db.execute(
            "INSERT INTO count_docs(school,day,canteen,warehouse,ref,round) VALUES(?,?,?,?,?,?)",
            (*key, last["round"] + 1 if last else 1),
        ).lastrowid
    raw = event or {}
    db.execute(
        "INSERT INTO count_lines VALUES(?,?,?,?,?,?,?,?,?,?,?,?)",
        (
            school,
            seq,
            doc,
            row["id"],
            row["code"],
            row["food"],
            store.text(raw, "spec"),
            row["unit"],
            row["lot"],
            row["rate"] if event is not None else None,
            store.text(raw, "reason", limit=500),
            event is None,
        ),
    )
    if type(raw.get("count_complete", False)) is not bool:
        raise ValueError("count_complete 须为布尔值")
    if raw.get("count_complete"):
        db.execute(
            """INSERT INTO count_notes(school,entry,doc,kind,stamp,operator,result,fingerprint)
                    VALUES(?,?,?,'盘点完成',?,?,?,?)""",
            (
                school,
                f"event:{seq}",
                doc,
                row["stamp"],
                row["operator"],
                "来源学校确认完成本次盘点",
                str(seq),
            ),
        )


def append_note(db, raw, *, token=None, folder=None):
    return append(db, raw, "count", NOTES, token=token, folder=folder)
