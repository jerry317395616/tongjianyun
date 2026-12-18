"""Read-only inventory projections for a single, permission-scoped database snapshot."""

import csv
import io
from collections import defaultdict
from datetime import datetime, timedelta
from decimal import Decimal, ROUND_HALF_UP

from werkzeug.exceptions import BadRequest, Forbidden, NotFound

from .inventory import LOCAL, UTC, number
from .ledger import safe_cell

STALE = timedelta(minutes=15)
WARN_DAYS = 7
ISSUES = ("临期", "过期", "负库存", "账实差异", "隔离", "超额预留", "缺效期")
VIEWS = ("schools", "foods", "lots", "alerts")
AUTH = """ FROM stock_grants g JOIN schools s ON g.school=s.code
           JOIN stock_sources a ON a.school=g.school """
LOTS = (
    """SELECT l.id,l.canteen,l.warehouse,l.code,l.food,l.unit,l.lot,l.supplier,l.expiry,l.qty,l.reserved,
                 l.isolated,l.difference,l.counted_at,l.updated,
                 CASE WHEN g.money THEN l.rate END rate,
                 g.school,s.title,g.money,g.download,a.cursor,a.as_of,a.gap
           """
    + AUTH
    + " JOIN stock_lots l ON l.school=g.school WHERE g.login=? "
)
SCHOOLS = (
    """SELECT g.school,s.title,g.money,g.download,a.cursor,a.as_of,a.gap """ + AUTH + " WHERE g.login=? "
)


def local_time(value):
    return datetime.fromisoformat(value).astimezone(LOCAL).strftime("%Y-%m-%d %H:%M:%S") if value else None


def sync_status(source, now):
    if source["gap"]:
        return "待补传"
    if not source["as_of"]:
        return "未接入"
    if now - datetime.fromisoformat(source["as_of"]) > STALE:
        return "同步超时"
    return "已同步"


def school_info(source, now):
    return dict(
        school=source["school"],
        title=source["title"],
        sync=sync_status(source, now),
        asOf=local_time(source["as_of"]),
        through=source["cursor"],
    )


def project(row, now):
    lot = dict(row)
    qty, reserved = Decimal(lot["qty"]), Decimal(lot["reserved"])
    diff = Decimal(lot["difference"] or 0)
    flags = []
    if qty < 0:
        flags.append("负库存")
    if diff:
        flags.append("账实差异")
    if reserved and reserved > qty:
        flags.append("超额预留")
    if qty > 0:
        if lot["isolated"]:
            flags.append("隔离")
        if not lot["expiry"]:
            flags.append("缺效期")
        else:
            left = (datetime.fromisoformat(lot["expiry"]).date() - now.astimezone(LOCAL).date()).days
            if left < 0:
                flags.append("过期")
            elif left <= WARN_DAYS:
                flags.append("临期")
    lot["flags"] = flags
    lot["available"] = number(
        Decimal(0) if any(f in flags for f in ("隔离", "缺效期", "过期")) else max(qty - reserved, Decimal(0))
    )
    lot["amount"] = None
    if not lot["money"]:
        lot.pop("rate")
    elif not qty:
        lot["amount"] = "0.00"
    elif lot["rate"] is not None:
        lot["amount"] = str((qty * Decimal(lot["rate"])).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP))
    lot.update(school_info(row, now))
    for field in ("updated", "counted_at"):
        lot[field] = local_time(lot[field])
    for key in ("cursor", "as_of", "gap", "download"):
        del lot[key]
    return lot


def scoped(db, login, args, now):
    school = args.get("school", "")
    values = [login]
    condition = ""
    if school:
        condition = " AND g.school=?"
        values.append(school)
    sources = list(db.execute(SCHOOLS + condition + " ORDER BY s.title,g.school", values))
    options = {}
    for field in ("canteen", "warehouse", "supplier"):
        options[field] = [
            r[0]
            for r in db.execute(
                "SELECT DISTINCT l."
                + field
                + AUTH
                + " JOIN stock_lots l ON l.school=g.school WHERE g.login=?"
                + condition
                + " AND l."
                + field
                + "<>'' ORDER BY l."
                + field,
                values,
            )
        ]
    for field in ("canteen", "warehouse", "supplier", "code", "unit"):
        value = args.get(field, "")
        if value:
            condition += " AND l." + field + "=?"
            values.append(value)
    query = args.get("q", "").strip()
    if len(query) > 120:
        raise BadRequest("搜索词过长")
    if query:
        cols = ("l.food", "l.code", "l.lot", "l.supplier", "s.title", "g.school")
        condition += " AND (" + " OR ".join("instr(lower(" + col + "),lower(?))" for col in cols) + ")"
        values.extend([query] * len(cols))
    issue = args.get("issue", "")
    if issue and issue not in ISSUES:
        raise BadRequest("未知库存状态")
    rows = []
    for item in db.execute(LOTS + condition + " ORDER BY l.updated DESC,l.id DESC", values):
        lot = project(item, now)
        if not lot["flags"] and not Decimal(lot["qty"]) and args.get("empty") != "1":
            continue
        if issue and issue not in lot["flags"]:
            continue
        rows.append(lot)
    return sources, options, rows


def rollup(rows):
    totals = defaultdict(Decimal)
    for r in rows:
        totals[r["unit"]] += Decimal(r["qty"])
    money = all(r["money"] for r in rows)
    count = sum(r["amount"] is None for r in rows)
    value = None if count else format(sum((Decimal(r["amount"]) for r in rows), Decimal(0)), ".2f")
    return dict(
        qtyByUnit={u: number(q) for u, q in sorted(totals.items())},
        money=money,
        amount=value,
        lots=len(rows),
        foods=len({r["code"] for r in rows}),
        schools=len({r["school"] for r in rows}),
        expiring=sum("临期" in r["flags"] for r in rows),
        expired=sum("过期" in r["flags"] for r in rows),
        alerts=sum(bool(r["flags"]) for r in rows),
    )


def grouping(rows, sources, args, now):
    schools = defaultdict(list)
    foods = defaultdict(list)
    for lot in rows:
        schools[lot["school"]].append(lot)
        foods[(lot["code"], lot["unit"])].append(lot)
    by_school = []
    for src in sources:
        lots = schools[src["school"]]
        if not lots and any(
            args.get(k) for k in ("q", "canteen", "warehouse", "supplier", "issue", "code", "unit")
        ):
            continue
        group = {**school_info(src, now), **rollup(lots)}
        if not src["as_of"]:
            group.update(amount=None, lots=None, alerts=None, foods=None, expiring=None, expired=None)
        if not src["money"]:
            group.update(money=False, amount=None)
        by_school.append(group)
    by_school.sort(key=lambda s: (s["sync"] == "已同步", -(s["alerts"] or 0), s["school"]))
    by_food = []
    for (code, unit), lots in foods.items():
        by_food.append(
            dict(
                code=code,
                unit=unit,
                food=lots[0]["food"],
                **rollup(lots),
                incomplete=any(lot["sync"] != "已同步" for lot in lots),
                available=number(sum(Decimal(r["available"]) for r in lots)),
            )
        )
    by_food.sort(key=lambda f: (-f["alerts"], f["food"], f["unit"]))
    return {"schools": by_school, "foods": by_food, "lots": rows, "alerts": [r for r in rows if r["flags"]]}


def paginate(args, length):
    try:
        size = int(args.get("size", "20"))
        page = int(args.get("page", "1"))
    except ValueError:
        raise BadRequest("无效分页") from None
    if size not in (10, 20, 50) or page < 1:
        raise BadRequest("无效分页")
    page = min(page, max(1, (length + size - 1) // size))
    return page, size, (page - 1) * size


def report(db, login, args, *, now=None):
    now = now or datetime.now(UTC)
    view = args.get("view", "schools")
    if view not in VIEWS:
        raise BadRequest("库存视图无效")
    sources, options, rows = scoped(db, login, args, now)
    groups = grouping(rows, sources, args, now)
    selected = groups[view]
    page, size, offset = paginate(args, len(selected))
    summary = rollup(rows)
    if not any(s["as_of"] for s in sources):
        summary = None
    matches = groups["alerts"] if view == "alerts" else rows
    included = {r["school"] for r in matches}
    grants = [s for s in sources if s["school"] in included]
    options["schools"] = [
        dict(r)
        for r in db.execute(
            "SELECT g.school,s.title" + AUTH + "WHERE g.login=? ORDER BY s.title,g.school", (login,)
        )
    ]
    options["issues"] = ISSUES
    return dict(
        login=login,
        options=options,
        summary=summary,
        view=view,
        total=len(selected),
        page=page,
        size=size,
        counts={k: len(v) for k, v in groups.items()},
        rows=selected[offset : offset + size],
        exportable=bool(matches) and all(g["download"] for g in grants),
        exportMoney=all(g["money"] for g in grants),
        sync=[school_info(src, now) for src in sources],
        checked=now.astimezone(LOCAL).strftime("%H:%M:%S"),
    )


def detail(db, login, uid, args):
    row = db.execute(LOTS + " AND l.id=?", (login, uid)).fetchone()
    if not row:
        raise NotFound
    result = project(row, datetime.now(UTC))
    query = " FROM stock_events WHERE school=? AND lot_id=?"
    values = [row["school"], uid]
    result["trend"] = [
        dict(r)
        for r in db.execute("SELECT stamp,balance,seq" + query + " ORDER BY seq DESC LIMIT 30", values)
    ][::-1]
    for point in result["trend"]:
        point["stamp"] = local_time(point["stamp"])
    result["total"] = db.execute("SELECT count(*)" + query, values).fetchone()[0]
    page, size, offset = paginate(args, result["total"])
    result.update(page=page, size=size)
    result["events"] = [
        dict(r)
        for r in db.execute(
            "SELECT seq,kind,ref,stamp,operator,qty,delta,balance,difference"
            + query
            + " ORDER BY seq DESC LIMIT ? OFFSET ?",
            [*values, size, offset],
        )
    ]
    for event in result["events"]:
        event["stamp"] = local_time(event["stamp"])
    return result


def export(db, login, args):
    if args.get("view", "schools") not in VIEWS:
        raise BadRequest("库存视图无效")
    sources, _, rows = scoped(db, login, args, datetime.now(UTC))
    if args.get("view") == "alerts":
        rows = [r for r in rows if r["flags"]]
    included = {r["school"] for r in rows}
    if not rows or any(not s["download"] for s in sources if s["school"] in included):
        raise Forbidden("没有可导出的批次或部分学校未开通导出权限")
    if len(rows) > 50000:
        raise BadRequest("超过五万条，请缩小筛选范围")
    money = all(r["money"] for r in rows)
    output = io.StringIO(newline="")
    writer = csv.writer(output)
    header = [
        "学校编码",
        "学校",
        "食堂",
        "仓库",
        "食材编码",
        "食材",
        "单位",
        "批次",
        "供应商",
        "效期",
        "账存",
        "预留",
        "可用",
        "盘点差异",
        "状态",
        "同步状态",
        "数据截至（北京时间）",
    ]
    writer.writerow(header + (["批次单价（元）", "账存金额（元）"] if money else []))
    for row in rows:
        cells = [
            safe_cell(row[k])
            for k in (
                "school",
                "title",
                "canteen",
                "warehouse",
                "code",
                "food",
                "unit",
                "lot",
                "supplier",
                "expiry",
            )
        ]
        cells.extend(
            [
                row["qty"],
                row["reserved"],
                row["available"],
                row["difference"],
                "、".join(row["flags"]) or "正常",
                row["sync"],
                row["asOf"],
            ]
        )
        if money:
            cells.extend([row["rate"], row["amount"]])
        writer.writerow(cells)
    return output.getvalue().encode("utf-8-sig")
