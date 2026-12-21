"""Select only the school's mapped canteen warehouses and their posted stock facts."""

from collections import defaultdict

import frappe

from tongjianyun.canteen_ops import common as c
from tongjianyun.canteen_ops import inventory
from tongjianyun.ingredient_library import MARKER
from tongjianyun.tongjianyun_supervision import (
    fund_sources as src,
)
from tongjianyun.tongjianyun_supervision import (
    regional_board as board,
)
from tongjianyun.tongjianyun_supervision import (
    stock_fund_book as book,
)

STORES = (
    ("raw_warehouse", "原料仓"),
    ("kitchen_warehouse", "厨房仓"),
    ("quarantine_warehouse", "隔离仓"),
)


def warehouses(school):
    co = school["id"]
    if not school["sites"]:
        return {}, ["没有启用的食堂"]
    mapping = defaultdict(list)
    notes = []
    for site in board._rows(
        c.CANTEEN,
        dict(company=co, disabled=0),
        "name company raw_warehouse kitchen_warehouse quarantine_warehouse",
    ):
        if site.company != co or site.name not in school["sites"]:
            continue
        for key, label in STORES:
            name = site.get(key)
            if name:
                mapping[name].append((site.name, label))
            elif key != "quarantine_warehouse":
                notes.append(school["sites"][site.name] + " · 未配置" + label)
    valid = {
        r.name
        for r in src.indexed(
            "Warehouse",
            dict(company=co, is_group=0, disabled=0),
            "name",
            mapping,
            "name company",
        )
        if r.company == co
    }
    result = {}
    for name, owners in mapping.items():
        if name not in valid or len(owners) != 1:
            notes.append("仓库停用、跨校或重复绑定，已排除")
            continue
        site, label = owners[0]
        result[name] = dict(
            warehouse=name, site=site, canteen=school["sites"][site], kind=label
        )
    if not result:
        notes.append("没有可核对的食堂仓库")
    return result, list(dict.fromkeys(notes))


def ledger(company, stores, start, end):
    # One opening snapshot per item/warehouse, not a sum of every historical balance.
    params = dict(company=company, stores=tuple(stores), start=start, end=end)
    opening = frappe.db.sql(
        """
        SELECT warehouse, item_code, posting_date, qty_after_transaction, stock_value, valuation_rate, last_move
        FROM (
          SELECT warehouse, item_code, posting_date, qty_after_transaction, stock_value, valuation_rate,
             MAX(CASE WHEN actual_qty<>0 THEN posting_date END) OVER (PARTITION BY warehouse,item_code) AS last_move,
             ROW_NUMBER() OVER (PARTITION BY warehouse,item_code ORDER BY posting_datetime DESC, creation DESC, name DESC) AS row_num
          FROM `tabStock Ledger Entry`
          WHERE company=%(company)s AND warehouse IN %(stores)s
            AND is_cancelled=0 AND posting_date < %(start)s
        ) balances WHERE row_num=1""",
        params,
        as_dict=True,
    )
    changes = frappe.db.sql(
        """
        SELECT name, warehouse, item_code, posting_date, posting_time, voucher_type, voucher_no, voucher_detail_no, actual_qty,
               qty_after_transaction, stock_value_difference, stock_value, valuation_rate
        FROM `tabStock Ledger Entry`
        WHERE company=%(company)s AND warehouse IN %(stores)s AND is_cancelled=0
          AND posting_date BETWEEN %(start)s AND %(end)s
        ORDER BY posting_datetime, creation, name""",
        params,
        as_dict=True,
    )
    return opening, changes


def _lots(school, stores, end):
    active = [
        r
        for r in inventory.live_movements(school["id"], until=end)
        if r.company == school["id"] and r.canteen in school["sites"]
    ]
    balances, lots = inventory.lot_balances(active)
    result = defaultdict(list)
    for (warehouse, key, receipt), qty in balances.items():
        lot = lots[key, receipt]
        if (
            warehouse not in stores
            or abs(qty) <= book.EPS
            or lot.canteen != stores[warehouse]["site"]
        ):
            continue
        result[warehouse, lot.item_code].append(
            dict(
                number=lot.lot_number or "未记录",
                expiry=str(lot.expires_on or ""),
                qty=qty,
            )
        )
    return result


def load(school, start, end):
    stores, issues = warehouses(school)
    if not stores:
        return [], issues, False
    co = school["id"]
    initial, entries = ledger(co, stores, start, end)
    opening = {(e.warehouse, e.item_code): e for e in initial if e.warehouse in stores}
    movements = defaultdict(list)
    for e in entries:
        if e.warehouse in stores:
            movements[e.warehouse, e.item_code].append(e)
    keys = opening.keys() | movements.keys()
    if not keys:
        return [], [*issues, "已配置仓库，截止日暂无库存流水"], False
    stocks = {
        r.name: r
        for r in src.indexed(
            "Stock Entry",
            dict(company=co, docstatus=1),
            "name",
            [
                e.voucher_no
                for e in entries
                if e.voucher_type == "Stock Entry" and e.voucher_no
            ],
            "name company purpose custom_meal_action",
        )
        if r.company == co
    }
    pairs = book.paired(entries, stocks)
    items = {
        r.name: r
        for r in src.indexed(
            "Item",
            {},
            "name",
            [key[1] for key in keys],
            "name item_name item_group stock_uom " + MARKER,
        )
    }
    lots = _lots(school, stores, end)
    warnings = {}
    for policy in board._rows(
        c.POLICY,
        dict(company=co, docstatus=1, from_date=("<=", end), to_date=(">=", end)),
        "company canteen stock_warning_days",
    ):
        if policy.company == co and policy.canteen in school["sites"]:
            warnings[policy.canteen] = max(
                0, min(366, int(policy.stock_warning_days or 7))
            )
    rows = []
    for key in sorted(keys):
        wh, code = key
        store = stores[wh]
        warning = warnings.get(store["site"], 7)
        item = items.get(code) or frappe._dict(
            name=code, item_name=code, item_group="待核对", stock_uom=""
        )
        row = book.project(
            co,
            store,
            item,
            opening.get(key),
            movements[key],
            stocks,
            pairs,
            lots[key],
            start,
            end,
            warning,
        )
        row["warning"] = warning
        if not item.get(MARKER) and (row["closing"] or row["qty"] or row["history"]):
            row["flags"].append("食材档案待核对")
        if row["history"] or row["flags"] or row["closing"] or row["qty"]:
            rows.append(row)
    return rows, issues, True
