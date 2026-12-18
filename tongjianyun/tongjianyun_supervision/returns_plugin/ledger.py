"""All reads, including evidence and exports, go through the same school grant."""

import csv
import io
import json
from datetime import date

from werkzeug.exceptions import BadRequest, Forbidden, NotFound

from .store import KINDS, STATES

BASE = """ FROM documents d JOIN schools s ON s.code=d.school
           JOIN grants g ON g.school=d.school WHERE g.login=?"""
FIELDS = """d.id,d.school,s.title,d.kind,d.number,d.day,d.state,d.canteen,
            d.warehouse,d.supplier,d.items,g.money,g.proof,g.download,
            CASE WHEN g.money THEN d.cents END AS cents"""
ORIGINS = ("receipt", "purchase", "acceptance", "issue")
FILTERS = ("school", "canteen", "warehouse", "supplier", "kind", "state")


def amount(cents):
    return None if cents is None else f"{cents // 100}.{cents % 100:02d}"


def scope(login, args):
    sql, params = BASE, [login]
    for field in FILTERS:
        val = args.get(field, "").strip()
        if val:
            if (field == "kind" and val not in KINDS) or (field == "state" and val not in STATES):
                raise BadRequest("无效的业务类型或状态")
            sql += f" AND d.{field}=?"
            params.append(val)
    try:
        start, end = (args.get(k, "") for k in ("start", "end"))
        if start:
            sql += " AND d.day>=?"
            params.append(date.fromisoformat(start).isoformat())
        if end:
            sql += " AND d.day<=?"
            params.append(date.fromisoformat(end).isoformat())
        if start and end and params[-2] > params[-1]:
            raise ValueError
    except ValueError:
        raise BadRequest("请核对起止日期") from None
    query = args.get("q", "").strip()
    if query:
        if len(query) > 120:
            raise BadRequest("搜索词过长")
        sql += """ AND (instr(lower(d.number),lower(?)) OR instr(lower(d.supplier),lower(?))
            OR instr(lower(d.receipt),lower(?)) OR instr(lower(d.purchase),lower(?))
            OR instr(lower(d.acceptance),lower(?)) OR instr(lower(d.issue),lower(?))
            OR EXISTS(SELECT 1 FROM lines l WHERE l.document=d.id
                       AND (instr(lower(l.food),lower(?)) OR instr(lower(l.lot),lower(?)))))"""
        params.extend([query] * 8)
    return sql, params


def options(db, login, args):
    schools = db.execute(
        """SELECT s.code,s.title FROM schools s JOIN grants g ON s.code=g.school
                            WHERE g.login=? ORDER BY s.title,s.code""",
        (login,),
    )
    sql, params = scope(login, {"school": args.get("school", "")})
    values = {"schools": [dict(r) for r in schools], "kinds": list(KINDS), "states": list(STATES)}
    for name in ("canteen", "warehouse", "supplier"):
        values[name] = [
            r[0]
            for r in db.execute(
                f"SELECT DISTINCT d.{name}" + sql + f" AND d.{name}<>'' ORDER BY d.{name}", params
            )
        ]
    return values


def document(row):
    result = dict(row)
    result["amount"] = amount(result.pop("cents"))
    return result


def report(db, login, args):
    sql, params = scope(login, args)
    try:
        page, size = int(args.get("page", 1)), int(args.get("size", 20))
        if size not in (10, 20, 50) or page < 1:
            raise ValueError
    except ValueError:
        raise BadRequest("分页参数无效") from None
    total, exportable, export_money = db.execute(
        "SELECT count(*),min(g.download),min(g.money)" + sql, params
    ).fetchone()
    page = min(page, max(1, (total + size - 1) // size))
    # A refusal never entered stock. Only submitted purchase and issue returns enter the indicators.
    summary = dict(
        db.execute(
            """SELECT count(*) AS count,count(DISTINCT d.school) AS schools,
            count(DISTINCT CASE WHEN d.kind='采购退货' THEN d.supplier END) AS suppliers,
            min(g.money) AS money,count(d.cents) AS priced,
            CASE WHEN min(g.money)=1 AND count(*)=count(d.cents) THEN sum(d.cents) END AS cents"""
            + sql
            + " AND d.state='已提交' AND d.kind<>'验收拒收'",
            params,
        ).fetchone()
    )
    cents, priced = summary.pop("cents"), summary.pop("priced")
    summary["amount"] = amount(cents) if summary["count"] else "0.00"
    summary["pending"] = summary["count"] - priced if summary["money"] else None
    counts = {kind: 0 for kind in KINDS}
    tab_sql, tab_params = scope(login, {k: v for k, v in args.items() if k != "kind"})
    counts.update(db.execute("SELECT d.kind,count(*)" + tab_sql + " GROUP BY d.kind", tab_params))
    rows = db.execute(
        f"SELECT {FIELDS}" + sql + " ORDER BY d.day DESC,d.id DESC LIMIT ? OFFSET ?",
        [*params, size, (page - 1) * size],
    )
    return dict(
        rows=[document(r) for r in rows],
        summary=summary,
        counts=counts,
        total=total,
        page=page,
        size=size,
        exportable=bool(exportable),
        exportMoney=bool(export_money),
    )


def item_rows(db, uid, money):
    columns = "position,food,spec,lot,qty,unit,reason,source_line" + (",rate,cents" if money else "")
    for row in db.execute(f"SELECT {columns} FROM lines WHERE document=? ORDER BY position", (uid,)):
        line = dict(row)
        if money:
            line["amount"] = amount(line.pop("cents"))
        yield line


def detail(db, login, uid):
    row = db.execute(
        f"SELECT {FIELDS},d.operator,d.reason,d.receipt,d.purchase,d.acceptance,d.issue,d.revision"
        + BASE
        + " AND d.id=?",
        (login, uid),
    ).fetchone()
    if not row:
        raise NotFound
    result = document(row)
    result["lines"] = list(item_rows(db, uid, row["money"]))
    result["sources"] = {
        k: json.loads(data)
        for k, data in db.execute("SELECT source,details FROM snapshots WHERE document=?", (uid,))
    }
    if row["proof"]:
        result["files"] = [
            dict(r)
            for r in db.execute("SELECT id,title,mime FROM proofs WHERE document=? ORDER BY id", (uid,))
        ]
    # Only show other documents related by an exact reference within the same school.
    conditions = " OR ".join(f"(d.{k}<>'' AND d.{k}=?)" for k in ORIGINS)
    result["related"] = [
        dict(r)
        for r in db.execute(
            "SELECT d.id,d.number,d.kind,d.day,d.state"
            + BASE
            + f" AND d.school=? AND d.id<>? AND ({conditions}) ORDER BY d.day DESC,d.id DESC LIMIT 20",
            (login, row["school"], uid, *(row[k] for k in ORIGINS)),
        )
    ]
    return result


def evidence(db, login, uid, proof_id):
    row = db.execute(
        """SELECT p.content,p.mime FROM proofs p JOIN documents d ON p.document=d.id
            JOIN grants g ON g.school=d.school WHERE g.login=? AND g.proof=1 AND d.id=? AND p.id=?""",
        (login, uid, proof_id),
    ).fetchone()
    if not row:
        raise NotFound
    return row


def safe_cell(value):
    cell = "" if value is None else str(value)
    if cell.lstrip().startswith(("=", "+", "-", "@", "＝", "＋", "－", "＠")):
        return "'" + cell
    return cell


def export(db, login, args):
    sql, params = scope(login, args)
    allowed, money, lines = db.execute(
        "SELECT min(g.download),min(g.money),sum(d.items)" + sql, params
    ).fetchone()
    if not allowed:
        raise Forbidden("无可导出的记录，或部分学校未开通导出，请按学校筛选")
    if lines > 50000:
        raise BadRequest("超过五万行，请缩小导出范围")
    output = io.StringIO(newline="")
    writer = csv.writer(output)
    header = [
        "学校编码",
        "学校",
        "食堂",
        "仓库",
        "业务类型",
        "单号",
        "日期",
        "状态",
        "供应商",
        "经办人",
        "采购订单",
        "入库单",
        "领料单",
        "验收单",
        "原单行",
        "食材",
        "规格",
        "批次",
        "数量",
        "单位",
        "原因",
    ]
    writer.writerow(header + (["单价（元）", "行金额（元）"] if money else []))
    documents = db.execute(
        f"SELECT {FIELDS},d.operator,d.reason,d.purchase,d.receipt,d.issue,d.acceptance"
        + sql
        + " ORDER BY d.day DESC,d.id DESC",
        params,
    )
    for doc in documents:
        meta = [
            doc[k]
            for k in (
                "school",
                "title",
                "canteen",
                "warehouse",
                "kind",
                "number",
                "day",
                "state",
                "supplier",
                "operator",
                "purchase",
                "receipt",
                "issue",
                "acceptance",
            )
        ]
        for line in item_rows(db, doc["id"], money):
            cells = meta + [line[k] for k in ("source_line", "food", "spec", "lot", "qty", "unit")]
            cells.append(line["reason"] or doc["reason"])
            if money:
                cells.extend([line["rate"], line["amount"]])
            writer.writerow(map(safe_cell, cells))
    return output.getvalue().encode("utf-8-sig")
