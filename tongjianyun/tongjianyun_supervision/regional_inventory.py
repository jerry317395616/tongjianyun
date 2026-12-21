"""School-scoped stock movement reports, drill-down, exports and immutable revisions."""

import base64
import json
from datetime import date
from decimal import Decimal

import frappe
from frappe.utils import cint, getdate, today
from tongjianyun.canteen_ops import common as c, flow_assistant as flow
from tongjianyun.tongjianyun_supervision import (
    bureau_export as output,
    directory,
    inventory_register as book,
    regional_board as board,
    regional_funds as funds,
    school_ledgers as school,
)

DT = "Tongjianyun Inventory Report"
TOPIC = "regional_inventory"
VIEWS = tuple(book.TITLES)
SIZE = 20
NOTE = "按库存账过账日统计。明细按仓库增减记正负，校内领退料在进销存中计入调拨净额。"
FILTERS = (
    "start",
    "end",
    "area",
    "company",
    "site",
    "warehouse",
    "category",
    "search",
    "number",
    "supplier",
    "label",
    "view",
    "group",
    "measure",
    "grain",
)


def _query(filters):
    raw = frappe.parse_json(filters) if isinstance(filters, str) else filters or {}
    c.require(isinstance(raw, dict), "请核对库存报表筛选。")
    q = frappe._dict()
    for k in FILTERS:
        v = raw.get(k, "")
        c.require(isinstance(v, str) and len(v) <= 180, "筛选项无效。")
        q[k] = v.strip()
    now = getdate(today())
    if not q.start and not q.end:
        q.start, q.end = now.replace(day=1), now
    else:
        try:
            q.start, q.end = date.fromisoformat(q.start), date.fromisoformat(q.end)
        except ValueError:
            frappe.throw("请填写有效起止日期。")
    c.require(
        0 <= (q.end - q.start).days < 366 and q.end <= now and q.start.year > 1900,
        "请选择截至今天、最长 366 天的日期。",
    )
    q.group = q.group or "food"
    q.grain = q.grain or "month"
    c.require(
        q.view in VIEWS
        and q.measure in ("", "qty", "amount")
        and (q.group in book.GROUPS or (q.view == "analysis" and q.group == "compare"))
        and q.grain in ("day", "week", "month", "year"),
        "请选择报表及统计方式。",
    )
    if q.view in ("", "balance", "analysis"):
        c.require(
            not (q.supplier or q.number or q.label),
            "库存结存和综合分析需使用完整流水，请清空单号、供应商和业务筛选。",
        )
    schools, areas = funds.scope(inventory=True)
    selected = {
        co: s
        for co, s in schools.items()
        if (not q.company or q.company == co) and (not q.area or q.area in s["areas"])
    }
    c.permission(selected, "无权查看所选学校的库存报表。")
    c.permission(not q.site or (q.company and q.site in selected[q.company]["sites"]))
    priced = all(s["amount"] for s in selected.values())
    q.measure = q.measure or ("amount" if priced else "qty")
    if not priced:
        q.measure = "qty"
    return q, schools, areas, selected, priced


def _load(filters):
    q, schools, areas, target, priced = _query(filters)
    rows, notes, warehouses = [], [], {}
    for s in target.values():
        stores, warnings = book.source.warehouses(s)
        notes.extend(s["title"] + " · " + v for v in warnings)
        warehouses.update(
            {
                wh: store["site"]
                for wh, store in stores.items()
                if not q.site or store["site"] == q.site
            }
        )
        batch = book.load(s, stores, q.start, q.end)
        if stores and not batch:
            notes.append(s["title"] + " · 暂无可列示的库存记录")
        rows.extend(batch)
    c.permission(not q.warehouse or (q.company and q.warehouse in warehouses))
    if q.group == "compare":
        notes.append(
            "仅对比同一食材编码、库存单位且有实际耗用记录的学校。无记录不补零，未按就餐人次折算。"
        )
    scope = list(book.selected(rows, q))
    grid = book.render(q, target, scope, priced)
    return frappe._dict(
        q=q,
        schools=schools,
        areas=areas,
        target=target,
        priced=priced,
        all_rows=rows,
        rows=scope,
        grid=grid,
        notes=notes,
        warehouses=sorted(warehouses) if q.company else [],
    )


def _visible(g):
    return dict(
        headers=g["headers"],
        rows=[dict(id=r["id"], values=r["values"]) for r in g["rows"]],
    )


def _page(g, page):
    total = len(g["rows"])
    p = max(1, min(cint(page), (total + SIZE - 1) // SIZE))
    visible = _visible(
        dict(headers=g["headers"], rows=g["rows"][(p - 1) * SIZE : p * SIZE])
    )
    return dict(**visible, total=total, page=p, size=SIZE)


def _filters(q):
    return {k: str(q[k]) for k in FILTERS}


def _caption(x):
    q = x.q
    scope = x.target[q.company]["title"] if q.company else f"{len(x.target)} 所学校"
    if q.site:
        scope += " · " + x.target[q.company]["sites"][q.site]
    return "　".join(
        filter(
            None,
            [
                scope,
                f"{q.start} 至 {q.end}",
                q.warehouse,
                q.category,
                q.search,
                q.label,
                q.supplier,
                q.number,
            ],
        )
    )


def _snapshot(x):
    return dict(
        filters=_filters(x.q),
        title=book.TITLES[x.q.view],
        caption=_caption(x),
        priced=x.priced,
        grid=_visible(x.grid),
    )


def _json(data):
    return json.dumps(
        data,
        default=lambda n: float(n) if isinstance(n, Decimal) else str(n),
        sort_keys=True,
        ensure_ascii=False,
        allow_nan=False,
    )


def _digest(data):
    return school.digest(_json(data))


def _any(x):
    return bool(x.grid["rows"] and x.rows)


@frappe.whitelist(methods=["GET"])
def dashboard(filters=None, page=1):
    x = _load(filters)
    q = x.q
    currencies = {s["currency"] for s in x.target.values()}
    stats = book.indicators(x.rows, x.priced and len(currencies) == 1)
    opts = sorted(
        {
            e["supplier"]: e["supplier_name"]
            for r in x.all_rows
            for e in r["history"]
            if e["supplier"]
        }.items()
    )
    return dict(
        **_page(x.grid, page),
        filters=_filters(q),
        today=today(),
        caption=_caption(x),
        titles=book.TITLES,
        stats=stats,
        groups=book.GROUPS,
        notes=x.notes,
        areas=x.areas,
        terms=funds._terms(x.target),
        schools=[
            dict(id=k, title=s["title"], areas=s["areas"]) for k, s in x.schools.items()
        ],
        sites=x.target[q.company]["sites"] if q.company else {},
        warehouses=x.warehouses,
        categories=sorted({r["category"] for r in x.all_rows}),
        suppliers=opts,
        labels=sorted(
            {e["label"] for r in x.all_rows for e in r["history"] if e["direction"]}
        ),
        currency=next(iter(currencies)) if len(currencies) == 1 else "",
        priced=x.priced,
        can_export=_any(x) and all(s["export"] for s in x.target.values()),
        fingerprint=_digest(_snapshot(x))
        if _any(x) and q.company and x.target[q.company]["archive"]
        else "",
        ai=bool(
            x.rows
            and (q.company or q.view == "analysis")
            and q.view in ("", "analysis", "balance")
            and flow._configured()
        ),
    )


def _find(g, uid):
    r = next((r for r in g["rows"] if r["id"] == uid), None)
    c.permission(r, "记录或权限已变化，请刷新列表。")
    return r


@frappe.whitelist(methods=["GET"])
def detail(filters, uid, line="", page=1):
    x = _load(filters)
    row = _find(x.grid, uid)
    data = book.lines(row["refs"], x.priced)
    fields = []
    if line or len(data["rows"]) == 1:
        ref = _find(data, line) if line else data["rows"][0]
        r, e = ref["refs"][0]
        fields = book.breakdown(r, e, x.priced)
    return dict(
        **_page(data, page),
        fields=fields,
        summary=list(zip(x.grid["headers"], row["values"])),
    )


@frappe.whitelist(methods=["POST"])
def archive(filters, fingerprint):
    directory._locked()
    x = _load(filters)
    q = x.q
    c.permission(q.company and x.target[q.company]["archive"])
    c.require(_any(x), "当前没有可归档的记录。")
    data = _snapshot(x)
    c.require(fingerprint == _digest(data), "库存数据有变化，请刷新后复核。")
    raw = _json(data)
    c.require(len(raw.encode()) <= 6 * 1024 * 1024, "归档内容过多，请缩短周期。")
    scope_key = school.digest(data["filters"], x.priced)
    last = frappe.db.get_value(
        DT,
        dict(company=q.company, scope_key=scope_key),
        ["revision", "fingerprint"],
        as_dict=True,
        order_by="revision desc",
        for_update=True,
    )
    c.require(not last or last.fingerprint != fingerprint, "相同版本已归档。")
    revision = last.revision + 1 if last else 1
    doc = frappe.get_doc(
        dict(
            doctype=DT,
            company=q.company,
            kind=q.view or "overview",
            site=q.site,
            period_start=q.start,
            period_end=q.end,
            revision=revision,
            scope_key=scope_key,
            record_key=school.digest(scope_key, revision),
            with_amount=int(x.priced),
            fingerprint=fingerprint,
            snapshot=raw,
        )
    )
    doc.insert(ignore_permissions=True)
    directory._event(
        "归档库存报表", doc.name, f"{data['title']} · 第 {revision} 版", q.company
    )
    return dict(id=doc.name, revision=revision)


def _history(q, selected):
    filters = dict(
        company=board._inside(selected),
        period_start=["<=", q.end],
        period_end=[">=", q.start],
    )
    if q.site:
        filters["site"] = q.site
    rows = board._rows(
        DT,
        filters,
        "name company site kind period_start period_end revision creation with_amount",
    )
    return [
        dict(
            id=d.name,
            title=book.TITLES.get(d.kind, book.TITLES[""]),
            school=selected[d.company]["title"],
            period=f"{d.period_start} 至 {d.period_end}",
            revision=d.revision,
            created=str(d.creation)[:16],
            priced=bool(d.with_amount),
            export=selected[d.company]["export"],
        )
        for d in sorted(rows, key=lambda d: d.creation, reverse=True)
        if d.company in selected
        and (not d.with_amount or selected[d.company]["amount"])
        and (not d.site or d.site in selected[d.company]["sites"])
    ]


def _stored(q, selected, uid):
    c.permission(
        isinstance(uid, str) and any(a["id"] == uid for a in _history(q, selected))
    )
    doc = frappe.get_doc(DT, uid)
    data = json.loads(doc.snapshot)
    c.permission(
        data["filters"]["company"] == doc.company
        and _digest(data) == doc.fingerprint
        and (not data["priced"] or selected[doc.company]["amount"])
    )
    data["caption"] += f"　归档第 {doc.revision} 版"
    return data, selected[doc.company]


@frappe.whitelist(methods=["GET"])
def history(filters, uid="", page=1):
    q, _, _, selected, _ = _query(filters)
    if not uid:
        rows = _history(q, selected)
        p = max(1, min(cint(page), (len(rows) + SIZE - 1) // SIZE))
        return dict(
            total=len(rows), size=SIZE, page=p, rows=rows[(p - 1) * SIZE : p * SIZE]
        )
    data, s = _stored(q, selected, uid)
    return dict(
        **_page(data["grid"], page),
        caption=data["caption"],
        title=data["title"],
        export=s["export"],
    )


def _output(data, mode):
    g = data["grid"]
    c.require(mode in ("xlsx", "print", "pdf") and g["rows"], "请选择输出方式和报表。")
    c.require(
        len(g["rows"]) <= (10000 if mode == "xlsx" else 1000),
        "每次最多导出一万行 Excel 或一千行打印明细，请缩小范围。",
    )
    values = [r["values"] for r in g["rows"]]
    args = [data["title"], data["caption"], f"共 {len(values)} 行", g["headers"]]
    if mode == "xlsx":
        return output.workbook(*args, values)

    def fmt(v):
        if isinstance(v, (float, Decimal)):
            return f"{v:.6f}".rstrip("0").rstrip(".") or "0"
        return str(v) if v is not None else ""

    html = output.print_table(*args, [[fmt(v) for v in row] for row in values], NOTE)
    return html if mode == "print" else output.pdf_from_html(html)


@frappe.whitelist(methods=["POST"])
def download(filters, mode, uid=""):
    if uid:
        q, _, _, selected, _ = _query(filters)
        data, s = _stored(q, selected, uid)
        targets = [s]
    else:
        x = _load(filters)
        c.require(_any(x), "请选择有库存记录的范围。")
        data = _snapshot(x)
        targets = list(x.target.values())
    c.permission(all(s["export"] for s in targets), "请缩小到有导出权限的学校范围。")
    content = _output(data, mode)
    c.require(len(content) < 20 * 1024 * 1024, "文件过大，请缩短周期。")
    f = data["filters"]
    for s in targets:
        directory._event(
            "打印库存报表" if mode == "print" else "导出库存报表",
            uid or data["title"],
            f"{f['start']} 至 {f['end']} · {mode} · {len(data['grid']['rows'])} 行",
            s["id"],
        )
    if mode == "print":
        return dict(html=content)
    return dict(
        filename=f"{data['title']}_{f['start']}_{f['end']}.{mode}",
        content=base64.b64encode(content).decode("ascii"),
    )


def ai_report(data):
    x = _load(data)
    q = x.q
    c.permission(
        (q.company or q.view == "analysis")
        and q.view in ("", "balance", "analysis")
        and flow._configured()
    )
    c.require(x.rows, "暂无可分析的库存记录。")
    a = book.indicators(x.rows, False)
    facts = {
        "入库单": a["inbound"],
        "出库单": a["outbound"],
        "退库单": a["returned"],
        "食材种数": a["foods"],
        "需核对的分仓食材数": a["alerts"],
        "同仓同食材至少三单退库": sum("多次退库" in r["flags"] for r in x.rows),
        "正结存且三十天未动": sum("30 天未动" in r["flags"] for r in x.rows),
        "损耗行数": sum(h["label"] == "损耗" for r in x.rows for h in r["history"]),
        "出库有提醒行数": sum(
            bool(e["flags"]) for _, e in book.hits(x.rows, q, "outbound")
        ),
    }
    if q.view == "analysis" and not q.company:
        amounts = [v for _, _, v in book.comparable(x.rows)]
        facts.update(
            {
                "已选学校数": len(x.target),
                "可比食材组数": len(amounts),
                "同食材最高总耗用达到最低两倍的组数": sum(
                    max(v.values()) >= 2 * min(v.values()) for v in amounts
                ),
            }
        )
    ref = min(x.rows, key=lambda r: (r["company"], r["site"]))
    return frappe._dict(company=ref["company"], name=ref["site"]), dict(
        basis=school.digest(sorted(x.target), _digest(_visible(x.grid))),
        topic=TOPIC,
        title="库存报表分析",
        date=_filters(q),
        period=f"{q.start} 至 {q.end}",
        facts=facts,
    )


@frappe.whitelist(methods=["GET"])
def preview(filters):
    site, report = ai_report(filters)
    return dict(facts=report["facts"], fingerprint=flow._fingerprint(site, report))


@frappe.whitelist(methods=["POST"])
def analyze(filters, fingerprint, consent):
    c.require(consent == "DeepSeek", "请先确认匿名统计。")
    site, report = ai_report(filters)
    c.require(
        fingerprint == flow._fingerprint(site, report), "数据已变化，请重新预览。"
    )
    prompt = (
        "跨校对比仅指同食材同单位总耗用量，未按就餐人次折算，先核对供餐规模，无可比数据不要推断差异。根据匿名库存统计，按优先级给出出库异常、退库频次、长期结存的人工核对建议。提醒可能重叠，不得认定违规，不推算金额。"
        + json.dumps(report["facts"], ensure_ascii=False)
    )
    return flow._launch(site, TOPIC, report["date"], report, fingerprint, prompt)
