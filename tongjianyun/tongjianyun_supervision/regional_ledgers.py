"""Regional read models, scoped exports and native school rectification handoff."""

import base64
import csv
import io
import json
from datetime import timedelta

import frappe
from frappe.utils import cint, getdate, now_datetime, today
from tongjianyun.canteen_ops import common as c, flow_assistant as flow
from tongjianyun.tongjianyun_supervision import (
    alarm_input,
    alarm_findings as cases,
    directory,
    ledger_sources as sources,
    regional_board as board,
    school_ledgers as school,
    order_history,
)

TOPIC = "regional_ledgers"
STALE = "台账、整改或权限已变化，请刷新核对。"
VIEWS = ("", "schools", *sources.GROUPS, "issues", "completeness")
STATES = (
    "应填",
    "已填",
    "待日结",
    "今日待填",
    "缺报",
    "迟填",
    "缺凭证",
    "异常",
    "待整改",
    "待复核",
    "已销项",
    "整改逾期",
)


def _scope():
    role, allowed = board._scope()
    rows, _ = directory._records(role, allowed)
    schools = {
        r["company"]: dict(
            id=r["company"],
            title=r["school_name"],
            area=r["area_label"] or "未划分区域",
            rights=set(r["rights"]),
            sites={},
        )
        for r in rows
        if r["company"] and not r["disabled"] and "ledgers" in r["rights"]
    }
    c.permission(schools or role in directory.ADMIN, "请联系管理员按学校授权台账监管。")
    return schools


def _query(filters, now):
    raw = frappe.parse_json(filters) if isinstance(filters, str) else filters or {}
    c.require(isinstance(raw, dict), "请核对查询条件。")
    q = frappe._dict()
    for k in (
        "company",
        "site",
        "area",
        "view",
        "kind",
        "status",
        "search",
        "start",
        "end",
    ):
        v = raw.get(k, "")
        c.require(isinstance(v, str) and len(v) <= 180, "筛选条件无效。")
        q[k] = v.strip()
    c.require(q.view in VIEWS and q.status in ("", *STATES), "请选择有效栏目及状态。")
    q.start, q.end = board._period(
        q.start or str(now - timedelta(days=6)), q.end or str(now), now
    )
    c.require(q.end <= now, "请选择截至今天的日期。")
    schools = _scope()
    selected = {
        k: v
        for k, v in schools.items()
        if (not q.area or v["area"] == q.area) and (not q.company or q.company == k)
    }
    c.permission(not (q.company or q.area) or selected)
    sites = {}
    if selected:
        for co in board._rows(
            "Company", {"name": board._inside(selected)}, "name default_currency"
        ):
            selected[co.name]["currency"] = co.default_currency
        for site in board._rows(
            c.CANTEEN,
            dict(company=board._inside(selected), disabled=0),
            "name company canteen_name service_mode raw_warehouse kitchen_warehouse",
        ):
            if site.company in selected:
                selected[site.company]["sites"][site.name] = (
                    site.canteen_name or site.name
                )
                sites[site.name] = (site, {})
    c.permission(not q.site or (q.company and q.site in sites))
    return q, schools, selected, sites


def _case(row, f=None):
    return frappe._dict(
        ledger_issue=True,
        name=row["id"],
        company=row["company"],
        canteen=row["site"],
        finding_id=f.name if f else "",
    )


def _enrich(rows, schools, now):
    found = {}
    if schools and rows:
        for f in board._rows(
            c.FINDING,
            dict(
                company=board._inside(schools),
                finding_key=("like", "TJL-%"),
                docstatus=("<", 2),
            ),
            "name company canteen finding_key progress assigned_to due_date modified source_type source docstatus",
        ):
            found[f.finding_key[4:]] = f
    for r in rows:
        s = schools[r["company"]]
        r.update(
            school=s["title"],
            canteen=s["sites"].get(r["site"], "校级或跨食堂"),
            task="",
            progress="",
        )
        f = found.get(r["id"])
        if f and cases.matches(_case(r, f), f):
            r.update(task=f.name, progress=f.progress)
            if f.progress != "已销项" and getdate(f.due_date) < now:
                r["flags"].append("整改逾期")
        r["status"] = (
            ("缺报" if "缺报" in r["flags"] else "今日待填")
            if not r["filled"]
            else "已登记 · 待日结"
            if r.get("pending_close")
            else "已填"
            if r["required"]
            else "已登记"
        )
        r["version"] = school.digest(
            r["id"],
            r["version"],
            r["summary"],
            r["status"],
            r["flags"],
            r["task"],
            f.modified if f else "",
        )
    return sorted(
        rows, key=lambda r: (r["date"], bool(r["flags"]), r["id"]), reverse=True
    )


def _hit(r, status):
    if status == "已填":
        return r["required"] and r["filled"]
    if status == "待日结":
        return bool(r.get("pending_close"))
    if status == "应填":
        return r["required"]
    if status == "异常":
        return bool(r["flags"])
    if status == "缺凭证":
        return bool({"缺照片", "缺凭证"}.intersection(r["flags"]))
    return not status or status in (r["status"], r["progress"], *r["flags"])


def _filter(rows, q):
    return [
        r
        for r in rows
        if (not q.kind or r["kind"] == q.kind)
        and _hit(r, q.status)
        and (
            not q.search
            or any(
                q.search.lower() in str(r[k]).lower()
                for k in (
                    "school",
                    "canteen",
                    "kind",
                    "summary",
                    "number",
                    "relation",
                    "slot",
                )
            )
        )
    ]


def _load(filters):
    now = getdate(today())
    q, schools, selected, sites = _query(filters, now)
    records, notes = sources.collect(q, selected, sites, now)
    rows = _enrich(records, selected, now)
    if q.view in sources.GROUPS:
        rows = [r for r in rows if r["group"] == q.view]
    if q.view == "issues":
        rows = [r for r in rows if r["flags"] or r["task"]]
    if q.view == "completeness":
        rows = [r for r in rows if r["required"]]
    return q, schools, selected, rows, notes


def summary(rows):
    due = sum(r["required"] for r in rows)
    done = sum(r["required"] and r["filled"] for r in rows)
    missing = sum("缺报" in r["flags"] for r in rows)
    return dict(
        due=due,
        done=done,
        missing=missing,
        pending=due - done - missing,
        issues=sum(bool(r["flags"]) for r in rows),
        rate=round(done * 100 / due, 1) if due else None,
        count=len(rows),
    )


def _public(r):
    return {
        k: v
        for k, v in r.items()
        if k not in ("fields", "version", "right", "exportable", "accountable", "photo")
    }


@frappe.whitelist(methods=["GET"])
def dashboard(filters=None, page=1):
    q, schools, selected, rows, notes = _load(filters)
    kinds = sorted({r["kind"] for r in rows})
    base = [r for r in rows if not q.kind or r["kind"] == q.kind]
    visible = _filter(rows, q)
    count = len(visible)
    page = max(1, min(cint(page), (count + 19) // 20))
    start = (page - 1) * 20
    by_school = {co: [] for co in selected}
    for r in base:
        by_school[r["company"]].append(r)
    return dict(
        filters=q,
        schools=[
            dict(id=k, title=s["title"], area=s["area"]) for k, s in schools.items()
        ],
        sites=selected[q.company]["sites"] if q.company else {},
        groups=sources.GROUPS,
        states=STATES,
        kinds=kinds,
        notes=notes[:8],
        total=count,
        page=page,
        today=today(),
        refreshed_at=str(now_datetime())[:19],
        stats=summary(base),
        by_school=[
            dict(id=k, title=selected[k]["title"], **summary(v))
            for k, v in by_school.items()
        ]
        if q.view == "schools"
        else [],
        rows=[_public(r) for r in visible[start : start + 20]],
        can_export=bool(visible and all(r["exportable"] for r in visible)),
        ai=bool(q.company and rows and flow._configured()),
    )


def _one(filters, uid, version=None, lock=False):
    _, _, schools, rows, _ = _load(filters)
    r = next((r for r in rows if r["id"] == uid), None)
    c.permission(r, STALE)
    if version is not None:
        c.require(r["version"] == version, STALE)
    f = frappe.get_doc(c.FINDING, r["task"], for_update=lock) if r["task"] else None
    if f:
        c.permission(cases.matches(_case(r, f), f))
    return r, schools[r["company"]]["rights"], f


def _actions(r, rights, f):
    if not f:
        return (
            ["下发整改"]
            if "ledger_assign" in rights and r["accountable"] and r["flags"]
            else []
        )
    if (
        f.progress == "待复核"
        and {"ledger_review", "ledger_media"} <= rights
        and f.assigned_to != frappe.session.user
    ):
        return ["通过", "退回"]
    return []


@frappe.whitelist(methods=["GET"])
def detail(filters, uid):
    r, rights, f = _one(filters, uid)
    actions = _actions(r, rights, f)
    media = "ledger_media" in rights
    fields = list(r["fields"])
    if r["kind"] in school.FORMS and r["number"]:
        doc = frappe.get_doc(school.DT, r["number"])
        c.permission(doc.company == r["company"] and doc.canteen == r["site"])
        fields.append(
            sources.pair(
                "填报人",
                frappe.db.get_value("User", doc.reporter, "full_name") or "已登记",
            )
        )
        for item in json.loads(doc.history or "[]"):
            fields.append(
                sources.pair(item["modified"][:16] + " 版修订原因", item.get("change"))
            )
    if f:
        fields.extend(
            [
                sources.pair(
                    "整改责任人",
                    frappe.db.get_value("User", f.assigned_to, "full_name") or "已分配",
                ),
                sources.pair("整改期限", f.due_date),
                sources.pair("任务说明", f.description),
            ]
        )
        if media:
            fields.extend(
                [
                    sources.pair("整改反馈", f.rectification),
                    sources.pair("复核意见", f.review_note),
                ]
            )
    return dict(
        **_public(r),
        version=r["version"],
        fields=fields,
        photo=bool(r["photo"] and media),
        evidence=bool(f and f.evidence and media),
        actions=actions,
        candidates=cases.candidates(_case(r)) if "下发整改" in actions else [],
    )


@frappe.whitelist(methods=["POST"])
def image(filters, uid, version, kind):
    r, rights, f = _one(filters, uid, version)
    c.permission("ledger_media" in rights and kind in ("整改", "台账"))
    if kind == "整改":
        content = alarm_input.picture(None, "整改", f)
    else:
        c.permission(r["photo"])
        dt, name = r["photo"]
        doc = frappe.get_doc(dt, name)
        c.permission(doc.company == r["company"] and doc.canteen == r["site"])
        if dt == school.DT:
            content = school.photo(doc)
        else:
            c.permission(
                dt == c.SAMPLE and doc.photo and doc.photo.startswith("/private/files/")
            )
            ref = frappe.db.get_value(
                "File",
                dict(
                    attached_to_doctype=dt,
                    attached_to_name=name,
                    file_url=doc.photo,
                    is_private=1,
                ),
                "name",
            )
            c.permission(ref, "请核对该留样的私有照片。")
            file = frappe.get_doc("File", ref)
            c.require((file.file_size or 0) <= 10 * 1024 * 1024, "照片过大。")
            content = base64.b64encode(
                alarm_input.normalized(file.get_content(), preview=True)
            ).decode("ascii")
    directory._event("查看台账照片", uid, kind, r["company"])
    return content


@frappe.whitelist(methods=["POST"])
def act(filters, uid, version, action, note, assignee="", due=""):
    directory._locked()
    r, rights, f = _one(filters, uid, version, True)
    c.permission(action in _actions(r, rights, f), STALE)
    text = school.clean(note, 250)
    doc = _case(r, f)
    if action == "下发整改":
        doc.title = f"台账整改 · {r['kind']} · {r['date']} {r['slot']}"
        doc.description = f"{doc.title} · {'、'.join(r['flags'])}。{text}。请核对原记录并上传整改照片。"
        f = cases._assign(doc, assignee, due)
    else:
        if action == "通过":
            c.require(r["filled"], "原台账仍缺报，请退回学校补录后再复核。")
            alarm_input.picture(None, "整改", f)
        f.progress = "已销项" if action == "通过" else "待整改"
        f.review_note = text
        cases._save(doc, f, True)
    directory._event("台账·" + action, uid, f.name, r["company"])
    return f.name


@frappe.whitelist(methods=["POST"])
def download(filters, mode="csv"):
    q, _, _, rows, _ = _load(filters)
    records = _filter(rows, q)
    c.permission(
        records and all(r["exportable"] for r in records),
        "请缩小至已授权导出的台账范围。",
    )
    c.require(
        mode in ("csv", "print")
        and len(records) <= (500 if mode == "print" else 30000),
        "请缩小日期或学校范围。",
    )
    table = [
        [
            "日期",
            "学校",
            "食堂",
            "类别",
            "台账",
            "餐次",
            "记录摘要",
            "状态",
            "异常",
            "原单",
            "关联单据",
            "整改进度",
        ]
    ]
    for r in records:
        table.append(
            [
                r["date"],
                r["school"],
                r["canteen"],
                sources.GROUPS[r["group"]],
                r["kind"],
                r["slot"],
                r["summary"],
                r["status"],
                "、".join(r["flags"]),
                r["number"],
                r["relation"],
                r["progress"],
            ]
        )
    for company in {r["company"] for r in records}:
        directory._event(
            "打印台账" if mode == "print" else "导出台账",
            str(q.start) + " 至 " + str(q.end),
            q.kind,
            company,
        )
    if mode == "print":
        return table
    output = io.StringIO()
    writer = csv.writer(output)
    for row in table:
        writer.writerow([order_history._safe(v) for v in row])
    return output.getvalue()


def ai_report(data):
    q, _, selected, rows, _ = _load(data)
    c.permission(q.company and flow._configured())
    s = selected[q.company]
    c.require(rows and s["sites"], "暂无可分析的台账。")
    visible = _filter(rows, q)
    c.require(visible, "请先选择有数据的范围。")
    totals = summary(visible)
    facts = {
        "应填": totals["due"],
        "已填": totals["done"],
        "今日待填": totals["pending"],
        "缺报": totals["missing"],
        "异常记录": totals["issues"],
        "存在迟填": sum(_hit(r, "迟填") for r in visible),
        "凭证待补": sum(_hit(r, "缺凭证") for r in visible),
        "待复核": sum(_hit(r, "待复核") for r in visible),
        "整改逾期": sum(_hit(r, "整改逾期") for r in visible),
    }
    c.require(not q.search, "请清空关键词后分析。")
    params = {k: str(v) for k, v in q.items() if k != "search"}
    return frappe._dict(company=q.company, name=sorted(s["sites"])[0]), dict(
        topic=TOPIC,
        title="台账风险解读",
        date=params,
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
        "根据以下匿名台账计数提供人工核查顺序和建议。今日待填未逾期，各异常可能重叠，不可断定违规或代替复核。"
        + json.dumps(report["facts"], ensure_ascii=False)
    )
    return flow._launch(site, TOPIC, report["date"], report, fingerprint, prompt)
