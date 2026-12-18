"""School-scoped meal purchase history. No direct permissions on ERP documents are granted."""

import csv
import io
from collections import Counter, defaultdict
from datetime import date
from decimal import Decimal

import frappe
from frappe.utils import cint, getdate, strip_html

from tongjianyun.canteen_ops import common as c
from tongjianyun.tongjianyun_supervision import (
    directory,
    diet_scope,
    diet_reports,
    meal_prices as prices,
    order_trace as trace,
    regional_board as board,
)

PO = "Purchase Order"
HEADER = "name company supplier supplier_name transaction_date schedule_date custom_meal_week currency grand_total docstatus status per_received per_billed"
LINE = "idx item_name qty uom received_qty returned_qty schedule_date stock_uom conversion_factor base_net_rate is_free_item"
EXTRA = " description weight_per_unit weight_uom material_request material_request_item supplier_quotation supplier_quotation_item"
STAGES = (
    "草稿",
    "待配送",
    "待到货",
    "待验收",
    "待开票",
    "已完成",
    "已暂停",
    "已关闭",
    "已取消",
)
BATCH = 80


def scope(action="orders"):
    role, allowed = board._scope()
    rows, _ = directory._records(role, allowed)
    schools = {
        r["company"]: dict(
            id=r["company"],
            title=r["school_name"],
            area=r["area_label"],
            orders="orders" in r["rights"],
            receipts="receipts" in r["rights"],
            amount="receipt_amount" in r["rights"],
            proof="receipt_proof" in r["rights"],
            tickets="tickets" in r["rights"],
            download="ticket_download" in r["rights"] and "receipt_proof" in r["rights"],
            export={"receipts":"receipt_export","tickets":"ticket_export","orders":"order_export"}[action] in r["rights"],
            compare="meal_cost" in r["rights"],
        )
        for r in rows
        if r["company"] and not r["disabled"] and action in r["rights"]
    }
    label = {"receipts":"入库单监管","tickets":"入库票证监管","orders":"历史采购订单监管"}[action]
    c.permission(schools or role in directory.ADMIN, f"请联系管理员逐校开通{label}。")
    if not schools:
        return {}, {}
    companies = board._inside(schools)
    for company in board._rows("Company", dict(name=companies, is_group=0), "name default_currency"):
        schools[company.name]["currency"] = company.default_currency
    sites = {
        s.name: (s, None)
        for s in board._rows(
            c.CANTEEN,
            dict(company=companies),
            "name company canteen_name raw_warehouse kitchen_warehouse disabled",
        )
        if s.company in schools
    }
    return schools, sites


def _filters(data, date_label="采购"):
    data = frappe.parse_json(data) if isinstance(data, str) else data
    keys = ("company", "site", "start", "end", "supplier", "order", "item", "stage")
    c.require(
        isinstance(data, dict)
        and all(isinstance(data.get(k, ""), str) and len(data.get(k, "")) <= 160 for k in keys),
        "请核对查询条件。",
    )
    query = frappe._dict({k: data.get(k, "").strip() for k in keys})
    c.require(query.stage in ("", "异常", *STAGES), "请选择有效的订单状态。")
    try:
        for key in ("start", "end"):
            if query[key]:
                query[key] = date.fromisoformat(query[key])
    except ValueError:
        frappe.throw(f"请核对{date_label}日期。")
    c.require(
        not query.start or not query.end or query.start <= query.end,
        f"{date_label}开始日期不能晚于结束日期。",
    )
    return query


def _targets(q, schools, sites):
    company = q.company
    if q.site:
        pair = sites.get(q.site)
        c.permission(pair and (not company or pair[0].company == company))
        company = pair[0].company
    if company:
        c.permission(company in schools)
        return {company: schools[company]}
    return schools


def _has(keyword, *texts):
    return not keyword or any(keyword.casefold() in str(t or "").casefold() for t in texts)


def _headers(q, schools, sites, name=None):
    if not schools:
        return []
    filters = dict(company=board._inside(schools), custom_meal_week=("is", "set"))
    if name is not None:
        filters["name"] = name
    if q.start or q.end:
        filters["transaction_date"] = (
            ("between", [q.start, q.end])
            if q.start and q.end
            else ((">=", q.start) if q.start else ("<=", q.end))
        )
    orders = [
        r
        for r in board._rows(PO, filters, HEADER)
        if r.company in schools
        and r.custom_meal_week
        and (name is None or name == r.name)
        and _has(q.order, r.name)
        and _has(q.supplier, r.supplier, r.supplier_name)
    ]
    weeks = prices._indexed(
        c.WEEK,
        {r.custom_meal_week for r in orders},
        "company custom_tjy_canteen raw_material_warehouse kitchen_warehouse",
        company=filters["company"],
    )
    selected = []
    for order in orders:
        week = weeks.get(order.custom_meal_week)
        if not week or order.company != week.company:
            continue
        order.site = board._menu_site(week, sites)
        if q.site and q.site != order.site:
            continue
        order.canteen = (sites[order.site][0].canteen_name or order.site) if order.site else "食堂待核对"
        selected.append(order)
    return sorted(selected, key=lambda r: (str(r.transaction_date), r.name), reverse=True)


def _prices(orders, schools):
    companies = {o.company for o in orders.values() if schools[o.company]["compare"]}
    rates = defaultdict(list)
    if companies:
        days = [getdate(o.transaction_date) for o in orders.values() if o.company in companies]
        for g in prices.guides(companies, min(days), max(days)):
            rates[g.company, g.item_code].append(g)
    return rates, diet_scope.policies(companies)


def _guide(result, line, doc, school, rates, policies):
    if not school["compare"]:
        return
    quote = diet_reports._price(
        line,
        line.stock_uom,
        getdate(doc.transaction_date),
        school.get("currency"),
        diet_scope.limits(policies.get(doc.company)),
        rates[doc.company, line.item_code],
    )
    result.update(
        dict(
            stock_unit=line.stock_uom,
            base_currency=school.get("currency"),
            actual=quote["actual"],
            guide=quote["guide"],
            delta=quote["delta"],
            price_status=quote["status"],
            reference=quote["reference"],
        )
    )


def _summary(order, school):
    return dict(
        name=order.name,
        company=order.company,
        school=school["title"],
        site=order.site,
        canteen=order.canteen,
        day=order.transaction_date,
        due=order.schedule_date,
        week=order.custom_meal_week,
        supplier=order.supplier_name or order.supplier,
        amount=order.grand_total,
        currency=order.currency,
        state=order.docstatus,
        stage=order.stage,
        invoice=order.invoice,
        received=order.per_received,
        issues=order.issues,
        done=order.done,
        total=order.total,
        batches=order.batch_count,
        compare=school["compare"],
        can_export=school["export"],
    )


def _spec(line):
    desc = strip_html(line.description or "").strip()
    if desc and desc not in (line.item_name, line.item_code):
        return desc[:180]
    if line.weight_per_unit and line.weight_uom:
        return f"{line.weight_per_unit:g} {line.weight_uom}/{line.uom}"
    return line.uom


def _collect(docs, q, schools, mode):
    detailed = mode == "detail"
    want_lines = detailed or mode == "lines"
    # Only project one chunk of order items into memory, even for multi-year searches.
    for offset in range(0, len(docs), BATCH):
        orders = {o.name: o for o in docs[offset : offset + BATCH]}
        items = defaultdict(list)
        for i in trace.children(PO, orders, LINE + (" rate amount" + EXTRA if want_lines else "")):
            if i.parent in orders:
                items[i.parent].append(i)
        orders = {
            k: v
            for k, v in orders.items()
            if not q.item or any(_has(q.item, i.item_name, i.item_code) for i in items[k])
        }
        if not orders:
            continue
        for name in orders:
            items[name].sort(key=lambda r: r.idx)
        events, checks = trace.progress(orders, items, detailed)
        rates, policies = _prices(orders, schools)
        for doc in orders.values():
            school = schools[doc.company]
            lines = items[doc.name]
            for line, row in zip(lines, doc.results, strict=True):
                if want_lines:
                    row.update(
                        idx=line.idx,
                        spec=_spec(line),
                        day=line.schedule_date,
                        rate=line.rate,
                        amount=line.amount,
                        returned=line.returned_qty,
                        inspections=checks.get(line.name, []),
                    )
                    row["overdue"] = bool(
                        "到货逾期" in doc.issues
                        and line.schedule_date
                        and getdate(line.schedule_date) < getdate()
                        and row["qty"] > row["arrived"] + 1e-9
                    )
                    if doc.docstatus != 1 and not row["arrived"]:
                        row["result"] = "已取消" if doc.docstatus == 2 else "草稿"
                _guide(row, line, doc, school, rates, policies)
            if doc.docstatus == 1:
                for message in ("关注", "预警"):
                    if any(r.get("price_status") == message for r in doc.results):
                        doc.issues.append("价格" + message)
            result = _summary(doc, school)
            if mode != "listing" and not _matches(result, q.stage):
                doc.pop("results", None)
                continue
            if want_lines:
                result["lines"] = doc.results
            if detailed:
                result.update(
                    events=events,
                    refs=trace.sources(doc, lines),
                    movements=trace.movements(doc, lines),
                    can_receipts=school.get("receipts", False),
                )
            doc.pop("results", None)
            yield result


def _matches(order, stage):
    return bool(order["issues"]) if stage == "异常" else not stage or stage == order["stage"]


def _summary_counts(rows):
    totals = defaultdict(Decimal)
    for row in rows:
        if row["state"] == 1:
            totals[row["currency"]] += Decimal(str(row["amount"] or 0))
    counts = Counter(r["stage"] for r in rows)
    return dict(
        amounts=dict(totals),
        counts=dict(counts),
        issues=sum(bool(r["issues"]) for r in rows),
    )


@frappe.whitelist(methods=["GET"])
def listing(filters=None, page=1, size=20):
    schools, sites = scope()
    q = _filters({} if filters is None else filters)
    permitted = _targets(q, schools, sites)
    docs = _headers(q, permitted, sites)
    all_rows = list(_collect(docs, q, permitted, "listing"))
    rows = [r for r in all_rows if _matches(r, q.stage)]
    size = cint(size)
    c.require(size in (10, 20, 50, 100), "请选择有效分页大小。")
    page = max(1, min(cint(page), (len(rows) + size - 1) // size))
    return dict(
        schools=list(schools.values()),
        sites=[
            dict(id=k, title=s.canteen_name or k, company=s.company, disabled=s.disabled)
            for k, (s, _) in sites.items()
        ],
        stages=STAGES,
        today=str(getdate()),
        total=len(rows),
        page=page,
        can_export=bool(permitted) and all(s["export"] for s in permitted.values()),
        rows=rows[(page - 1) * size : page * size],
        population=len(all_rows),
        **_summary_counts(all_rows),
    )


@frappe.whitelist(methods=["GET"])
def detail(name):
    c.permission(isinstance(name, str) and 0 < len(name) <= 140)
    schools, sites = scope()
    q = _filters({})
    orders = _headers(q, schools, sites, name=name)
    c.permission(len(orders) == 1, "该膳食采购订单不可见，请核对学校授权。")
    return next(_collect(orders, q, schools, "detail"))


def _safe(value):
    if isinstance(value, str) and value.lstrip().lstrip("\ufeff").lstrip().startswith(("=", "+", "-", "@")):
        return "'" + value
    return value


COLUMNS = {
    "school": "学校",
    "canteen": "食堂",
    "name": "订单编号",
    "day": "采购日期",
    "supplier": "供应商",
    "week": "周食谱",
    "currency": "订单币种",
    "amount": "订单总额",
    "stage": "订单状态",
    "due": "预计到货",
    "received": "入库进度(%)",
    "invoice": "开票状态",
}
DETAIL = {
    "idx": "订单行",
    "title": "食材",
    "code": "食材编码",
    "spec": "规格",
    "unit": "单位",
    "qty": "采购量",
    "rate": "订单单价",
    "amount": "行金额",
    "day": "需求日期",
    "received": "已入库",
    "returned": "退货量",
    "result": "验收情况",
    "base_currency": "本位币",
    "stock_unit": "库存单位",
    "actual": "未税库存单价",
    "guide": "指导价",
    "delta": "偏差(%)",
    "price_status": "价格核对",
}


@frappe.whitelist(methods=["POST"])
def download(kind, filters=None):
    c.require(kind in ("summary", "lines"), "请选择订单或食材明细。")
    schools, sites = scope()
    q = _filters({} if filters is None else filters)
    permitted = _targets(q, schools, sites)
    c.permission(
        permitted and all(s["export"] for s in permitted.values()),
        "请先选择有导出权限的学校。",
    )
    docs = _headers(q, permitted, sites)
    output = io.StringIO()
    writer = csv.writer(output, quoting=csv.QUOTE_ALL)
    columns = DETAIL if kind == "lines" else {}
    writer.writerow([*COLUMNS.values(), "异常", *columns.values()])
    count = 0
    for order in _collect(docs, q, permitted, kind):
        for row in order.get("lines", [{}]):
            if columns and not _has(q.item, row["title"], row["code"]):
                continue
            count += 1
            c.require(
                count <= 50000 and output.tell() < 16000000,
                "本次导出数据较多，请按学校或采购日期分批导出。",
            )
            writer.writerow(
                [
                    *(_safe(order[k]) for k in COLUMNS),
                    "、".join(order["issues"]),
                    *(_safe(row.get(k)) for k in columns),
                ]
            )
    c.require(count, "未找到可导出的记录。")
    return output.getvalue()
