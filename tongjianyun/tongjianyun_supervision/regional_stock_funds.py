"""Read-only regional canteen stock balances and ledger drill-down."""

import csv
import io
from collections import defaultdict

import frappe
from frappe.utils import cint, getdate, now_datetime, today

from tongjianyun.canteen_ops import common as c
from tongjianyun.tongjianyun_supervision import (
    regional_board as board,
)
from tongjianyun.tongjianyun_supervision import (
    regional_funds as funds,
)
from tongjianyun.tongjianyun_supervision import (
    stock_fund_book as book,
)
from tongjianyun.tongjianyun_supervision import (
    stock_fund_sources as sources,
)


def context(filters):
    now = getdate(today())
    schools, areas = funds.scope(stock=True)
    q, selected = funds._query(
        filters,
        schools,
        now,
        categories=None,
        extra_fields=("warehouse", "site", "current"),
    )
    c.require(q.current in ("", "1"), "请核对库存查询模式。")
    if q.current:
        q.start, q.end = now.replace(day=1), now
    c.require(q.end <= now, "截止日期不能超过今天。")
    return schools, areas, q, selected, now


def collect(q, schools, students=False):
    rows = []
    totals = []
    population = {co: {"students": None} for co in schools}
    if students and population:
        board._enrollment(population, q.end)
    days = (q.end - q.start).days + 1
    for co, school in schools.items():
        items, warnings, seen = sources.load(school, q.start, q.end)
        metrics = book.total(items, days, seen=seen)
        count = population[co]["students"]
        per_student = (
            metrics["closing"] / count if count and seen and not warnings else None
        )
        totals.append(
            dict(
                id=co,
                title=school["title"],
                reported=seen,
                issues_text=warnings,
                per_student=per_student,
                **metrics,
            )
        )
        rows.extend(items)
    return rows, totals


def visible(q, rows):
    for row in rows:
        if (q.site and q.site != row["site"]) or (
            q.warehouse and q.warehouse != row["warehouse"]
        ):
            continue
        if q.category and q.category != row["category"]:
            continue
        if q.exception and (
            not row["flags"]
            or (q.exception != "全部异常" and q.exception not in row["flags"])
        ):
            continue
        if q.search and not any(
            q.search.casefold() in str(row[k]).casefold()
            for k in ("code", "food", "canteen", "warehouse", "category")
        ):
            continue
        yield row


def public(r):
    return {k: v for k, v in r.items() if k not in ("history", "lots")}


@frappe.whitelist(methods=["GET"])
def dashboard(filters=None, page=1, size=20):
    schools, areas, q, selected, now = context(filters)
    size = cint(size)
    c.require(cint(page) > 0 and size in (20, 50, 100), "请核对分页。")
    rows, by_school = collect(q, selected, True)
    seen = any(s["reported"] for s in by_school)
    days = (q.end - q.start).days + 1
    groups = defaultdict(list)
    for r in rows:
        groups[r["category"]].append(r)
    categories = [
        dict(title=k, **book.total(v, days)) for k, v in sorted(groups.items())
    ]
    detail_rows = [r for r in rows if selected[r["company"]]["detail"]]
    data = sorted(
        visible(q, detail_rows),
        key=lambda r: (-r["closing"], r["company"], r["warehouse"], r["code"]),
    )
    page = min(cint(page), max(1, (len(data) + size - 1) // size))
    sites = sorted(
        {
            (r["site"], selected[r["company"]]["title"] + " · " + r["canteen"])
            for r in detail_rows
        }
    )
    warehouses = sorted(
        {r["warehouse"] for r in detail_rows if not q.site or r["site"] == q.site}
    )
    return dict(
        today=str(now),
        checked=str(now_datetime())[:19],
        filters=q,
        areas=areas,
        schools=[
            {k: v for k, v in s.items() if k != "sites"} for s in schools.values()
        ],
        terms=funds._terms(selected),
        by_school=by_school,
        summary=book.total(rows, days, seen=seen),
        categories=categories,
        timeline=book.series(rows, q.start, q.end, q.grain, seen=seen),
        sites=sites,
        warehouses=warehouses,
        flags=sorted({flag for r in detail_rows for flag in r["flags"]}),
        records=[public(r) for r in data[(page - 1) * size : page * size]],
        total=len(data),
        page=page,
        size=size,
        detailed=sum(s["detail"] for s in selected.values()),
        can_export=bool(selected) and all(s["export"] for s in selected.values()),
    )


@frappe.whitelist(methods=["GET"])
def detail(company, key, filters=None, page=1):
    _, _, q, schools, _ = context(filters)
    c.permission(
        isinstance(company, str)
        and company in schools
        and schools[company]["detail"]
        and isinstance(key, str)
    )
    c.require(cint(page) > 0, "页码无效。")
    rows, _ = collect(q, {company: schools[company]})
    row = next((r for r in visible(q, rows) if r["key"] == key), None)
    c.permission(row, "请核对选择的学校、仓库、时间和库存资金明细权限。")
    history = row["history"]
    total = len(history)
    page = min(cint(page), max(1, (total + 49) // 50))
    return dict(
        **public(row),
        lots=row["lots"],
        history=history[(page - 1) * 50 : page * 50],
        page=page,
        total=total,
    )


@frappe.whitelist(methods=["POST"])
def download(filters=None, kind="records"):
    _, _, q, schools, _ = context(filters)
    c.permission(
        schools and all(s["export"] for s in schools.values()),
        "请仅选择已取得库存资金导出授权的学校。",
    )
    c.require(kind in ("summary", "records"), "请选择学校汇总或库存资金明细。")
    rows, totals = collect(q, schools)
    out = io.StringIO()
    csvout = csv.writer(out, quoting=csv.QUOTE_ALL)
    fields = (
        "opening",
        "inbound",
        "outbound",
        "transfer",
        "adjustment",
        "variance",
        "closing",
        "loss",
        "expiring",
        "expired",
        "turnover",
        "days",
    )
    headings = [
        "期初",
        "入库",
        "出库（含损耗）",
        "调拨净额",
        "盘点及估值调整",
        "核对差额",
        "期末",
        "其中损耗",
        "临期估算",
        "过期估算",
        "周转次数",
        "周转天数",
    ]
    more = (
        ["食堂", "仓库", "食材编码", "食材", "分类", "单位", "期末数量", "估值单价"]
        if kind == "records"
        else []
    )
    csvout.writerow(
        ["学校", "开始日期", "截止日期", "本位币", *more, *headings, "核对提示"]
    )
    data = visible(q, rows) if kind == "records" else totals
    for index, r in enumerate(data, 1):
        c.require(index <= 50000, "请缩小导出范围，每次最多 5 万行。")
        if kind == "records":
            title = schools[r["company"]]["title"]
            extra = [
                r[k]
                for k in (
                    "canteen",
                    "warehouse",
                    "code",
                    "food",
                    "category",
                    "unit",
                    "qty",
                    "rate",
                )
            ]
            notes = r["flags"]
        else:
            title = r["title"]
            extra = []
            notes = r["issues_text"]
        csvout.writerow(
            [
                funds._safe(v)
                for v in [
                    title,
                    q.start,
                    q.end,
                    q.currency,
                    *extra,
                    *(r[k] for k in fields),
                    "、".join(notes),
                ]
            ]
        )
        c.require(out.tell() <= 16000000, "请缩小导出范围。")
    return out.getvalue()
