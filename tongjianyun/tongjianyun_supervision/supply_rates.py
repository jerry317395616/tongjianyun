"""Versioned school and supplier specific supply prices. All mutations are explicit POSTs."""

from collections import defaultdict
import base64
import io
from datetime import timedelta

import frappe
from frappe.utils import getdate, now_datetime
from tongjianyun.canteen_ops.common import permission, require
from tongjianyun.nutrition_math import positive
from tongjianyun.tongjianyun_supervision import (
    diet_files,
    directory,
    meal_prices,
    regional_board as board,
    supply_access as access,
    supply_pricing as pricing,
    vendor_scope as v,
)

HEADER = (*diet_files.HEADER[:3], "供货单价（未税）")
FIELDS = (
    pricing.FIELDS
    + " owner creation modified batch origin reason review_note reviewer reviewed_at replaces_rate successor"
)
ORIGINS = {"region": "区域监管", "buyer": "学校采购", "portal": "供应商门户"}


def _eligible(obj, co, first, last):
    from tongjianyun.tongjianyun_supervision.admission_rules import check
    require(not obj.doc.disabled, "该供应商已停用。")
    check(co, [obj.doc.name], on=first)
    agreement = obj.agreements.get(co)
    if agreement:
        require(
            all(v.stage(agreement, day) == "合作中" for day in (first, last)),
            "请核对供应商合作状态及合同期限。",
        )


def _list(reg):
    if not reg.vendors or not reg.schools:
        return []
    filters = dict(company=board._inside(reg.schools), supplier=board._inside(reg.vendors))
    return [
        r
        for r in board._rows(access.RATE, filters, FIELDS)
        if r.supplier in reg.vendors
        and r.company in reg.schools
        and r.company in reg.vendors[r.supplier].visible
        and (reg.mode == "region" or r.stage == "已通过" or r.owner == frappe.session.user)
    ]


def _reference(reg, rows, today):
    """Separate authorization for official guidance and purchase order comparison."""
    companies = {co for co, s in reg.schools.items() if s["guide"]}
    guides = defaultdict(list)
    if companies and rows:
        for g in meal_prices.guides(
            companies,
            min(getdate(r.valid_from) for r in rows),
            max(today, max(getdate(r.valid_to) for r in rows)),
        ):
            guides[g.company, g.item_code].append(g)
    history = defaultdict(list)
    buyers = {co for co, s in reg.schools.items() if s["orders"]}
    if buyers and rows:
        orders = board._rows(
            "Purchase Order",
            dict(
                company=board._inside(buyers),
                docstatus=1,
                custom_meal_week=("is", "set"),
                transaction_date=("between", [today - timedelta(days=89), today]),
            ),
            "name company supplier custom_meal_week",
        )
        weeks = meal_prices._indexed(
            board.c.WEEK,
            {d.custom_meal_week for d in orders},
            "company",
            company=board._inside(buyers),
            docstatus=1,
        )
        docs = {
            d.name: d
            for d in orders
            if d.custom_meal_week in weeks
            and weeks[d.custom_meal_week].company == d.company
            and d.company in buyers
        }
        if docs:
            for line in board._rows(
                "Purchase Order Item",
                dict(parenttype="Purchase Order", parentfield="items", parent=board._inside(docs)),
                "parent item_code stock_uom stock_qty base_net_amount is_free_item returned_qty",
            ):
                doc = docs.get(line.parent)
                qty, value = positive(line.stock_qty), positive(line.base_net_amount)
                if doc and value and qty and not line.is_free_item and not line.returned_qty:
                    history[doc.company, doc.supplier, line.item_code, line.stock_uom].append((qty, value))
    return guides, {
        key: sum(v for q, v in items) / sum(q for q, v in items) for key, items in history.items()
    }


def _view(r, reg, today, guides, history):
    school = reg.schools[r.company]
    mine = r.owner == frappe.session.user
    state = pricing.label(r, today)
    when = today if state == "生效中" else getdate(r.valid_from)
    guide = avg = None
    if school["guide"]:
        matched = meal_prices.preferred(
            [
                g
                for g in guides[r.company, r.item_code]
                if g.stock_uom == r.stock_uom
                and g.currency == r.currency
                and positive(g.unit_rate)
                and getdate(g.valid_from) <= when <= getdate(g.valid_to)
            ]
        )
        rates = {positive(m.unit_rate) for m in matched}
        if len(rates) == 1:
            guide = next(iter(rates))
    if school["orders"] and school["currency"] == r.currency:
        avg = history.get((r.company, r.supplier, r.item_code, r.stock_uom))
    return dict(
        id=r.name,
        company=r.company,
        vendor=r.supplier,
        code=r.item_code,
        title=r.item_title,
        unit=r.stock_uom,
        currency=r.currency,
        rate=r.unit_rate,
        start=str(r.valid_from),
        end=str(r.valid_to),
        status=state,
        version=str(r.modified),
        batch=r.batch,
        origin=r.origin,
        submitted=str(r.creation),
        reviewed=str(r.reviewed_at or ""),
        reason=r.reason if reg.mode == "region" or mine else "",
        note=r.review_note if reg.mode == "region" or mine else "",
        maker=r.owner if reg.admin else "",
        reviewer=r.reviewer if reg.admin else "",
        previous=r.replaces_rate,
        cutoff=str(r.stop_before or ""),
        successor=r.successor,
        guide=guide,
        history=avg,
        reference_date=str(when),
        review=state == "待审核" and school["review"] and not mine,
        withdraw=state == "待审核" and school["write"] and mine,
    )


@frappe.whitelist(methods=["GET"])
def listing(mode="region", vendor=""):
    reg = access.scope(mode, vendor)
    today = getdate()
    rows = _list(reg)
    guides, history = _reference(reg, rows, today)
    return dict(
        today=str(today),
        admin=reg.admin,
        schools=list(reg.schools.values()),
        vendors=[
            dict(id=key, title=obj.doc.supplier_name, schools=obj.visible, disabled=obj.doc.disabled)
            for key, obj in reg.vendors.items()
        ],
        rows=[
            _view(r, reg, today, guides, history)
            for r in sorted(rows, key=lambda r: r.creation, reverse=True)
        ],
    )


@frappe.whitelist(methods=["GET"])
def catalog(company, vendor, mode="region"):
    reg = access.scope(mode, vendor)
    access.pair(reg, company, vendor, "write")
    return sorted(meal_prices.admin_items(), key=lambda x: x["code"])


@frappe.whitelist(methods=["GET"])
def template(company, vendor, mode="region"):
    return diet_files.workbook(catalog(company, vendor, mode), HEADER, "供应商供货价")


@frappe.whitelist(methods=["POST"])
def preview(company, vendor, encoded, mode="region"):
    return diet_files.parse(encoded, catalog(company, vendor, mode), HEADER)


def _validated(lines):
    require(isinstance(lines, list) and 0 < len(lines) <= diet_files.MAX_ROWS, "请选择 1 至 3000 行食材。")
    required = {"code", "title", "unit", "rate"}
    require(
        all(
            isinstance(i, dict)
            and set(i) == required
            and all(isinstance(i[k], str) and i[k] for k in ("code", "title", "unit"))
            and isinstance(i["rate"], (str, int, float))
            and not isinstance(i["rate"], bool)
            and len(str(i["rate"])) <= 30
            and i["rate"] != ""
            for i in lines
        ),
        "请检查食材和单价，不能留空。",
    )
    return diet_files.validate(
        [(i["code"], i["title"], i["unit"], i["rate"]) for i in lines], meal_prices.admin_items()
    )


def _overlap(existing, values, first, last, replaces, skip=()):
    for r in existing:
        if r.name in skip or r.item_code not in values:
            continue
        if getdate(r.valid_from) > last or pricing.end(r) < first:
            continue
        require(
            r.stage == "已通过"
            and replaces.get(r.item_code) == r.name
            and not r.stop_before
            and getdate(r.valid_from) <= first
            and last >= getdate(r.valid_to),
            f"{r.item_title} 与有效或待审价格重叠。请从原价调价并覆盖剩余期限，或选择不重叠的日期。",
        )
    for code, name in replaces.items():
        require(
            any(
                r.name == name
                and r.item_code == code
                and r.stage == "已通过"
                and not r.stop_before
                and getdate(r.valid_from) <= first <= getdate(r.valid_to)
                and last >= getdate(r.valid_to)
                for r in existing
            ),
            "调价所依据的版本已变化或不在新日期范围内，请刷新核对。",
        )


def _existing(company, vendor):
    return board._rows(
        access.RATE, dict(company=company, supplier=vendor, stage=("in", ["待审核", "已通过"])), FIELDS
    )


@frappe.whitelist(methods=["POST"])
def propose(company, vendor, first, last, lines, reason, mode="region", replaces=None):
    directory._locked()
    reg = access.scope(mode, vendor)
    obj = access.pair(reg, company, vendor, "write")
    start, finish = v.period(first, last, True)
    require(start >= getdate(), "新价格不能追溯至过去日期。")
    _eligible(obj, company, start, finish)
    note = v.text(reason, 300, True)
    prior = directory._object(replaces) if replaces else {}
    validated = _validated(frappe.parse_json(lines) if isinstance(lines, str) else lines)
    codes = {r["code"] for r in validated}
    require(set(prior) <= codes and all(isinstance(k, str) and k for k in prior.values()), "请核对原价版本。")
    require(not prior or start > getdate(), "调价最早从明天生效，请保留今天的交易依据。")
    _overlap(_existing(company, vendor), codes, start, finish, prior)
    batch = frappe.generate_hash(length=16)
    for row in validated:
        frappe.get_doc(
            dict(
                doctype=access.RATE,
                company=company,
                supplier=vendor,
                item_code=row["code"],
                item_title=row["title"],
                stock_uom=row["unit"],
                unit_rate=row["rate"],
                currency=reg.schools[company]["currency"],
                valid_from=start,
                valid_to=finish,
                batch=batch,
                stage="待审核",
                origin=ORIGINS[mode],
                reason=note,
                replaces_rate=prior.get(row["code"]),
            )
        ).insert(ignore_permissions=True)
    directory._event("供货价·提交申请", batch, f"{vendor} · {len(codes)} 项", company)
    return batch


def _guard(r, school, action, user):
    permission(
        r.stage == "待审核"
        and (
            (action == "撤回" and r.owner == user and school["write"])
            or (action in ("通过", "驳回") and r.owner != user and school["review"])
        ),
        "仅申请人可撤回，审批需由另一名有审核权限的人员办理。",
    )


def _selected(data, rows):
    data = directory._object(data)
    require(0 < len(data) <= diet_files.MAX_ROWS, "请选择 1 至 3000 条记录。")
    matches = [r for r in rows if r.name in data]
    permission(len(matches) == len(data))
    require(all(str(r.modified) == data[r.name] for r in matches), "记录已有变化，请刷新后重新选择。")
    return matches


@frappe.whitelist(methods=["POST"])
def decide(selection, action, note="", mode="region", vendor=""):
    directory._locked()
    reg = access.scope(mode, vendor)
    comment = v.text(note, 300, action == "驳回")
    chosen = _selected(selection, _list(reg))
    groups = defaultdict(list)
    for r in chosen:
        _guard(r, reg.schools[r.company], action, frappe.session.user)
        groups[r.company, r.supplier].append(r)
    if action == "通过":
        catalog_items = meal_prices.admin_items()
        for (co, supplier), rows in groups.items():
            obj = access.pair(reg, co, supplier, "review")
            current = _existing(co, supplier)
            for r in rows:
                first, last = getdate(r.valid_from), getdate(r.valid_to)
                require(
                    first >= getdate() and r.currency == reg.schools[co]["currency"],
                    "生效日已过或学校币种有变，请驳回后重新申请。",
                )
                _eligible(obj, co, first, last)
                require(not r.replaces_rate or first > getdate(), "调价须在生效日前完成审核。")
                prior = {r.item_code: r.replaces_rate} if r.replaces_rate else {}
                _overlap(current, {r.item_code}, first, last, prior, {r.name})
            # Different periods may be approved together, including the same ingredient.
            catalog_map = {i["code"]: i for i in catalog_items}
            for r in rows:
                i = catalog_map.get(r.item_code)
                require(
                    i and i["unit"] == r.stock_uom and i["title"] == r.item_title and positive(r.unit_rate),
                    "食材资料已更改，请重新申请。",
                )
    states = {"通过": "已通过", "驳回": "已驳回", "撤回": "已撤回"}
    for r in chosen:
        if action == "通过" and r.replaces_rate:
            frappe.db.set_value(
                access.RATE, r.replaces_rate, dict(stop_before=r.valid_from, successor=r.name)
            )
        frappe.db.set_value(
            access.RATE,
            r.name,
            dict(
                stage=states[action],
                reviewer=frappe.session.user,
                reviewed_at=now_datetime(),
                review_note=comment,
            ),
        )
    for (co, supplier), rows in groups.items():
        directory._event("供货价·" + action, supplier, f"{len(rows)} 项 · {comment}"[:480], co)
    return len(chosen)


@frappe.whitelist(methods=["POST"])
def export_rates(selection, mode="region", vendor=""):
    from openpyxl import Workbook

    reg = access.scope(mode, vendor)
    rows = _selected(selection, _list(reg))
    permission(all(reg.schools[r.company]["export"] for r in rows))
    wb = Workbook()
    ws = wb.active
    ws.title = "供货价台账"
    ws.freeze_panes = "A2"
    ws.append(
        [
            "学校",
            "供应商",
            "食材编码",
            "食材名称",
            "库存单位",
            "币种",
            "未税单价",
            "生效日",
            "截止日",
            "提前失效日（不含）",
            "状态",
            "批次",
            "版本",
        ]
    )
    for idx, r in enumerate(rows, 2):
        ws.append(
            [
                reg.schools[r.company]["title"],
                reg.vendors[r.supplier].doc.supplier_name,
                r.item_code,
                r.item_title,
                r.stock_uom,
                r.currency,
                float(r.unit_rate),
                str(r.valid_from),
                str(r.valid_to),
                str(r.stop_before or ""),
                pricing.label(r, getdate()),
                r.batch,
                r.name,
            ]
        )
        for col in range(1, 14):
            if col != 7:
                ws.cell(idx, col).data_type = "s"
    for col in "ABCDEFGHIJKLM":
        ws.column_dimensions[col].width = 22
    data = io.BytesIO()
    wb.save(data)
    return base64.b64encode(data.getvalue()).decode("ascii")
