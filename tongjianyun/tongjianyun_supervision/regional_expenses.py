"""Read-only school spending analysis. Every call rechecks school and data-level access."""

import csv
import io
from collections import defaultdict
from datetime import timedelta

import frappe
from frappe.utils import cint, getdate, today

from tongjianyun.canteen_ops import common as c
from tongjianyun.tongjianyun_supervision import (
    expense_sources as expense,
)
from tongjianyun.tongjianyun_supervision import (
    fund_book as book,
)
from tongjianyun.tongjianyun_supervision import (
    fund_sources as sources,
)
from tongjianyun.tongjianyun_supervision import (
    regional_board as board,
)
from tongjianyun.tongjianyun_supervision import (
    regional_funds as funds,
)


def _targets(filters, now):
    schools, areas = funds.scope(expenses=True)
    q, selected = funds._query(filters, schools, now, expense.CATEGORIES)
    return schools, areas, q, selected


def _collect(q, schools, now, compare=False):
    breakdown = []
    rows = []
    students = {co: dict(students=None) for co in schools}
    if students and compare:
        board._enrollment(students, min(q.end, now))
    for co, school in schools.items():
        policies, centers = sources.policy_records(co, school["sites"], q.end)
        data, issues = expense.load(school, q.start, q.end, now, policies, centers)
        totals = expense.summarize(data)
        if compare:
            count = students[co]["students"]
            value = totals["expense"]
            previous = [
                funds._prior(school, a, b, policies, centers, root="Expense")
                if value is not None and not issues
                else None
                for a, b in funds.comparisons(q.start, q.end)
            ]
            totals.update(
                per_student=value / count
                if value is not None and count and not issues
                else None,
                previous=previous[0],
                year_ago=previous[1],
            )
        if not issues and not data:
            issues = ["已配置，本期未见支出记录"]
        breakdown.append(
            dict(
                id=co,
                title=school["title"],
                reported=bool(data),
                issues_text=issues,
                **totals,
            )
        )
        rows.extend(data)
    return rows, breakdown


def _summary(rows, schools):
    totals = expense.summarize(rows)
    for key in ("previous", "year_ago"):
        amounts = [s[key] for s in schools]
        value = sum(amounts) if amounts and None not in amounts else None
        totals[key] = value
        totals[key + "_rate"] = book.ratio(totals["expense"], value)
    food = expense.summarize(r for r in rows if r["category"] == expense.FOOD)
    totals["food"] = food["expense"]
    totals["other"] = expense.summarize(
        r for r in rows if r["category"] != expense.FOOD
    )["expense"]
    return totals


def _timeline(q, rows):
    series = defaultdict(list)
    for row in rows:
        series[book.bucket(book.day(row["date"]), q.grain)].append(row)
    periods = dict.fromkeys(
        book.bucket(q.start + timedelta(days=i), q.grain)
        for i in range((q.end - q.start).days + 1)
    )
    return [dict(period=k, **expense.summarize(series[k])) for k in periods]


def _visible(q, schools, rows):
    for r in rows:
        if not schools[r["company"]]["detail"]:
            continue
        if q.category and q.category != r["category"]:
            continue
        if q.exception and (
            not r["flags"]
            or q.exception != "全部异常"
            and q.exception not in r["flags"]
        ):
            continue
        if q.search and not any(
            q.search.casefold() in r[k].casefold()
            for k in (
                "date",
                "number",
                "supplier",
                "document",
                "canteen",
                "center",
                "category",
                "mode",
            )
        ):
            continue
        yield r


def _public(r, *, detail=False, proof=False):
    hidden = {"gl", "chain"}
    record = {k: v for k, v in r.items() if k not in hidden and not k.startswith("_")}
    if detail:
        record["chain"] = {
            k: v
            for k, v in r["chain"].items()
            if proof or k not in ("journals", "requests")
        }
        record["proof"] = proof
        if proof:
            record["gl"] = r["gl"]
    return record


@frappe.whitelist(methods=["GET"])
def dashboard(filters=None, page=1, size=20):
    now = getdate(today())
    schools, areas, q, selected = _targets(filters, now)
    size = cint(size)
    c.require(size in (20, 50, 100) and cint(page) > 0, "请核对分页。")
    rows, by_school = _collect(q, selected, now, compare=True)
    summary = _summary(rows, by_school)
    data = sorted(
        _visible(q, selected, rows),
        key=lambda r: (r["date"], r["number"], r["center"]),
        reverse=True,
    )
    page = min(cint(page), max(1, (len(data) + size - 1) // size))
    categories = [
        dict(
            title=label, **expense.summarize(r for r in rows if r["category"] == label)
        )
        for label in expense.CATEGORIES
    ]
    return dict(
        today=str(now),
        filters=q,
        areas=areas,
        schools=[
            {k: v for k, v in s.items() if k != "sites"} for s in schools.values()
        ],
        terms=funds._terms(selected),
        by_school=by_school,
        summary=summary,
        categories=categories,
        comparison_dates=funds.comparisons(q.start, q.end),
        timeline=_timeline(q, rows),
        flags=sorted(
            {f for r in rows if selected[r["company"]]["detail"] for f in r["flags"]}
        ),
        records=[_public(r) for r in data[(page - 1) * size : page * size]],
        page=page,
        size=size,
        total=len(data),
        detailed=sum(s["detail"] for s in selected.values()),
        can_export=bool(selected) and all(s["export"] for s in selected.values()),
    )


@frappe.whitelist(methods=["GET"])
def detail(key, company, filters=None):
    now = getdate(today())
    _, _, q, selected = _targets(filters, now)
    c.permission(
        isinstance(key, str)
        and isinstance(company, str)
        and company in selected
        and selected[company]["detail"]
    )
    school = selected[company]
    rows, _ = _collect(q, {company: school}, now)
    item = next((r for r in _visible(q, selected, rows) if r["key"] == key), None)
    c.permission(item, "未找到可见记录，请核对学校、筛选条件和支出明细授权。")
    return _public(item, detail=True, proof=school["proof"])


@frappe.whitelist(methods=["POST"])
def download(filters=None, kind="records"):
    now = getdate(today())
    _, _, q, selected = _targets(filters, now)
    c.permission(
        selected and all(s["export"] for s in selected.values()),
        "请仅选择已取得支出导出权限的学校。",
    )
    c.require(kind in ("records", "summary"), "请选择支出明细或学校汇总。")
    rows, by_school = _collect(q, selected, now)
    out = io.StringIO()
    writer = csv.writer(out, quoting=csv.QUOTE_ALL)

    def write(values):
        writer.writerow([funds._safe(v) for v in values])
        c.require(out.tell() <= 16000000, "请按学校或缩短日期范围后导出。")

    header = ["会计支出", "发票应付", "实际付款", "收回退款", "本期发票当前待付"]
    if kind == "summary":
        write(
            ["学校", "开始日期", "结束日期", "本位币", *header, "异常笔数", "数据说明"]
        )
        for r in by_school:
            write(
                [
                    r["title"],
                    q.start,
                    q.end,
                    q.currency,
                    *(r[k] for k in expense.METRICS),
                    r["issues"],
                    "、".join(r["issues_text"]),
                ]
            )
    else:
        write(
            [
                "学校",
                "食堂",
                "成本中心",
                "记账日期",
                "本位币",
                "单据",
                "单号",
                "供应商",
                "分类",
                "方式",
                *header,
                "到期日",
                "异常",
            ]
        )
        for index, r in enumerate(_visible(q, selected, rows), 1):
            c.require(index <= 50000, "请按学校或缩短日期范围后导出。")
            write(
                [
                    selected[r["company"]]["title"],
                    r["canteen"],
                    r["center"],
                    r["date"],
                    q.currency,
                    r["document"],
                    r["number"],
                    r["supplier"],
                    r["category"],
                    r["mode"],
                    *(r[k] for k in expense.METRICS),
                    r["due"],
                    "、".join(r["flags"]),
                ]
            )
    return out.getvalue()
