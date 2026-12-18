"""Read-only, school-scoped projections. Loss rates use the same scope for both values."""

import csv
import io
from bisect import bisect_left, bisect_right
from collections import defaultdict
from datetime import date, datetime
from decimal import Decimal, ROUND_HALF_UP

from werkzeug.exceptions import BadRequest, Forbidden, NotFound

from . import losses
from .count_report import window
from .inventory import LOCAL, UTC, number
from .ledger import safe_cell
from .stock_report import local_time, paginate, sync_status

VIEWS = ("records", "schools", "foods", "alerts")
AUTH = """ FROM loss_grants g JOIN schools s ON s.code=g.school
         JOIN stock_sources a ON a.school=g.school """
ACTIVITY = (
    AUTH
    + """ JOIN loss_lines l ON l.school=g.school
          JOIN stock_events e ON e.school=l.school AND e.seq=l.seq
          JOIN stock_lots b ON b.id=e.lot_id AND b.school=l.school """
)
FIELDS = """SELECT s.title,g.school,g.money,g.download,g.proof,l.doc,l.day,l.category,l.spec,l.reason,l.remarks,
          l.method,l.legacy,e.seq,e.ref,e.kind,e.stamp,e.operator,e.delta,e.balance,b.canteen,b.warehouse,b.code,
          b.food,b.unit,b.lot,CASE WHEN g.money THEN l.rate END rate"""
LINKS = """ LEFT JOIN stock_events receipt ON receipt.school=l.school AND receipt.seq=l.receipt
          LEFT JOIN stock_events issue ON issue.school=l.school AND issue.seq=l.issue
          LEFT JOIN stock_events counted ON counted.school=l.school AND counted.seq=l.count_seq """
TRACE = FIELDS + ",receipt.ref receipt,issue.ref issue,counted.ref count_ref" + ACTIVITY + LINKS
ALERTS = ("高损耗", "频繁损耗", "原因缺失", "库存待核对", "退回补充")


def policies(db, login):
    return [
        dict(r)
        for r in db.execute(
            """SELECT p.*,s.title FROM loss_rules p
        JOIN loss_grants g ON g.school=p.school JOIN schools s ON s.code=p.school
        WHERE g.login=? ORDER BY p.school,p.category,p.start DESC""",
            (login,),
        )
    ]


def warnings(db, login, rows):
    """Evaluate against preceding documents even when a filter hides the earlier losses."""
    if not rows:
        return
    rules = defaultdict(list)
    longest = losses.DEFAULT["days"]
    for rule in policies(db, login):
        rules[rule["school"], rule["category"]].append(rule)
        longest = max(longest, rule["days"])
    earliest = min(r["day"] for r in rows)
    latest = max(r["day"] for r in rows)
    start = max(1, date.fromisoformat(earliest).toordinal() - longest + 1)
    history = defaultdict(list)
    for r in db.execute(
        """SELECT DISTINCT g.school,b.code,l.day,l.doc"""
        + ACTIVITY
        + """WHERE g.login=? AND l.doc IS NOT NULL AND l.day BETWEEN ? AND ?
               ORDER BY l.day,l.doc""",
        (login, date.fromordinal(start).isoformat(), latest),
    ):
        history[r["school"], r["code"]].append((date.fromisoformat(r["day"]).toordinal(), r["doc"]))
    for r in rows:
        rule = next(
            (p for key in (r["category"], "*") for p in rules[r["school"], key] if p["start"] <= r["day"]),
            losses.DEFAULT,
        )
        day = date.fromisoformat(r["day"]).toordinal()
        series = history[r["school"], r["code"]]
        count = bisect_right(series, (day, r["doc"])) - bisect_left(series, (day - rule["days"] + 1, 0))
        flags = []
        before = Decimal(r["before"])
        if before <= 0 or Decimal(r["balance"]) < 0:
            flags.append("库存待核对")
        if before > 0 and Decimal(r["qty"]) * 100 >= before * Decimal(rule["threshold"]):
            flags.append("高损耗")
        if count >= rule["frequency"]:
            flags.append("频繁损耗")
        if not r["reason"] or (r["reason"] == "其他" and not r["remarks"]):
            flags.append("原因缺失")
        r.update(
            flags=flags,
            times=count,
            days=rule["days"],
            frequency=rule["frequency"],
            threshold=rule["threshold"],
        )


def value(row):
    if row["rate"] is None:
        return None
    return str(
        (abs(Decimal(row["delta"])) * Decimal(row["rate"])).quantize(Decimal(".01"), rounding=ROUND_HALF_UP)
    )


def project(row):
    data = dict(row)
    data.update(
        amount=value(row),
        qty=number(abs(Decimal(row["delta"]))),
        before=number(Decimal(row["balance"]) - Decimal(row["delta"])),
        stamp=local_time(row["stamp"]),
    )
    if not row["money"]:
        data.pop("rate")
    return data


def sums(rows):
    visible = all(r["money"] for r in rows)
    priced = visible and all(r["amount"] is not None for r in rows)
    return dict(
        money=visible, amount=format(sum(Decimal(r["amount"]) for r in rows), ".2f") if priced else None
    )


def cost_ratio(loss, used, ready, filtered):
    if filtered:
        return None, "仅按日期、学校、食堂、仓库和类别计算"
    if not ready:
        return None, "同步待核对"
    if not loss["money"] or not all(r["money"] for r in used):
        return None, "金额未授权"
    if not used:
        return None, "缺少正常耗用"
    consumption = sums(used)["amount"]
    if loss["amount"] is None or consumption is None:
        return None, "缺少历史单价"
    amount = Decimal(loss["amount"])
    total = amount + Decimal(consumption)
    if total <= 0:
        return None, "分母为零"
    return str((amount * 100 / total).quantize(Decimal(".01"), rounding=ROUND_HALF_UP)), ""


def annotate(db, login, rows):
    reviews = {}
    if not rows:
        return
    for row in db.execute(
        """SELECT n.doc,n.kind,n.operator FROM loss_notes n JOIN loss_grants g ON g.school=n.school
        WHERE g.login=? AND n.kind IN ('审核通过','退回补充') ORDER BY n.stamp,n.id""",
        (login,),
    ):
        reviews[row["doc"]] = (row["kind"], row["operator"])
    warnings(db, login, rows)
    for row in rows:
        row["review"], row["reviewer"] = reviews.get(row["doc"], ("未见审核记录", ""))
        if row["review"] == "退回补充":
            row["flags"].append("退回补充")


def select(db, login, args, now, *, include_links=False):
    start, end = window(args)
    if args.get("view", "records") not in VIEWS or args.get("alert") and args["alert"] not in ALERTS:
        raise BadRequest("未知视图或异常类型")
    sources = list(
        db.execute(
            "SELECT g.school,s.title,g.money,a.as_of,a.gap"
            + AUTH
            + " WHERE g.login=? ORDER BY s.title,g.school",
            (login,),
        )
    )
    options = {
        "schools": [dict(school=s["school"], title=s["title"]) for s in sources],
        "reason": [*losses.REASONS, "未填写"],
        "alert": ALERTS,
    }
    sql = " WHERE g.login=?"
    params = [login]
    if args.get("school"):
        sql += " AND g.school=?"
        params.append(args["school"])
    for key, field in (("canteen", "b.canteen"), ("warehouse", "b.warehouse"), ("category", "l.category")):
        options[key] = [
            r[0]
            for r in db.execute(f"SELECT DISTINCT {field}" + ACTIVITY + sql + f" ORDER BY {field}", params)
        ]
    for key, field in (("canteen", "b.canteen"), ("warehouse", "b.warehouse"), ("category", "l.category")):
        if args.get(key):
            sql += f" AND {field}=?"
            params.append(args[key])
    sql += " AND l.day BETWEEN ? AND ? ORDER BY e.stamp DESC,e.seq DESC"
    params.extend([start.isoformat(), end.isoformat()])
    q = args.get("q", "").strip().casefold()
    if len(q) > 120:
        raise BadRequest("搜索词过长")
    rows = []
    used = defaultdict(list)
    for r in db.execute((TRACE if include_links else FIELDS + ACTIVITY) + sql, params):
        if r["doc"] is None:
            used[r["school"]].append(dict(money=r["money"], amount=value(r)))
            continue
        if q and not any(
            q in r[k].casefold() for k in ("school", "title", "ref", "operator", "food", "code", "lot")
        ):
            continue
        if args.get("reason") and (r["reason"] or "未填写") != args["reason"]:
            continue
        if any(args.get(k) and r[k] != args[k] for k in ("code", "unit")):
            continue
        rows.append(project(r))
    annotate(db, login, rows)
    if args.get("alert"):
        rows = [r for r in rows if args["alert"] in r["flags"]]
    by_school = defaultdict(list)
    for r in rows:
        by_school[r["school"]].append(r)
    schools = []
    consumption = []
    sliced = bool(q or any(args.get(k) for k in ("reason", "alert", "code", "unit")))
    ready = True
    for s in sources:
        school = s["school"]
        if args.get("school") and args["school"] != school:
            continue
        lines = by_school[school]
        if not lines and (
            sliced or any(args.get(k) for k in ("category", "warehouse", "canteen")) and not used[school]
        ):
            continue
        state = sync_status(s, now)
        reported = datetime.fromisoformat(s["as_of"]).astimezone(LOCAL).date() if s["as_of"] else None
        complete = bool(not s["gap"] and reported and (state == "已同步" or reported > end))
        money = sums(lines)
        if not s["money"]:
            money.update(money=False, amount=None)
        rate, why = cost_ratio(money, used[school], complete, sliced)
        if not complete and not lines:
            money["amount"] = None
        ready = ready and complete and bool(used[school])
        consumption.extend(used[school])
        schools.append(
            dict(
                school=school,
                title=s["title"],
                sync=state,
                asOf=local_time(s["as_of"]),
                docs=len({line["doc"] for line in lines}),
                foods=len({line["code"] for line in lines}),
                alerts=len({line["doc"] for line in lines if line["flags"]}),
                rate=rate,
                why=why,
                rank=None,
                **money,
            )
        )
    schools.sort(key=lambda r: (r["rate"] is None, -Decimal(r["rate"] or 0), r["school"]))
    for i, r in enumerate(schools):
        if r["rate"] is not None:
            r["rank"] = schools[i - 1]["rank"] if i and r["rate"] == schools[i - 1]["rate"] else i + 1
    money = sums(rows)
    rate, why = cost_ratio(money, consumption, ready, sliced)
    if not sliced and any(s["why"] == "缺少正常耗用" for s in schools):
        why = "部分学校缺少正常耗用"
    summary = dict(
        **money,
        schools=len(by_school),
        docs=len({line["doc"] for line in rows}),
        foods=len({line["code"] for line in rows}),
        alerts=len({line["doc"] for line in rows if line["flags"]}),
        rate=rate,
        why=why,
        unconfirmed=sum(s["sync"] != "已同步" for s in schools),
    )
    return rows, schools, summary, options


def group(rows, schools):
    docs = defaultdict(list)
    groups = defaultdict(list)
    for r in rows:
        docs[r["doc"]].append(r)
        groups[r["category"], r["code"], r["unit"], r["reason"]].append(r)
    records = []
    for lines in docs.values():
        first = lines[0]
        record = {
            k: first[k]
            for k in ("doc", "ref", "stamp", "title", "school", "warehouse", "canteen", "review", "reviewer")
        }
        record.update(
            sums(lines),
            count=len(lines),
            legacy=any(r["legacy"] for r in lines),
            reasons=list(dict.fromkeys(r["reason"] or "未填写" for r in lines)),
            flags=list(dict.fromkeys(f for r in lines for f in r["flags"])),
        )
        records.append(record)
    foods = []
    for (category, code, unit, reason), lines in groups.items():
        foods.append(
            dict(
                category=category,
                code=code,
                food=lines[0]["food"],
                unit=unit,
                reason=reason or "未填写",
                schools=len({r["school"] for r in lines}),
                docs=len({r["doc"] for r in lines}),
                qty=number(sum(Decimal(r["qty"]) for r in lines)),
                **sums(lines),
            )
        )
    foods.sort(key=lambda r: (-r["docs"], r["food"], r["category"]))
    return dict(records=records, schools=schools, foods=foods, alerts=[r for r in records if r["flags"]])


def report(db, login, args, *, now=None):
    view = args.get("view", "records")
    rows, schools, summary, options = select(db, login, args, now or datetime.now(UTC))
    groups = group(rows, schools)
    if view == "alerts":
        rows = [r for r in rows if r["flags"]]
        groups["alerts"] = group(rows, [])["records"]
    results = groups[view]
    page, size, offset = paginate(args, len(results))
    return dict(
        login=login,
        summary=summary,
        options=options,
        view=view,
        page=page,
        size=size,
        total=len(results),
        rows=results[offset : offset + size],
        counts={k: len(v) for k, v in groups.items()},
        exportable=bool(rows) and all(r["download"] for r in rows),
        exportMoney=all(r["money"] for r in rows),
    )


def detail(db, login, uid):
    records = list(
        db.execute(
            TRACE + " WHERE g.login=? AND l.doc=? ORDER BY e.seq",
            (login, uid),
        )
    )
    if not records:
        raise NotFound
    lines = [project(r) for r in records]
    annotate(db, login, lines)
    first = lines[0]
    doc = group(lines, [])["records"][0]
    doc["lines"] = lines
    doc["notes"] = [
        dict(n, stamp=local_time(n["stamp"]))
        for n in db.execute(
            "SELECT kind,stamp,operator,result FROM loss_notes WHERE doc=? AND school=? ORDER BY stamp,id",
            (uid, first["school"]),
        )
    ]
    doc["proof"] = first["proof"]
    if first["proof"]:
        doc["files"] = [
            dict(r)
            for r in db.execute(
                """SELECT f.id,f.title,f.mime,n.kind FROM loss_files f
            JOIN loss_notes n ON n.id=f.note WHERE n.doc=? AND n.school=? ORDER BY f.id""",
                (uid, first["school"]),
            )
        ]
    return doc


def evidence(db, login, uid, file_id):
    row = db.execute(
        """SELECT f.mime,f.content FROM loss_files f JOIN loss_notes n ON n.id=f.note
            JOIN loss_docs d ON d.id=n.doc AND d.school=n.school JOIN loss_grants g ON g.school=n.school
            WHERE g.login=? AND g.proof=1 AND n.doc=? AND f.id=?""",
        (login, uid, file_id),
    ).fetchone()
    if not row:
        raise NotFound
    return row


def export(db, login, args):
    rows, _, _, _ = select(db, login, args, datetime.now(UTC), include_links=True)
    if args.get("view") == "alerts":
        rows = [r for r in rows if r["flags"]]
    if not rows or any(not r["download"] for r in rows):
        raise Forbidden("当前无可导出明细或部分学校未授权导出")
    if len(rows) > 50000:
        raise BadRequest("超过五万行，请缩小导出范围")
    money = all(r["money"] for r in rows)
    buf = io.StringIO(newline="")
    writer = csv.writer(buf)
    writer.writerow(
        [
            "学校编码",
            "学校",
            "食堂",
            "仓库",
            "损耗单号",
            "时间",
            "经办人",
            "审核人",
            "审核状态",
            "食材类别",
            "食材编码",
            "食材名称",
            "规格",
            "批次",
            "单位",
            "损耗数量",
            "变动前",
            "变动后",
            "损耗原因",
            "说明",
            "处理方式",
            "入库单号",
            "出库单号",
            "盘点单号",
            "异常",
        ]
        + (["单价（元）", "损耗金额（元）"] if money else [])
    )
    for r in rows:
        values = [
            safe_cell(r[k])
            for k in (
                "school",
                "title",
                "canteen",
                "warehouse",
                "ref",
                "stamp",
                "operator",
                "reviewer",
                "review",
                "category",
                "code",
                "food",
                "spec",
                "lot",
                "unit",
            )
        ]
        values.extend(
            [
                r["qty"],
                r["before"],
                r["balance"],
                r["reason"] or "未填写",
                safe_cell(r["remarks"]),
                safe_cell(r["method"]),
                safe_cell(r["receipt"]),
                safe_cell(r["issue"]),
                safe_cell(r["count_ref"]),
                "、".join(r["flags"]),
            ]
        )
        if money:
            values.extend([r["rate"], r["amount"]])
        writer.writerow(values)
    return buf.getvalue().encode("utf-8-sig")
