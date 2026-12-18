"""Queries over school-authorized, immutable count snapshots."""

import calendar
import csv
import io
from collections import defaultdict
from datetime import date, datetime, timedelta
from decimal import Decimal, ROUND_HALF_UP

from werkzeug.exceptions import BadRequest, Forbidden, NotFound

from .inventory import LOCAL, UTC, number
from .ledger import safe_cell
from .stock_report import local_time, paginate, sync_status

VIEWS = ("schools", "history", "analysis", "alerts")
AUTH = """ FROM count_grants g JOIN schools s ON s.code=g.school
         JOIN stock_sources a ON a.school=g.school """
DOCS = """SELECT d.id,d.school,s.title,d.day,d.canteen,d.warehouse,d.ref,d.round,g.money,g.download,g.proof
         FROM count_docs d JOIN count_grants g ON g.school=d.school
         JOIN schools s ON s.code=d.school WHERE g.login=?"""
LINES = """SELECT c.doc,c.seq,c.food,c.unit,c.spec,c.lot,c.code,c.reason,c.legacy,
        CASE WHEN g.money THEN c.rate END rate,e.balance book,e.qty actual,e.difference diff,e.operator,e.stamp,
        n.kind next_kind,n.ref next_ref,n.delta next_delta,n.operator next_operator,n.stamp next_stamp
        FROM count_lines c JOIN count_grants g ON g.school=c.school
        JOIN count_docs d ON d.id=c.doc AND d.school=c.school
        JOIN stock_events e ON e.school=c.school AND e.seq=c.seq
        LEFT JOIN stock_events n ON n.school=c.school AND n.seq=(
          SELECT x.seq FROM stock_events x WHERE x.lot_id=c.lot_id AND x.seq>c.seq
          AND x.kind IN ('盘点','盘点调整') ORDER BY x.seq LIMIT 1)
        WHERE g.login=?"""
NOTES = """SELECT n.id note,n.doc,n.kind,n.operator,n.stamp,n.result FROM count_notes n
         JOIN count_docs d ON d.id=n.doc AND d.school=n.school
         JOIN count_grants g ON g.school=d.school WHERE g.login=?"""


def window(args):
    try:
        start = date.fromisoformat(args["start"]) if args.get("start") else date.min
        end = date.fromisoformat(args["end"]) if args.get("end") else date.max
        if end < start:
            raise ValueError
        return start, end
    except ValueError:
        raise BadRequest("请核对起止日期") from None


def stages(plans, first, last):
    for i, plan in enumerate(plans):
        begin = date.fromisoformat(plan["start"])
        stop = (
            date.fromisoformat(plans[i + 1]["start"]) - timedelta(days=1) if i + 1 < len(plans) else date.max
        )
        if plan["cycle"] == "暂停" or stop < first or begin > last:
            continue
        current = max(first, begin)
        while current <= min(last, stop):
            if plan["cycle"] == "每周":
                due = current + timedelta(days=6 - current.weekday())
                since = due - timedelta(days=6)
            else:
                months = 3 if plan["cycle"] == "每季度" else 1
                month = (current.month - 1) // months * months + 1
                since = current.replace(month=month, day=1)
                final = month + months - 1
                due = current.replace(month=final, day=calendar.monthrange(current.year, final)[1])
            yield plan["cycle"], since, min(due, stop)
            current = due + timedelta(days=1)


def policies(db, login):
    values = defaultdict(list)
    for row in db.execute(
        """SELECT p.* FROM count_plans p JOIN count_grants g ON g.school=p.school
           WHERE g.login=? ORDER BY p.start""",
        (login,),
    ):
        values[row["school"]].append(row)
    return values


def money(value):
    return None if value is None else format(value, ".2f")


def totals(rows):
    if any(not r["money"] for r in rows):
        return {"gain": None, "loss": None, "money": False}
    sums = {}
    for key in ("gain", "loss"):
        sums[key] = None if any(r[key] is None for r in rows) else money(sum(Decimal(r[key]) for r in rows))
    return dict(**sums, money=True)


def project(row, doc, limit, handled):
    r = dict(row)
    r["stamp"] = local_time(r["stamp"])
    delta = Decimal(r["diff"])
    book = Decimal(r["book"])
    r["large"] = bool(delta and abs(delta) * 100 >= abs(book) * limit)
    r["money"] = doc["money"]
    amount = None
    if not r["money"]:
        r.pop("rate")
    elif r["rate"] is not None:
        amount = (abs(delta) * Decimal(r["rate"])).quantize(Decimal(".01"), rounding=ROUND_HALF_UP)
    r["gain"] = money(amount if delta > 0 else Decimal(0)) if r["money"] else None
    r["loss"] = money(amount if delta < 0 else Decimal(0)) if r["money"] else None
    if not delta:
        status = "相符"
    elif r["next_kind"] == "盘点调整":
        status = "已调整"
    elif handled:
        status = "已处理"
    elif r["next_kind"] == "盘点":
        status = "已复盘"
    else:
        status = "待处理"
    r["status"] = status
    r["next_stamp"] = local_time(r["next_stamp"])
    return r


def documents(db, login, condition, params, plans):
    docs = {
        r["id"]: dict(r, lines=[], notes=[], operators=[], complete=False, reviewer="", review="未复核")
        for r in db.execute(DOCS + condition, [login, *params])
    }
    if not docs:
        return []
    for r in db.execute(NOTES + condition + " ORDER BY n.stamp,n.id", [login, *params]):
        doc = docs[r["doc"]]
        doc["notes"].append(dict(r, stamp=local_time(r["stamp"])))
        if r["kind"] == "盘点完成":
            doc["complete"] = True
        if r["kind"] in ("复核通过", "退回复核"):
            doc.update(reviewer=r["operator"], review=r["kind"])
    for doc in docs.values():
        applicable = [p for p in plans[doc["school"]] if p["start"] <= doc["day"]]
        doc["threshold"] = applicable[-1]["threshold"] if applicable else "10"
        doc["handled"] = any(n["kind"] == "差异处理" for n in doc["notes"])
    for r in db.execute(LINES + condition + " ORDER BY c.seq", [login, *params]):
        doc = docs[r["doc"]]
        line = project(r, doc, Decimal(doc["threshold"]), doc["handled"])
        if line["operator"] and line["operator"] not in doc["operators"]:
            doc["operators"].append(line["operator"])
        doc["lines"].append(line)
    for doc in docs.values():
        rows = doc["lines"]
        doc.update(totals(rows))
        doc.update(
            count=len(rows),
            stamp=max(r["stamp"] for r in rows),
            pending=sum(r["status"] == "待处理" for r in rows),
            large=sum(r["large"] for r in rows),
            changed=sum(bool(Decimal(r["diff"])) for r in rows),
            legacy=any(r["legacy"] for r in rows),
        )
    return sorted(docs.values(), key=lambda d: (d["stamp"], d["id"]), reverse=True)


def progress(db, login, sources, plans, start, end, now):
    confirmed = defaultdict(set)
    for row in db.execute(
        """SELECT DISTINCT d.school,d.day FROM count_docs d
         JOIN count_grants g ON g.school=d.school JOIN count_notes n ON n.doc=d.id
         WHERE g.login=? AND n.kind='盘点完成' AND d.day<=?""",
        (login, end.isoformat()),
    ):
        confirmed[row["school"]].add(date.fromisoformat(row["day"]))
    today = now.astimezone(LOCAL).date()
    results = {}
    for src in sources:
        school = src["school"]
        synced = datetime.fromisoformat(src["as_of"]).astimezone(LOCAL).date() if src["as_of"] else None
        tasks = []
        for cycle, since, due in stages(plans[school], start, min(today, end)):
            if any(since <= d <= due for d in confirmed[school]):
                state = "已完成"
            elif src["gap"] or not synced or (due < today and due <= end and synced <= due):
                state = "待核对"
            elif due < today and due <= end:
                state = "已逾期"
            else:
                state = "待盘点"
            tasks.append(dict(cycle=cycle, since=since.isoformat(), due=due.isoformat(), state=state))
        states = {t["state"] for t in tasks}
        status = next((k for k in ("已逾期", "待核对", "待盘点", "已完成") if k in states), "未安排")
        results[school] = dict(
            school=school,
            title=src["title"],
            scheduled=len(tasks),
            done=sum(t["state"] == "已完成" for t in tasks),
            state=status,
            sync=sync_status(src, now),
            periods=tasks,
            asOf=local_time(src["as_of"]),
        )
    return results


def selection(db, login, args, now):
    start, end = window(args)
    school = args.get("school", "")
    plans = policies(db, login)
    sources = list(
        db.execute(
            "SELECT s.title,g.school,g.money,a.as_of,a.gap"
            + AUTH
            + " WHERE g.login=? ORDER BY s.title,s.code",
            (login,),
        )
    )
    options = {"schools": [dict(title=r["title"], school=r["school"]) for r in sources]}
    chosen = [s for s in sources if not school or s["school"] == school]
    tracking = progress(db, login, chosen, plans, start, end, now)
    condition = " AND d.day BETWEEN ? AND ?"
    params = [start.isoformat(), end.isoformat()]
    if school:
        condition += " AND d.school=?"
        params.append(school)
    for field in ("canteen", "warehouse"):
        options[field] = [
            r[0]
            for r in db.execute(
                "SELECT DISTINCT d."
                + field
                + " FROM count_docs d JOIN count_grants g ON g.school=d.school WHERE g.login=?"
                + (" AND d.school=?" if school else "")
                + " ORDER BY d."
                + field,
                [login, school] if school else [login],
            )
        ]
        if args.get(field):
            condition += f" AND d.{field}=?"
            params.append(args[field])
    docs = documents(db, login, condition, params, plans)
    q = args.get("q", "").strip().casefold()
    if len(q) > 120:
        raise BadRequest("搜索词过长")

    def matches(doc):
        if args.get("code") and not any(
            r["code"] == args["code"] and r["unit"] == args.get("unit") and Decimal(r["diff"])
            for r in doc["lines"]
        ):
            return False
        if not q:
            return True
        terms = [doc["title"], doc["ref"], doc["school"], doc["reviewer"], *doc["operators"]]
        return any(q in v.casefold() for v in terms) or any(
            q in line[k].casefold() for line in doc["lines"] for k in ("food", "lot", "code")
        )

    docs = [d for d in docs if matches(d)]
    return docs, tracking, options


def public_doc(d):
    return {k: v for k, v in d.items() if k not in ("lines", "notes", "download", "proof")}


def group(docs, tracking, args):
    schools = defaultdict(list)
    buckets = defaultdict(list)
    alerts = []
    by_school = []
    for d in docs:
        schools[d["school"]].append(d)
        for line in d["lines"]:
            if Decimal(line["diff"]):
                buckets[line["code"], line["unit"]].append((d, line))
        reasons = []
        if d["pending"]:
            reasons.append(f"{d['pending']} 行待处理")
        if d["large"]:
            reasons.append(f"{d['large']} 行差异较大")
        if d["review"] == "退回复核":
            reasons.append("退回复核")
        if reasons:
            alerts.append(
                dict(
                    id=d["id"],
                    school=d["school"],
                    title=d["title"],
                    ref=d["ref"],
                    warehouse=d["warehouse"],
                    day=d["day"],
                    reason=" · ".join(reasons),
                )
            )
    specific = any(args.get(k) for k in ("q", "warehouse", "canteen", "code"))
    for school, item in tracking.items():
        history = schools[school]
        if specific and not history:
            continue
        for t in item["periods"]:
            if not specific and t["state"] == "已逾期":
                alerts.append(
                    dict(school=school, title=item["title"], day=t["due"], reason="逾期未盘点", period=t)
                )
        by_school.append(
            dict(
                **item,
                **totals(history),
                last=history[0]["stamp"] if history else None,
                count=len(history),
                pending=sum(d["pending"] for d in history),
            )
        )
    by_school.sort(key=lambda s: (s["state"] != "已逾期", -s["pending"], s["title"]))
    analysis = []
    for (code, unit), pairs in buckets.items():
        lines = [r for _, r in pairs]
        analysis.append(
            dict(
                code=code,
                food=lines[0]["food"],
                unit=unit,
                schools=len({d["school"] for d, _ in pairs}),
                documents=len({d["id"] for d, _ in pairs}),
                positive=number(sum((max(Decimal(r["diff"]), Decimal(0)) for r in lines), Decimal(0))),
                negative=number(sum((max(-Decimal(r["diff"]), Decimal(0)) for r in lines), Decimal(0))),
                pending=sum(r["status"] == "待处理" for r in lines),
                **totals(lines),
            )
        )
    analysis.sort(key=lambda x: (-x["pending"], x["food"]))
    return dict(schools=by_school, history=[public_doc(d) for d in docs], analysis=analysis, alerts=alerts)


def report(db, login, args, *, now=None):
    now = now or datetime.now(UTC)
    view = args.get("view", "schools")
    if view not in VIEWS:
        raise BadRequest("盘点视图无效")
    docs, tracking, options = selection(db, login, args, now)
    groups = group(docs, tracking, args)
    rows = groups[view]
    page, size, offset = paginate(args, len(rows))
    scheduled = sum(bool(r["scheduled"]) for r in tracking.values())
    done = sum(r["state"] == "已完成" for r in tracking.values())
    unknown = sum(r["state"] == "待核对" for r in tracking.values())
    summary = dict(
        scheduled=scheduled,
        done=done,
        unknown=unknown,
        remaining=scheduled - done - unknown,
        percent=round(100 * done / scheduled, 1) if scheduled and not unknown else None,
        **totals(docs),
    )
    return dict(
        login=login,
        summary=summary,
        options=options,
        view=view,
        page=page,
        size=size,
        total=len(rows),
        rows=rows[offset : offset + size],
        counts={k: len(v) for k, v in groups.items()},
        exportable=bool(docs) and all(d["download"] for d in docs),
        exportMoney=all(d["money"] for d in docs),
    )


def schedules(db, login):
    return [
        dict(row)
        for row in db.execute(
            """SELECT s.title,g.school,p.start,p.cycle,p.threshold
            FROM count_grants g JOIN schools s ON s.code=g.school
            LEFT JOIN count_plans p ON g.school=p.school WHERE g.login=? ORDER BY s.title,g.school,p.start DESC""",
            (login,),
        )
    ]


def detail(db, login, uid):
    docs = documents(db, login, " AND d.id=?", [uid], policies(db, login))
    if not docs:
        raise NotFound
    doc = docs[0]
    if doc["proof"]:
        doc["files"] = [
            dict(r)
            for r in db.execute(
                """SELECT f.id,f.title,n.kind FROM count_files f
                   JOIN count_notes n ON n.id=f.note WHERE n.doc=? ORDER BY f.id""",
                (uid,),
            )
        ]
    return doc


def evidence(db, login, uid, file_id):
    row = db.execute(
        """SELECT f.mime,f.content FROM count_files f JOIN count_notes n ON n.id=f.note
            JOIN count_docs d ON d.id=n.doc AND d.school=n.school JOIN count_grants g ON g.school=n.school
            WHERE g.login=? AND g.proof=1 AND n.doc=? AND f.id=?""",
        (login, uid, file_id),
    ).fetchone()
    if not row:
        raise NotFound
    return row


def export(db, login, args):
    docs, _, _ = selection(db, login, args, datetime.now(UTC))
    if not docs or any(not d["download"] for d in docs):
        raise Forbidden("无可导出记录或部分学校未授权导出")
    if sum(d["count"] for d in docs) > 50000:
        raise BadRequest("超过五万行，请缩小查询范围")
    priced = all(d["money"] for d in docs)
    buf = io.StringIO(newline="")
    writer = csv.writer(buf)
    writer.writerow(
        [
            "学校编码",
            "学校",
            "食堂",
            "仓库",
            "盘点单号",
            "轮次",
            "盘点时间",
            "盘点人",
            "复核人",
            "复核状态",
            "食材编码",
            "食材名称",
            "规格",
            "批次",
            "单位",
            "账存",
            "实盘",
            "差异",
            "原因",
            "处理状态",
            "后续单号",
            "处理结果",
        ]
        + (["单价（元）", "盘盈（元）", "盘亏（元）"] if priced else [])
    )
    for d in docs:
        for r in d["lines"]:
            row = [safe_cell(d[k]) for k in ("school", "title", "canteen", "warehouse", "ref", "round")]
            row.extend(
                safe_cell(v)
                for v in [
                    r["stamp"],
                    r["operator"],
                    d["reviewer"],
                    d["review"],
                    r["code"],
                    r["food"],
                    r["spec"],
                    r["lot"],
                    r["unit"],
                ]
            )
            row.extend(
                [
                    r["book"],
                    r["actual"],
                    r["diff"],
                    safe_cell(r["reason"]),
                    r["status"],
                    safe_cell(r["next_ref"]),
                    safe_cell("；".join(n["result"] for n in d["notes"] if n["kind"] == "差异处理")),
                ]
            )
            if priced:
                row.extend([r["rate"], r["gain"], r["loss"]])
            writer.writerow(row)
    return buf.getvalue().encode("utf-8-sig")
