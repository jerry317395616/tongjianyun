"""Read-only canteen ledger projections. Money always remains in company currency."""

from collections import defaultdict
from datetime import date, timedelta
from decimal import Decimal
from hashlib import sha256

ZERO = Decimal("0")
SALES = "Sales Invoice"
FEE = "Fees"
PAY = "Payment Entry"
JOURNAL = "Journal Entry"
BILLS = (FEE, SALES)
TYPES = {FEE: "学生收费单", SALES: "销售发票", PAY: "收付款单", JOURNAL: "会计凭证"}
MEAL = "学生伙食费"
STAFF = "教职工餐费"
GRANT = "财政补助"
OTHER = "其他收入"
MIXED = "多类合并"
UNKNOWN = "待分类"
CATEGORIES = (MEAL, STAFF, GRANT, OTHER, MIXED, UNKNOWN)
LABELS = {
    MEAL: (
        "学生伙食费",
        "幼儿伙食费",
        "伙食费",
        "膳食费",
        "学生餐费",
        "学生餐费收入",
        "伙食费收入",
        "幼儿伙食费收入",
        "学生伙食费收入",
    ),
    STAFF: ("教职工餐费", "职工餐费", "教职工伙食费", "教职工餐费收入", "职工餐费收入"),
    GRANT: (
        "财政补助",
        "财政补助收入",
        "财政补贴",
        "财政补贴收入",
        "营养餐补助",
        "政府补助",
        "营养改善计划补助",
    ),
    OTHER: ("其他收入", "其他业务收入", "其他食堂收入"),
}
METRICS = ("income", "expense", "received", "refund", "billed", "open")
GAP = "未配置食堂成本中心"


def money(value):
    return Decimal(str(value or 0))


def day(value):
    return value if type(value) is date else date.fromisoformat(str(value)[:10])


def category(labels, company):
    types = set()
    for text in labels:
        label = (text or "").strip().removeprefix(company + " · ").strip()
        types.add(next((k for k, names in LABELS.items() if label in names), UNKNOWN))
    if not types:
        return UNKNOWN
    return next(iter(types)) if len(types) == 1 else MIXED


def coverage(start, end, sites, rules, centers):
    """Each center is matched once, even if overlapping policies reference it."""
    ranges = defaultdict(list)
    issues = []
    if not sites:
        issues.append("没有启用的食堂")
    for site, title in sites.items():
        spans = []
        matching = [
            r
            for r in rules
            if r["canteen"] == site
            and day(r["from_date"]) <= end
            and day(r["to_date"]) >= start
        ]
        if not matching:
            issues.append(title + " · 未见有效财务政策")
        for row in matching:
            center = row.get("cost_center")
            if not center:
                issues.append(title + " · " + GAP)
                continue
            if center not in centers:
                issues.append(title + " · 成本中心无效或已停用")
                continue
            left, right = day(row["from_date"]), day(row["to_date"])
            ranges[center].append((left, right, title))
            spans.append((left, right))
        if spans:
            cursor = start
            for left, right in sorted(spans):
                if left > cursor:
                    break
                cursor = max(
                    cursor, min(right, date.max - timedelta(days=1)) + timedelta(days=1)
                )
            if cursor <= end:
                issues.append(title + " · 政策未覆盖全部日期")
    return ranges, list(dict.fromkeys(issues))


def match(periods, center, posted):
    return sorted(
        {title for a, b, title in periods.get(center, ()) if a <= posted <= b}
    )


def make_key(company, kind, doc, center):
    return sha256("\0".join((company, kind, doc, center)).encode()).hexdigest()


def bucket(when, grain):
    if grain == "month":
        return when.strftime("%Y-%m")
    if grain == "week":
        return str(when - timedelta(days=when.weekday()))
    return str(when)


def summarize(rows):
    out = {k: None for k in METRICS}
    flagged = set()
    for r in rows:
        for k in METRICS:
            if r.get(k) is not None:
                out[k] = (out[k] or ZERO) + r[k]
        if r.get("flags"):
            flagged.add(r["key"])
    out["issues"] = len(flagged)
    out["balance"] = (
        None
        if out["income"] is None and out["expense"] is None
        else (out["income"] or ZERO) - (out["expense"] or ZERO)
    )
    out["net"] = (
        None
        if out["received"] is None and out["refund"] is None
        else (out["received"] or ZERO) - (out["refund"] or ZERO)
    )
    return out


def timeline(rows, first, last, grain):
    groups = defaultdict(list)
    for r in rows:
        groups[bucket(day(r["date"]), grain)].append(r)
    keys = dict.fromkeys(
        bucket(first + timedelta(days=i), grain) for i in range((last - first).days + 1)
    )
    return [dict(period=k, **summarize(groups[k])) for k in keys]


def ratio(current, old):
    if current is None or old is None or old <= 0:
        return None
    return (current - old) * 100 / old


def record(company, kind, doc, posted, center, sites):
    return dict(
        key=make_key(company, kind, doc, center),
        company=company,
        source=kind,
        number=doc,
        document=TYPES.get(kind, "其他会计凭证"),
        date=str(posted),
        center=center,
        canteen="、".join(sites),
        category=UNKNOWN,
        mode="",
        flags=[],
        gl=[],
        links=[],
        events=[],
        **{k: None for k in METRICS},
    )


def classify_ledger(row, lines):
    """Derive accruals only from in-scope ledgers. Never add bill or receipt face amounts."""
    labels = []
    for line in lines:
        dr, cr = money(line["debit"]), money(line["credit"])
        if line["root"] == "Income":
            row["income"] = (row["income"] or ZERO) + cr - dr
            labels.append(line["account_name"])
        elif line["root"] == "Expense":
            row["expense"] = (row["expense"] or ZERO) + dr - cr
        row["gl"].append(
            dict(
                account=line["account_name"],
                debit=dr,
                credit=cr,
                kind=line["root"],
                account_type=line["account_type"],
            )
        )
    row["category"] = category(labels, row["company"])


def reconcile_bill(row, bill, today):
    if bill.get("is_return"):
        row["document"] = "销售退回"
        return
    if bill.get("bill_amount") is not None:
        row["billed"] = money(bill["bill_amount"])
    if bill.get("open_amount") is None:
        row["flags"].append("待收币种或余额待核对")
    else:
        amount = money(bill["open_amount"])
        if amount < 0:
            row["flags"].append("待收余额为负")
        row["open"] = max(amount, ZERO)
        if amount > 0 and bill.get("due_date") and day(bill["due_date"]) < today:
            row["flags"].append("逾期待收")
    if row["income"] is None:
        row["flags"].append("缺少收入分录")


def cash(row, bank_lines, payment=None):
    """Use cash/bank movements as evidence, not allocations or a credit note alone."""
    if not bank_lines:
        if payment:
            row["flags"].append("缺少到账凭证")
        return
    amount = sum(
        (money(line["debit"]) - money(line["credit"]) for line in bank_lines), ZERO
    )
    if not amount:
        if payment:
            row["flags"].append("到账金额待核对")
        return
    if payment:
        outgoing = payment["payment_type"] == "Pay"
        expected = money(
            payment["base_paid_amount" if outgoing else "base_received_amount"]
        )
        if (amount < 0) != outgoing or abs(abs(amount) - expected) > Decimal("0.005"):
            row["flags"].append("单据与账面金额不符")
        if any(
            line["account_type"] == "Bank" for line in bank_lines
        ) and not payment.get("clearance_date"):
            row["flags"].append("银行未勾兑")
    row["received" if amount > 0 else "refund"] = abs(amount)


def duplicates(rows):
    refs = defaultdict(list)
    for row in rows:
        ref = row.pop("_reference", None)
        if ref and row.get("received"):
            refs[row["company"], ref, row["received"]].append(row)
    for group in refs.values():
        if len({r["number"] for r in group}) > 1:
            for row in group:
                row["flags"].append("疑似重复收款")
