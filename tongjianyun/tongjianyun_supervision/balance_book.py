"""School meal operating results. All aggregation stays in the company's base currency."""

from collections import defaultdict
from datetime import timedelta
from decimal import Decimal

from tongjianyun.tongjianyun_supervision import (
    fund_book as book,
)
from tongjianyun.tongjianyun_supervision import (
    regional_funds as funds,
)

ZERO = book.ZERO
OPENING = "期初结余"
PEOPLE = "就餐人数"
PENDING = "待复核"
VERIFIED = "已复核"


def rate(value, income):
    if value is None or not income or income <= 0:
        return None
    return value * 100 / income


def latest(records, kind, start, end):
    matches = [
        r
        for r in records
        if r.basis_type == kind
        and r.state == VERIFIED
        and (
            book.day(r.start_date) <= start
            if kind == OPENING
            else book.day(r.start_date) == start and book.day(r.end_date) == end
        )
    ]
    return max(
        matches,
        key=lambda r: (book.day(r.start_date), str(r.reviewed_at), r.name),
        default=None,
    )


def entry_rows(rows, accounts, periods, company):
    result = []
    for r in rows:
        if (
            r.company != company
            or r.is_cancelled
            or r.is_opening == "Yes"
            or r.voucher_type == "Period Closing Voucher"
        ):
            continue
        posted = book.day(r.posting_date)
        if not book.match(periods, r.cost_center, posted):
            continue
        a = accounts.get(r.account)
        if not a or a.root_type not in ("Income", "Expense"):
            continue
        field = "income" if a.root_type == "Income" else "expense"
        value = book.money(r.credit) - book.money(r.debit)
        result.append(
            dict(
                date=posted,
                field=field,
                value=value if field == "income" else -value,
                key=book.make_key(
                    company, r.voucher_type or "", r.voucher_no or "", r.cost_center
                ),
            )
        )
    return result


def figures(rows, complete=True):
    result = dict(income=None, expense=None, balance=None, rate=None)
    if not rows:
        return result
    for line in rows:
        k = line["field"]
        result[k] = (result[k] or ZERO) + line["value"]
    if complete:
        result["balance"] = (result["income"] or ZERO) - (result["expense"] or ZERO)
        result["rate"] = rate(result["balance"], result["income"])
    return result


def in_period(rows, first, last):
    return [r for r in rows if first <= r["date"] <= last]


def roll_forward(anchor, first, rows, sites, rules, centers):
    if not anchor:
        return None
    day = book.day(anchor.start_date)
    value = book.money(anchor.value_text)
    if day == first:
        return value
    last = first - timedelta(days=1)
    periods, gaps = book.coverage(day, last, sites, rules, centers)
    if gaps or not periods:
        return None
    prior = figures(in_period(rows, day, last))
    return value + (prior["balance"] or ZERO)


def streak(rows, end, months, sites, rules, centers):
    last = end.replace(day=1)
    if (end + timedelta(days=1)).day == 1:
        last = end + timedelta(days=1)
    count = 0
    for _ in range(months):
        left = funds.shift(last, -1)
        right = last - timedelta(days=1)
        periods, gaps = book.coverage(left, right, sites, rules, centers)
        value = figures(in_period(rows, left, right))["balance"]
        if not periods or gaps or value is None or value >= 0:
            break
        count += 1
        last = left
    return count


def evaluate(school, q, records, rows, policies, centers, rule):
    co = school["id"]
    sites = school["sites"]
    periods, issues = book.coverage(q.start, q.end, sites, policies, centers)
    current = in_period(rows, q.start, q.end)
    complete = bool(periods) and not issues
    result = figures(current, complete)
    income, expense, balance = result["income"], result["expense"], result["balance"]
    anchor = latest(records, OPENING, q.start, q.end)
    population = latest(records, PEOPLE, q.start, q.end)
    people = int(population.value_text) if population else None
    opening = roll_forward(anchor, q.start, rows, sites, policies, centers)
    closing = opening + balance if opening is not None and balance is not None else None
    flags = []
    if not current and periods:
        issues.append("本期未见有效损益分录")
    if current and (income is None or expense is None):
        issues.append("本期仅一侧入账，请核对")
    if not anchor:
        issues.append("缺少已复核期初结余")
    elif opening is None:
        issues.append("历史政策覆盖不全，期初无法接续")
    if not population:
        issues.append("本期就餐人数待核实")
    if balance is not None and balance < 0:
        flags.append("本期赤字")
    if closing is not None and closing < 0:
        flags.append("期末负结余")
    if (income is not None and income < 0) or (expense is not None and expense < 0):
        flags.append("冲减金额待查")
    months = rule["months"]
    if streak(rows, q.end, months, sites, policies, centers) >= months:
        flags.append(f"连续{months}个月赤字")
    if (
        result["rate"] is not None
        and rule["limit"] is not None
        and result["rate"] > rule["limit"]
    ):
        flags.append("结余率超限")
    result.update(
        id=co,
        title=school["title"],
        opening=opening,
        closing=closing,
        people=people,
        anchor_date=str(anchor.start_date) if anchor else "",
        anchor_value=book.money(anchor.value_text) if anchor else None,
        issues_text=issues,
        flags=flags,
        reported=balance is not None,
        rule=rule,
    )
    for k in ("income", "expense", "balance"):
        result["per_" + k] = (
            result[k] / people
            if people and result[k] is not None and complete
            else None
        )
    return result


def summary(schools):
    complete = [s for s in schools if s["reported"]]

    def total(field, all_required=False):
        values = [s[field] for s in complete]
        if all_required and (len(complete) != len(schools) or None in values):
            return None
        known = [x for x in values if x is not None]
        return sum(known) if known else None

    values = dict(
        opening=total("opening", True),
        income=total("income"),
        expense=total("expense"),
        balance=total("balance"),
        closing=total("closing", True),
    )
    values.update(
        rate=rate(values["balance"], values["income"]),
        covered=len(complete),
        missing=sum(bool(s["issues_text"]) for s in schools),
        alerts=sum(bool(s["flags"]) for s in schools),
        deficit=sum(s["balance"] is not None and s["balance"] < 0 for s in schools),
    )
    return values


def monthly(rows, start, end, opening):
    groups = defaultdict(list)
    for r in rows:
        groups[book.bucket(r["date"], "month")].append(r)
    cursor = start.replace(day=1)
    data = []
    while cursor <= end:
        key = book.bucket(cursor, "month")
        values = figures(groups[key])
        if opening is not None:
            opening += values["balance"] or ZERO
        data.append(dict(period=key, closing=opening, **values))
        cursor = funds.shift(cursor, 1)
    return data


def structure(rows, classes):
    sums = defaultdict(Decimal)
    for line in rows:
        kind = line["field"]
        label = classes.get((kind, line["key"])) or "待分类"
        sums[kind, label] += line["value"]
    return [
        dict(kind=kind, title=title, amount=value)
        for (kind, title), value in sorted(sums.items())
    ]
