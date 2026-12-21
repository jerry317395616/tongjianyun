"""Reconcile daily observations against current, scoped operational sources."""

from collections import defaultdict
from datetime import timedelta

import frappe
from frappe.utils import getdate
from tongjianyun import meal_adjustments, weekly_menu_checks
from tongjianyun.canteen_ops import common as c, inventory
from tongjianyun.tongjianyun_supervision import (
    admission_rules,
    alarm_input,
    balance_basis,
    ledger_sources,
    order_history,
    regional_board as board,
    regional_meal_balance,
    regional_video,
    settlement_book,
    stock_fund_sources,
    video_gateway,
    warning_rules as rules,
)


def periods(s, now, docs, policies, emit):
    co = s["id"]

    def check(kind, site, origin, due, subject):
        days = rules.threshold(kind, policies.get(site), docs.get((co, kind)))
        left = (getdate(due) - now).days
        if left <= days:
            label = (
                "已过期" if left < 0 else "今日到期" if not left else f"剩余 {left} 天"
            )
            emit(kind, site, origin, due, subject + " · " + label, left <= 0)

    if s["sites"]:
        for r in board._rows(
            c.CREDENTIAL,
            dict(company=co, canteen=board._inside(s["sites"]), docstatus=1),
            "name company canteen subject_kind credential_type to_date",
        ):
            if r.to_date and r.company == co and r.canteen in s["sites"]:
                check(
                    rules.credential(r),
                    r.canteen,
                    r.name,
                    r.to_date,
                    r.credential_type or r.subject_kind,
                )
    if "expiry" in s["kinds"]:
        for site, info in s["info"].items():
            balances, lots = inventory.lot_balances(
                inventory.live_movements(co, canteen=site)
            )
            for key, receipt in {
                (k, r)
                for (wh, k, r), qty in balances.items()
                if qty > inventory.EPSILON
                and wh in (info.raw_warehouse, info.kitchen_warehouse)
            }:
                lot = lots[key, receipt]
                if lot.expires_on and lot.company == co and lot.canteen == site:
                    check(
                        "expiry",
                        site,
                        lot.name,
                        lot.expires_on,
                        "批次 " + str(lot.lot_number or lot.receipt_trace_no),
                    )
    if "admission" in s["kinds"]:
        by_vendor = defaultdict(list)
        for row in board._rows(
            admission_rules.CASE, dict(company=co), admission_rules.FIELDS
        ):
            if row.company == co:
                by_vendor[row.supplier].append(row)
        for rs in by_vendor.values():
            st = admission_rules.state(rs, now)
            if st.grant and st.status in ("已准入", "即将到期", "已过期"):
                check("admission", "", st.grant.name, st.grant.ends_on, "供应商准入")


def _ledger(s, q, now, emit):
    # Reuse approved, non-suspended service days and linked meal/sample checks.
    school = dict(s, rights={"ledgers"})
    sites = {k: (v, {}) for k, v in s["info"].items()}
    rows, notes = ledger_sources.collect(q, {s["id"]: school}, sites, now)
    for r in rows:
        if not r["flags"]:
            continue
        kind = (
            "safety"
            if r["kind"]
            in ("食品留样", "清洗消毒", "食品添加剂使用", "日管控", "周排查", "月调度")
            else "ledger"
        )
        emit(
            kind,
            r["site"],
            r["id"],
            r["date"],
            " · ".join(filter(None, [r["kind"], r["slot"], "、".join(r["flags"])])),
            kind == "safety" and "迟填" not in r["flags"],
            r["relation"] if r["kind"] in ("日管控", "周排查", "月调度") else "",
        )
    return notes


def _orders(s, q, now, emit):
    co = s["id"]
    orders = {co: dict(s, compare="price" in s["kinds"])}
    sites = {k: (v, {}) for k, v in s["info"].items()}
    headers = [
        r
        for r in order_history._headers(
            frappe._dict(q, start=None, end=None), orders, sites
        )
        if r.docstatus == 1
        and r.site in sites
        and (
            r.status not in ("Closed", "Completed")
            or getdate(r.transaction_date) >= q.start
        )
    ]
    for r in order_history._collect(headers, q, orders, "listing"):
        for msg in r["issues"]:
            kind = "price" if msg.startswith("价格") else "order"
            if kind == "order" and msg not in (
                "到货逾期",
                "含退货",
                "配送异常",
                "预计到货逾期",
                "到货异常",
            ):
                continue
            emit(
                kind,
                r["site"],
                r["name"],
                (r["due"] or r["day"]) if kind == "order" else r["day"],
                msg,
                "逾期" in msg or "预警" in msg,
            )
    for r in board._rows(
        c.DELIVERY,
        dict(company=co, docstatus=1, expected_on=("between", [q.start, q.end])),
        "name canteen progress expected_on",
    ):
        if r.progress == "拒接" or (
            getdate(r.expected_on) < now and r.progress != "到货"
        ):
            emit(
                "order",
                r.canteen,
                r.name,
                r.expected_on,
                "拒接配送" if r.progress == "拒接" else "配送逾期",
                True,
            )


def _stock(s, q, now, emit):
    stores, _ = stock_fund_sources.warehouses(s)
    if stores:
        # Never apply a group warehouse's threshold to a single kitchen.
        levels = {
            (r.warehouse, r.parent): r.warehouse_reorder_level
            for r in board._rows(
                "Item Reorder",
                dict(
                    parenttype="Item",
                    warehouse=board._inside(stores),
                    warehouse_reorder_level=(">", 0),
                ),
                "parent warehouse warehouse_group warehouse_reorder_level",
            )
            if r.warehouse in stores
            and (not r.warehouse_group or r.warehouse_group == r.warehouse)
        }
        if levels:
            codes = {code for _, code in levels}
            enabled = set(
                frappe.get_all(
                    "Item",
                    filters={
                        "name": board._inside(codes),
                        "disabled": 0,
                        "is_stock_item": 1,
                    },
                    pluck="name",
                )
            )
            bins = {
                (r.warehouse, r.item_code): r.actual_qty
                for r in board._rows(
                    "Bin",
                    dict(
                        warehouse=board._inside(stores), item_code=board._inside(codes)
                    ),
                    "warehouse item_code actual_qty",
                )
            }
            for k, limit in levels.items():
                wh, code = k
                if code in enabled and 0 <= bins.get(k, 0) < limit:
                    emit(
                        "stock",
                        stores[wh]["site"],
                        rules.digest(wh, code),
                        now,
                        "库存低于补货线 · " + code,
                    )
    rows, notes, _ = stock_fund_sources.load(s, q.start, now)
    for r in rows:
        if r["qty"] < 0:
            emit("stock", r["site"], r["key"], now, "负库存 · " + r["food"], True)
        # Flag actual loss postings for review. Never infer a monetary loss from stock age.
        for item in r["history"]:
            if item["kind"] == "loss" or item["label"] == "盘亏":
                emit(
                    "stock",
                    r["site"],
                    item["number"],
                    item["date"],
                    "损耗待核对 · " + item["label"],
                )
    return notes


def _menu(s, q, now, emit):
    sites = {k: (v, {}) for k, v in s["info"].items()}
    start = now - timedelta(days=now.weekday())
    pubs = {
        (r.meal_week, r.canteen)
        for r in board._rows(
            board.PUBLIC,
            dict(company=s["id"], docstatus=1, week_start=start),
            "meal_week canteen",
        )
    }
    for r in board._rows(
        c.WEEK,
        dict(company=s["id"], week_start=start, docstatus=("<", 2)),
        "name company docstatus custom_tjy_canteen raw_material_warehouse kitchen_warehouse",
    ):
        site = board._menu_site(r, sites)
        if not site:
            continue
        if not r.docstatus:
            emit("menu", site, r.name, start, "本周食谱待审核")
            continue
        if (r.name, site) not in pubs:
            emit("menu", site, r.name, start, "本周食谱未见公示")
        week = frappe.get_doc(c.WEEK, r.name)
        meals = meal_adjustments._effective_meals_from_doc(week)
        plan = weekly_menu_checks._expected(
            week, {(str(m.meal_date), m.meal_type): m for m in meals}
        )
        rate = board._nutrition(week, meals, plan)
        if rate is not None and rate < 100:
            emit("menu", site, r.name, start, "营养指标需核对")


def _fund(s, q, now, emit):
    rule = balance_basis.rules([s["id"]])[s["id"]]
    query = frappe._dict(q, start=now.replace(day=1))
    result, _, _ = regional_meal_balance._load(s, query, now, rule)
    for label in result["flags"]:
        emit(
            "fund",
            "",
            str(query.start),
            query.start,
            label,
            "赤字" in label or "负结余" in label,
        )
    return result["issues_text"] if not result["reported"] else []


def _settlements(s, q, now, emit):
    for row in settlement_book.load(s, q, now):
        for flag in row["flags"]:
            emit("settlement", "", row["number"], row["date"], flag, True)


def _devices(s, q, now, emit):
    points = {
        k: v for k, v in regional_video._points({s["id"]: s}).items() if not v.disabled
    }
    if not points:
        return
    cfg = video_gateway.config()
    if not cfg:
        return ["视频网关未配置"]
    states = video_gateway.status(points, cfg)
    for k, p in points.items():
        if states.get(k) == "offline":
            emit("device", p.canteen, k, now, "监控点位离线", True)
    if any(states.get(k) not in ("online", "offline") for k in points):
        return ["部分点位状态未知"]


def collect(s, now, docs, policies):
    co = s["id"]
    q = frappe._dict(
        start=now - timedelta(days=29),
        end=now,
        currency=s["currency"],
        site="",
        item="",
        order="",
        supplier="",
    )
    found = {}
    notes = []
    failed = set()

    def emit(kind, site, origin, day, summary, high=False, finding=""):
        if kind not in s["kinds"] or (site and site not in s["sites"]):
            return
        identity = (
            summary
            if kind not in rules.EXPIRY | {"safety", "ledger", "alarm", "rectify"}
            else ""
        )
        key = rules.digest(co, site, kind, origin, identity)
        found[key] = dict(
            record_key=key,
            kind=kind,
            company=co,
            canteen=site,
            origin=origin,
            due_on=str(day)[:10],
            summary=summary,
            severity="高" if high else "一般",
            finding_id=finding or "",
        )

    def complaints():
        from tongjianyun.tongjianyun_supervision.regional_complaints import DT
        for r in board._rows(DT, dict(company=co, stage=("!=", "已办结"), due_date=("<", now)),
                             "name canteen due_date"):
            emit("complaint", r.canteen, r.name, r.due_date, "投诉逾期未办结", True)

    def simple():
        if "alarm" in s["kinds"]:
            for r in board._rows(
                alarm_input.DT,
                dict(company=co, decision=("!=", "误报")),
                "name canteen occurred_at alarm_type decision severity finding_id",
            ):
                emit(
                    "alarm",
                    r.canteen,
                    r.name,
                    r.occurred_at,
                    r.alarm_type + " · " + r.decision,
                    r.severity == "高风险",
                    r.finding_id,
                )
        if "person" in s["kinds"]:
            for r in board._rows(
                "Tongjianyun Worker Check",
                dict(
                    company=co, check_date=("between", [q.start, now]), outcome="异常"
                ),
                "name canteen check_date period",
            ):
                emit("person", r.canteen, r.name, r.check_date, r.period + "异常", True)
        if "receipt" in s["kinds"]:
            records = {
                r.name: r
                for r in board._rows(
                    c.RECEIVING,
                    dict(
                        company=co,
                        docstatus=1,
                        received_at=(
                            "between",
                            [str(q.start), str(now) + " 23:59:59.999999"],
                        ),
                    ),
                    "name canteen received_at",
                )
            }
            if records:
                for line in board._rows(
                    "Tongjianyun Canteen Receiving Item",
                    dict(parenttype=c.RECEIVING, parent=board._inside(records)),
                    "parent rejected_qty expected_qty accepted_qty",
                ):
                    if line.parent in records and (
                        line.rejected_qty or line.accepted_qty != line.expected_qty
                    ):
                        r = records[line.parent]
                        emit(
                            "receipt",
                            r.canteen,
                            r.name,
                            r.received_at,
                            "验收数量差异或拒收",
                            True,
                        )
        if "rectify" in s["kinds"]:
            for r in board._rows(
                c.FINDING,
                dict(
                    company=co,
                    docstatus=("<", 2),
                    progress=("!=", "已销项"),
                    due_date=("<", now),
                ),
                "name canteen finding_key progress due_date",
            ):
                if str(r.finding_key or "").startswith(("TJA-", "TJW-")):
                    continue
                emit(
                    "rectify",
                    r.canteen,
                    r.name,
                    r.due_date,
                    "复核超期" if r.progress == "待复核" else "整改超期",
                    True,
                    r.name,
                )

    for kinds, run in [
        ({"complaint"}, complaints),
        (rules.EXPIRY, lambda: periods(s, now, docs, policies, emit)),
        ({"safety", "ledger"}, lambda: _ledger(s, q, now, emit)),
        ({"order", "price"}, lambda: _orders(s, q, now, emit)),
        ({"stock"}, lambda: _stock(s, q, now, emit)),
        ({"menu"}, lambda: _menu(s, q, now, emit)),
        ({"fund"}, lambda: _fund(s, q, now, emit)),
        ({"settlement"}, lambda: _settlements(s, q, now, emit)),
        ({"device"}, lambda: _devices(s, q, now, emit)),
        ({"alarm", "person", "receipt", "rectify"}, simple),
    ]:
        allowed = kinds & s["kinds"]
        if not allowed:
            continue
        try:
            hints = run()
            if hints:
                failed.update(allowed)
                notes.append(
                    "、".join(sorted(rules.KINDS[k][0] for k in allowed))
                    + " · "
                    + str(hints[0])
                )
        except (
            frappe.ValidationError,
            KeyError,
            TypeError,
            ValueError,
            frappe.PermissionError,
        ):
            failed.update(allowed)
            notes.append(
                "、".join(sorted(rules.KINDS[k][0] for k in allowed))
                + " · 业务依据暂不可核对"
            )
            frappe.logger("tongjianyun").exception("Warning source not available")
    return found, notes, failed
