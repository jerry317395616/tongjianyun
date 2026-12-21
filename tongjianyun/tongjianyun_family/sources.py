"""Small, explicitly selected public fields. No employee identity or raw file URLs."""

from collections import Counter
from decimal import Decimal, InvalidOperation
import json
import frappe
from frappe.utils import getdate
from tongjianyun.canteen_ops import common as c
from tongjianyun.tongjianyun_cockpit import business, devices
from tongjianyun.tongjianyun_cockpit.access import ENV, text
from tongjianyun.tongjianyun_school import reports, access as school
from tongjianyun.tongjianyun_supervision import (
    diet_guidance,
    regional_video,
    workforce,
    regional_board as board,
)
from . import access as a


def card(title, meta="", **fields):
    return dict(
        title=title,
        meta=meta,
        fields={k: str(v) for k, v in fields.items() if v is not None and v != ""},
    )


def period(ctx, first, last):
    return frappe._dict(
        start=first, end=last, slot="", person="", search="", kind="", supplier=""
    )


def amount(v):
    return reports.money(v) if v is not None else None


def points(ctx):
    return {
        p.name: p
        for p in board._rows(
            regional_video.POINT, dict(ctx.filters, disabled=0), regional_video.FIELDS
        )
    }


def choices(ctx, kind):
    if kind in ("committee", "child"):
        data = a.pupils(ctx.co)
        batches = c.allowed_values("Student Batch Name") if not ctx.admin else set()
        if batches:
            data = [p for p in data if p.batch in batches]
        if kind == "committee":
            return {
                p.account: f"{p.guardian_name} · {p.batch_name} · {p.student_name}家长"
                for p in data
            }
        return {p.name: f"{p.student_name} · {p.batch_name}" for p in data}
    if kind == "live":
        return {k: f"{p.zone} · {p.point_label}" for k, p in points(ctx).items()}
    if kind == "market":
        from tongjianyun.ingredient_library import MARKER

        return {
            r.name: f"{r.item_name} · {r.stock_uom} · {r.name}"
            for r in frappe.get_list(
                "Item",
                filters={"disabled": 0, MARKER: 1},
                fields=["name", "item_name", "stock_uom"],
                limit_page_length=0,
            )
        }
    return {}


def counts(ctx, q, form):
    facts = business.menus(ctx, q, True)
    actual = facts["confirmed"]
    visits = board._rows(
        c.COMPANION, dict(ctx.filters, docstatus=1, meal_date=q.start), "companion"
    )
    fields = {}
    if actual:
        units = "份" if ctx.site.service_mode == "园外供餐" else "人"
        for row in actual:
            fields[row["slot"]] = str(row["people"]) + units
    distinct = form.get("people")
    if distinct:
        c.require(
            isinstance(distinct, str)
            and distinct.isascii()
            and distinct.isdigit()
            and 0 < int(distinct) <= 1000000,
            "请填写校方核实的当日去重人数",
        )
        if actual and ctx.site.service_mode != "园外供餐":
            c.require(
                int(distinct) >= max(d["people"] for d in actual),
                "去重人数不能少于单餐实供人数",
            )
    if not visits and not actual and not distinct:
        return []
    return [
        card(
            "当日供餐",
            "逐餐人数不累加为人数",
            就餐人数=(str(int(distinct)) + " 人") if distinct else "待校方核实",
            陪餐人数=str(len({v.companion for v in visits if v.companion})) + " 人"
            if visits
            else "暂无已提交记录",
            **fields,
        )
    ]


def nutrition(ctx, q):
    data = business.menus(ctx, q, True)
    labels = {
        "energy": "能量 kcal",
        "protein": "蛋白质 g",
        "fat": "脂肪 g",
        "carbohydrate": "碳水化合物 g",
        "calcium": "钙 mg",
        "iron": "铁 mg",
        "vitamin_c": "维生素 C mg",
    }
    out = []
    for r in data["rows"]:
        measures = {
            labels[k]: str(v["value"]) + ("（估算）" if v["estimated"] else "")
            for k, v in r["metrics"].items()
            if k in labels and v["value"] is not None
        }
        if measures:
            out.append(card(r["title"], r["slot"] + " · 计划每份", **measures))
    return out


def prices(ctx, first, last):
    guides = diet_guidance.regional_rates([ctx.co], first, last)
    names = (
        {
            i.name: i.item_name
            for i in board._rows(
                "Item",
                dict(name=board._inside({g.item_code for g in guides})),
                "name item_name",
            )
        }
        if guides
        else {}
    )
    return [
        dict(
            card(
                names.get(g.item_code) or g.item_code,
                g.authority,
                指导价=f"{g.unit_rate} {g.currency}/{g.stock_uom}",
                有效期=f"{g.valid_from} 至 {g.valid_to}",
            ),
            code=g.item_code,
            unit=g.stock_uom,
            currency=g.currency,
            rate=str(g.unit_rate),
        )
        for g in guides
        if getdate(g.valid_from) <= first <= last <= getdate(g.valid_to)
    ]


def trace(ctx, q, kind):
    ctx.rights = {"orders", "receipts", "receipt_amount"}
    docs = business.trace(ctx, q)["rows"]
    ids = {r["id"] for r in docs if kind == "receipt" and r["kind"] != "采购"}
    events = (
        board._rows(
            c.RECEIVING,
            dict(ctx.filters, docstatus=1, purchase_receipt=board._inside(ids)),
            "purchase_receipt delivery received_at arrived_at supplier",
        )
        if ids
        else []
    )
    event_counts = Counter(e.purchase_receipt for e in events)
    by_receipt = {
        e.purchase_receipt: e for e in events if event_counts[e.purchase_receipt] == 1
    }
    totals = Counter()
    incomplete = set()
    for row in docs:
        if row["amount"] is None:
            incomplete.add(row["id"])
        else:
            totals[row["id"]] += Decimal(str(row["amount"]))
    batches = {e.delivery for e in events if e.delivery}
    delivery = (
        {
            d.name: d
            for d in board._rows(
                c.DELIVERY,
                dict(ctx.filters, docstatus=1, name=board._inside(batches)),
                "name purchase_order progress expected_on supplier",
            )
        }
        if batches
        else {}
    )
    order_dates = {}
    linked = {r["reference"] for r in docs if r.get("reference")}
    if linked:
        order_dates = {
            d.name: d
            for d in board._rows(
                "Purchase Order",
                dict(company=ctx.co, name=board._inside(linked), docstatus=1),
                "name transaction_date supplier",
            )
        }
    result = []
    for row in docs:
        if (kind == "buy") != (row["kind"] == "采购"):
            continue
        fields = {}
        ref = row.get("reference") or row["id"]
        d = order_dates.get(ref)
        if kind == "buy":
            fields["下单时间"] = row["time"]
            fields["预计送达"] = row["expected"]
        else:
            if d and d.supplier == row["vendor"]:
                fields["关联采购单"] = ref
                fields["关联采购日期"] = d.transaction_date
            event = by_receipt.get(row["id"])
            if event and event.supplier == row["vendor"]:
                batch = delivery.get(event.delivery)
                if (
                    batch
                    and batch.purchase_order == ref
                    and batch.supplier == row["vendor"]
                ):
                    fields["配送批次"] = batch.name
                    fields["配送进度"] = batch.progress
                fields["到货时间"] = event.arrived_at
                fields["验收时间"] = event.received_at
            fields["入库时间"] = row["time"]
        label = "收货" if kind == "receipt" else "采购"
        fields[label + "数量"] = f"{row['qty']} {row['unit']}"
        rate = (
            Decimal(str(row["amount"])) / Decimal(str(row["qty"]))
            if row["qty"] and row["amount"] is not None
            else None
        )
        if rate is not None:
            fields["未税单价"] = f"{rate:.4f} {ctx.currency}/{row['unit']}"
        if row["amount"] is not None:
            fields["本项金额（未税）"] = amount(row["amount"]) + " " + ctx.currency
        if row["id"] not in incomplete:
            fields["本食堂" + label + "总价（未税）"] = (
                amount(totals[row["id"]]) + " " + ctx.currency
            )
        result.append(
            dict(
                card(row["title"], row["supplier"] or "—", **fields),
                ref=row["id"],
                code=row["code"],
                unit=row["unit"],
                currency=ctx.currency,
                rate=str(rate) if rate is not None else None,
            )
        )
    return result


def certificates(ctx, day):
    rows = board._rows(
        c.CREDENTIAL,
        dict(ctx.filters, docstatus=1, from_date=("<=", day)),
        "credential_type subject_kind supplier from_date to_date",
    )
    vendors = {r.supplier for r in rows if r.supplier}
    labels = (
        {
            d.name: d.supplier_name
            for d in board._rows(
                "Supplier", {"name": board._inside(vendors)}, "name supplier_name"
            )
        }
        if vendors
        else {}
    )
    result = []
    states = Counter()
    for r in rows:
        state = (
            "未标明有效期"
            if not r.to_date
            else "已过期"
            if getdate(r.to_date) < day
            else "有效"
        )
        if r.subject_kind == "从业人员":
            if "健康" in r.credential_type:
                states[state] += 1
            continue
        if r.subject_kind not in ("食堂", "供应商"):
            continue
        title = (
            labels.get(r.supplier)
            if r.subject_kind == "供应商"
            else ctx.site.canteen_name
        )
        if title:
            result.append(
                card(
                    title,
                    r.subject_kind,
                    证照=r.credential_type,
                    有效期至=r.to_date,
                    状态=state,
                )
            )
    if states:
        result.append(
            card(
                "从业人员健康证明",
                "按证照统计",
                **{k: f"{n} 份" for k, n in states.items()},
            )
        )
    return result


def build(ctx, kind, first, last, form):
    q = period(ctx, first, last)
    subject = form.get("subject", "")
    if kind in ("child", "committee", "market", "live"):
        opts = choices(ctx, kind)
        c.require(isinstance(subject, str) and subject in opts, "请选择本校有效对象")
        if kind == "committee":
            return [card("家委会资格", opts[subject])]
        if kind == "child":
            return [
                dict(
                    card(
                        text(form.get("title"), 75, True),
                        "营养餐登记",
                        餐次=text(form.get("slot"), 45, True),
                        供餐安排=text(form.get("body"), 240, True),
                    ),
                    target=opts[subject],
                )
            ]
        if kind == "live":
            p = points(ctx)[subject]
            return [dict(card(p.point_label, p.zone), revision=str(p.modified))]
        item = frappe.db.get_value(
            "Item", subject, ["item_name", "stock_uom"], as_dict=True
        )
        try:
            rate = Decimal(text(form.get("rate"), 20, True))
        except InvalidOperation:
            frappe.throw("请填写有效市场价")
        c.require(
            rate.is_finite() and 0 < rate < 1000000 and rate.as_tuple().exponent >= -6,
            "请核对市场价",
        )
        return [
            dict(
                card(
                    item.item_name,
                    text(form.get("source"), 120, True),
                    市场价=f"{rate} {ctx.currency}/{item.stock_uom}",
                    采价日期=first,
                ),
                code=subject,
                unit=item.stock_uom,
                rate=str(rate),
                currency=ctx.currency,
            )
        ]
    if kind == "notice":
        return [
            card(
                text(form.get("title"), 75, True),
                "学校通知",
                内容=text(form.get("body"), 600, True),
            )
        ]
    if kind == "env":
        return [card("厨房环境", "仅显示已启用的环境设备读数")]
    if kind == "guide":
        return prices(ctx, first, last)
    if kind == "counts":
        return counts(ctx, q, form)
    if kind == "nutrition":
        return nutrition(ctx, q)
    if kind == "cost":
        table = reports.generate(ctx, reports.query(ctx, str(first), str(first), "day"))
        return [
            card(
                "人均食材成本",
                ctx.currency + " · 日结按实供人次核算",
                **dict(zip(table["headers"][1:], r[1:])),
            )
            for r in table["rows"]
        ]
    if kind in ("buy", "receipt"):
        return trace(ctx, q, kind)
    if kind == "cert":
        return certificates(ctx, first)
    if kind == "check":
        rows = board._rows(
            workforce.CHECK,
            dict(ctx.filters, check_date=first, period="晨检"),
            "outcome",
        )
        summary = Counter(r.outcome for r in rows)
        return (
            [card("晨检记录", "仅展示当天汇总", 已登记=len(rows), **dict(summary))]
            if rows
            else []
        )
    if kind == "clean":
        table = reports.generate(
            ctx, reports.query(ctx, str(first), str(first), "clean")
        )
        stat = Counter(r[-3] for r in table["rows"] if r[-1] and r[-3] != "缺报")
        return [card("洗消间消毒", "记录汇总", **dict(stat))] if stat else []
    if kind == "food":
        rows = board._rows(
            school.ENTRY,
            dict(ctx.filters, kind="mealphoto", state="在用", day=first),
            "name payload slot",
        )
        return [
            dict(card(v["菜品名称"], r.slot, 拍摄时间=v["拍摄时间"]), ref=r.name)
            for r in rows
            for v in [json.loads(r.payload)["values"]]
        ]
    if kind == "samples":
        return [
            dict(
                card(
                    r.dish or r.external_dish,
                    r.meal_type,
                    留样时间=r.sampled_at,
                    留样量=f"{r.weight} g",
                    处置时间=r.disposed_at,
                ),
                ref=r.name,
            )
            for r in board._rows(
                c.SAMPLE,
                dict(ctx.filters, docstatus=1, meal_date=first),
                "name dish external_dish meal_type sampled_at weight disposed_at",
            )
        ]
    if kind == "visits":
        return [
            dict(
                card(
                    "陪餐记录", r.meal_type, 陪餐时间=r.attended_at, 评价=r.evaluation
                ),
                ref=r.name,
            )
            for r in board._rows(
                c.COMPANION,
                dict(ctx.filters, docstatus=1, meal_date=first),
                "name meal_type attended_at evaluation",
            )
        ]
    frappe.throw("请选择公示类别")


def environment(ctx):
    ctx.rights = set()
    return [
        card(
            r["kind"],
            r["state"],
            采集时间=r["at"],
            读数=r["value"] if r["online"] else None,
        )
        for r in devices.current(ctx)
        if r["kind"] in ENV
    ]
