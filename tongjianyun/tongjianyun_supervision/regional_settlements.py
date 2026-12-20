"""Read-only, grant-scoped online meal settlement reporting."""

import csv
import io
import json

import frappe
from frappe.utils import cint, getdate, today
from tongjianyun.canteen_ops import common as c, flow_assistant as flow
from tongjianyun.tongjianyun_supervision import (
    regional_funds as funds,
    settlement_book as book,
)

TOPIC = "regional_settlements"


def context(filters, company=None):
    now = getdate(today())
    schools, areas = funds.scope(settlements=True)
    q, selected = funds._query(filters, schools, now, book.STAGES, ("supplier",))
    c.require(q.end <= now, "截止日期不能超过今天。")
    if company is not None:
        c.permission(isinstance(company, str) and company in selected)
        selected = {company: selected[company]}
    return schools, areas, q, selected, now


def _visible(q, row):
    if q.exception and (
        not row["flags"]
        or q.exception != "全部异常"
        and q.exception not in row["flags"]
    ):
        return False
    if (
        q.category
        and q.category != row["stage"]
        or q.supplier
        and q.supplier != row["supplier"]
    ):
        return False
    return not q.search or any(
        q.search.casefold() in row[k].casefold()
        for k in ("number", "invoice", "supplier", "statement", "canteen")
    )


def _public(row):
    return {
        k: v
        for k, v in row.items()
        if k not in ("payments", "prior", "orders", "receipts", "checks")
    }


def _report(q, selected, now):
    all_rows = []
    schools = []
    for key, s in selected.items():
        rows = book.load(s, q, now)
        schools.append(
            dict(
                id=key,
                title=s["title"],
                reported=bool(rows),
                detail=s["detail"],
                **book.summary(rows),
            )
        )
        all_rows.extend(rows)
    visible = [r for r in all_rows if selected[r["company"]]["detail"]]
    detail = sorted(
        (_public(r) for r in visible if _visible(q, r)),
        key=lambda r: (r["date"], r["number"]),
        reverse=True,
    )
    return dict(
        by_school=schools,
        summary=book.summary(all_rows),
        timeline=book.timeline(all_rows, q),
        suppliers=book.supplier_totals(visible),
        detailed=sum(s["detail"] for s in selected.values()),
        can_export=bool(selected) and all(s["export"] for s in selected.values()),
        flags=sorted({flag for r in visible for flag in r["flags"]}),
        stages=book.STAGES,
        records=detail,
    )


@frappe.whitelist(methods=["GET"])
def dashboard(filters=None, page=1, size=20):
    schools, areas, q, selected, now = context(filters)
    size = cint(size)
    c.require(size in (20, 50, 100) and cint(page) > 0, "请核对分页。")
    report = _report(q, selected, now)
    total = len(report["records"])
    page = min(cint(page), max(1, (total + size - 1) // size))
    report["records"] = report["records"][(page - 1) * size : page * size]
    return dict(
        today=str(now),
        filters=q,
        areas=areas,
        schools=[
            {k: v for k, v in s.items() if k != "sites"} for s in schools.values()
        ],
        terms=funds._terms(selected),
        page=page,
        total=total,
        size=size,
        **report,
    )


@frappe.whitelist(methods=["GET"])
def detail(company, number, filters=None):
    c.permission(isinstance(company, str) and isinstance(number, str))
    _, _, q, selected, now = context(filters, company)
    s = selected[company]
    c.permission(s["detail"])
    rows = book.load(s, q, now, proof=s["proof"])
    row = next((r for r in rows if r["number"] == number and _visible(q, r)), None)
    c.permission(row, "未找到有权查看的结算单，请刷新后重试。")
    return dict(row if s["proof"] else _public(row), proof=s["proof"])


def _projection(s, q, row):
    site = frappe._dict(company=s["id"], name=sorted(s["sites"])[0])
    facts = {
        name: format(row[k], ".2f") if row[k] is not None else None
        for k, name in zip(book.METRICS, book.TITLES, strict=True)
    }
    facts.update(
        {
            "有效申请笔数": row["valid"],
            "待核对笔数": row["excluded"],
            "异常笔数": row["issues"],
        }
    )
    return site, dict(
        topic=TOPIC,
        title="学校线上结算解读",
        facts=facts,
        date=dict(
            company=s["id"], start=str(q.start), end=str(q.end), currency=q.currency
        ),
        period=f"{q.start} 至 {q.end}",
    )


def ai_report(data):
    c.permission(isinstance(data.get("company"), str))
    _, _, q, selected, now = context(data, data["company"])
    s = selected[data["company"]]
    c.permission(s["sites"] and flow._configured())
    row = book.summary(book.load(s, q, now))
    c.require(row["valid"], "所选期间没有可核算的线上结算申请。")
    return _projection(s, q, row)


@frappe.whitelist(methods=["GET"])
def preview(company, filters=None):
    c.permission(isinstance(company, str))
    _, _, q, selected, now = context(filters, company)
    s = selected[company]
    row = book.summary(book.load(s, q, now))
    ai = None
    if row["valid"] and s["sites"] and flow._configured():
        site, report = _projection(s, q, row)
        ai = dict(facts=report["facts"], fingerprint=flow._fingerprint(site, report))
    return dict(**row, title=s["title"], id=s["id"], detail=s["detail"], ai=ai)


@frappe.whitelist(methods=["POST"])
def analyze(company, fingerprint, consent, filters=None):
    c.require(consent == "DeepSeek", "请先查看匿名数字并确认使用 DeepSeek。")
    c.permission(isinstance(company, str))
    _, _, q, _, _ = context(filters, company)
    site, report = ai_report(
        dict(company=company, start=str(q.start), end=str(q.end), currency=q.currency)
    )
    c.require(
        fingerprint == flow._fingerprint(site, report), "结算数据已变化，请重新预览。"
    )
    prompt = (
        "请根据匿名线上结算汇总给出简明核对建议。统计按申请日期，已结算金额为账面分摊，不代表银行清算。不要推测或代办审批付款。"
        + json.dumps(report["facts"], ensure_ascii=False)
    )
    return flow._launch(site, TOPIC, report["date"], report, fingerprint, prompt)


def _rows(data, kind, selected):
    if kind in ("details", "alerts"):
        yield [
            "学校",
            "食堂",
            "申请日期",
            "结算单",
            "对账单",
            "采购发票",
            "供应商",
            "审核状态",
            "进度",
            "申请金额",
            *book.TITLES,
            "银行勾兑",
            "异常",
        ]
        for r in data["records"]:
            yield [
                selected[r["company"]]["title"],
                r["canteen"],
                r["date"],
                r["number"],
                r["statement"],
                r["invoice"],
                r["supplier"],
                r["state"],
                r["stage"],
                r["requested"],
                *(r[k] for k in book.METRICS),
                r["bank"],
                "、".join(r["flags"]),
            ]
    else:
        yield [
            {"timeline": "申请期间", "by_school": "学校", "suppliers": "供应商"}[kind],
            "申请笔数",
            "有效笔数",
            *book.TITLES,
            "完成率（%）",
            "异常笔数",
            "待核对",
            "撤回或驳回",
        ]
        for r in data[kind]:
            yield [
                r.get("title") or r.get("period"),
                r["count"],
                r["valid"],
                *(r[k] for k in book.METRICS),
                round(r["rate"], 2) if r["rate"] is not None else None,
                r["issues"],
                r["excluded"],
                r["closed"],
            ]


@frappe.whitelist(methods=["POST"])
def download(filters=None, kind="by_school", output="csv"):
    _, _, q, selected, now = context(filters)
    c.permission(
        selected and all(s["export"] for s in selected.values()),
        "请仅选择已获结算导出权限的学校。",
    )
    c.require(
        kind in ("by_school", "details", "suppliers", "timeline", "alerts")
        and output in ("csv", "print"),
        "请核对报表。",
    )
    if kind == "alerts":
        q.exception = q.exception or "全部异常"
    if kind == "details":
        q.exception = ""
    data = _report(q, selected, now)
    rows = list(_rows(data, kind, selected))
    c.require(len(rows) <= 50001, "请缩小范围后再导出。")
    if output == "print":
        c.require(len(rows) <= 2001, "打印最多 2,000 行，请缩小范围或导出。")
        return rows
    out = io.StringIO()
    writer = csv.writer(out, quoting=csv.QUOTE_ALL)
    writer.writerow(
        [
            "线上结算监管",
            q.start,
            q.end,
            q.currency,
            "按申请日期统计，状态截至报表生成日",
            now,
        ]
    )
    for row in rows:
        writer.writerow([funds._safe(value) for value in row])
        c.require(out.tell() <= 16000000, "请缩小查询范围。")
    return out.getvalue()
