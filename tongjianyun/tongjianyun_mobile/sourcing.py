"""Demand, quotations and order drafts reuse the desktop procurement services."""

from datetime import timedelta

import frappe
from frappe.utils import getdate

from tongjianyun.canteen_ops import (
    common as c,
    inquiry_board as ib,
    supply_outlook as so,
)
from tongjianyun.tongjianyun_cockpit.access import text
from . import access as a, reviews, rfqs


def _outlook(ctx):
    # Use the same seven-day calculation without recalculating the supplier leaderboard on a phone.
    site, start, end = so._scope(ctx.id, str(ctx.today))
    c.permission(
        site.company == ctx.co
        and site.name == ctx.id
        and site.raw_warehouse in ctx.stores
    )
    weeks = list(so._weeks(site, start, end))
    rows = so._forecast(site, weeks, start, end, ctx.today, {}, []) if weeks else []
    return weeks, rows


def alerts(ctx):
    if not ctx.stores or ctx.site.raw_warehouse not in ctx.stores:
        return []
    _, items = _outlook(ctx)
    shortages = sorted(
        (i["date"], i["item_code"], i["shortage"]) for i in items if i["shortage"] > 0
    )
    if not shortages:
        return []
    days = len({v[0] for v in shortages})
    foods = len({v[1] for v in shortages})
    return [
        dict(
            kind="forecast",
            title="备料库存不足",
            alert=True,
            count=foods,
            channel="stock",
            day=shortages[0][0],
            info=f"未来 7 天中有 {days} 天缺料，含 {len(shortages)} 行需求",
            version=a.digest(shortages),
            state="核对缺口",
        )
    ]


def _supply_state(line):
    if line["shortage"]:
        return "有缺口", f"缺 {line['shortage']:g} {line['uom']}"
    if line["requested"]:
        return "待下单", "已申请待下单"
    if line["expected"]:
        if line.get("unconfirmed", line["expected"]):
            return "待到货", "待确认配送"
        if line.get("arrived", 0) >= line["expected"]:
            return "待到货", "到货待验收"
        if line.get("transit"):
            return "待到货", "配送中"
        return "待到货", "已安排配送"
    return "实物已备", "已领用" if line.get("issued", 0) >= line["required"] else "现货可用"


def forecast(ctx):
    if not ctx.stores or ctx.site.raw_warehouse not in ctx.stores:
        return dict(rows=[], note="请确认当前食堂的原料仓及查看权限。")
    weeks, items = _outlook(ctx)
    missing = [x for x in items if x["shortage"] > 0]
    today = [x for x in items if x["date"] == str(ctx.today)]
    incoming = sum(bool(x["expected"]) for x in today)
    rows = []
    for x in sorted(
        items, key=lambda x: (not x["shortage"], x["date"], x["item_name"])
    ):
        unit = x["uom"]
        need = x["shortage"]
        group, state = _supply_state(x)
        parts = [
            f"{label} {x[key]:g}"
            for key, label in [
                ("required", "需用"),
                ("available", "可用"),
                ("expected", "预计到货"),
                ("requested", "已申请"),
            ]
            if x[key]
        ]
        rows.append(
            dict(
                title=x["item_name"],
                code=x["item_code"],
                group=group,
                detail=x["date"] + " · " + " · ".join(parts) + " " + unit,
                state=state,
                info=(
                    "单位待核对"
                    if x["review"]
                    else f"建议采购 {x['purchase_qty']:g} {x['purchase_uom']}"
                )
                if need
                else "",
            )
        )
    drafts = []
    if "request" in ctx.actions and reviews.accessible(ctx, a.MR):
        for week in weeks:
            if any(
                str(week.week_start) <= x["date"] <= str(week.week_end) for x in missing
            ):
                draft = so._draft(ctx.site, week, ctx.today)
                drafts.append(draft)
    return dict(
        rows=rows,
        drafts=drafts,
        links=["inventory", "request", "supply"],
        notes=[f"今日需用 {len(today)} 种食材，其中 {incoming} 种依赖预计到货，备餐前请核实到货和验收。"]
        if incoming else [],
        note=f"{ctx.today} 至 {ctx.today + timedelta(days=6)} · 同一天的同种食材合并为一行。预计到货和已提交申请均不计入现货。"
        if weeks
        else "未来 7 天暂无可核算的已审核食谱。",
        metrics={
            "缺口品种": len({x["item_code"] for x in missing}),
            "缺口天数": len({x["date"] for x in missing}),
            "依赖到货行": sum(bool(x["expected"]) for x in items),
            "需求行": len(items),
        },
    )


def create_request(ctx, d):
    c.permission(
        d.get("op") == "request"
        and "request" in ctx.actions
        and reviews.accessible(ctx, a.MR)
        and ctx.site.raw_warehouse in ctx.stores
    )
    current = forecast(ctx)
    draft = next(
        (
            x
            for x in current["drafts"]
            if x["week"] == d.get("week")
            and x["can_create"]
            and x["fingerprint"] == d.get("stamp")
        ),
        None,
    )
    c.require(draft, "食谱、库存或申请依据已变化，请重新核对。")
    result = so.create_draft(ctx.id, str(ctx.today), draft["fingerprint"])
    return dict(id=result["name"], type=a.MR, state="已生成采购申请草稿")


def can_compare(ctx):
    return (
        "orders" in ctx.actions
        and "request" in ctx.actions
        and all(
            reviews.accessible(ctx, dt)
            for dt in (ib.RFQ, ib.QUOTE, a.MR, a.PO, c.DISPATCH)
        )
    )


def comparison(ctx, key, lock=False):
    c.permission(can_compare(ctx))
    if not lock and isinstance(key, str) and key.startswith("dispatch/"):
        return rfqs.prepare(ctx, key[9:])[0]
    name = text(key, 140, True)
    doc, info = ib.inquiry(name, lock=lock)
    c.permission(doc.company == ctx.co and info.canteen == ctx.id and doc.docstatus < 2)
    report = ib.project(doc, info, detailed=True)
    opened = bool(doc.docstatus == 1 and not report.closed and not report.orders)
    quotes = []
    for row in report.quotes:
        available = bool(
            row.approved
            and row.current
            and row.amount is not None
            and not row.admission_issue
        )
        status = (
            "待重报"
            if row.returned
            else "待审核"
            if not row.approved
            else "准入待核对"
            if row.admission_issue
            else "已失效"
            if not row.current
            else "缺项"
            if row.amount is None
            else "已选定"
            if row.name == report.award
            else "可比价"
        )
        self_quoted = frappe.db.get_value(ib.QUOTE, row.name, "owner") == ctx.actor
        quotes.append(
            dict(
                id=row.name,
                title=row.supplier_name or row.supplier,
                state=status,
                amount=row.amount,
                valid=str(row.valid_till or ""),
                covered=row.covered,
                recommended=row.recommended,
                can_award=bool(
                    opened
                    and report.manage
                    and available
                    and not report.award
                    and not self_quoted
                    and "reviews" in ctx.features
                ),
                review=bool(
                    row.reviewable
                    and not self_quoted
                    and "quote" in reviews.categories(ctx)
                ),
            )
        )
    preview = None
    note = ""
    if opened and report.award and report.can_order and not report.source_order:
        try:
            preview = ib.order_preview(doc.name, report.award)
        except (
            frappe.ValidationError,
            frappe.PermissionError,
            frappe.DoesNotExistError,
        ):
            frappe.clear_last_message()
            note = "请核对选定报价的有效期、待下单数量和采购权限。"
    if report.source_order:
        note = "本次询价来自已有订单，请在原采购订单核对变更。"
    result = dict(
        name=doc.name,
        suppliers=[s.supplier_name or s.supplier for s in doc.suppliers],
        can_open=rfqs.can_open(ctx, doc),
        deadline=str(doc.get(ib.CUTOFF) or "")[:16],
        title=report.title,
        state=report.stage,
        rule=report.rule,
        quotes=quotes,
        currency=report.currency,
        lines=report.lines,
        award=report.award,
        orders=report.orders,
        today=str(ctx.today),
        preview=preview,
        note=note,
    )
    result["stamp"] = a.digest(doc.modified, result)
    return result


def change(ctx, d):
    if d.get("op") == "create":
        return rfqs.create(ctx, d)
    if d.get("op") == "release":
        c.lock_company(ctx.co)
    card = comparison(ctx, d.get("key"), True)
    c.require(
        d.get("stamp") == card["stamp"], "询价、报价或订单依据有变化，请再次核对。"
    )
    key = card["name"]
    if d.get("op") == "release":
        return rfqs.release(ctx, card)
    q = d.get("quotation")
    if d.get("op") == "award":
        c.permission(any(r["can_award"] and r["id"] == q for r in card["quotes"]))
        ib.decide(key, "award", q)
        return dict(id=key, type=ib.RFQ, state="已确定比价结果")
    preview = card["preview"]
    c.permission(
        d.get("op") == "convert"
        and q
        and q == card["award"]
        and preview
        and preview["rows"]
        and not preview["orders"]
        and not preview["source_order"]
    )
    day = text(d.get("arrival", ""), 10)
    if preview["past_due"]:
        c.require(
            day and getdate(day) >= ctx.today,
            "请填写已与供应商确认且不早于今天的到货日。",
        )
    else:
        c.require(not day, "请沿用原单有效到货日。")
    orders = ib.convert(key, day or None, q)
    c.require(orders, "未生成草稿，请核对采购申请。")
    return dict(
        id=orders[0], type=a.PO, state=f"已生成 {len(orders)} 张订单草稿", orders=orders
    )
