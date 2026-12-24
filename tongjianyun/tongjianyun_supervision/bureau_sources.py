"""Specialized safety registers. Preserve both source lines and the service duty key."""

import json
from calendar import monthrange
from collections import defaultdict
from datetime import timedelta
from decimal import Decimal, InvalidOperation

import frappe
from frappe.utils import getdate, now_datetime
from tongjianyun.canteen_ops import common as c
from tongjianyun.tongjianyun_supervision import (
    fund_sources as src,
    ledger_sources as ledger,
    regional_ledgers,
    school_ledgers as school,
    workforce,
)

TITLES = {
    "samples": "留样记录表",
    "clean": "洗消间消毒记录表",
    "checks": "从业人员晨午检记录表",
    "training": "安全培训记录表",
    "additives": "食品添加剂使用记录表",
    "waste": "餐厨废弃物处理记录表",
    "oil": "废油脂处理记录表",
    "daily": "日管控记录表",
    "weekly": "周排查记录表",
    "monthly": "月调度记录表",
}
FORMS = {
    "clean": "清洗消毒",
    "additives": "食品添加剂使用",
    "waste": "餐厨废弃物处理",
    "oil": "废油脂处理",
}
SAFETY = {"daily": "日管控", "weekly": "周排查", "monthly": "月调度"}
PERSONAL = {"checks", "training"}
MAP = {
    v: k
    for k, v in {
        **FORMS,
        **SAFETY,
        "samples": ledger.SAMPLE,
        "training": "安全培训",
    }.items()
}
MAP.update({p: "checks" for p in workforce.PERIODS})
HEADERS = {
    "samples": [
        "餐次",
        "菜品",
        "留样量（克）",
        "留样时间",
        "存放位置",
        "留样人",
        "保留至",
        "处置时间",
        "处置说明",
    ],
    "checks": ["人员", "岗位", "时段", "检查结果", "异常处理", "登记人"],
    "training": [
        "人员",
        "岗位",
        "培训主题",
        "培训单位或讲师",
        "学时",
        "考核结果",
        "凭证",
    ],
    **{k: [*school.FORMS[v], "未发生或异常说明"] for k, v in FORMS.items()},
    **{
        k: [
            "检查项目",
            "结果",
            "事实及处置",
            "检查结论或会议决定",
            "确认人",
            "整改责任人",
            "整改期限",
        ]
        for k in SAFETY
    },
}
SOURCES = {
    "samples": (
        c.SAMPLE,
        "meal_date",
        "meal_type dish external_dish weight sampled_at storage_location operator dispose_after disposed_at disposal_note photo",
    ),
    "checks": (
        workforce.CHECK,
        "check_date",
        "employee period outcome handling modified_by",
    ),
    "training": (
        c.TRAINING,
        "training_date",
        "employee designation topic trainer hours result evidence",
    ),
    **{
        k: (
            school.DT,
            "service_date",
            "details no_activity exception evidence history reporter kind reported_at",
        )
        for k in FORMS
    },
    **{
        k: (
            ledger.CHECK,
            "service_date",
            "summary assigned_to due_date signed_by finding period",
        )
        for k in SAFETY
    },
}


def requires(s, k):
    return (
        "bureau" in s["rights"]
        and "ledgers" in s["rights"]
        and (k not in PERSONAL or "workers" in s["rights"])
    )


def period_slots(records, q):
    # Only closed weeks/months wholly covered by this query can be assessed.
    slots = {}
    for r in records:
        if r["kind"] != "日管控" or not r["required"]:
            continue
        day = getdate(r["date"])
        start = day - timedelta(days=day.weekday())
        for k, a, b in (
            ("weekly", start, start + timedelta(days=6)),
            (
                "monthly",
                day.replace(day=1),
                day.replace(day=monthrange(day.year, day.month)[1]),
            ),
        ):
            if q.start <= a and b <= q.end and b < q.now:
                slots[r["company"], r["site"], k, a, b] = False
    for r in records:
        k = MAP.get(r["kind"])
        if k not in ("weekly", "monthly"):
            continue
        day = getdate(r["date"])
        first = (
            day - timedelta(days=day.weekday()) if k == "weekly" else day.replace(day=1)
        )
        last = (
            first + timedelta(days=6)
            if k == "weekly"
            else day.replace(day=monthrange(day.year, day.month)[1])
        )
        key = r["company"], r["site"], k, first, last
        if key in slots:
            slots[key] = True
            r["period_key"] = school.digest(*key)
            r["required"] = True
            r["status"] = "已填"
    return slots


def _source_records(records, refs, selected):
    ids = defaultdict(set)
    for r in records:
        if r["filled"]:
            ids[MAP[r["kind"]]].update(refs.get(r["id"], []))
    docs = {}
    for key, keys in ids.items():
        dt, stamp, fields = SOURCES[key]
        filters = {"company": ["in", list(selected)]}
        if dt not in (school.DT, workforce.CHECK):
            filters["docstatus"] = 1
        for d in src.indexed(
            dt,
            filters,
            "name",
            keys,
            f"name company canteen modified creation {stamp} {fields}",
        ):
            if d.company in selected and d.canteen in selected[d.company]["sites"]:
                docs[key, d.name] = d
    return docs


def _labels(docs, selected):
    staff = {d.employee for d in docs.values() if d.employee}
    employees = {
        (e.company, e.name): e
        for e in src.indexed(
            "Employee",
            {"company": ["in", list(selected)]},
            "name",
            staff,
            "name company employee_name designation",
        )
    }
    users = {
        d.get(f)
        for d in docs.values()
        for f in ("operator", "signed_by", "assigned_to", "modified_by", "reporter")
        if d.get(f)
    }
    labels = {
        r.name: r.full_name
        for r in src.indexed("User", {}, "name", users, "name full_name")
    }
    dishes = {
        r.name: r.item_name
        for r in src.indexed(
            "BOM",
            {},
            "name",
            {d.dish for d in docs.values() if d.dish},
            "name item_name",
        )
    }
    checks = src.children(
        ledger.CHECK,
        "Tongjianyun Safety Check Item",
        {d.name for d in docs.values() if d.period in SAFETY.values()},
        "idx control result observation",
        "checks",
    )
    return employees, labels, dishes, checks


def _lines(k, d, lookup, now):
    employees, labels, dishes, checks = lookup

    def user(key):
        return labels.get(key) or ("已登记" if key else "")

    if k in PERSONAL:
        person = employees.get((d.company, d.employee))
        who = person.employee_name if person else "人员归属待核对"
        job = d.designation or (person.designation if person else "")
        if k == "checks":
            yield [who, job, d.period, d.outcome, d.handling, user(d.modified_by)], []
        else:
            yield (
                [
                    who,
                    job,
                    d.topic,
                    d.trainer,
                    d.hours,
                    d.result,
                    "已登记" if d.evidence else "未登记",
                ],
                [],
            )
    elif k == "samples":
        flags = []
        if not d.photo:
            flags.append("缺照片")
        if d.dispose_after and not d.disposed_at and str(d.dispose_after) < str(now):
            flags.append("逾期未处置")
        if d.disposed_at and d.dispose_after and d.disposed_at < d.dispose_after:
            flags.append("提前处置待核对")
        if not d.weight or d.weight <= 0:
            flags.append("留样量待核对")
        yield (
            [
                d.meal_type,
                d.external_dish or dishes.get(d.dish) or d.dish,
                d.weight,
                d.sampled_at,
                d.storage_location,
                user(d.operator),
                d.dispose_after,
                d.disposed_at,
                d.disposal_note,
            ],
            flags,
        )
    elif k in FORMS:
        data = json.loads(d.details)
        if d.no_activity:
            yield (
                [
                    *[""] * len(school.FORMS[d.kind]),
                    "未发生 · " + data.get("reason", ""),
                ],
                [],
            )
        else:
            for entry in data["entries"]:
                flags = []
                if k == "clean" and entry[4] == "异常":
                    flags.append("消毒检查异常")
                if k == "additives":
                    try:
                        n = Decimal(str(entry[4]))
                        if not n.is_finite() or n <= 0:
                            flags.append("用量待核对")
                    except InvalidOperation:
                        flags.append("用量待核对")
                yield [*entry, d.exception], flags
    else:
        for line in sorted(
            checks.get(d.name) or [frappe._dict()], key=lambda v: v.idx or 0
        ):
            yield (
                [
                    line.control,
                    line.result,
                    line.observation,
                    d.summary,
                    user(d.signed_by),
                    user(d.assigned_to),
                    d.due_date,
                ],
                ["检查异常"] if line.result == "异常" else [],
            )


def _missing(s, site, k, day, key, values, flag):
    return dict(
        id=key,
        duty=key,
        kind=k,
        company=s["id"],
        school=s["title"],
        site=site,
        canteen=s["sites"][site],
        date=str(day),
        values=values,
        required=True,
        filled=False,
        status=flag,
        flags=[flag] if flag == "缺报" else [],
        source="",
        task="",
        progress="",
        photo=False,
        proof=False,
        modified="",
        history=[],
        owner="",
    )


def _staff_scope(q, selected, now):
    companies = [co for co, s in selected.items() if requires(s, "checks")]
    if not companies or not q.start <= now.date() <= q.end:
        return {}
    roster = workforce._register(companies, now)
    reg = {}
    for site, worker in roster.get("members", {}):
        if q.site and q.site != site:
            continue
        e = roster["employees"][worker]
        s = selected.get(e.company)
        if not s or site not in s["sites"] or not requires(s, "checks"):
            continue
        for period in workforce.PERIODS:
            if workforce._due(roster["windows"].get((site, worker), []), period, now):
                reg[e.company, site, worker, period] = e
    return reg


def _compare_additives(rows):
    # Grams per recorded use are not a legal limit; do not compare unrelated dishes.
    from statistics import median

    batches = defaultdict(list)
    for r in rows:
        if (
            r["kind"] == "additives"
            and r["filled"]
            and r["values"][4]
            and "用量待核对" not in r["flags"]
        ):
            batches[r["company"], r["site"], r["values"][1], r["values"][3]].append(r)
    for group in batches.values():
        if len(group) < 3:
            continue
        mid = median(Decimal(x["values"][4]) for x in group)
        for r in group:
            if Decimal(r["values"][4]) > 2 * mid:
                r["flags"].append("单次用量超同菜中位数两倍，核对批量")


def collect(q, selected, sites):
    restricted = {
        co: dict(s, rights=s["rights"] & {"ledgers", "workers"})
        for co, s in selected.items()
    }
    refs = {}
    raw, notes = ledger.collect(q, restricted, sites, q.now, report_refs=refs)
    raw = [
        r
        for r in raw
        if r["kind"] in MAP
        and requires(selected[r["company"]], MAP[r["kind"]])
        and (
            not q.kind
            or MAP[r["kind"]] == q.kind
            or (q.kind in ("weekly", "monthly") and MAP[r["kind"]] == "daily")
        )
    ]
    records = regional_ledgers._enrich(raw, selected, q.now)
    slots = period_slots(records, q)
    docs = _source_records(records, refs, selected)
    look = _labels(docs, selected)
    tasks = {r["task"] for r in records if r["task"]} | {
        r["relation"] for r in records if r["kind"] in SAFETY.values() and r["relation"]
    }
    findings = {
        r.name: r
        for r in src.indexed(
            c.FINDING,
            dict(company=["in", list(selected)], docstatus=["<", 2]),
            "name",
            tasks,
            "name company canteen progress due_date evidence source_type source modified",
        )
    }
    rows = []
    now = now_datetime()
    expected = _staff_scope(q, selected, now) if q.kind in ("", "checks") else {}
    for r in records:
        k = MAP[r["kind"]]
        co, site = r["company"], r["site"]
        s = selected[co]
        if not r["filled"]:
            blank = [""] * len(HEADERS[k])
            if k == "samples":
                blank[0] = r["slot"]
            miss = _missing(s, site, k, r["date"], r["id"], blank, r["status"])
            f = findings.get(r["task"])
            miss.update(
                flags=r["flags"],
                progress=r["progress"],
                task=r["task"],
                proof=bool(f and f.company == co and f.canteen == site and f.evidence),
            )
            rows.append(miss)
            continue
        for name in refs.get(r["id"], []):
            doc = docs.get((k, name))
            stamp = SOURCES[k][1]
            c.permission(
                doc
                and doc.company == co
                and doc.canteen == site
                and str(doc.get(stamp)) == r["date"]
            )
            is_check = (
                k == "checks"
                and getdate(doc.check_date) == now.date()
                and expected.pop((co, site, doc.employee, doc.period), None)
            )
            required = bool(r["required"] or is_check)
            f = findings.get(doc.finding if k in SAFETY and doc.finding else r["task"])
            if f and (
                f.company != co
                or f.canteen != site
                or (
                    f.name != r["task"]
                    and (f.source_type != ledger.CHECK or f.source != name)
                )
            ):
                f = None
            for i, (line, extra) in enumerate(_lines(k, doc, look, now)):
                flags = set(r["flags"]) - {"迟填"}
                if k == "samples":
                    flags -= {"缺照片", "逾期未处置"}
                if k in SAFETY:
                    flags.discard("检查异常")
                if getdate(doc.reported_at or doc.creation) > getdate(r["date"]):
                    flags.add("迟填")
                if (
                    f
                    and f.progress != "已销项"
                    and f.due_date
                    and getdate(f.due_date) < q.now
                ):
                    flags.add("整改逾期")
                if k in PERSONAL and not look[0].get((co, doc.employee)):
                    flags.add("人员归属待核对")
                flags.update(extra)
                revisions = []
                if k in FORMS:
                    revisions = [
                        str(e.get("modified", ""))[:16]
                        + " · "
                        + str(e.get("change") or "修订")
                        for e in json.loads(doc.history or "[]")
                    ]
                rows.append(
                    dict(
                        id=school.digest(k, co, site, name, i),
                        duty=r.get("period_key") or r["id"],
                        kind=k,
                        company=co,
                        school=s["title"],
                        site=site,
                        canteen=s["sites"][site],
                        date=r["date"],
                        values=[str(v) if v is not None else "" for v in line],
                        required=required,
                        filled=True,
                        status="已登记 · 待日结" if r.get("pending_close") else ("已填" if required else "已登记"),
                        flags=sorted(flags),
                        source=name,
                        task=f.name if f else "",
                        progress=f.progress if f else "",
                        photo=bool(doc.photo or doc.evidence),
                        proof=bool(f and f.evidence),
                        modified=str(doc.modified),
                        history=revisions,
                        owner=look[1].get(doc.reporter, ""),
                    )
                )
    for (co, site, k, a, b), done in slots.items():
        if not done:
            rows.append(
                _missing(
                    selected[co],
                    site,
                    k,
                    b,
                    school.digest(co, site, k, a, b),
                    [f"{a} 至 {b}"] + [""] * (len(HEADERS[k]) - 1),
                    "缺报",
                )
            )
    for (co, site, worker, period), e in expected.items():
        rows.append(
            _missing(
                selected[co],
                site,
                "checks",
                q.now,
                school.digest(co, site, worker, period, q.now),
                [e.employee_name, e.designation or "", period, "", "", ""],
                "排班待检",
            )
        )
    _compare_additives(rows)
    return sorted(
        rows,
        key=lambda r: (r["date"], r["school"], r["site"], r["kind"], r["source"]),
        reverse=True,
    ), notes


def stats(rows):
    due = {r["duty"] for r in rows if r["required"]}
    filled = {r["duty"] for r in rows if r["filled"]} & due
    missing = {r["duty"] for r in rows if r["status"] == "缺报"}
    return dict(
        due=len(due),
        filled=len(filled),
        missing=len(missing),
        pending=len(due - filled - missing),
        alerts=sum(bool(r["flags"]) for r in rows),
        late=sum("迟填" in r["flags"] for r in rows),
        count=len(rows),
        rate=round(100 * len(filled) / len(due), 1) if due else None,
    )
