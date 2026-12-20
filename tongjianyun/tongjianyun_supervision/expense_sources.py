"""Canteen expense recognition and settlement. Source documents are never changed."""

from collections import defaultdict
from decimal import Decimal

from tongjianyun.canteen_ops import common as c
from tongjianyun.canteen_ops.finance import STATEMENT_ITEM
from tongjianyun.tongjianyun_supervision import (
    fund_book as b,
)
from tongjianyun.tongjianyun_supervision import (
    fund_sources as src,
)
from tongjianyun.tongjianyun_supervision import (
    regional_board as board,
)

INVOICE = "Purchase Invoice"
ORDER = "Purchase Order"
RECEIPT = "Purchase Receipt"
FOOD = "食材采购"
UTILITIES = "水电燃气"
LABOR = "人工"
EQUIPMENT = "设备"
OTHER = "其他费用"
MIXED = "多类合并"
CATEGORIES = (FOOD, UTILITIES, LABOR, EQUIPMENT, OTHER, MIXED)
TITLES = {
    INVOICE: "采购发票",
    b.PAY: "付款单",
    b.JOURNAL: "会计凭证",
    "Stock Entry": "库存移动",
    RECEIPT: "采购入库",
    "Stock Reconciliation": "库存盘点",
}
METRICS = ("expense", "billed", "paid", "returned", "open")
TOL = Decimal("0.005")


def category(labels):
    kinds = set()
    for label in labels:
        name = (label or "").strip().casefold()
        for group, words in (
            (
                FOOD,
                (
                    "食材",
                    "伙食原料",
                    "食品原料",
                    "膳食原料",
                    "食物成本",
                    "food ingredients",
                ),
            ),
            (
                UTILITIES,
                ("水费", "电费", "燃气", "水电", "天然气", "utilities", "electricity"),
            ),
            (
                LABOR,
                (
                    "工资",
                    "福利费",
                    "人工费",
                    "薪酬",
                    "劳务费",
                    "salary",
                    "salaries",
                    "wages",
                ),
            ),
            (EQUIPMENT, ("设备", "器具", "厨具", "equipment")),
        ):
            if any(word in name for word in words):
                kinds.add(group)
                break
        else:
            kinds.add(OTHER)
    return one_category(kinds)


def one_category(kinds):
    unique = set(kinds)
    if len(unique) > 1:
        return MIXED
    return next(iter(unique), OTHER)


def summarize(rows):
    totals = {k: None for k in METRICS}
    flagged = 0
    for r in rows:
        for key in METRICS:
            if r.get(key) is not None:
                totals[key] = (totals[key] or b.ZERO) + r[key]
        flagged += bool(r["flags"])
    totals["issues"] = flagged
    if totals["paid"] is None and totals["returned"] is None:
        totals["net"] = None
    else:
        totals["net"] = (totals["paid"] or b.ZERO) - (totals["returned"] or b.ZERO)
    return totals


def _links(school, docs, items):
    """Check ownership, supplier, submission and canteen before exposing chain IDs."""
    co = school["id"]
    base = dict(company=co, docstatus=1)

    def sources(dt, field):
        ids = {i[field] for parts in items.values() for i in parts if i.get(field)}
        return {
            r.name: r.supplier
            for r in src.indexed(dt, base, "name", ids, "name company supplier")
            if r.company == co
        }

    orders = sources(ORDER, "purchase_order")
    receipts = sources(RECEIPT, "purchase_receipt")
    accepted = defaultdict(list)
    for r in src.indexed(
        c.RECEIVING,
        base,
        "purchase_receipt",
        receipts,
        "name company canteen purchase_receipt",
    ):
        if r.company == co and r.canteen in school["sites"]:
            accepted[r.purchase_receipt].append(r)
    parents = defaultdict(list)
    for line in src.indexed(
        STATEMENT_ITEM,
        dict(parenttype=c.STATEMENT, parentfield="items", docstatus=1),
        "purchase_invoice",
        docs,
        "parent purchase_invoice purchase_receipt receipt_item disputed",
    ):
        if not line.disputed:
            parents[line.parent].append(line)
    for st in src.indexed(
        c.STATEMENT, base, "name", parents, "name company supplier canteen"
    ):
        if st.company != co or st.canteen not in school["sites"]:
            continue
        for line in parents[st.name]:
            info = docs.get(line.purchase_invoice)
            if (
                info
                and st.supplier == info["doc"].supplier
                and st.canteen in info["sites"]
            ):
                info["statements"][line.purchase_receipt, line.receipt_item] = st.name

    for key, info in docs.items():
        supplier = info["doc"].supplier
        chain = info["chain"]
        for i in items[key]:
            po, pr = i.purchase_order, i.purchase_receipt
            if po and orders.get(po) == supplier:
                chain["orders"].add(po)
            if pr and receipts.get(pr) == supplier:
                chain["receipts"].add(pr)
                for row in accepted[pr]:
                    if row.canteen in info["sites"]:
                        chain["checks"].add(row.name)
                if st := info["statements"].get((pr, i.pr_detail)):
                    chain["statements"].add(st)
        if items[key] and all(
            (i.purchase_receipt, i.pr_detail) in info["statements"]
            and i.purchase_receipt in chain["receipts"]
            for i in items[key]
        ):
            info["category"] = FOOD


def _invoices(school, periods, prior, first, last, extra):
    co = school["id"]
    headers = src._header_rows(
        INVOICE,
        co,
        first,
        last,
        None,  # ERPNext may only set the cost center on the invoice items.
        extra,
        src.BASE
        + " supplier supplier_name due_date base_grand_total base_rounded_total party_account_currency outstanding_amount is_return return_against bill_no is_paid mode_of_payment",
    )
    parts = src.children(
        INVOICE,
        "Purchase Invoice Item",
        headers,
        "purchase_order purchase_receipt pr_detail cost_center expense_account",
        "items",
    )
    docs = {}
    mixed = False
    for no, doc in headers.items():
        center = src._bill_center(doc, parts[no])
        when = b.day(doc.posting_date)
        sites = [
            p.canteen
            for p in prior
            if p.cost_center == center
            and b.day(p.from_date) <= when <= b.day(p.to_date)
        ]
        if not sites or not center:
            if first <= when <= last and any(
                b.match(periods, i.cost_center or doc.cost_center, when)
                for i in parts[no]
            ):
                mixed = True
            continue
        docs[no] = dict(
            doc=doc,
            center=center,
            sites=sites,
            category=category(i.expense_account for i in parts[no]),
            statements={},
            chain=defaultdict(set),
            amount=b.money(doc.base_rounded_total or doc.base_grand_total),
        )
    _links(school, docs, parts)
    return docs, mixed


def _record(company, kind, no, center, when, sites, lines):
    row = dict(
        key=b.make_key(company, kind, no, center),
        company=company,
        source=kind,
        number=no,
        document=TITLES.get(kind, "总账凭证"),
        date=str(when),
        center=center,
        canteen="、".join(sites),
        category=OTHER,
        supplier="",
        flags=[],
        mode="",
        due="",
        cleared="",
        chain=defaultdict(set),
        gl=[],
        **{k: None for k in METRICS},
    )
    labels = []
    for line in lines:
        dr, cr = b.money(line["debit"]), b.money(line["credit"])
        if line["root"] == "Expense":
            row["expense"] = (row["expense"] or b.ZERO) + dr - cr
            labels.append(line["account_name"])
        row["gl"].append(_entry(line))
    row["category"] = category(labels)
    return row


def _entry(line):
    account = {"Bank": "银行存款", "Cash": "现金"}.get(
        line["account_type"], line["account_name"]
    )
    return dict(
        account=account, debit=b.money(line["debit"]), credit=b.money(line["credit"])
    )


def _attach(row, info):
    for k, values in info["chain"].items():
        row["chain"][k].update(values)
    row["chain"]["invoices"].add(info["doc"].name)


def _bill(row, info, now, currency):
    doc = info["doc"]
    row.update(
        supplier=doc.supplier_name or doc.supplier,
        due=str(doc.due_date or ""),
        mode=doc.mode_of_payment or "",
    )
    _attach(row, info)
    if info["category"] != OTHER:
        row["category"] = info["category"]
    if doc.is_return:
        row["document"] = "采购退回"
        return
    row["billed"] = info["amount"]
    if not doc.bill_no:
        row["flags"].append("缺少供应商发票号")
    if not row["gl"]:
        row["flags"].append("未见成本中心分录")
    if doc.party_account_currency != currency or doc.outstanding_amount is None:
        row["flags"].append("应付币种或余额待核对")
    else:
        balance = b.money(doc.outstanding_amount)
        row["open"] = max(balance, b.ZERO)
        if balance < 0:
            row["flags"].append("疑似超额付款")
        if balance > 0 and doc.due_date and b.day(doc.due_date) < now:
            row["flags"].append("逾期未付")


def _cash(row, bank, expected=None, refund=False):
    if not bank or any(
        line["cost_center"] and line["cost_center"] != row["center"] for line in bank
    ):
        row["flags"].append("付款归属待核对" if bank else "缺少收付款分录")
        return
    amount = sum(b.money(line["credit"]) - b.money(line["debit"]) for line in bank)
    for line in bank:
        if not line["cost_center"]:
            row["gl"].append(_entry(line))
    if not amount or (amount < 0) != refund:
        row["flags"].append("收付方向或金额异常")
        return
    if expected is not None and abs(abs(amount) - expected) > TOL:
        row["flags"].append("单据与付款金额不符")
    row["returned" if refund else "paid"] = abs(amount)


def _payments(docs, payments, refs, periods, issues):
    eligible = {}
    for p in payments.values():
        day = b.day(p.posting_date)
        keys = {(r.reference_doctype, r.reference_name) for r in refs[p.name]}
        bills = [
            docs[n]
            for dt, n in sorted(keys)
            if dt == INVOICE and n in docs and docs[n]["doc"].supplier == p.party
        ]
        center = src._cash_center(p, bills, keys, periods)
        if not center:
            if bills or b.match(periods, p.cost_center, day):
                issues.append("部分付款跨中心或关联不完整，未计入实际付款")
            continue
        eligible[p.name] = dict(doc=p, center=center, bills=bills)
        for info in bills:
            info["chain"]["payments"].add(p.name)
    return eligible


def _settle(row, payment, bank):
    p = payment["doc"]
    bills = payment["bills"]
    refund = p.payment_type == "Receive"
    row.update(
        supplier=p.party_name or p.party,
        document="供应商退款" if refund else "供应商付款",
        mode=p.mode_of_payment or "",
        cleared=str(p.clearance_date or ""),
    )
    row["chain"]["payments"].add(p.name)
    if bills:
        row["category"] = one_category(v["category"] for v in bills)
        for info in bills:
            _attach(row, info)
    else:
        row["flags"].append("未关联采购发票")
    account = p.paid_to if refund else p.paid_from
    selected = [line for line in bank if line["account"] == account]
    expected = b.money(p.base_received_amount if refund else p.base_paid_amount)
    _cash(row, selected, expected, refund)
    if (
        any(line["account_type"] == "Bank" for line in selected)
        and not p.clearance_date
    ):
        row["flags"].append("银行未勾兑")
    if (
        row["paid"]
        and bills
        and row["paid"] > sum(abs(v["amount"]) for v in bills) + TOL
    ):
        row["flags"].append("疑似超额付款")
    if row["paid"] and p.reference_no:
        row["_reference"] = (p.paid_from, p.reference_no, row["paid"])


def load(school, first, last, now, policies, centers):
    co = school["id"]
    periods, issues = b.coverage(first, last, school["sites"], policies, centers)
    if not periods:
        return [], issues
    span = ("between", [first, last])
    accounts = src.accounts_for(co)
    ledgers = defaultdict(list)
    vouchers = defaultdict(set)
    gl_base = dict(company=co, posting_date=span, is_cancelled=0)
    data = src.query(
        "GL Entry", dict(**gl_base, cost_center=board._inside(periods)), src.GL_FIELDS
    )
    for line in src.enrich(data, accounts, co):
        posted = b.day(line["posting_date"])
        center = line["cost_center"]
        if not b.match(periods, center, posted):
            continue
        kind = line["voucher_type"] or ""
        no = line["voucher_no"] or line["name"]
        vouchers[kind].add(no)
        ledgers[kind, no, center, posted].append(line)

    pays = {
        p.name: p
        for p in src.query(
            b.PAY,
            dict(
                company=co,
                docstatus=1,
                posting_date=span,
                party_type="Supplier",
                payment_type=("in", ["Pay", "Receive"]),
            ),
            src.PAY_FIELDS + " party party_name",
        )
        if p.company == co
        and p.party_type == "Supplier"
        and p.payment_type in ("Pay", "Receive")
    }
    refs = src.children(
        b.PAY,
        "Payment Entry Reference",
        pays,
        "reference_doctype reference_name",
        "references",
    )
    for rows in refs.values():
        vouchers[INVOICE].update(
            r.reference_name
            for r in rows
            if r.reference_doctype == INVOICE and r.reference_name
        )
    docs, mixed = _invoices(
        school,
        periods,
        [p for p in policies if p.cost_center in centers],
        first,
        last,
        vouchers[INVOICE],
    )
    if mixed:
        issues.append("跨成本中心发票只汇总可归属的费用分录")
    eligible = _payments(docs, pays, refs, periods, issues)
    for name, info in eligible.items():
        ledgers[b.PAY, name, info["center"], b.day(info["doc"].posting_date)]
    for name, info in docs.items():
        doc = info["doc"]
        posted = b.day(doc.posting_date)
        if first <= posted <= last:
            ledgers[INVOICE, name, info["center"], posted]
        original = docs.get(doc.return_against)
        if (
            original
            and original["center"] == info["center"]
            and original["doc"].supplier == doc.supplier
        ):
            info["chain"]["invoices"].add(doc.return_against)
            original["chain"]["invoices"].add(name)

    requests = defaultdict(list)
    for doc in src.indexed(
        c.VOUCHER,
        dict(company=co, docstatus=1),
        "journal_entry",
        vouchers[b.JOURNAL],
        "name company canteen journal_entry posting_date",
    ):
        if doc.company == co and doc.canteen in school["sites"]:
            requests[doc.journal_entry].append(doc)
    banks = defaultdict(list)
    cash_accounts = [a.name for a in accounts.values() if a.account_type in src.BANK]
    if cash_accounts:
        movements = src.query(
            "GL Entry",
            dict(
                **gl_base,
                account=board._inside(cash_accounts),
                voucher_type=("in", [b.PAY, b.JOURNAL, INVOICE]),
            ),
            src.GL_FIELDS,
        )
        for line in src.enrich(movements, accounts, co):
            banks[
                line["voucher_type"], line["voucher_no"], b.day(line["posting_date"])
            ].append(line)
    result = []
    duplicates = defaultdict(list)
    for (kind, no, center, posted), lines in ledgers.items():
        row = _record(
            co, kind, no, center, posted, b.match(periods, center, posted), lines
        )
        bank = banks[kind, no, posted]
        if kind == INVOICE:
            info = docs.get(no)
            if (
                info
                and info["center"] == center
                and b.day(info["doc"].posting_date) == posted
            ):
                _bill(row, info, now, school["currency"])
                if bank or info["doc"].is_paid:
                    _cash(row, bank, refund=bool(info["doc"].is_return))
            elif row["expense"] is not None:
                row["flags"].append("发票归属待核对")
        elif kind == b.PAY:
            payment = eligible.get(no)
            if (
                payment
                and payment["center"] == center
                and b.day(payment["doc"].posting_date) == posted
            ):
                _settle(row, payment, bank)
        elif kind == b.JOURNAL and row["expense"] is not None:
            row["chain"]["journals"].add(no)
            for request in requests[no]:
                if b.day(request.posting_date) == posted and any(
                    p.cost_center == center
                    and p.canteen == request.canteen
                    and b.day(p.from_date) <= posted <= b.day(p.to_date)
                    for p in policies
                ):
                    row["chain"]["requests"].add(request.name)
            if bank:
                cash = sum(b.money(x["credit"]) - b.money(x["debit"]) for x in bank)
                if (
                    all(x["cost_center"] == center for x in bank)
                    and abs(cash - row["expense"]) <= TOL
                ):
                    _cash(row, bank, refund=cash < 0)
                else:
                    row["flags"].append("凭证付款归属待核对")
        if row["expense"] is not None and any(not x["voucher_no"] for x in lines):
            row["flags"].append("缺少凭证编号")
        if not any(row[k] is not None for k in METRICS) and not row["flags"]:
            continue
        key = row.pop("_reference", None)
        if key:
            duplicates[key].append(row)
        row["chain"] = {k: sorted(v) for k, v in row["chain"].items() if v}
        result.append(row)
    # Only single-invoice settlements can be accumulated without guessing allocations.
    single = defaultdict(list)
    for row in result:
        if row["source"] == b.PAY and (row["paid"] or row["returned"]):
            keys = row["chain"].get("invoices", [])
            if len(keys) == 1:
                single[keys[0]].append(row)
    for invoice, settlements in single.items():
        net = sum(
            (r["paid"] or b.ZERO) - (r["returned"] or b.ZERO) for r in settlements
        )
        if net > abs(docs[invoice]["amount"]) + TOL:
            for row in settlements:
                if row["paid"] and "疑似超额付款" not in row["flags"]:
                    row["flags"].append("疑似超额付款")
    for group in duplicates.values():
        if len({r["number"] for r in group}) > 1:
            for row in group:
                row["flags"].append("疑似重复付款")
    return result, list(dict.fromkeys(issues))
