"""Read-only regional access to meal purchase receipts, with school-specific data permissions."""

import csv
import io
from collections import Counter, defaultdict
from decimal import Decimal

import frappe
from frappe.utils import cint, strip_html

from tongjianyun.canteen_ops import common as c
from tongjianyun.tongjianyun_supervision import (
    meal_prices as prices,
    order_history as orders,
    order_trace,
    regional_board as board,
    receipt_trace as trace,
)

STAGES = ("已入库", "部分退货", "已退货", "草稿", "已取消")
HEADER = "name posting_date posting_time docstatus company supplier supplier_name supplier_delivery_note currency grand_total"
ITEM = "idx purchase_order purchase_order_item item_name description warehouse qty uom stock_qty stock_uom rate amount base_net_amount rejected_qty batch_no"


def _scope(filters, action="receipts"):
    schools, sites = orders.scope(action)
    raw = frappe.parse_json(filters) if isinstance(filters, str) else ({} if filters is None else filters)
    c.require(isinstance(raw, dict), "请核对入库查询条件。")
    q = orders._filters({**raw, "stage": ""}, date_label="入库")
    for k in ("area", "warehouse", "receipt", "stage"):
        value = raw.get(k, "")
        c.require(isinstance(value, str) and len(value) <= 160, "请核对入库查询条件。")
        q[k] = value.strip()
    c.require(q.stage in ("", "异常", *STAGES), "请选择有效入库状态。")
    targets = orders._targets(q, schools, sites)
    if q.area:
        targets = {co: s for co, s in targets.items() if s["area"] == q.area}
    return q, schools, sites, targets


def _headers(q, targets, name=None):
    if not targets:
        return []
    filters = dict(company=board._inside(targets), is_return=0)
    if q.posted_only:
        filters["docstatus"] = 1
    if name:
        filters["name"] = name
    if q.start or q.end:
        filters["posting_date"] = (
            ("between", [q.start, q.end])
            if q.start and q.end
            else ((">=", q.start) if q.start else ("<=", q.end))
        )
    rows = [
        r
        for r in board._rows(trace.PR, filters, HEADER)
        if r.company in targets
        and (not name or name == r.name)
        and orders._has(q.receipt, r.name)
        and orders._has(q.supplier, r.supplier_name, r.supplier)
    ]
    return sorted(rows, key=lambda r: (str(r.posting_date), str(r.posting_time), r.name), reverse=True)


def _batches(q, schools, sites, name=None):
    headers = _headers(q, schools, name)
    for offset in range(0, len(headers), orders.BATCH):
        docs = {r.name: r for r in headers[offset : offset + orders.BATCH]}
        grouped = defaultdict(list)
        for row in order_trace.children(trace.PR, docs, ITEM):
            grouped[row.parent].append(row)
        lines = [line for rows in grouped.values() for line in rows]
        if not lines:
            continue
        parents = prices._indexed(
            orders.PO,
            {r.purchase_order for r in lines if r.purchase_order},
            "company supplier custom_meal_week",
            company=board._inside(schools),
            custom_meal_week=("is", "set"),
        )
        weeks = prices._indexed(
            c.WEEK,
            {p.custom_meal_week for p in parents.values() if p.custom_meal_week},
            "company custom_tjy_canteen raw_material_warehouse kitchen_warehouse",
            company=board._inside(schools),
        )
        for p in parents.values():
            week = weeks.get(p.custom_meal_week)
            if week and p.company == week.company:
                p.verified = True
                p.site = board._menu_site(week, sites)
        source = prices._indexed(
            orders.PO + " Item",
            {i.purchase_order_item for i in lines if i.purchase_order_item},
            "parent item_code base_net_rate conversion_factor",
            parenttype=orders.PO,
            parentfield="items",
        )
        warehouses = prices._indexed(
            "Warehouse",
            {i.warehouse for i in lines if i.warehouse},
            "company",
            company=board._inside(schools),
        )

        def belongs(doc, line):
            p = parents.get(line.purchase_order)
            original = source.get(line.purchase_order_item)
            if not (
                p
                and p.verified
                and p.company == doc.company
                and p.supplier == doc.supplier
                and original
                and original.parent == p.name
                and original.item_code == line.item_code
            ):
                return False
            if line.warehouse and (
                line.warehouse not in warehouses or warehouses[line.warehouse].company != doc.company
            ):
                return False
            line.site = p.site
            line.order_row = original
            return True

        # Never expose a whole header or its total if only part of a mixed receipt is in scope.
        allowed = {}
        scoped = {}
        for doc in docs.values():
            rows = grouped[doc.name]
            if not rows or not all(belongs(doc, i) for i in rows):
                continue
            doc.lines = sorted(rows, key=lambda r: r.idx)
            if not any(_match_line(r, q) for r in rows):
                continue
            allowed[doc.name] = doc
            scoped.update({i.name: i for i in rows})
        trace.enrich(allowed, scoped, parents)
        if q.posted_only:
            catalog = prices._indexed("Item", {i.item_code for i in scoped.values()}, "item_group")
            for item in scoped.values():
                item.group = catalog[item.item_code].item_group if item.item_code in catalog else None
        for doc in allowed.values():
            yield doc


def _match_line(row, q):
    return (
        (not q.site or row.site == q.site)
        and orders._has(q.warehouse, row.warehouse)
        and orders._has(q.order, row.purchase_order)
        and orders._has(q.item, row.item_code, row.item_name)
    )


def _stage(doc):
    if doc.docstatus != 1:
        return "草稿" if doc.docstatus == 0 else "已取消"
    if not doc.returns:
        return "已入库"
    return (
        "已退货" if all(i.returned + trace.EPS >= c.decimal(i.stock_qty) for i in doc.lines) else "部分退货"
    )


def _project(doc, school, sites, details=False):
    site_names = sorted(
        {(sites[i.site][0].canteen_name or i.site) if i.site else "食堂待核对" for i in doc.lines}
    )
    if any(not i.site for i in doc.lines):
        doc.issues.add("食堂待核对")
    if doc.docstatus == 1 and any(not i.warehouse for i in doc.lines):
        doc.issues.add("仓库待核对")
    if any(c.decimal(i.rejected_qty) > 0 for i in doc.lines):
        doc.issues.add("有拒收")
    result = dict(
        name=doc.name,
        day=doc.posting_date,
        time=str(doc.posting_time or "")[:8],
        stage=_stage(doc),
        company=doc.company,
        school=school["title"],
        canteen="、".join(site_names),
        supplier=doc.supplier_name or doc.supplier,
        warehouses=sorted({r.warehouse for r in doc.lines if r.warehouse}),
        count=len(doc.lines),
        orders=sorted({i.purchase_order for i in doc.lines}),
        can_order=school["orders"],
    )
    if school["amount"]:
        result.update(amount=doc.grand_total, currency=doc.currency)
    lines = []
    for item in doc.lines:
        ref = item.order_row
        variance = False
        if (
            school["amount"]
            and doc.docstatus == 1
            and c.decimal(ref.conversion_factor) > 0
            and ref.base_net_rate is not None
            and item.base_net_amount is not None
        ):
            expected = (
                c.decimal(ref.base_net_rate) * c.decimal(item.stock_qty) / c.decimal(ref.conversion_factor)
            )
            variance = abs(c.decimal(item.base_net_amount) - expected) > c.decimal("0.01")
            if variance:
                doc.issues.add("订单价差")
        if details:
            row = dict(
                idx=item.idx,
                title=item.item_name or item.item_code,
                code=item.item_code,
                order=item.purchase_order,
                spec=strip_html(item.description or "").strip()[:180] or item.uom,
                warehouse=item.warehouse,
                qty=item.qty,
                unit=item.uom,
                stock=item.stock_qty,
                stock_unit=item.stock_uom,
                returned=item.returned,
                lots=item.lots,
                native_batch=item.batch_no,
            )
            if school["amount"]:
                row.update(rate=item.rate, amount=item.amount, variance=variance)
            lines.append(row)
    result["issues"] = sorted(doc.issues)
    if details:
        files = []
        for f in doc.files:
            item = {k: f.get(k) for k in ("kind", "source", "lot", "code", "until")}
            item["available"] = bool(f["file"])
            if school["proof"]:
                item.update(file=f["file"], number=f.get("number"))
            files.append(item)
        result.update(
            lines=lines,
            receiving=doc.receiving,
            returns=doc.returns,
            files=files,
            proof=school["proof"],
            download=school["download"],
            tickets=school["tickets"],
        )
        if school["proof"]:
            result["note"] = doc.supplier_delivery_note
    return result


def _matches(row, q):
    return bool(row["issues"]) if q.stage == "异常" else not q.stage or row["stage"] == q.stage


def _all(schools, right):
    return bool(schools) and all(s[right] for s in schools.values())


@frappe.whitelist(methods=["GET"])
def listing(filters=None, page=1, size=20):
    q, schools, sites, targets = _scope(filters)
    size = cint(size)
    c.require(size in (10, 20, 50, 100), "请选择有效分页大小。")
    counts = Counter()
    amounts = defaultdict(Decimal)
    codes = set()
    companies = set()
    rows = []
    priced = _all(targets, "amount")
    for doc in _batches(q, targets, sites):
        row = _project(doc, targets[doc.company], sites)
        counts[row["stage"]] += 1
        if row["issues"]:
            counts["异常"] += 1
        if not _matches(row, q):
            continue
        rows.append(row)
        if doc.docstatus == 1:
            companies.add(doc.company)
            codes.update(i.item_code for i in doc.lines)
            if priced:
                amounts[doc.currency] += c.decimal(doc.grand_total)
    page = max(1, min(cint(page), (len(rows) + size - 1) // size))
    return dict(
        schools=list(schools.values()),
        sites=[dict(id=k, title=s.canteen_name or k, company=s.company) for k, (s, _) in sites.items()],
        counts=dict(counts),
        stages=STAGES,
        total=len(rows),
        page=page,
        rows=rows[(page - 1) * size : page * size],
        can_export=_all(targets, "export"),
        amounts=dict(amounts) if priced else None,
        companies=len(companies),
        items=len(codes),
        issues=sum(bool(r["issues"]) for r in rows),
        submitted=sum(r["stage"] not in ("草稿", "已取消") for r in rows),
    )


def _one(name, action="receipts"):
    c.permission(isinstance(name, str) and 0 < len(name) <= 140)
    q, schools, sites, _ = _scope({}, action)
    q.posted_only = action == "tickets"
    doc = next(_batches(q, schools, sites, name), None)
    c.permission(doc, "该入库单不可见，请核对学校授权和膳食采购来源。")
    return doc, schools[doc.company], sites


@frappe.whitelist(methods=["GET"])
def detail(name):
    return _project(*_one(name), details=True)


def _access_file(name, key, action, download=False):
    c.require(action in ("receipts", "tickets"), "请核对票证入口。")
    doc, school, _ = _one(name, action)
    c.permission(school["proof"] and (not download or school["download"]) and isinstance(key, str) and key)
    match = next((f for f in doc.files if f["file"] == key), None)
    c.permission(match, "无权查看该票证原件。")
    return key, match["binding"], doc.name, doc.company


@frappe.whitelist(methods=["POST"])
def original(name, key, action="receipts"):
    return trace.original(*_access_file(name, key, action, True))


@frappe.whitelist(methods=["POST"])
def preview(name, key, page=1, action="receipts"):
    return trace.preview(*_access_file(name, key, action), page)


@frappe.whitelist(methods=["POST"])
def download(filters=None, kind="summary"):
    c.require(kind in ("summary", "lines"), "请选择入库单或食材明细。")
    q, _, sites, schools = _scope(filters)
    c.permission(_all(schools, "export"), "请先选择有入库单导出权限的学校。")
    priced = _all(schools, "amount")
    output = io.StringIO()
    writer = csv.writer(output, quoting=csv.QUOTE_ALL)
    header = ["学校", "食堂", "入库单号", "入库日期", "供应商", "状态", "整单异常"]
    if kind == "lines":
        header += [
            "订单号",
            "行号",
            "食材编码",
            "食材",
            "规格",
            "仓库",
            "入库量",
            "单位",
            "退货量（库存单位）",
            "库存单位",
            "批号或追溯号",
        ]
        if priced:
            header += ["币种", "入库单价", "行金额"]
    else:
        header += ["订单号", "仓库", "食材行数"]
        if priced:
            header += ["币种", "入库单总额"]
    writer.writerow(header)
    count = 0
    for doc in _batches(q, schools, sites):
        row = _project(doc, schools[doc.company], sites, details=kind == "lines")
        if not _matches(row, q):
            continue
        common = [
            row["school"],
            row["canteen"],
            row["name"],
            row["day"],
            row["supplier"],
            row["stage"],
            "、".join(row["issues"]),
        ]
        for i, line in enumerate(row.get("lines", [{}])):
            if line:
                if not _match_line(doc.lines[i], q):
                    continue
                cells = [
                    line[k]
                    for k in (
                        "order",
                        "idx",
                        "code",
                        "title",
                        "spec",
                        "warehouse",
                        "qty",
                        "unit",
                        "returned",
                        "stock_unit",
                    )
                ]
                cells.append(
                    "、".join(lot["batch"] or lot["trace"] or "" for lot in line["lots"])
                    or line["native_batch"]
                )
                if priced:
                    cells.extend([row["currency"], line["rate"], line["amount"]])
            else:
                cells = ["、".join(row["orders"]), "、".join(row["warehouses"]), row["count"]]
                if priced:
                    cells.extend([row["currency"], row["amount"]])
            count += 1
            c.require(count <= 50000 and output.tell() < 16000000, "请按学校或入库日期分批导出。")
            writer.writerow([orders._safe(v) for v in common + cells])
    return output.getvalue()
