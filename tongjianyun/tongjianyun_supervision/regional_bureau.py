"""Read-only regional safety registers, explicit snapshot creation and scoped output."""

import base64
import json
from collections import defaultdict
from datetime import date, timedelta

import frappe
from frappe.utils import cint, getdate, now_datetime, today
from tongjianyun.canteen_ops import common as c, flow_assistant as flow
from tongjianyun.tongjianyun_supervision import (
    alarm_input,
    bureau_export,
    bureau_sources as src,
    directory,
    regional_board as board,
    regional_funds,
    regional_ledgers,
    school_ledgers as school,
    ticket_preview,
    workforce,
)

DT = "Tongjianyun Bureau Report"
TOPIC = "regional_bureau"
VIEWS = ("", *src.TITLES, "completeness", "archives")
STATES = ("", "缺报", "待填", "已填", "待日结", "迟填", "异常", "整改中", "已销项")
SIZE = 20


def _query(filters):
    raw = frappe.parse_json(filters) if isinstance(filters, str) else (filters or {})
    c.require(isinstance(raw, dict), "请核对查询条件。")
    q = frappe._dict()
    for field in (
        "company",
        "area",
        "site",
        "view",
        "kind",
        "status",
        "search",
        "start",
        "end",
    ):
        v = raw.get(field, "")
        c.require(isinstance(v, str) and len(v) <= 180, "请检查筛选项。")
        q[field] = v.strip()
    q.now = getdate(today())
    c.require(
        q.view in VIEWS and q.status in STATES and (not q.kind or q.kind in src.TITLES),
        "报表或状态无效。",
    )
    try:
        q.start = date.fromisoformat(q.start) if q.start else q.now - timedelta(days=6)
        q.end = date.fromisoformat(q.end) if q.end else q.now
    except ValueError:
        frappe.throw("请检查报表起止日期。")
    c.require(
        q.start <= q.end <= q.now and (q.end - q.start).days < 366,
        "请选择截至今天、最多 366 天的日期范围。",
    )
    q.kind = q.view if q.view in src.TITLES else q.kind if q.view == "archives" else ""
    schools = {
        k: s for k, s in regional_ledgers._scope().items() if src.requires(s, "samples")
    }
    c.permission(schools, "请先按学校授权台账监管和监管局报表。")
    selected = {
        co: s
        for co, s in schools.items()
        if (not q.company or q.company == co)
        and (not q.area or q.area == s["area"])
        and src.requires(s, q.kind)
    }
    c.permission(selected, "无权查看所选学校或此类报表。")
    sites = {}
    for r in board._rows(
        c.CANTEEN,
        dict(company=board._inside(selected), disabled=0),
        "name company canteen_name service_mode raw_warehouse kitchen_warehouse",
    ):
        if r.company in selected:
            selected[r.company]["sites"][r.name] = r.canteen_name or r.name
            sites[r.name] = (r, {})
    c.permission(not q.site or (q.company and q.site in sites))
    return q, schools, selected, sites


def _match(r, q):
    if q.kind and r["kind"] != q.kind:
        return False
    if (
        q.status
        and not {
            "缺报": r["status"] == "缺报",
            "待填": not r["filled"] and r["status"] != "缺报",
            "已填": r["filled"],
            "待日结": r["status"] == "已登记 · 待日结",
            "迟填": "迟填" in r["flags"],
            "异常": bool(r["flags"]),
            "整改中": r["task"] and r["progress"] != "已销项",
            "已销项": r["progress"] == "已销项",
        }[q.status]
    ):
        return False
    return (
        not q.search
        or q.search.casefold()
        in " ".join(
            [
                r["school"],
                r["canteen"],
                r["source"],
                r["task"],
                *r["flags"],
                *r["values"],
            ]
        ).casefold()
    )


def _load(filters):
    q, schools, selected, sites = _query(filters)
    c.require(q.view != "archives", "请先选择实时记录。")
    rows, notes = src.collect(q, selected, sites)
    return q, schools, selected, [r for r in rows if _match(r, q)], notes


def _matrix(selected, rows):
    cells = defaultdict(list)
    for r in rows:
        cells[r["company"], r["kind"]].append(r)
    return [
        dict(
            company=co,
            title=s["title"],
            cells={
                k: src.stats(cells[co, k]) for k in src.TITLES if src.requires(s, k)
            },
        )
        for co, s in selected.items()
    ]


def _can_output(s):
    return {"ledger_export", "bureau_export"} <= s["rights"]


def _can_media(s):
    return {"ledger_media", "bureau_media"} <= s["rights"]


def _history(q, selected):
    filters = dict(
        company=board._inside(selected),
        period_start=["<=", q.end],
        period_end=[">=", q.start],
    )
    if q.kind:
        filters["kind"] = q.kind
    if q.site:
        filters["site"] = q.site
    rows = board._rows(
        DT, filters, "name company site kind period_start period_end revision creation"
    )
    return [
        dict(
            id=d.name,
            school=selected[d.company]["title"],
            site=selected[d.company]["sites"].get(d.site, "全部食堂"),
            kind=d.kind,
            period=f"{d.period_start} 至 {d.period_end}",
            revision=d.revision,
            created=str(d.creation)[:16],
            export=_can_output(selected[d.company]),
        )
        for d in sorted(rows, key=lambda d: d.creation, reverse=True)
        if d.company in selected
        and d.kind in src.TITLES
        and src.requires(selected[d.company], d.kind)
        and (not d.site or d.site in selected[d.company]["sites"])
    ]


def _snapshot(q, s, rows):
    return dict(
        school=s["title"],
        company=s["id"],
        start=str(q.start),
        end=str(q.end),
        site=q.site,
        kind=q.kind,
        label="筛选明细" if q.search or q.status else "实时查询",
        rows=rows,
    )


def _fingerprint(data):
    return school.digest(json.dumps(data, ensure_ascii=False, sort_keys=True))


@frappe.whitelist(methods=["GET"])
def dashboard(filters=None, page=1):
    q, schools, selected, sites = _query(filters)
    kinds = {
        k: t
        for k, t in src.TITLES.items()
        if any(src.requires(s, k) for s in schools.values())
    }
    archive_view = q.view == "archives"
    res = dict(
        today=str(q.now),
        refreshed_at=str(now_datetime())[:19],
        start=str(q.start),
        end=str(q.end),
        kinds=kinds,
        headers={k: src.HEADERS[k] for k in kinds},
        schools=[
            dict(
                id=co, title=s["title"], area=s["area"], staff=src.requires(s, "checks")
            )
            for co, s in schools.items()
        ],
        sites=selected[q.company]["sites"] if q.company else {},
        terms=regional_funds._terms(selected),
        selected=len(selected),
        can_export=bool(q.kind and all(_can_output(s) for s in selected.values())),
        ai=bool(not archive_view and q.company and not q.search and flow._configured()),
        states=STATES,
    )
    if archive_view:
        rows = _history(q, selected)
    else:
        records, notes = src.collect(q, selected, sites)
        rows = [r for r in records if _match(r, q)]
        res.update(
            totals=src.stats(rows),
            notes=notes,
            matrix=_matrix(selected, rows) if not q.kind else [],
        )
        if (
            q.company
            and q.kind
            and rows
            and not (q.status or q.search)
            and "bureau_archive" in selected[q.company]["rights"]
        ):
            res["fingerprint"] = _fingerprint(_snapshot(q, selected[q.company], rows))
        rows = [
            {
                k: v
                for k, v in r.items()
                if k not in ("history", "owner", "modified", "duty", "proof", "photo")
            }
            for r in rows
        ]
    p = max(1, min(cint(page), (len(rows) + SIZE - 1) // SIZE))
    res.update(page=p, total=len(rows), size=SIZE, rows=rows[(p - 1) * SIZE : p * SIZE])
    return res


def _one(filters, uid):
    q, _, selected, rows, _ = _load(filters)
    row = next((r for r in rows if r["id"] == uid), None)
    c.permission(row, "记录或权限已变更，请刷新。")
    return row, selected[row["company"]]


@frappe.whitelist(methods=["GET"])
def detail(filters, uid):
    r, s = _one(filters, uid)
    return dict(row=r, media=_can_media(s), version=school.digest(r))


@frappe.whitelist(methods=["POST"])
def media(filters, uid, version, kind, page=1):
    r, s = _one(filters, uid)
    c.permission(
        _can_media(s) and version == school.digest(r) and kind in ("报表", "整改")
    )
    if kind == "整改":
        c.permission(r["proof"] and r["task"])
        f = frappe.get_doc(c.FINDING, r["task"])
        c.permission(
            f.company == r["company"] and f.canteen == r["site"] and f.docstatus != 2
        )
        result = dict(page=1, pages=1, content=alarm_input.picture(None, "整改", f))
    else:
        c.permission(r["photo"] and r["source"])
        dt = src.SOURCES[r["kind"]][0]
        doc = frappe.get_doc(dt, r["source"])
        c.permission(
            doc.company == r["company"]
            and doc.canteen == r["site"]
            and str(doc.modified) == r["modified"]
        )
        if dt == school.DT:
            result = dict(page=1, pages=1, content=school.photo(doc))
        else:
            url = doc.get("photo") or doc.get("evidence")
            c.permission(
                dt in (c.SAMPLE, c.TRAINING)
                and url
                and url.startswith("/private/files/")
            )
            ref = frappe.db.get_value(
                "File",
                dict(
                    attached_to_doctype=dt,
                    attached_to_name=doc.name,
                    file_url=url,
                    is_private=1,
                ),
                "name",
            )
            c.permission(ref, "请核对原单私有凭证。")
            file = frappe.get_doc("File", ref)
            c.require((file.file_size or 0) <= 12 * 1024 * 1024, "凭证过大。")
            raw = file.get_content()
            result = ticket_preview.render(raw, workforce._mime(raw), page)
    directory._event("查看监管报表凭证", uid, kind, r["company"])
    return result


@frappe.whitelist(methods=["POST"])
def archive(filters, fingerprint):
    directory._locked()
    q, _, selected, rows, _ = _load(filters)
    c.permission(
        q.company and q.kind and "bureau_archive" in selected[q.company]["rights"]
    )
    c.require(rows and not (q.status or q.search), "请选择完整的单校单类报表。")
    data = _snapshot(q, selected[q.company], rows)
    c.require(fingerprint == _fingerprint(data), "数据已变化，请刷新后核对。")
    raw = json.dumps(data, ensure_ascii=False)
    c.require(len(raw.encode()) <= 6 * 1024 * 1024, "归档过大，请缩短周期。")
    key = dict(
        company=q.company,
        kind=q.kind,
        site=q.site,
        period_start=q.start,
        period_end=q.end,
    )
    last = frappe.db.get_value(
        DT,
        key,
        ["revision", "fingerprint"],
        as_dict=True,
        order_by="revision desc",
        for_update=True,
    )
    c.require(
        not last or last.fingerprint != fingerprint, "该版本已归档，无需重复操作。"
    )
    revision = last.revision + 1 if last else 1
    doc = frappe.get_doc(
        dict(
            doctype=DT,
            **key,
            revision=revision,
            record_key=school.digest(key, revision),
            fingerprint=fingerprint,
            snapshot=raw,
        )
    )
    doc.insert(ignore_permissions=True)
    directory._event(
        "归档监管报表", doc.name, f"{src.TITLES[q.kind]} · 第 {revision} 版", q.company
    )
    return dict(id=doc.name, revision=revision)


def _stored(filters, uid):
    q, _, selected, _ = _query(filters)
    c.permission(
        q.view == "archives"
        and isinstance(uid, str)
        and any(r["id"] == uid for r in _history(q, selected))
    )
    doc = frappe.get_doc(DT, uid)
    data = json.loads(doc.snapshot)
    c.permission(
        data["company"] == doc.company
        and data["kind"] == doc.kind
        and _fingerprint(data) == doc.fingerprint
    )
    s = selected[doc.company]
    c.permission(
        all(
            r["site"] in s["sites"]
            and r["company"] == doc.company
            and r["kind"] == doc.kind
            for r in data["rows"]
        ),
        "部分食堂已停用，请核对权限。",
    )
    data["label"] = f"归档第 {doc.revision} 版 · {str(doc.creation)[:16]}"
    return data, s


@frappe.whitelist(methods=["GET"])
def history(filters, uid, page=1):
    data, s = _stored(filters, uid)
    rows = data.pop("rows")
    p = max(1, min(cint(page), (len(rows) + SIZE - 1) // SIZE))
    return dict(
        **data,
        rows=rows[(p - 1) * SIZE : p * SIZE],
        page=p,
        size=SIZE,
        total=len(rows),
        totals=src.stats(rows),
        export=_can_output(s),
    )


@frappe.whitelist(methods=["POST"])
def download(filters, mode, uid=""):
    if uid:
        data, s = _stored(filters, uid)
        c.permission(_can_output(s))
        reports = [data]
    else:
        q, _, selected, rows, _ = _load(filters)
        c.permission(q.kind and all(_can_output(s) for s in selected.values()))
        grouped = defaultdict(list)
        for r in rows:
            grouped[r["company"]].append(r)
        c.require(grouped, "所选范围没有可输出的明细。")
        reports = [_snapshot(q, selected[co], group) for co, group in grouped.items()]
    ext, content = bureau_export.pack(reports, mode)
    c.require(len(content) < 20 * 1024 * 1024, "报表过大，请缩短周期。")
    for d in reports:
        directory._event(
            "打印监管报表" if mode == "print" else "导出监管报表",
            uid or src.TITLES[d["kind"]],
            f"{d['start']} 至 {d['end']} · {len(d['rows'])} 行 · {mode}",
            d["company"],
        )
    if mode == "print":
        return dict(html=content)
    d = reports[0]
    return dict(
        filename=f"{src.TITLES[d['kind']]}_{d['start']}_{d['end']}.{ext}",
        content=base64.b64encode(content).decode("ascii"),
    )


def ai_report(data):
    q, _, selected, rows, _ = _load(data)
    c.permission(q.company and flow._configured())
    s = selected[q.company]
    c.require(not q.search and rows and s["sites"], "请清空关键词并选择有明细的学校。")
    a = src.stats(rows)
    facts = {
        "应填": a["due"],
        "已填": a["filled"],
        "缺报": a["missing"],
        "待填": a["pending"],
        "提醒行数": a["alerts"],
        "迟填行数": a["late"],
        "整改逾期行数": sum("整改逾期" in r["flags"] for r in rows),
    }
    return frappe._dict(company=q.company, name=q.site or sorted(s["sites"])[0]), dict(
        topic=TOPIC,
        title="监管报表解读",
        date={k: str(v) for k, v in q.items() if k not in ("now", "search")},
        period=f"{q.start} 至 {q.end}",
        facts=facts,
    )


@frappe.whitelist(methods=["GET"])
def preview(filters):
    site, report = ai_report(filters)
    return dict(facts=report["facts"], fingerprint=flow._fingerprint(site, report))


@frappe.whitelist(methods=["POST"])
def analyze(filters, fingerprint, consent):
    c.require(consent == "DeepSeek", "请先确认使用匿名统计。")
    site, report = ai_report(filters)
    c.require(fingerprint == flow._fingerprint(site, report), "请刷新并重新预览。")
    prompt = (
        "请根据监管报表匿名汇总安排人工核对顺序，待填不等于逾期，提醒行数可能重叠，不可判定违规。"
        + json.dumps(report["facts"], ensure_ascii=False)
    )
    return flow._launch(site, TOPIC, report["date"], report, fingerprint, prompt)
