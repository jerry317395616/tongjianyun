"""Project online applications by filing date and reconcile their current invoice allocations."""

from collections import Counter, defaultdict
from datetime import timedelta

from frappe.utils import getdate

from tongjianyun.canteen_ops import common as c, finance, meal_settlement as app
from tongjianyun.tongjianyun_supervision import fund_book as book, fund_sources as src

STAGES = ("待审核", "待付款", "部分结算", "已结算", "已驳回", "已撤回", "待核对")
METRICS = ("amount", "paid", "pending", "reviewing")
TITLES = ("结算总额", "已结算金额", "待结算金额", "审核中金额")


def _references(school, invoices):
    # A single payment can settle several invoices and have several terms for one invoice.
    amounts = defaultdict(lambda: c.ZERO)
    for ref in src.indexed(
        app.REF,
        dict(
            parenttype=app.PAY,
            parentfield="references",
            docstatus=1,
            reference_doctype=finance.INVOICE,
        ),
        "reference_name",
        invoices,
        "parent reference_name allocated_amount",
    ):
        if ref.reference_name in invoices:
            amounts[ref.parent, ref.reference_name] += c.decimal(ref.allocated_amount)
    co = school["id"]
    docs = {
        p.name: p
        for p in src.indexed(
            app.PAY,
            dict(company=co, docstatus=1, party_type="Supplier", payment_type="Pay"),
            "name",
            {k[0] for k in amounts},
            "name company party posting_date paid_from paid_to_account_currency mode_of_payment reference_no clearance_date base_paid_amount",
        )
        if p.company == co
    }
    accounts = {
        r.name: r.account_type
        for r in src.indexed(
            "Account",
            {"company": co},
            "name",
            {p.paid_from for p in docs.values() if p.paid_from},
            "name company account_type",
        )
        if r.company == co
    }
    seen = Counter(
        (r.paid_from, r.reference_no, c.decimal(r.base_paid_amount))
        for r in docs.values()
        if r.reference_no
    )
    result = defaultdict(list)
    for (parent, key), amount in amounts.items():
        p = docs.get(parent)
        if (
            not p
            or p.party != invoices[key].supplier
            or p.paid_to_account_currency != school["currency"]
        ):
            result[key].append(None)
            continue
        account = accounts.get(p.paid_from)
        result[key].append(
            dict(
                number=p.name,
                date=str(p.posting_date),
                amount=amount,
                method=p.mode_of_payment
                or {"Bank": "银行", "Cash": "现金"}.get(account, "其他"),
                bank=account == "Bank",
                cash=account == "Cash",
                cleared=str(p.clearance_date or ""),
                duplicate=seen[
                    p.paid_from, p.reference_no, c.decimal(p.base_paid_amount)
                ]
                > 1,
            )
        )
    return result


def _chain(school, invoices):
    co = school["id"]
    links = defaultdict(lambda: defaultdict(set))
    for item in src.indexed(
        "Purchase Invoice Item",
        dict(parenttype=finance.INVOICE, parentfield="items", docstatus=1),
        "parent",
        invoices,
        "parent purchase_receipt purchase_order",
    ):
        if item.parent not in invoices:
            continue
        if item.purchase_receipt:
            links[item.parent]["receipts"].add(item.purchase_receipt)
        if item.purchase_order:
            links[item.parent]["orders"].add(item.purchase_order)
    for kind, dt in (("orders", "Purchase Order"), ("receipts", "Purchase Receipt")):
        ids = {name for grouped in links.values() for name in grouped[kind]}
        allowed = {
            r.name: r.supplier
            for r in src.indexed(
                dt, dict(company=co, docstatus=1), "name", ids, "name company supplier"
            )
            if r.company == co
        }
        for key, values in links.items():
            values[kind] = {
                i for i in values[kind] if allowed.get(i) == invoices[key].supplier
            }
    receipt_ids = {name for grouped in links.values() for name in grouped["receipts"]}
    checks = defaultdict(set)
    for row in src.indexed(
        c.RECEIVING,
        dict(company=co, docstatus=1),
        "purchase_receipt",
        receipt_ids,
        "name company canteen purchase_receipt supplier",
    ):
        if row.company == co and row.canteen in school["sites"]:
            checks[row.purchase_receipt, row.supplier, row.canteen].add(row.name)
    return links, checks


def project(request, inv, verified, payments, now):
    amount = c.decimal(request.amount_text)
    approved = request.state == "已通过"
    active = request.state in app.OPEN
    r = dict(
        number=request.name,
        company=request.company,
        date=str(request.applied_on),
        supplier=request.supplier,
        invoice=request.invoice_id,
        statement=request.statement_id,
        state=request.state,
        stage=request.state,
        requested=amount,
        submitted=str(request.creation)[:16],
        reviewed=str(request.reviewed_at or "")[:16],
        due="",
        flags=[],
        payments=[],
        bank="—",
        amount=None,
        paid=None,
        pending=None,
        reviewing=None,
    )
    flags = r["flags"]
    if not active:
        return r
    if (
        not verified
        or not inv
        or inv.docstatus != 1
        or inv.is_return
        or inv.supplier != request.supplier
        or (inv.party_account_currency or inv.currency) != request.currency
    ):
        flags.append("发票或对账依据失效")
        r["stage"] = "待核对"
        return r
    balance = c.decimal(inv.outstanding_amount)
    r["due"] = str(inv.due_date or "")
    if inv.on_hold:
        flags.append("暂缓付款")
    if balance > 0 and inv.due_date and getdate(inv.due_date) < now:
        flags.append("逾期未结算")
    if any(x is None for x in payments):
        flags.append("付款归属待核对")
    payments = [x for x in payments if x is not None]
    prior = c.decimal(request.baseline_paid)
    allocated = sum((p["amount"] for p in payments), c.ZERO) - prior
    r["payments"] = payments
    r["prior"] = prior
    if any(p["duplicate"] for p in payments):
        flags.append("疑似重复付款")
    if balance < 0 or allocated > amount:
        flags.append("疑似超额付款")
    if (
        balance < 0
        or allocated < 0
        or allocated + balance != amount
        or (not approved and allocated)
    ):
        flags.append("账款差异")
    if any(f in flags for f in ("付款归属待核对", "账款差异", "疑似超额付款")):
        r["stage"] = "待核对"
        return r
    r.update(
        amount=amount,
        paid=allocated,
        pending=balance if approved else c.ZERO,
        reviewing=c.ZERO if approved else amount,
    )
    if approved:
        r["stage"] = "已结算" if balance == 0 else "部分结算" if allocated else "待付款"
    if allocated:
        banks = [p for p in payments if p["bank"]]
        if any(not p["cleared"] for p in banks):
            r["bank"] = "银行待勾兑"
            flags.append("银行未勾兑")
        elif any(not (p["bank"] or p["cash"]) for p in payments):
            r["bank"] = "方式待核对"
        else:
            r["bank"] = "银行已勾兑" if banks else "现金"
    return r


def load(school, q, now, proof=False):
    co = school["id"]
    requests = [
        r
        for r in src.query(
            app.DT,
            dict(
                company=co,
                currency=q.currency,
                applied_on=("between", [q.start, q.end]),
            ),
            app.FIELDS,
        )
        if r.company == co and r.currency == q.currency
    ]
    if not requests:
        return []
    invoices = {
        r.name: r
        for r in src.indexed(
            finance.INVOICE,
            {"company": co},
            "name",
            {r.invoice_id for r in requests},
            "name company supplier currency party_account_currency outstanding_amount due_date is_return on_hold docstatus",
        )
        if r.company == co
    }
    statements = {
        r.name: r
        for r in src.indexed(
            c.STATEMENT,
            dict(company=co, docstatus=1),
            "name",
            {r.statement_id for r in requests},
            "name company supplier canteen",
        )
        if r.company == co and r.canteen in school["sites"]
    }
    lines = {
        (r.parent, r.purchase_invoice)
        for r in src.indexed(
            finance.STATEMENT_ITEM,
            dict(parenttype=c.STATEMENT, parentfield="items", docstatus=1, disputed=0),
            "parent",
            statements,
            "parent purchase_invoice",
        )
    }
    payments = _references(school, invoices)
    if proof:
        links, checks = _chain(school, invoices)
    records = []
    for req in requests:
        st = statements.get(req.statement_id)
        inv = invoices.get(req.invoice_id)
        verified = bool(
            st
            and st.supplier == req.supplier
            and st.canteen == req.canteen
            and (st.name, req.invoice_id) in lines
            and inv
            and inv.supplier == req.supplier
        )
        row = project(req, inv, verified, payments[req.invoice_id], now)
        row["canteen"] = school["sites"].get(req.canteen, "食堂已停用或待核对")
        if not verified:
            row["statement"] = row["invoice"] = ""
        if proof and verified:
            group = links[req.invoice_id]
            row["orders"] = sorted(group["orders"])
            row["receipts"] = sorted(group["receipts"])
            row["checks"] = sorted(
                {
                    k
                    for no in group["receipts"]
                    for k in checks[no, req.supplier, req.canteen]
                }
            )
        records.append(row)
    return records


def summary(rows):
    valid = [r for r in rows if r["amount"] is not None]
    sums = {k: sum((r[k] for r in valid), c.ZERO) if valid else None for k in METRICS}
    return dict(
        **sums,
        count=len(rows),
        valid=len(valid),
        issues=sum(bool(r["flags"]) for r in rows),
        rate=sums["paid"] * 100 / sums["amount"] if sums["amount"] else None,
        completed=sum(r["stage"] == "已结算" for r in rows),
        excluded=sum(r["stage"] == "待核对" for r in rows),
        closed=sum(r["stage"] in ("已驳回", "已撤回") for r in rows),
    )


def timeline(rows, q):
    buckets = defaultdict(list)
    for r in rows:
        buckets[book.bucket(getdate(r["date"]), q.grain)].append(r)
    periods = dict.fromkeys(
        book.bucket(q.start + timedelta(days=i), q.grain)
        for i in range((q.end - q.start).days + 1)
    )
    return [dict(period=k, **summary(buckets[k])) for k in periods]


def supplier_totals(rows):
    groups = defaultdict(list)
    for r in rows:
        groups[r["supplier"]].append(r)
    return [
        dict(title=k, schools=len({r["company"] for r in v}), **summary(v))
        for k, v in sorted(groups.items())
    ]
