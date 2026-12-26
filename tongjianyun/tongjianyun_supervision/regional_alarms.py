"""Regional alert desk. Recompute authorization for every document, image and action."""

import json
from collections import Counter, defaultdict
from datetime import timedelta

import frappe
from frappe.utils import cint, getdate, today

from tongjianyun.canteen_ops import common as c, flow_assistant as flow
from tongjianyun.tongjianyun_supervision import (
    alarm_findings as cases,
    alarm_input as incoming,
    directory,
    fund_sources,
    regional_board as board,
    regional_video as video,
)

TOPIC = "regional_alarms"
STATES = ("待确认", "待下发", "待整改", "整改中", "待复核", "已闭环", "误报", "待核对")
FIELDS = "name company canteen camera point_label zone occurred_at alarm_type severity confidence decision finding_id modified"
TRACK = STATES[1:6] + ("待核对",)


def _scope():
    return video._scope(alarms=True)


def _one(name, lock=False):
    schools = _scope()
    c.permission(isinstance(name, str) and 1 <= len(name) <= 140)
    key = frappe.db.get_value(incoming.DT, name, "company")
    c.permission(key in schools)
    doc = frappe.get_doc(incoming.DT, name, for_update=lock)
    c.permission(doc.company == key and doc.canteen in schools[key]["sites"])
    return doc, schools[key]


def _query(filters):
    schools = _scope()
    raw = frappe.parse_json(filters) if isinstance(filters, str) else filters or {}
    c.require(isinstance(raw, dict), "查询条件无效。")
    q = frappe._dict()
    for k in (
        "company",
        "start",
        "end",
        "kind",
        "status",
        "severity",
        "search",
        "view",
    ):
        v = raw.get(k, "")
        c.require(isinstance(v, str) and len(v) <= 140, "请核对查询条件。")
        q[k] = v.strip()
    c.require(
        q.view in ("", "tracking", "analysis")
        and q.status in ("", *STATES, "已逾期")
        and len(q.kind) <= 60
        and q.severity in ("", "一般", "重要", "高风险"),
        "筛选项无效。",
    )
    c.permission(not q.company or q.company in schools)
    now = getdate(today())
    end = getdate(q.end) if q.end else now
    start = getdate(q.start) if q.start else end - timedelta(days=29)
    c.require(
        0 <= (end - start).days < 366 and end <= now,
        "请选择截至今天、最多 366 天的报警记录。",
    )
    q.start, q.end = str(start), str(end)
    return schools, q, ({q.company: schools[q.company]} if q.company else schools)


def _row(doc, f, s):
    state = cases.state(doc, f)
    if not cases.matches(doc, f):
        f = None
    return dict(
        id=doc.name,
        company=doc.company,
        school=s["title"],
        site=s["sites"][doc.canteen],
        camera=doc.camera,
        label=doc.point_label,
        zone=doc.zone,
        time=str(doc.occurred_at)[:19],
        kind=doc.alarm_type,
        severity=doc.severity,
        confidence=doc.confidence,
        status=state,
        due=str(f.due_date) if f else "",
        overdue=bool(
            f and state != "已闭环" and getdate(f.due_date) < getdate(today())
        ),
        owner=f.assigned_to if f else "",
        finding=f.name if f else "",
    )


def _owners(rows):
    ids = {r["owner"] for r in rows if r["owner"]}
    labels = {
        u.name: u.full_name
        for u in fund_sources.indexed("User", {}, "name", ids, "name full_name")
    }
    for r in rows:
        if r["owner"]:
            r["owner"] = labels.get(r["owner"]) or "已分配"
    return rows


def _load(q, selected):
    if not selected:
        return []
    docs = board._rows(
        incoming.DT,
        dict(
            company=board._inside(selected),
            occurred_at=(
                "between",
                [q.start + " 00:00:00", q.end + " 23:59:59.999999"],
            ),
        ),
        FIELDS,
    )
    docs = [
        x
        for x in docs
        if x.company in selected and x.canteen in selected[x.company]["sites"]
    ]
    tasks = {
        f.name: f
        for f in fund_sources.indexed(
            c.FINDING,
            {"company": board._inside(selected)},
            "name",
            {d.finding_id for d in docs if d.finding_id},
            "name docstatus company canteen source source_type finding_key progress due_date assigned_to rectification review_note",
        )
    }
    return [_row(x, tasks.get(x.finding_id), selected[x.company]) for x in docs]


def _summary(rows):
    counts = Counter(r["status"] for r in rows)
    total = sum(counts[k] for k in TRACK)
    return dict(
        count=len(rows),
        pending=counts["待确认"],
        waiting=counts["待下发"] + counts["待整改"],
        active=counts["整改中"] + counts["待复核"],
        review=counts["待复核"],
        closed=counts["已闭环"],
        false=counts["误报"],
        late=sum(r["overdue"] for r in rows),
        confirmed=total,
        rate=round(counts["已闭环"] * 100 / total, 1) if total else None,
        high=sum(r["severity"] == "高风险" and r["status"] != "误报" for r in rows),
    )


def _stats(rows, selected):
    grouped = defaultdict(list)
    kinds = Counter()
    days = Counter()
    repeats = Counter()
    for r in rows:
        grouped[r["company"]].append(r)
        if r["status"] in TRACK:
            kinds[r["kind"]] += 1
            repeats[
                (
                    r["school"],
                    r["site"],
                    r["label"],
                    r["kind"],
                    r["company"],
                    r["zone"],
                    r["camera"],
                )
            ] += 1
        days[r["time"][:10]] += 1
    return dict(
        by_school=[
            dict(id=k, title=s["title"], **_summary(grouped[k]))
            for k, s in selected.items()
        ],
        kinds=kinds.most_common(),
        days=sorted(days.items()),
        repeat=[
            dict(
                school=k[0],
                site=k[1],
                label=k[2],
                kind=k[3],
                company=k[4],
                zone=k[5],
                count=v,
            )
            for k, v in repeats.most_common()
            if v > 1
        ],
    )


def _matches(q, r):
    return (
        (q.view != "tracking" or r["status"] in TRACK)
        and (
            not q.status
            or r["status"] == q.status
            or (q.status == "已逾期" and r["overdue"])
        )
        and (not q.kind or r["kind"] == q.kind)
        and (not q.severity or r["severity"] == q.severity)
        and (
            not q.search
            or any(
                q.search.casefold() in r[k].casefold()
                for k in ("id", "label", "zone", "school", "site", "finding", "kind")
            )
        )
    )


@frappe.whitelist(methods=["GET"])
def dashboard(filters=None, page=1):
    schools, q, selected = _query(filters)
    all_rows = _load(q, selected)
    current = today()
    sample = (
        all_rows
        if q.end == current
        else _load(frappe._dict(start=current, end=current), selected)
    )
    counts = Counter(r["company"] for r in all_rows)
    filtered = sorted(
        (r for r in all_rows if _matches(q, r)),
        key=lambda r: (r["time"], r["id"]),
        reverse=True,
    )
    p = min(max(1, cint(page)), max(1, (len(filtered) + 19) // 20))
    return dict(
        filters=q,
        schools=[
            dict(id=k, title=s["title"], area=s["area"], count=counts[k])
            for k, s in schools.items()
        ],
        today=current,
        today_count=sum(r["time"][:10] == current for r in sample),
        types=list(dict.fromkeys([r[0] for r in incoming.TYPES.values()] + sorted({r["kind"] for r in all_rows}))),
        states=STATES,
        summary=_summary(all_rows),
        items=_owners(filtered[(p - 1) * 20 : p * 20]),
        total=len(filtered),
        page=p,
        stats=_stats(all_rows, selected) if q.view == "analysis" else None,
        can_ai=bool(
            q.view == "analysis" and q.company and all_rows and flow._configured()
        ),
    )


@frappe.whitelist(methods=["GET"])
def detail(name):
    doc, s = _one(name)
    f = cases.linked(doc)
    result = _row(doc, f, s)
    _owners([result])
    handle = s["alarm_handle"] and s["alarm_image"]
    result.update(
        version=cases.version(doc, f),
        images=s["alarm_image"],
        actions=["确认", "误报"]
        if handle and doc.decision == "待确认"
        else ["下发整改"]
        if handle and result["status"] == "待下发"
        else ["通过", "退回"]
        if s["alarm_review"]
        and s["alarm_image"]
        and result["status"] == "待复核"
        and f.assigned_to != frappe.session.user
        else [],
        candidates=cases.candidates(doc)
        if handle and result["status"] == "待下发"
        else [],
        history=json.loads(doc.history or "[]") if s["alarm_image"] else [],
        evidence=bool(f and f.evidence and s["alarm_image"]),
        rectification=(f.rectification or "") if f and s["alarm_image"] else "",
        review_note=(f.review_note or "") if f and s["alarm_image"] else "",
    )
    return result


@frappe.whitelist(methods=["POST"])
def image(name, kind, version):
    doc, s = _one(name)
    c.permission(s["alarm_image"])
    f = cases.linked(doc)
    c.require(cases.version(doc, f) == version, cases.STALE)
    content = incoming.picture(doc, kind, f)
    directory._event("查看报警图片", doc.name, kind, doc.company)
    return dict(content=content, mime="image/jpeg")


@frappe.whitelist(methods=["POST"])
def act(name, version, action, note="", assignee="", due=""):
    directory._locked()
    doc, s = _one(name, True)
    return cases.process(doc, s, version, action, note, assignee, due)


def ai_report(data):
    _, q, selected = _query(data)
    c.permission(q.company and flow._configured())
    rows = _load(q, selected)
    s = selected[q.company]
    c.require(rows and s["sites"], "暂无可分析的报警记录。")
    stats = _stats(rows, selected)
    totals = _summary(rows)
    facts = {
        "报警总数": totals["count"],
        "待确认": totals["pending"],
        "已确认": totals["confirmed"],
        "误报": totals["false"],
        "已闭环": totals["closed"],
        "逾期": totals["late"],
        "重复点位同类问题组数": len(stats["repeat"]),
    }
    facts.update(
        {
            "已确认·" + k: n
            for k, n in stats["kinds"]
            if k in {v[0] for v in incoming.TYPES.values()}
        }
    )
    first = sum(
        n
        for day, n in stats["days"]
        if (getdate(day) - getdate(q.start)).days * 2
        < (getdate(q.end) - getdate(q.start)).days + 1
    )
    facts.update({"前半段报警": first, "后半段报警": len(rows) - first})
    return frappe._dict(company=q.company, name=sorted(s["sites"])[0]), dict(
        topic=TOPIC,
        title="AI 报警趋势解读",
        date=dict(company=q.company, start=q.start, end=q.end),
        period=f"{q.start} 至 {q.end}",
        facts=facts,
    )


@frappe.whitelist(methods=["GET"])
def preview(filters):
    site, report = ai_report(filters)
    return dict(facts=report["facts"], fingerprint=flow._fingerprint(site, report))


@frappe.whitelist(methods=["POST"])
def analyze(filters, fingerprint, consent):
    c.require(consent == "DeepSeek", "请先确认使用匿名统计进行解读。")
    site, report = ai_report(filters)
    c.require(
        fingerprint == flow._fingerprint(site, report), "数据已变化，请重新预览。"
    )
    prompt = (
        "请仅依据以下匿名报警统计，概括变化、重复问题和人工核查建议。未经确认的报警不能判定为违规。不要识别个人、评价责任或代替审批。"
        + json.dumps(report["facts"], ensure_ascii=False)
    )
    return flow._launch(site, TOPIC, report["date"], report, fingerprint, prompt)
