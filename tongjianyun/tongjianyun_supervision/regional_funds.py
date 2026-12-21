"""Regional canteen income and expense oversight. All access is read only."""

import calendar
import csv
import io
from collections import defaultdict
from datetime import date, timedelta

import frappe
from frappe.utils import cint, getdate, today

from tongjianyun.canteen_ops import common as c
from tongjianyun.tongjianyun_supervision import (
    directory,
    geography,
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


def scope(*, expenses=False, stock=False, balance=False, settlements=False, inventory=False):
    summary_right = "expenses" if expenses else "funds"
    detail_right = "expense_detail" if expenses else "fund_detail"
    export_right = "expense_export" if expenses else "fund_export"
    if stock:
        summary_right, detail_right, export_right = (
            "stock_funds",
            "stock_detail",
            "stock_export",
        )
    if inventory:
        summary_right, detail_right, export_right = "inv_reports", "inv_amount", "inv_export"
    if settlements:
        summary_right, detail_right, export_right = "settlements", "settle_detail", "settle_export"
    if balance:
        summary_right = "meal_balance"
    role, allowed = board._scope()
    rows, _ = directory._records(role, allowed)
    records = {
        s["company"]: s
        for s in rows
        if s["company"] and not s["disabled"] and summary_right in s["rights"]
    }
    c.permission(
        records or role in directory.ADMIN,
        "请联系管理员逐校开通库存报表。"
        if inventory
        else "请联系管理员逐校开通线上结算汇总。"
        if settlements
        else "请联系管理员逐校开通膳食经费收支平衡。"
        if balance
        else "请联系管理员逐校开通库存资金汇总。"
        if stock
        else "请联系管理员逐校开通资金支出汇总。"
        if expenses
        else "请联系管理员逐校开通资金收支汇总。",
    )
    if not records:
        return {}, []
    schools = {}
    areas = geography.locations(records)
    for co in board._rows(
        "Company",
        dict(name=board._inside(records), is_group=0),
        "name default_currency",
    ):
        info = records[co.name]
        rights = info["rights"]
        schools[co.name] = dict(
            id=co.name,
            title=info["school_name"],
            area=info["area_label"],
            areas=areas.get(co.name, {}).get("codes", []),
            currency=co.default_currency,
            sites={},
            detail=detail_right in rights,
            export=detail_right in rights and export_right in rights,
            **(
                {"proof": detail_right in rights and "expense_proof" in rights}
                if expenses
                else {}
            ),
        )
        if inventory:
            schools[co.name].update(amount="inv_amount" in rights, export="inv_export" in rights,
                                    archive="inv_archive" in rights)
        if settlements:
            schools[co.name]["proof"] = detail_right in rights and "settle_proof" in rights
        if balance:
            schools[co.name].update(
                receipts="funds" in rights,
                payments="expenses" in rights,
                detail="fund_detail" in rights,
                expense_detail="expense_detail" in rights,
                proof="expense_proof" in rights,
                stock="stock_funds" in rights,
                basis="balance_basis" in rights,
                rule="balance_rule" in rights,
                export="balance_export" in rights,
            )
    if schools:
        for r in board._rows(
            c.CANTEEN,
            dict(company=board._inside(schools), disabled=0),
            "name company canteen_name",
        ):
            if r.company in schools:
                schools[r.company]["sites"][r.name] = r.canteen_name or r.name
    codes = {a for s in schools.values() for a in s["areas"]}
    return schools, [
        dict(id=k, title=r["label"]) for k, r in geography.paths().items() if k in codes
    ]


def _terms(schools):
    if not schools or not frappe.db.table_exists("Academic Term"):
        return []
    terms = set()
    for r in board._rows(
        "Academic Term",
        dict(company=board._inside(schools)),
        "company term_name term_start_date term_end_date",
    ):
        if r.company in schools and r.term_start_date and r.term_end_date:
            terms.add((str(r.term_start_date), str(r.term_end_date), r.term_name))
    return [dict(start=a, end=b, title=t) for a, b, t in sorted(terms, reverse=True)]


def _query(filters, schools, now, categories=book.CATEGORIES, extra_fields=()):
    raw = (
        frappe.parse_json(filters)
        if isinstance(filters, str)
        else ({} if filters is None else filters)
    )
    c.require(isinstance(raw, dict), "请核对资金查询条件。")
    q = frappe._dict()
    for key in (
        "start",
        "end",
        "company",
        "area",
        "currency",
        "category",
        "search",
        "grain",
        "exception",
        *extra_fields,
    ):
        val = raw.get(key, "")
        c.require(isinstance(val, str) and len(val) <= 180, "请核对资金查询条件。")
        q[key] = val.strip()
    if not q.start and not q.end:
        q.start, q.end = now.replace(day=1), now
    else:
        try:
            q.start, q.end = date.fromisoformat(q.start), date.fromisoformat(q.end)
        except ValueError:
            frappe.throw("请填写有效起止日期。")
    c.require(
        0 <= (q.end - q.start).days < 366 and 1901 <= q.start.year <= 9998,
        "单次可查询 1 至 366 天。",
    )
    q.grain = q.grain or ("month" if (q.end - q.start).days > 62 else "day")
    c.require(
        q.grain in ("day", "week", "month")
        and (categories is None or q.category in ("", *categories)),
        "请核对统计粒度或分类。",
    )
    if q.company:
        c.permission(q.company in schools)
    targets = {
        k: v
        for k, v in schools.items()
        if (not q.area or q.area in v["areas"]) and (not q.company or k == q.company)
    }
    c.permission(targets or not schools)
    currencies = sorted({r["currency"] for r in targets.values() if r["currency"]})
    q.currency = q.currency or (currencies[0] if currencies else "")
    c.require(not targets or q.currency in currencies, "请选择学校对应的本位币。")
    return q, {k: v for k, v in targets.items() if v["currency"] == q.currency}


def shift(d, months):
    year, m = divmod(d.year * 12 + d.month - 1 + months, 12)
    return date(year, m + 1, min(d.day, calendar.monthrange(year, m + 1)[1]))


def comparisons(first, last):
    prior_end = first - timedelta(days=1)
    if first.day == 1 and last.month == first.month and last.year == first.year:
        prior_start = shift(first, -1)
        if last.day < calendar.monthrange(last.year, last.month)[1]:
            prior_end = shift(last, -1)
    else:
        prior_start = prior_end - (last - first)
    return [(prior_start, prior_end), (shift(first, -12), shift(last, -12))]


def _prior(school, first, last, policies, centers, *, root="Income"):
    periods, issues = book.coverage(first, last, school["sites"], policies, centers)
    if not periods or issues:
        return None
    co = school["id"]
    accounts = [
        a.name for a in sources.accounts_for(co).values() if a.root_type == root
    ]
    if not accounts:
        return None
    lines = board._rows(
        "GL Entry",
        dict(
            company=co,
            is_cancelled=0,
            account=board._inside(accounts),
            posting_date=("between", [first, last]),
            cost_center=board._inside(periods),
        ),
        "company posting_date cost_center credit debit",
    )
    values = [
        (book.money(r.credit) - book.money(r.debit)) * (-1 if root == "Expense" else 1)
        for r in lines
        if r.company == co
        and book.match(periods, r.cost_center, book.day(r.posting_date))
    ]
    return sum(values) if values else None


def _collect(q, targets, now, compare=False):
    by_school = []
    rows = []
    for company, school in targets.items():
        policies, centers = sources.policy_records(company, school["sites"], q.end)
        entries, issues = sources.load(school, q.start, q.end, now, policies, centers)
        totals = book.summarize(entries)
        if not entries and not issues:
            issues = ["已配置，本期未见有效收支"]
        if compare:
            prior = [
                _prior(school, a, b, policies, centers)
                if totals["income"] is not None and not issues
                else None
                for a, b in comparisons(q.start, q.end)
            ]
            totals.update(previous=prior[0], year_ago=prior[1])
        by_school.append(
            dict(
                id=company,
                title=school["title"],
                issues_text=issues,
                reported=any(
                    any(r[k] is not None for k in book.METRICS) for r in entries
                ),
                **totals,
            )
        )
        rows.extend(entries)
    return rows, by_school


def _visible_rows(q, schools, rows):
    for r in rows:
        if not schools[r["company"]]["detail"]:
            continue
        if all(r[k] is None for k in book.METRICS if k != "expense") and not r["flags"]:
            continue
        if q.category and r["category"] != q.category:
            continue
        if q.exception and (
            not r["flags"]
            or q.exception != "全部异常"
            and q.exception not in r["flags"]
        ):
            continue
        if q.search and not any(
            q.search.lower() in str(r[k]).lower()
            for k in ("number", "document", "canteen", "center", "mode", "category")
        ):
            continue
        yield r


def _public(row, detail=False):
    hidden = {"gl", "links", "events"} if not detail else set()
    return {k: v for k, v in row.items() if k not in hidden and not k.startswith("_")}


def _summary(rows, by_school):
    result = book.summarize(rows)
    for key in ("previous", "year_ago"):
        values = [s[key] for s in by_school]
        total = sum(values) if values and None not in values else None
        result[key] = total
        result[key + "_rate"] = book.ratio(result["income"], total)
    return result


def _classes(rows):
    groups = defaultdict(list)
    for r in rows:
        if any(r[k] is not None for k in book.METRICS if k != "expense") or r["flags"]:
            groups[r["category"]].append(r)
    return [dict(title=k, **book.summarize(groups[k])) for k in book.CATEGORIES]


@frappe.whitelist(methods=["GET"])
def dashboard(filters=None, page=1, size=20):
    schools, areas = scope()
    now = getdate(today())
    q, targets = _query(filters, schools, now)
    c.require(cint(size) in (20, 50, 100) and cint(page) > 0, "请核对分页。")
    size = cint(size)
    rows, by_school = _collect(q, targets, now, True)
    visible = sorted(
        _visible_rows(q, targets, rows),
        key=lambda r: (r["date"], r["number"], r["center"]),
        reverse=True,
    )
    flags = sorted(
        {v for r in rows if targets[r["company"]]["detail"] for v in r["flags"]}
    )
    page = min(cint(page), max(1, (len(visible) + size - 1) // size))
    return dict(
        filters=q,
        today=str(now),
        schools=[
            {k: v for k, v in sc.items() if k != "sites"} for sc in schools.values()
        ],
        areas=areas,
        terms=_terms(targets),
        summary=_summary(rows, by_school),
        by_school=by_school,
        categories=_classes(rows),
        timeline=book.timeline(rows, q.start, q.end, q.grain),
        comparison_dates=comparisons(q.start, q.end),
        flags=flags,
        records=[_public(r) for r in visible[(page - 1) * size : page * size]],
        total=len(visible),
        page=page,
        size=size,
        detailed=sum(1 for s in targets.values() if s["detail"]),
        can_export=bool(targets) and all(s["export"] for s in targets.values()),
    )


@frappe.whitelist(methods=["GET"])
def detail(key, company, filters=None):
    schools, _ = scope()
    now = getdate(today())
    q, targets = _query(filters, schools, now)
    c.permission(
        isinstance(company, str)
        and company in targets
        and targets[company]["detail"]
        and isinstance(key, str)
    )
    rows, _ = _collect(q, {company: targets[company]}, now)
    record = next((r for r in _visible_rows(q, targets, rows) if r["key"] == key), None)
    c.permission(record, "记录不可见，请刷新并核对学校及收入明细权限。")
    result = _public(record, True)
    if result["source"] in book.TYPES:
        changes = frappe.get_all(
            "Version",
            filters={"ref_doctype": result["source"], "docname": result["number"]},
            fields=["creation"],
            order_by="creation desc",
            limit_page_length=20,
        )
        result["events"] += [
            dict(label="变更记录", at=str(r.creation)) for r in changes
        ]
    return result


def _safe(value):
    if value is None:
        return ""
    if not isinstance(value, str):
        return value
    return (
        "'" + value
        if value.lstrip().startswith(("=", "+", "-", "@"))
        or value.startswith(("\t", "\r", "\n"))
        else value
    )


@frappe.whitelist(methods=["POST"])
def download(filters=None, kind="records"):
    schools, _ = scope()
    now = getdate(today())
    q, targets = _query(filters, schools, now)
    c.permission(
        targets and all(s["export"] for s in targets.values()),
        "请仅选择已取得资金导出授权的学校。",
    )
    c.require(kind in ("records", "summary"), "请选择收入明细或学校汇总。")
    rows, by_school = _collect(q, targets, now)
    out = io.StringIO()
    writer = csv.writer(out, quoting=csv.QUOTE_ALL)
    fields = ["收入", "实际到账", "退款", "应收", "当前待收"]
    if kind == "summary":
        writer.writerow(
            [
                "学校",
                "开始日期",
                "结束日期",
                "币种",
                *fields,
                "费用",
                "收支差额",
                "数据说明",
            ]
        )
        for s in by_school:
            writer.writerow(
                [
                    _safe(s["title"]),
                    q.start,
                    q.end,
                    q.currency,
                    s["income"],
                    s["received"],
                    s["refund"],
                    s["billed"],
                    s["open"],
                    s["expense"],
                    s["balance"],
                    _safe("、".join(s["issues_text"])),
                ]
            )
    else:
        writer.writerow(
            [
                "学校",
                "食堂",
                "成本中心",
                "记账日期",
                "币种",
                "来源",
                "单号",
                "分类",
                "收款方式",
                *fields,
                "异常",
            ]
        )
        for index, r in enumerate(_visible_rows(q, targets, rows), 1):
            c.require(
                index <= 50000 and out.tell() < 16000000, "请分学校或缩短日期后导出。"
            )
            writer.writerow(
                [
                    _safe(v)
                    for v in (
                        targets[r["company"]]["title"],
                        r["canteen"],
                        r["center"],
                        r["date"],
                        q.currency,
                        r["document"],
                        r["number"],
                        r["category"],
                        r["mode"],
                        r["income"],
                        r["received"],
                        r["refund"],
                        r["billed"],
                        r["open"],
                        "、".join(r["flags"]),
                    )
                ]
            )
    return out.getvalue()
