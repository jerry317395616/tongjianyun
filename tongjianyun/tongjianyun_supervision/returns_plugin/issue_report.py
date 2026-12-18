"""Read-only school-scoped outbound reporting and CSV export."""

import csv
import io
from collections import defaultdict
from datetime import datetime
from decimal import Decimal, ROUND_HALF_UP

from werkzeug.exceptions import BadRequest, Forbidden, NotFound

from . import issues
from .count_report import window
from .inventory import number, UTC
from .ledger import safe_cell
from .stock_report import local_time, paginate, sync_status

VIEWS = ("records", "schools", "foods", "alerts")
GROUPS = {
    "品种": ("code", "food"),
    "类别": ("category",),
    "批次": ("school", "canteen", "warehouse", "code", "food", "lot"),
    "用途": ("purpose",),
}
ALERTS = ("超量出库", "过期食材", "负库存", "用途缺失", "退回补充")
AUTH = """ FROM issue_grants g JOIN schools s ON g.school=s.code """
ROWS = (
    AUTH
    + """ JOIN issue_docs d ON g.school=d.school
 JOIN issue_lines l ON l.doc=d.id AND l.school=g.school
 JOIN stock_events e ON e.school=g.school AND e.seq=l.seq
 JOIN stock_lots b ON b.school=g.school AND b.id=e.lot_id """
)
SELECT = (
    """SELECT s.title,g.school,g.money,g.download,g.proof,d.id doc,d.day,d.ref,d.canteen,d.warehouse,d.kind,
 l.category,l.spec,l.expiry,l.purpose,l.recipient,l.menu,l.service_day,l.meal,l.planned,l.issued,l.legacy,
 CASE WHEN g.money THEN l.rate END rate,e.seq,e.stamp,e.operator,e.delta,e.balance,b.food,b.code,b.lot,b.unit,
 origin.ref receipt,origin.stamp received,origin.qty received_qty,review.kind review,review.operator reviewer
 """
    + ROWS
    + """
 LEFT JOIN stock_events origin ON origin.school=g.school AND origin.seq=l.receipt AND origin.lot_id=e.lot_id
 LEFT JOIN issue_notes review ON review.id=(SELECT n.id FROM issue_notes n WHERE n.school=g.school
 AND n.doc=d.id AND n.kind IN ('审核通过','退回补充') ORDER BY n.stamp DESC,n.id DESC LIMIT 1)
 WHERE g.login=? """
)
DIMENSIONS = {
    "school": "g.school",
    "canteen": "d.canteen",
    "warehouse": "d.warehouse",
    "kind": "d.kind",
    "category": "l.category",
    "purpose": "l.purpose",
    "meal": "l.meal",
    "unit": "b.unit",
    "lot": "b.lot",
    "code": "b.code",
    "food": "b.food",
}


def project(row):
    r = dict(row)
    qty = -Decimal(r["delta"])
    r.update(
        qty=number(qty),
        before=number(Decimal(r["balance"]) + qty),
        stamp=local_time(r["stamp"]),
        received=local_time(r["received"]),
        amount=None,
        variance=None,
    )
    if not r["money"]:
        r.pop("rate")
    elif r["rate"] is not None:
        r["amount"] = str((qty * Decimal(r["rate"])).quantize(Decimal(".01"), rounding=ROUND_HALF_UP))
    flags = []
    if r["planned"] is not None:
        variance = Decimal(r["issued"]) - Decimal(r["planned"])
        r["variance"] = number(variance)
        if variance > 0:
            flags.append("超量出库")
    if r["expiry"] and r["expiry"] < r["day"]:
        flags.append("过期食材")
    if Decimal(r["balance"]) < 0:
        flags.append("负库存")
    if not r["purpose"]:
        flags.append("用途缺失")
    if r["review"] == "退回补充":
        flags.append("退回补充")
    r["flags"] = flags
    return r


def options(db, login, args):
    schools = db.execute(
        "SELECT g.school,s.title" + AUTH + " WHERE g.login=? ORDER BY s.title,g.school", (login,)
    )
    result = dict(schools=[dict(r) for r in schools], kind=issues.TYPES, alert=ALERTS)
    clause = " WHERE g.login=?"
    params = [login]
    if args.get("school"):
        clause += " AND g.school=?"
        params.append(args["school"])
    for name in ("canteen", "warehouse", "category", "meal", "purpose"):
        column = DIMENSIONS[name]
        result[name] = [
            r[0]
            for r in db.execute(
                f"SELECT DISTINCT {column}" + ROWS + clause + f" AND {column}<>'' ORDER BY {column}", params
            )
        ]
    return result


def selected(db, login, args):
    start, end = window(args)
    if args.get("view", "records") not in VIEWS or args.get("group", "品种") not in GROUPS:
        raise BadRequest("未知出库视图或汇总方式")
    alert = args.get("alert")
    if alert and alert not in ALERTS:
        raise BadRequest("未知异常类型")
    sql = SELECT + " AND d.day BETWEEN ? AND ?"
    params = [login, start.isoformat(), end.isoformat()]
    for field, column in DIMENSIONS.items():
        val = args.get(field)
        if val:
            sql += f" AND {column}=?"
            params.append(val)
    if args.get("no_purpose") == "1":
        sql += " AND l.purpose=''"
    q = args.get("q", "").strip()
    if len(q) > 120:
        raise BadRequest("搜索词过长")
    if q:
        columns = (
            "s.title",
            "d.ref",
            "e.operator",
            "l.recipient",
            "b.code",
            "b.food",
            "b.lot",
            "l.menu",
            "origin.ref",
            "review.operator",
        )
        sql += " AND (" + " OR ".join(f"instr(lower({col}),lower(?))" for col in columns) + ")"
        params.extend([q] * len(columns))
    for record in db.execute(sql + " ORDER BY e.stamp DESC,e.seq DESC,d.id DESC", params):
        row = project(record)
        if not alert or alert in row["flags"]:
            yield row


def total(rows):
    if any(not r["money"] for r in rows):
        return dict(money=False, amount=None)
    if any(r["amount"] is None for r in rows):
        return dict(money=True, amount=None)
    return dict(money=True, amount=format(sum(Decimal(r["amount"]) for r in rows), ".2f"))


def units(rows):
    values = defaultdict(Decimal)
    for row in rows:
        values[row["unit"]] += Decimal(row["qty"])
    return {k: number(v) for k, v in sorted(values.items())}


def document(rows):
    first = rows[0]
    doc = {
        k: first[k]
        for k in (
            "doc",
            "school",
            "title",
            "canteen",
            "warehouse",
            "kind",
            "day",
            "ref",
            "review",
            "reviewer",
        )
    }
    doc.update(
        total(rows),
        count=len(rows),
        stamp=max(r["stamp"] for r in rows),
        recipients=sorted({r["recipient"] for r in rows if r["recipient"]}),
        operators=sorted({r["operator"] for r in rows if r["operator"]}),
        purposes=sorted({r["purpose"] for r in rows if r["purpose"]}),
        flags=[f for f in ALERTS if any(f in r["flags"] for r in rows)],
        legacy=any(r["legacy"] for r in rows),
    )
    return doc


def children(rows, field):
    result = defaultdict(list)
    for r in rows:
        result[r[field]].append(r)
    return result


def school_summary(rows):
    days = children(rows, "day")
    return dict(
        school=rows[0]["school"],
        title=rows[0]["title"],
        docs=len({r["doc"] for r in rows}),
        foods=len({r["code"] for r in rows}),
        quantities=units(rows),
        **total(rows),
        alerts=len({r["doc"] for r in rows if r["flags"]}),
        trend=[
            dict(day=day, docs=len({r["doc"] for r in items}), quantities=units(items), **total(items))
            for day, items in sorted(days.items())
        ],
    )


def food_summary(rows, dimensions):
    return dict(
        **{k: rows[0][k] for k in dimensions},
        title=rows[0]["title"] if "school" in dimensions else None,
        docs=len({r["doc"] for r in rows}),
        schools=len({r["school"] for r in rows}),
        qty=number(sum(Decimal(r["qty"]) for r in rows)),
        **total(rows),
        alerts=len({r["doc"] for r in rows if r["flags"]}),
    )


def report(db, login, args):
    rows = list(selected(db, login, args))
    view = args.get("view", "records")
    dimensions = (*GROUPS[args.get("group", "品种")], "unit")
    foods = defaultdict(list)
    for r in rows:
        foods[tuple(r[k] for k in dimensions)].append(r)
    docs = children(rows, "doc")
    schools = children(rows, "school")
    involved = len(schools)
    now = datetime.now(UTC)
    sources = {
        s["school"]: dict(
            school=s["school"], title=s["title"], sync=sync_status(s, now), asOf=local_time(s["as_of"])
        )
        for s in db.execute(
            "SELECT g.school,s.title,a.as_of,a.gap"
            + AUTH
            + " JOIN stock_sources a ON a.school=g.school WHERE g.login=? ORDER BY s.title,g.school",
            (login,),
        )
        if not args.get("school") or s["school"] == args["school"]
    }
    if not any(args.get(k) for k in (*DIMENSIONS, "alert", "q", "no_purpose") if k != "school"):
        for school in sources:
            schools.setdefault(school, [])
    flagged = [r for r in rows if r["flags"]]
    alerts = children(flagged, "doc")
    groups = dict(records=docs, schools=schools, foods=foods, alerts=alerts)
    result = list(groups[view].items())
    if view in ("schools", "foods"):
        result.sort(key=lambda group: -len({r["doc"] for r in group[1]}))
    page, size, offset = paginate(args, len(result))

    def project_group(group):
        key, items = group
        if view == "schools":
            return {
                **sources[key],
                **(school_summary(items) if items else dict(docs=None, amount=None, trend=[])),
            }
        if view == "foods":
            return food_summary(items, dimensions)
        return document(items)

    issued = [r for r in rows if r["kind"] == "领料出库"]
    summary = dict(
        schools=involved,
        unconfirmed=sum(sources[key]["sync"] != "已同步" for key in schools),
        docs=len(docs),
        foods=len({r["code"] for r in rows}),
        alerts=len(alerts),
        **total(rows),
        requisition=total(issued),
    )
    export_rows = flagged if view == "alerts" else rows
    return dict(
        login=login,
        view=view,
        options=options(db, login, args),
        summary=summary,
        counts={k: len(v) for k, v in groups.items()},
        total=len(result),
        page=page,
        size=size,
        rows=[project_group(items) for items in result[offset : offset + size]],
        exportable=bool(export_rows) and all(r["download"] for r in export_rows),
        exportMoney=all(r["money"] for r in export_rows),
    )


def detail(db, login, uid):
    lines = [project(r) for r in db.execute(SELECT + " AND d.id=? ORDER BY e.seq", (login, uid))]
    if not lines:
        raise NotFound
    doc = document(lines)
    doc.update(lines=lines, proof=lines[0]["proof"], quantities=units(lines))
    doc["notes"] = [
        dict(n, stamp=local_time(n["stamp"]))
        for n in db.execute(
            "SELECT kind,stamp,operator,result FROM issue_notes WHERE doc=? AND school=? ORDER BY stamp,id",
            (uid, doc["school"]),
        )
    ]
    if doc["proof"]:
        doc["files"] = [
            dict(f)
            for f in db.execute(
                """SELECT f.id,f.title,f.mime,n.kind FROM issue_files f
                       JOIN issue_notes n ON n.id=f.note WHERE n.doc=? AND n.school=? ORDER BY f.id""",
                (uid, doc["school"]),
            )
        ]
    return doc


def evidence(db, login, uid, file_id):
    row = db.execute(
        """SELECT f.mime,f.content FROM issue_files f JOIN issue_notes n ON n.id=f.note
        JOIN issue_docs d ON d.id=n.doc AND d.school=n.school JOIN issue_grants g ON g.school=d.school
        WHERE g.login=? AND g.proof=1 AND d.id=? AND f.id=?""",
        (login, uid, file_id),
    ).fetchone()
    if not row:
        raise NotFound
    return row


def export(db, login, args):
    rows = []
    for r in selected(db, login, args):
        if args.get("view") == "alerts" and not r["flags"]:
            continue
        if not r["download"]:
            raise Forbidden("部分学校未授权导出，请按学校筛选")
        rows.append(r)
        if len(rows) > 50000:
            raise BadRequest("超过五万行，请缩小导出范围")
    if not rows:
        raise Forbidden("无可导出明细")
    priced = all(r["money"] for r in rows)
    output = io.StringIO(newline="")
    writer = csv.writer(output)
    writer.writerow(
        [
            "学校编码",
            "学校",
            "食堂",
            "仓库",
            "出库单号",
            "出库时间",
            "出库类型",
            "用途",
            "经办人",
            "领用人",
            "审核人",
            "审核状态",
            "食材类别",
            "食材编码",
            "食材",
            "规格",
            "批次",
            "单位",
            "到期日",
            "入库单号",
            "周食谱",
            "供餐日期",
            "餐次",
            "出库数量",
            "变动前",
            "变动后",
            "计划用量",
            "截至本行累计领用",
            "累计与计划差异",
            "异常",
        ]
        + (["历史单价（元）", "行金额（元）"] if priced else [])
    )
    for r in rows:
        cells = [
            safe_cell(r[k])
            for k in (
                "school",
                "title",
                "canteen",
                "warehouse",
                "ref",
                "stamp",
                "kind",
                "purpose",
                "operator",
                "recipient",
                "reviewer",
                "review",
                "category",
                "code",
                "food",
                "spec",
                "lot",
                "unit",
                "expiry",
                "receipt",
                "menu",
                "service_day",
                "meal",
            )
        ]
        cells.extend([r[k] for k in ("qty", "before", "balance", "planned", "issued", "variance")])
        cells.append("、".join(r["flags"]))
        if priced:
            cells.extend([r["rate"], r["amount"]])
        writer.writerow(cells)
    return output.getvalue().encode("utf-8-sig")
