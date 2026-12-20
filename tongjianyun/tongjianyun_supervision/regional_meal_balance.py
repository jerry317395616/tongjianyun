"""Read-only meal funding balances with independently authorized evidence and alert settings."""

import csv
import io
import json

import frappe
from frappe.utils import cint, getdate, today

from tongjianyun.canteen_ops import common as c
from tongjianyun.canteen_ops import flow_assistant as flow
from tongjianyun.tongjianyun_supervision import (
    balance_basis as basis,
)
from tongjianyun.tongjianyun_supervision import (
    balance_book as book,
)
from tongjianyun.tongjianyun_supervision import (
    directory,
)
from tongjianyun.tongjianyun_supervision import (
    expense_sources as expenses,
)
from tongjianyun.tongjianyun_supervision import (
    fund_book as income,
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
from tongjianyun.tongjianyun_supervision import (
    stock_fund_book as stock_book,
)
from tongjianyun.tongjianyun_supervision import (
    stock_fund_sources as stock_sources,
)

TOPIC = "regional_meal_balance"


def context(filters, company=None):
    now = getdate(today())
    schools, areas = funds.scope(balance=True)
    q, selected = funds._query(filters, schools, now)
    c.require(q.end <= now, "截止日期不能超过今天。")
    if company is not None:
        c.permission(isinstance(company, str) and company in selected)
        selected = {company: selected[company]}
    return schools, areas, q, selected, now


def _one(filters, company):
    c.permission(isinstance(company, str) and company)
    _, _, q, selected, now = context(filters, company)
    return selected[company], q, now


def _ledger(school, first, last, policies, centers):
    co = school["id"]
    periods, _ = income.coverage(first, last, school["sites"], policies, centers)
    if not periods:
        return []
    accounts = {
        k: a
        for k, a in sources.accounts_for(co).items()
        if a.root_type in ("Income", "Expense")
    }
    if not accounts:
        return []
    data = board._rows(
        "GL Entry",
        dict(
            company=co,
            is_cancelled=0,
            posting_date=("between", [first, last]),
            cost_center=board._inside(periods),
            account=board._inside(accounts),
        ),
        sources.GL_FIELDS + " is_opening is_cancelled",
    )
    return book.entry_rows(data, accounts, company=co, periods=periods)


def _load(school, q, now, rule, *, detail=False):
    co = school["id"]
    records = basis.evidence(school, q)
    policies, centers = sources.policy_records(co, school["sites"], q.end)
    anchor = book.latest(records, book.OPENING, q.start, q.end)
    first = min(q.start, funds.shift(q.end.replace(day=1), -rule["months"]))
    if anchor:
        first = min(first, income.day(anchor.start_date))
    ledger = _ledger(school, first, q.end, policies, centers)
    current = book.in_period(ledger, q.start, q.end)
    result = book.evaluate(school, q, records, ledger, policies, centers, rule)
    classes = {}
    incoming, outgoing = [], []
    if current or detail:
        incoming, in_notes = sources.load(
            school, q.start, q.end, now, policies, centers
        )
        outgoing, out_notes = expenses.load(
            school, q.start, q.end, now, policies, centers
        )
        for side, rows in [("income", incoming), ("expense", outgoing)]:
            for r in rows:
                classes[side, r["key"]] = r["category"]
        if any(r["flags"] for r in incoming):
            result["flags"].append("收入单据待核对")
        if any(r["flags"] for r in outgoing):
            result["flags"].append("支出单据待核对")
        if detail:
            extras = list(
                dict.fromkeys(
                    s for s in in_notes + out_notes if s not in result["issues_text"]
                )
            )
            result["issues_text"].extend(extras)
    result["pending"] = sum(
        r.state == book.PENDING and basis.relevant(r, q) for r in records
    )
    if result["pending"]:
        result["issues_text"].append("本期有依据待复核")
    result["rule"] = dict(months=rule["months"], limit=rule["limit"])
    if detail:
        result["basis_records"] = (
            basis.public_records(records, q) if school["basis"] else []
        )
        result["structure"] = book.structure(current, classes)
        result["timeline"] = (
            book.monthly(current, q.start, q.end, result["opening"])
            if result["reported"]
            else []
        )
        result["cash"] = _cash(
            incoming if school["receipts"] else [],
            outgoing if school["payments"] else [],
        )
        if not (school["receipts"] and school["payments"]):
            result["cash"]["net"] = None
        result["links"] = _links(school, incoming, outgoing)
        result["stock"] = None
        if school["stock"]:
            items, issues, seen = stock_sources.load(school, q.start, q.end)
            totals = stock_book.total(items, (q.end - q.start).days + 1, seen=seen)
            result["stock"] = dict(closing=totals["closing"], issues=issues)
    return result, current, classes


def _cash(incoming, outgoing):
    inc = income.summarize(incoming)
    exp = expenses.summarize(outgoing)
    return dict(
        received=inc["received"],
        refund=inc["refund"],
        paid=exp["paid"],
        returned=exp["returned"],
        receivable=inc["open"],
        payable=exp["open"],
        net=(inc["net"] or book.ZERO) - (exp["net"] or book.ZERO)
        if inc["net"] is not None or exp["net"] is not None
        else None,
    )


def _links(school, incoming, outgoing):
    links = []
    for kind, allowed, rows in [
        ("income", school["detail"], incoming),
        ("expense", school["expense_detail"], outgoing),
    ]:
        if not allowed:
            continue
        for r in rows:
            if r["source"] == "Period Closing Voucher":
                continue
            if (
                kind == "income"
                and all(r[k] is None for k in income.METRICS if k != "expense")
                and not r["flags"]
            ):
                continue
            links.append(
                dict(
                    key=r["key"],
                    side=kind,
                    document=r["document"],
                    date=r["date"],
                    number=r["number"],
                    amount=r[kind],
                )
            )
    return sorted(links, key=lambda r: (r["date"], r["number"]), reverse=True)


def _report(q, selected, now):
    rules = basis.rules(selected)
    schools = []
    valid = []
    labels = {}
    for co, school in selected.items():
        row, entries, classes = _load(school, q, now, rules[co])
        schools.append(row)
        if row["reported"]:
            valid.extend(entries)
            labels.update(classes)
    totals = book.summary(schools)
    return dict(
        by_school=schools,
        summary=totals,
        structure=book.structure(valid, labels),
        timeline=book.monthly(valid, q.start, q.end, totals["opening"])
        if valid
        else [],
        can_export=bool(selected) and all(s["export"] for s in selected.values()),
        can_set=bool(selected) and all(s["rule"] for s in selected.values()),
        version=basis.version(rules),
    )


@frappe.whitelist(methods=["GET"])
def dashboard(filters=None):
    schools, areas, q, selected, now = context(filters)
    return dict(
        today=str(now),
        filters=q,
        areas=areas,
        schools=[
            {k: v for k, v in s.items() if k != "sites"} for s in schools.values()
        ],
        terms=funds._terms(selected),
        **_report(q, selected, now),
    )


@frappe.whitelist(methods=["GET"])
def detail(company, filters=None, page=1):
    s, q, now = _one(filters, company)
    rule = basis.rules([company])[company]
    result, _, _ = _load(s, q, now, rule, detail=True)
    links = result["links"]
    result["total"] = len(links)
    result["page"] = min(max(1, cint(page)), max(1, (len(links) + 19) // 20))
    pos = (result["page"] - 1) * 20
    result["links"] = links[pos : pos + 20]
    result["ai"] = None
    if result["reported"] and s["sites"] and flow._configured():
        site, report = _projection(s, q, result)
        result["ai"] = dict(
            facts=report["facts"], fingerprint=flow._fingerprint(site, report)
        )
    return result


@frappe.whitelist(methods=["POST"])
def register(company, kind, value, reference, filters=None):
    directory._locked()
    s, q, _ = _one(filters, company)
    return basis.propose(s, q, kind, value, reference)


@frappe.whitelist(methods=["POST"])
def review(company, name, version, decision, filters=None):
    directory._locked()
    s, q, _ = _one(filters, company)
    return basis.review(s, q, name, version, decision)


@frappe.whitelist(methods=["POST"])
def configure(version, months, limit="", filters=None):
    directory._locked()
    _, _, _, selected, _ = context(filters)
    return basis.save_rule(selected, version, months, limit)


def _projection(s, q, row):
    """Use only a fixed list of numeric aggregates. No document IDs, school names or user text."""
    site = frappe._dict(company=s["id"], name=sorted(s["sites"])[0])
    fields = [
        ("income", "确认收入"),
        ("expense", "确认费用"),
        ("balance", "本期结余"),
        ("rate", "结余率百分比"),
        ("opening", "期初结余"),
        ("closing", "期末结余"),
    ]
    facts = {
        name: format(row[k], ".2f") if row[k] is not None else None
        for k, name in fields
    }
    facts["需核对项数"] = len(row["issues_text"])
    facts["预警项数"] = len(row["flags"])
    return site, dict(
        topic=TOPIC,
        title="膳食经费收支平衡解读",
        facts=facts,
        date=dict(
            company=s["id"], start=str(q.start), end=str(q.end), currency=q.currency
        ),
        period=f"{q.start} 至 {q.end}",
    )


def ai_report(data):
    site, q, now = _one(
        dict(start=data["start"], end=data["end"], currency=data["currency"]),
        data["company"],
    )
    c.permission(site["sites"] and flow._configured())
    row, _, _ = _load(site, q, now, basis.rules([site["id"]])[site["id"]], detail=True)
    c.require(row["reported"], "请先核对财务政策和损益分录。")
    return _projection(site, q, row)


@frappe.whitelist(methods=["POST"])
def analyze(company, fingerprint, consent, filters=None):
    c.require(consent == "DeepSeek", "请先查看脱敏汇总并确认使用 DeepSeek。")
    s, q, _ = _one(filters, company)
    site, report = ai_report(
        dict(company=s["id"], start=str(q.start), end=str(q.end), currency=q.currency)
    )
    c.require(
        flow._fingerprint(site, report) == fingerprint, "数据已变化，请刷新后再生成。"
    )
    prompt = (
        "请对这所学校本期膳食经费做简短解读，说明需核对的数据和建议步骤。仅使用以下匿名汇总，金额为同一本位币。结余为确认收入减确认费用，不能当作现金余额。空值表示依据缺失，不推算，不下合规结论。"
        + json.dumps(report["facts"], ensure_ascii=False)
    )
    return flow._launch(site, TOPIC, report["date"], report, fingerprint, prompt)


@frappe.whitelist(methods=["POST"])
def download(filters=None):
    _, _, q, selected, now = context(filters)
    c.permission(
        selected and all(s["export"] for s in selected.values()),
        "请仅选择已授权专报导出的学校。",
    )
    data = _report(q, selected, now)
    out = io.StringIO()
    writer = csv.writer(out, quoting=csv.QUOTE_ALL)

    def write(*values):
        writer.writerow([funds._safe(v) for v in values])

    write("膳食经费收支平衡专报", q.start, q.end, q.currency, "报表生成日", now)
    fields = ("opening", "income", "expense", "balance", "closing", "rate")
    headings = (
        "期初结余",
        "确认收入",
        "确认费用",
        "本期结余",
        "期末结余",
        "结余率（%）",
    )
    write(
        "学校",
        *headings,
        "实际就餐学生数",
        "生均收入",
        "生均费用",
        "生均结余",
        "预警",
        "核对事项",
    )
    for r in data["by_school"]:
        write(
            r["title"],
            *(r[k] for k in fields),
            "待核实" if r["people"] is None else r["people"],
            r["per_income"],
            r["per_expense"],
            r["per_balance"],
            "、".join(r["flags"]),
            "、".join(r["issues_text"]),
        )
    t = data["summary"]
    write("可核算学校合计", *(t[k] for k in fields))
    write("纳入核算学校数", t["covered"], "已选学校数", len(selected))
    write("月份", "确认收入", "确认费用", "本期结余", "期末结余")
    for r in data["timeline"]:
        write(r["period"], r["income"], r["expense"], r["balance"], r["closing"])
    write("类别", "名称", "本期金额")
    for r in data["structure"]:
        write("收入" if r["kind"] == "income" else "费用", r["title"], r["amount"])
    write(
        "注",
        "空白为无可核实数据或不适用。单边入账仅计算账面差额。期初和期末合计须所有学校可核实。",
    )
    return out.getvalue()
