"""Company and period-constrained projections. No payer, bank number, free text or contact fields."""

from collections import defaultdict

import frappe

from tongjianyun.canteen_ops import common as c
from tongjianyun.tongjianyun_supervision import (
    fund_book as book,
)
from tongjianyun.tongjianyun_supervision import (
    regional_board as board,
)

BASE = "name company posting_date cost_center creation modified"
BILL_FIELDS = {
    book.FEE: BASE + " due_date grand_total outstanding_amount currency",
    book.SALES: BASE
    + " due_date base_grand_total base_rounded_total outstanding_amount party_account_currency is_return return_against",
}
PAY_FIELDS = (
    BASE
    + " payment_type party_type paid_to paid_from base_paid_amount base_received_amount mode_of_payment reference_no clearance_date"
)
GL_FIELDS = (
    "name company posting_date cost_center account voucher_type voucher_no debit credit"
)
BANK = ("Cash", "Bank")


def query(dt, filters, fields):
    return board._rows(dt, filters, fields)


def indexed(dt, filters, key, ids, fields):
    keys = sorted(set(ids))
    for i in range(0, len(keys), 500):
        yield from query(dt, {**filters, key: board._inside(keys[i : i + 500])}, fields)


def children(parent, doctype, ids, fields, field):
    result = defaultdict(list)
    for row in indexed(
        doctype,
        {"parenttype": parent, "parentfield": field},
        "parent",
        ids,
        "parent " + fields,
    ):
        result[row.parent].append(row)
    return result


def accounts_for(company):
    return {
        r.name: r
        for r in query(
            "Account",
            dict(company=company, is_group=0),
            "name account_name account_type root_type company",
        )
        if r.company == company
    }


def enrich(lines, accounts, company):
    for line in lines:
        account = accounts.get(line.account)
        if line.company != company or not account:
            continue
        yield dict(
            line,
            root=account.root_type,
            account_type=account.account_type,
            account_name=account.account_name or line.account,
        )


def policy_records(company, sites, end):
    if not sites:
        return [], set()
    centers = {
        r.name
        for r in query(
            "Cost Center", dict(company=company, is_group=0, disabled=0), "company name"
        )
        if r.company == company
    }
    policies = query(
        c.POLICY,
        dict(
            company=company,
            canteen=board._inside(sites),
            docstatus=1,
            from_date=("<=", end),
        ),
        "company canteen cost_center from_date to_date",
    )
    return [r for r in policies if r.company == company and r.canteen in sites], centers


def _bill_center(doc, items):
    centers = {i.get("cost_center") or doc.cost_center for i in items} or {
        doc.cost_center
    }
    return next(iter(centers)) if len(centers) == 1 else None


def _bill_values(doc, typ, currency):
    foreign = (
        doc.currency if typ == book.FEE else doc.party_account_currency
    ) != currency
    billed = (
        (None if foreign else doc.grand_total)
        if typ == book.FEE
        else (doc.base_rounded_total or doc.base_grand_total)
    )
    return dict(
        bill_amount=billed,
        open_amount=None if foreign else doc.outstanding_amount,
        is_return=doc.get("is_return"),
        due_date=doc.due_date,
    )


def _payment_allowed(doc):
    return doc.payment_type in ("Receive", "Pay") and doc.party_type in (
        "Customer",
        "Student",
    )


def _cash_center(doc, linked, refs, periods):
    """A receipt must be attributable in full; never prorate mixed allocations."""
    if len(linked) != len(refs):
        return None
    centers = {r["center"] for r in linked}
    if doc.cost_center:
        centers.add(doc.cost_center)
    if len(centers) != 1:
        return None
    center = next(iter(centers))
    if not book.match(periods, center, book.day(doc.posting_date)):
        return None
    return center


def _header_rows(dt, company, first, last, centers, also, fields):
    base = dict(company=company, docstatus=1)
    documents = {
        r.name: r
        for r in query(
            dt,
            dict(
                **base,
                posting_date=("between", [first, last]),
                **(
                    {"cost_center": board._inside(centers)}
                    if centers is not None
                    else {}
                ),
            ),
            fields,
        )
    }
    for doc in indexed(dt, base, "name", set(also) - set(documents), fields):
        documents[doc.name] = doc
    return {
        k: d
        for k, d in documents.items()
        if d.company == company and book.day(d.posting_date) <= last
    }


def _bills(co, currency, first, last, periods, prior, sources):
    """Only links to submitted bills with a single eligible center can carry a receipt."""
    result = {}
    categories = {}
    if frappe.db.table_exists("Fee Category") and frappe.db.has_column(
        "Fee Category", "custom_tjy_fee_company"
    ):
        for r in query(
            "Fee Category",
            {"custom_tjy_fee_company": ("in", [co, ""])},
            "item category_name custom_tjy_fee_company",
        ):
            if r.item and r.custom_tjy_fee_company in (co, ""):
                categories[r.item] = r.category_name
    for kind, fields in BILL_FIELDS.items():
        if kind == book.FEE and not frappe.db.table_exists(kind):
            continue
        documents = _header_rows(kind, co, first, last, periods, sources[kind], fields)
        if kind == book.FEE:
            lines = children(
                kind, "Fee Component", documents, "fees_category", "components"
            )
        else:
            lines = children(
                kind, "Sales Invoice Item", documents, "item_code cost_center", "items"
            )
        for key, doc in documents.items():
            parts = lines[key]
            center = _bill_center(doc, parts)
            when = book.day(doc.posting_date)
            if not book.match(prior, center, when):
                continue
            labels = {
                r.fees_category if kind == book.FEE else categories.get(r.item_code)
                for r in parts
            }
            label = book.category(labels, co)
            result[kind, key] = dict(
                center=center,
                doc=doc,
                category=label,
                values=_bill_values(doc, kind, currency),
            )
    return result


def _events(row, doc):
    row["events"] = [dict(label="单据创建", at=str(doc.creation))]
    if doc.modified != doc.creation:
        row["events"].append(dict(label="单据最近更新", at=str(doc.modified)))
    row["events"].append(dict(label="记账日期", at=str(doc.posting_date)))


def _link(a, b):
    return dict(type=book.TYPES.get(a, "凭证"), number=b)


def _statement(row, cash_lines):
    for line in cash_lines:
        if not line["cost_center"]:
            row["gl"].append(
                dict(
                    account=line["account_name"],
                    kind=line["root"],
                    account_type=line["account_type"],
                    debit=book.money(line["debit"]),
                    credit=book.money(line["credit"]),
                )
            )


def load(school, first, last, today, policies, centers):
    co = school["id"]
    periods, issues = book.coverage(first, last, school["sites"], policies, centers)
    if not periods:
        return [], issues
    # Earlier fee invoices can justify later payments, but their income stays in its own period.
    prior, _ = book.coverage(
        min([book.day(p.from_date) for p in policies] + [first]),
        last,
        school["sites"],
        policies,
        centers,
    )
    accounts = accounts_for(co)
    span = ("between", [first, last])
    base = dict(company=co, posting_date=span, is_cancelled=0)
    lines = query(
        "GL Entry", dict(**base, cost_center=board._inside(periods)), GL_FIELDS
    )
    ledgers = defaultdict(list)
    sources = defaultdict(set)
    for line in enrich(lines, accounts, co):
        on = book.day(line["posting_date"])
        if not book.match(periods, line["cost_center"], on):
            continue
        kind, doc = line["voucher_type"], line["voucher_no"]
        if not kind or not doc:
            issues.append("存在缺少凭证编号的总账分录")
            continue
        sources[kind].add(doc)
        ledgers[kind, doc, line["cost_center"], on].append(line)

    payments = {
        p.name: p
        for p in query(
            book.PAY,
            dict(
                company=co,
                docstatus=1,
                posting_date=span,
                payment_type=("in", ["Receive", "Pay"]),
                party_type=("in", ["Customer", "Student"]),
            ),
            PAY_FIELDS,
        )
        if p.company == co and _payment_allowed(p)
    }
    refs = children(
        book.PAY,
        "Payment Entry Reference",
        payments,
        "reference_doctype reference_name",
        "references",
    )
    for rows in refs.values():
        for ref in rows:
            if ref.reference_doctype in book.BILLS:
                sources[ref.reference_doctype].add(ref.reference_name)
    bills = _bills(co, school["currency"], first, last, periods, prior, sources)
    cash_accounts = [a.name for a in accounts.values() if a.account_type in BANK]
    banks = defaultdict(list)
    if cash_accounts:
        cash_lines = query(
            "GL Entry",
            dict(
                **base,
                account=board._inside(cash_accounts),
                voucher_type=("in", [book.PAY, book.JOURNAL, *book.BILLS]),
            ),
            GL_FIELDS,
        )
        for line in enrich(cash_lines, accounts, co):
            banks[
                line["voucher_type"], line["voucher_no"], book.day(line["posting_date"])
            ].append(line)

    links = defaultdict(list)
    valid_payments = {}
    for no, pay in payments.items():
        keys = {(r.reference_doctype, r.reference_name) for r in refs[no]}
        linked = [bills[key] for key in keys if key in bills]
        when = book.day(pay.posting_date)
        center = _cash_center(pay, linked, keys, periods)
        if not center:
            if linked or book.match(periods, pay.cost_center, when):
                issues.append("跨成本中心或归属不明的收退款未计入")
            continue
        valid_payments[no] = dict(
            center=center, doc=pay, keys=sorted(keys), linked=linked
        )
        ledgers[book.PAY, no, center, when]
        for key in keys:
            links[key].append(
                dict(
                    _link(book.PAY, no),
                    type="退款单" if pay.payment_type == "Pay" else "收款单",
                    date=str(when),
                )
            )
    for (kind, no), bill in bills.items():
        doc = bill["doc"]
        when = book.day(doc.posting_date)
        if not first <= when <= last:
            continue
        ledgers[kind, no, bill["center"], when]
        original = doc.get("return_against")
        if original and (kind, original) in bills:
            links[kind, no].append(_link(kind, original))
            links[kind, original].append(
                dict(_link(kind, no), type="销售退回", date=str(when))
            )

    records = []
    for (kind, no, center, on), entries in ledgers.items():
        row = book.record(co, kind, no, on, center, book.match(periods, center, on))
        book.classify_ledger(row, entries)
        bank = banks[kind, no, on]
        cash_ok = all(not r["cost_center"] or r["cost_center"] == center for r in bank)
        if kind == book.PAY:
            payment = valid_payments.get(no)
            if (
                payment
                and payment["center"] == center
                and book.day(payment["doc"].posting_date) == on
            ):
                p = payment["doc"]
                _events(row, p)
                row["document"] = "收款单" if p.payment_type == "Receive" else "退款单"
                row["mode"] = p.mode_of_payment or ""
                row["cleared"] = str(p.clearance_date or "")
                row["_reference"] = (
                    (p.paid_to, p.reference_no) if p.reference_no else None
                )
                row["links"] = [
                    dict(
                        _link(*key),
                        date=str(bills[key]["doc"].posting_date),
                        type="销售退回"
                        if bills[key]["values"]["is_return"]
                        else book.TYPES[key[0]],
                    )
                    for key in payment["keys"]
                ]
                tags = {v["category"] for v in payment["linked"]}
                if tags:
                    row["category"] = next(iter(tags)) if len(tags) == 1 else book.MIXED
                paid_account = p.paid_to if p.payment_type == "Receive" else p.paid_from
                cash_lines = (
                    [line for line in bank if line["account"] == paid_account]
                    if cash_ok
                    else []
                )
                _statement(row, cash_lines)
                book.cash(row, cash_lines, p)
                if bank and not cash_ok:
                    row["flags"].append("收付成本中心不一致")
        elif kind in book.BILLS:
            bill = bills.get((kind, no))
            if (
                bill
                and center == bill["center"]
                and book.day(bill["doc"].posting_date) == on
            ):
                doc = bill["doc"]
                _events(row, doc)
                row["due"] = str(doc.due_date or "")
                row["links"] = links[kind, no]
                if bill["category"] != book.UNKNOWN:
                    row["category"] = bill["category"]
                book.reconcile_bill(row, bill["values"], today)
                if bill["category"] == book.MIXED:
                    row["flags"].append("混合收费待拆分")
                if cash_ok:
                    _statement(row, bank)
                    book.cash(row, bank)
                elif bank:
                    row["flags"].append("收付成本中心不一致")
            elif row["income"] is not None:
                row["flags"].append("原单或费用归属待核对")
        elif kind == book.JOURNAL and row["income"] is not None and bank:
            if cash_ok and all(line["cost_center"] == center for line in bank):
                book.cash(row, bank)
            else:
                row["flags"].append("凭证现金归属待核对")
        if any(row[k] is not None for k in book.METRICS) or row["flags"]:
            records.append(row)
    book.duplicates(records)
    return records, list(dict.fromkeys(issues))
