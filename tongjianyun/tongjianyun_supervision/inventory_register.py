"""Read posted stock ledger entries once, retaining both legs and the native voucher identity."""

from collections import defaultdict
from datetime import timedelta
from decimal import Decimal

import frappe
from frappe.utils import getdate
from tongjianyun.canteen_ops import common as c
from tongjianyun.ingredient_library import MARKER
from tongjianyun.tongjianyun_supervision import (
    stock_fund_book as accounting,
    stock_fund_sources as source,
    fund_sources,
    school_ledgers,
)
from tongjianyun.tongjianyun_supervision.fund_book import money, ZERO

TITLES = {
    "": "库存报表总览",
    "inbound": "入库明细表",
    "inbound_summary": "入库汇总表",
    "outbound": "出库明细表",
    "outbound_summary": "出库汇总表",
    "returned": "退库明细表",
    "returned_summary": "退库汇总表",
    "balance": "进销存汇总表",
    "analysis": "出入库综合分析",
    "issues": "出库单监管",
    "returns": "退库单监管",
}
DIRECTIONS = ("inbound", "outbound", "returned")
DOCUMENTS = {"issues": "outbound", "returns": "returned"}
GROUPS = {
    "food": "食材",
    "school": "学校",
    "canteen": "食堂",
    "warehouse": "仓库",
    "supplier": "供应商",
    "category": "食材分类",
    "period": "时间",
}
VOUCHERS = {
    "Purchase Receipt": "采购收货单",
    "Purchase Invoice": "采购发票",
    "Stock Entry": "库存分录",
    "Stock Reconciliation": "库存盘点",
}
EPS = accounting.EPS


def _links(company, entries):
    wanted = defaultdict(set)
    for e in entries:
        if e.voucher_no:
            wanted[e.voucher_type].add(e.voucher_no)
    docs = {}
    for dt in VOUCHERS:
        fields = "name company"
        if dt == "Stock Entry":
            fields += (
                " purpose custom_meal_action custom_meal_kitchen_day custom_meal_week"
            )
        elif dt in ("Purchase Receipt", "Purchase Invoice"):
            fields += " supplier supplier_name return_against"
        for doc in fund_sources.indexed(
            dt, dict(company=company, docstatus=1), "name", wanted[dt], fields
        ):
            if doc.company == company:
                docs[dt, doc.name] = doc
    batches = defaultdict(list)
    for dt in ("Stock Entry", "Purchase Receipt"):
        for r in fund_sources.indexed(
            c.LOT_MOVEMENT,
            dict(company=company, source_type=dt),
            "source",
            wanted[dt],
            "company canteen source source_type native_line item_code supplier lot_number quantity from_warehouse to_warehouse receiving",
        ):
            if r.company == company and (dt, r.source) in docs:
                for wh in {r.from_warehouse, r.to_warehouse} - {None, ""}:
                    batches[
                        dt, r.source, r.native_line, r.item_code, r.canteen, wh
                    ].append(r)
    return docs, batches


def _classify(e, doc, paired, qty):
    if e.voucher_type == "Stock Reconciliation":
        return (
            "adjustment",
            "盘盈" if qty > 0 else "盘亏" if qty < 0 else "盘点调整",
            "",
        )
    stock = doc if e.voucher_type == "Stock Entry" else None
    kind, label = accounting.movement(e, stock, paired)
    if (
        stock
        and stock.purpose in ("Material Transfer", "Material Transfer for Manufacture")
        and qty
    ):
        action = stock.custom_meal_action
        if action == "退料":
            return (
                "transfer",
                ("领料退库" if qty > 0 else "退料调出"),
                ("returned" if qty > 0 else ""),
            )
        if action == "领用":
            return (
                "transfer",
                ("领料入厨" if qty > 0 else "领料出库"),
                ("outbound" if qty < 0 else ""),
            )
        return (
            "transfer",
            ("调入" if qty > 0 else "调出"),
            ("inbound" if qty > 0 else "outbound"),
        )
    if label == "采购退货":
        return "purchase_return", label, "returned"
    if label == "领料退库":
        return "material_return", label, "returned"
    return kind, label, kind if kind in DIRECTIONS else ""


def project(s, stores, items, initial, entries, docs, batches, start, end):
    co = s["id"]
    stocks = {name: d for (dt, name), d in docs.items() if dt == "Stock Entry"}
    pairs = accounting.paired(entries, stocks)
    balances = {}

    def row(wh, code):
        key = (wh, code)
        if key not in balances:
            item = items.get(code) or frappe._dict()
            balances[key] = dict(
                company=co,
                school=s["title"],
                currency=s["currency"],
                **stores[wh],
                code=code,
                food=item.item_name or code,
                category=item.item_group or "未分类",
                unit=item.stock_uom or "待核对",
                opening=ZERO,
                opening_qty=ZERO,
                closing=ZERO,
                qty=ZERO,
                history=[],
                last=None,
                flags=[],
            )
        return balances[key]

    for e in initial:
        if e.warehouse not in stores:
            continue
        r = row(e.warehouse, e.item_code)
        r.update(
            opening=money(e.stock_value),
            closing=money(e.stock_value),
            opening_qty=money(e.qty_after_transaction),
            qty=money(e.qty_after_transaction),
            last=e.last_move or e.posting_date,
        )
    for e in entries:
        if e.warehouse not in stores:
            continue
        r = row(e.warehouse, e.item_code)
        qty = money(e.actual_qty)
        after = money(e.qty_after_transaction)
        if e.voucher_type == "Stock Reconciliation":
            qty = after - r["qty"]
        delta = money(e.stock_value_difference)
        balance = money(e.stock_value)
        doc = docs.get((e.voucher_type, e.voucher_no))
        pair = (e.voucher_no, e.item_code) in pairs
        kind, label, direction = _classify(e, doc, pair, qty)
        lots = batches.get(
            (
                e.voucher_type,
                e.voucher_no,
                e.voucher_detail_no,
                e.item_code,
                r["site"],
                e.warehouse,
            ),
            [],
        )
        suppliers = {lot.supplier for lot in lots if lot.supplier}
        supplier = (doc.supplier if doc else "") or (
            next(iter(suppliers))
            if len(suppliers) == 1
            else "多供应商"
            if suppliers
            else ""
        )
        flags = []
        if e.voucher_type in VOUCHERS and not doc:
            flags.append("原单待核对")
        if kind == "transfer" and not pair:
            flags.append("调拨对方仓待核对")
        if abs(r["qty"] + qty - after) > EPS:
            flags.append("数量不平")
        if after < 0:
            flags.append("负库存")
        if label in ("盘亏", "损耗"):
            flags.append(label)
        if (
            lots
            and abs(sum((money(lot.quantity) for lot in lots), ZERO) - abs(qty)) > EPS
        ):
            flags.append("批次数量待核对")
        if s["amount"]:
            if abs(r["closing"] + delta - balance) >= accounting.CENT:
                flags.append("金额不平")
            if delta * qty < 0:
                flags.append("估值异常")
        r["history"].append(
            dict(
                key=school_ledgers.digest(co, e.name),
                day=str(e.posting_date),
                time=str(e.posting_time or "")[:8],
                number=e.voucher_no or "",
                voucher=e.voucher_type,
                voucher_label=VOUCHERS.get(e.voucher_type, e.voucher_type),
                category_key=kind,
                label=label,
                direction=direction,
                qty=qty,
                delta=delta,
                after=after,
                balance=balance,
                supplier=supplier or "",
                supplier_name=(doc.supplier_name if doc else "") or supplier or "",
                link=(
                    doc.return_against
                    or doc.custom_meal_kitchen_day
                    or doc.custom_meal_week
                    or ""
                )
                if doc
                else "",
                lots="、".join(
                    sorted({lot.lot_number for lot in lots if lot.lot_number})
                ),
                receiving="、".join(
                    sorted({lot.receiving for lot in lots if lot.receiving})
                ),
                flags=flags,
            )
        )
        r.update(qty=after, closing=balance)
        if qty:
            r["last"] = e.posting_date
    result = []
    for r in balances.values():
        if not r["history"] and not r["qty"] and not r["closing"]:
            continue
        if not (items.get(r["code"]) or {}).get(MARKER):
            r["flags"].append("食材档案待核对")
        if r["qty"] > 0 and r["last"] and (end - getdate(r["last"])).days >= 30:
            r["flags"].append("30 天未动")
        if r["qty"] < 0:
            r["flags"].append("负库存")
        if sum(h["direction"] == "returned" for h in r["history"]) >= 3:
            if (
                len(
                    {
                        (h["voucher"], h["number"])
                        for h in r["history"]
                        if h["direction"] == "returned"
                    }
                )
                >= 3
            ):
                r["flags"].append("多次退库")
        result.append(r)
    return sorted(result, key=lambda r: (r["warehouse"], r["code"]))


def load(s, stores, start, end):
    if not stores:
        return []
    initial, entries = source.ledger(s["id"], stores, start, end)
    codes = {r.item_code for r in [*initial, *entries]}
    items = {
        i.name: i
        for i in fund_sources.indexed(
            "Item", {}, "name", codes, "name item_name item_group stock_uom " + MARKER
        )
    }
    return project(
        s, stores, items, initial, entries, *_links(s["id"], entries), start, end
    )


def period(day, grain):
    d = getdate(day)
    if grain == "week":
        return str(d - timedelta(days=d.weekday())) + " 起"
    return str(day)[: {"day": 10, "month": 7, "year": 4}[grain]]


def selected(rows, q):
    for r in rows:
        if q.category and q.category != r["category"]:
            continue
        if q.site and r["site"] != q.site:
            continue
        if q.warehouse and r["warehouse"] != q.warehouse:
            continue
        if (
            q.search
            and q.search.casefold() not in (r["code"] + " " + r["food"]).casefold()
        ):
            continue
        yield r


def hits(rows, q, direction=None):
    for r in rows:
        for e in r["history"]:
            if direction and e["direction"] != direction:
                continue
            if q.supplier and q.supplier != e["supplier"]:
                continue
            if q.number and q.number.casefold() not in e["number"].casefold():
                continue
            if q.label and q.label != e["label"]:
                continue
            yield r, e


def totals(rows):
    data = defaultdict(Decimal)
    for r in rows:
        for k in ("opening", "opening_qty", "closing", "qty"):
            data[k] += r[k]
        for h in r["history"]:
            kind = h["category_key"]
            sign = -1 if kind in ("outbound", "purchase_return") else 1
            data[kind] += sign * h["delta"]
            data[kind + "_qty"] += sign * h["qty"]
            if h["label"] == "损耗":
                data["loss"] -= h["delta"]
    for suf, closing in (("", "closing"), ("_qty", "qty")):
        data["gap" + suf] = (
            data[closing]
            - data["opening" + suf]
            - sum(
                sign * data[name + suf]
                for name, sign in [
                    ("inbound", 1),
                    ("outbound", -1),
                    ("material_return", 1),
                    ("purchase_return", -1),
                    ("transfer", 1),
                    ("adjustment", 1),
                ]
            )
        )
    return data


def count_docs(pairs):
    return len({(r["company"], h["voucher"], h["number"]) for r, h in pairs})


def indicators(rows, priced):
    pairs = [(r, h) for r in rows for h in r["history"]]
    counts = {
        kind: count_docs([(r, h) for r, h in pairs if h["direction"] == kind])
        for kind in DIRECTIONS
    }
    return dict(
        **counts,
        foods=len({r["code"] for r in rows}),
        alerts=sum(
            bool(r["flags"] or any(h["flags"] for h in r["history"])) for r in rows
        ),
        closing=totals(rows)["closing"] if priced and rows else None,
    )


def _flags(rows):
    return "、".join(
        sorted(
            {v for r in rows for v in r["flags"]}
            | {v for r in rows for h in r["history"] for v in h["flags"]}
        )
    )


def grid(headers):
    return dict(headers=headers, rows=[])


def push(g, key, values, refs=None):
    g["rows"].append(
        dict(id=school_ledgers.digest(key), values=values, refs=refs or [])
    )


def lines(pairs, priced):
    g = grid(
        [
            "日期",
            "学校",
            "食堂",
            "仓库",
            "业务",
            "单号",
            "食材",
            "单位",
            "数量变化",
            *(["金额变化", "币种"] if priced else []),
            "供应商",
            "核对提示",
        ]
    )
    for r, e in sorted(pairs, key=lambda p: (p[1]["day"], p[1]["time"]), reverse=True):
        push(
            g,
            e["key"],
            [
                e["day"],
                r["school"],
                r["canteen"],
                r["warehouse"],
                e["label"],
                e["number"],
                r["food"],
                r["unit"],
                e["qty"],
                *([e["delta"], r["currency"]] if priced else []),
                e["supplier_name"],
                "、".join(e["flags"]),
            ],
            [(r, e)],
        )
    return g


def breakdown(r, e, priced):
    return [
        ["学校", r["school"]],
        ["食堂", r["canteen"]],
        ["仓库", r["warehouse"]],
        ["原单类型", e["voucher_label"]],
        ["原单编号", e["number"]],
        ["过账时间", e["day"] + " " + e["time"]],
        ["业务", e["label"]],
        ["食材", r["food"]],
        ["食材编码", r["code"]],
        ["类别", r["category"]],
        ["库存单位", r["unit"]],
        ["数量变化", e["qty"]],
        ["过账后结存", e["after"]],
        *(
            [
                ["本位币", r["currency"]],
                ["账面金额变化", e["delta"]],
                ["过账后金额", e["balance"]],
            ]
            if priced
            else []
        ),
        ["供应商", e["supplier_name"]],
        ["关联原单或供餐日", e["link"]],
        ["批号", e["lots"]],
        ["验收单", e["receiving"]],
        ["核对提示", "、".join(e["flags"])],
    ]


def summary(pairs, q, priced, documents=False):
    groups = defaultdict(list)
    for r, e in pairs:
        dim = {
            "period": period(e["day"], q.grain),
            "canteen": r["site"],
            "school": r["company"],
            "warehouse": r["warehouse"],
            "food": r["code"],
            "category": r["category"],
            "supplier": e["supplier"],
        }[q.group]
        key = (
            (r["company"], e["voucher"], e["number"])
            if documents
            else (r["company"], dim, e["label"], r["unit"])
        )
        groups[key].append((r, e))
    if documents:
        g = grid(
            [
                "日期",
                "学校",
                "原单类型",
                "单号",
                "业务",
                "食材种数",
                "流水行数",
                *(["金额变化", "币种"] if priced else []),
                "提醒行数",
            ]
        )
    else:
        g = grid(
            [
                "学校",
                GROUPS[q.group] + "分组",
                "业务",
                "单据数",
                "食材种数",
                "单位",
                "数量变化",
                *(["金额变化", "币种"] if priced else []),
                "提醒行数",
            ]
        )
    for key, items in sorted(groups.items()):
        r, e = items[0]
        foods = len({item["code"] for item, _ in items})
        if documents:
            vals = [
                max(v["day"] for _, v in items),
                r["school"],
                e["voucher_label"],
                e["number"],
                "、".join(sorted({v["label"] for _, v in items})),
                foods,
                len(items),
            ]
        else:
            group = {
                "canteen": r["canteen"],
                "food": r["food"] + " · " + r["code"],
                "school": r["company"],
                "supplier": e["supplier_name"],
            }.get(q.group, key[1])
            vals = [
                r["school"],
                group or "未关联",
                e["label"],
                count_docs(items),
                foods,
                r["unit"],
                sum(v["qty"] for _, v in items),
            ]
        if priced:
            vals.extend([sum(v["delta"] for _, v in items), r["currency"]])
        push(g, key, [*vals, sum(bool(v["flags"]) for _, v in items)], items)
    if documents:
        g["rows"].sort(key=lambda r: r["values"][0], reverse=True)
    return g


FLOW_LABELS = {
    "opening": "期初",
    "inbound": "入库",
    "outbound": "出库",
    "purchase_return": "采购退货",
    "material_return": "领料退回",
    "transfer": "调拨净额",
    "adjustment": "调整",
    "gap": "核对差额",
    "closing": "期末",
}


def balances(rows, selected, priced, detailed, measure):
    qty = measure == "qty" or not priced
    dims = (
        ["学校", "食堂", "仓库", "食材", "单位"]
        if detailed
        else ["学校", "单位" if qty else "币种"]
    )
    g = grid([*dims, *FLOW_LABELS.values(), "核对提示"])
    groups = defaultdict(list)
    for r in rows:
        key = (
            (r["company"], r["warehouse"], r["code"])
            if detailed
            else (r["company"], r["unit"] if qty else r["currency"])
        )
        groups[key].append(r)
    for key, items in sorted(groups.items()):
        r = items[0]
        fields = (
            [
                r["school"],
                r["canteen"],
                r["warehouse"],
                r["food"],
                r["unit"] if qty else r["currency"],
            ]
            if detailed
            else [r["school"], key[1]]
        )
        t = totals(items)
        values = [
            t[("qty" if k == "closing" else k + "_qty") if qty else k]
            for k in FLOW_LABELS
        ]
        push(
            g,
            key,
            [*fields, *values, _flags(items)],
            [(i, e) for i in items for e in i["history"]],
        )
    if not detailed:
        for co, s in selected.items():
            if not any(k[0] == co for k in groups):
                push(
                    g,
                    co,
                    [
                        s["title"],
                        "—" if qty else s["currency"],
                        *["—"] * len(FLOW_LABELS),
                        "当前范围无库存记录",
                    ],
                )
    return g


def analysis(rows, q, priced):
    groups = defaultdict(list)
    for r in rows:
        for e in r["history"]:
            groups[r["company"], period(e["day"], q.grain)].append((r, e))
    g = grid(
        [
            "学校",
            "期间",
            "入库单",
            "出库单",
            "退库单",
            "食材种数",
            *(
                ["入库金额", "出库金额", "其中损耗", "采购退货", "调拨净额", "币种"]
                if priced
                else []
            ),
            "提醒行数",
        ]
    )
    for key, items in sorted(groups.items(), reverse=True):
        r = items[0][0]
        fields = [
            r["school"],
            key[1],
            *[
                count_docs([(a, b) for a, b in items if b["direction"] == k])
                for k in DIRECTIONS
            ],
            len({a["code"] for a, _ in items}),
        ]
        if priced:
            t = totals(
                [
                    dict(
                        opening=ZERO,
                        closing=ZERO,
                        qty=ZERO,
                        opening_qty=ZERO,
                        history=[b for _, b in items],
                    )
                ]
            )
            fields.extend(
                [
                    t["inbound"],
                    t["outbound"],
                    t["loss"],
                    t["purchase_return"],
                    t["transfer"],
                    r["currency"],
                ]
            )
        push(g, key, [*fields, sum(bool(e["flags"]) for _, e in items)], items)
    return g


def render(q, targets, rows, priced):
    if q.view in ("", "balance"):
        return balances(rows, targets, priced, q.view == "balance", q.measure)
    if q.view == "analysis":
        return comparison(rows) if q.group == "compare" else analysis(rows, q, priced)
    direction = DOCUMENTS.get(q.view, q.view.split("_")[0])
    pairs = list(hits(rows, q, direction))
    return (
        lines(pairs, priced)
        if q.view in DIRECTIONS
        else summary(pairs, q, priced, q.view in DOCUMENTS)
    )


def comparable(rows):
    """Only recorded consumption. A transfer to the kitchen is not consumption."""
    groups = defaultdict(lambda: defaultdict(list))
    for r in rows:
        if not r["unit"] or r["unit"] == "待核对":
            continue
        for e in r["history"]:
            if e["label"] == "耗用" and e["qty"] < 0:
                groups[r["code"], r["unit"]][r["company"]].append((r, e))
    for key, by_school in sorted(groups.items()):
        amounts = {
            co: sum(-e["qty"] for _, e in items) for co, items in by_school.items()
        }
        if len(amounts) >= 2:
            yield key, by_school, amounts


def comparison(rows):
    from statistics import median

    g = grid(
        [
            "食材",
            "食材编码",
            "单位",
            "学校",
            "耗用量",
            "可比学校数",
            "各校中位数",
            "与中位数差额",
            "耗用单数",
        ]
    )
    for key, schools, amounts in comparable(rows):
        mid = median(amounts.values())
        for co, n in sorted(amounts.items(), key=lambda kv: (-kv[1], kv[0])):
            items = schools[co]
            r = items[0][0]
            push(
                g,
                (*key, co),
                [
                    r["food"],
                    *key,
                    r["school"],
                    n,
                    len(schools),
                    mid,
                    n - mid,
                    count_docs(items),
                ],
                items,
            )
    return g
