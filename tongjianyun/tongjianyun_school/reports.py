"""School reports project the same approved records as regional reports in a single kitchen."""

from collections import defaultdict
from decimal import Decimal, ROUND_HALF_UP
from datetime import date
import frappe
from tongjianyun import business_roles as r
from tongjianyun.canteen_ops import common as c
from tongjianyun.tongjianyun_supervision import (
    bureau_sources as bureau,
    inventory_register as stock,
    meal_cost,
    regional_board as board,
    directory,
)
from tongjianyun.tongjianyun_cockpit import business
from tongjianyun.tongjianyun_cockpit.access import window
from .access import context, can

COST = {"meal": "每餐成本", "day": "每日成本", "month": "每月成本"}
INV = {k: v for k, v in stock.TITLES.items() if k and k not in stock.DOCUMENTS}


def catalog(ctx):
    out = {}
    if not ctx.id:
        return out
    if can(
        ctx,
        [r.HEALTH, r.BUYER, r.STOCK, r.FINANCE],
        "DocType:" + c.WEEK,
        "Report:Tongjianyun Canteen Operations Report",
    ) and frappe.has_permission(c.WEEK, "read"):
        out["食谱成本"] = COST
    if can(
        ctx,
        [r.STOCK, r.RECEIVER, r.FINANCE],
        "Report:Tongjianyun Canteen Inventory Batches",
        "DocType:Purchase Receipt",
    ):
        out["进销存"] = INV
    if can(ctx, [r.SAFETY], "Page:school-ledgers"):
        allowed = {
            "samples": "DocType:" + c.SAMPLE,
            "training": "DocType:" + c.TRAINING,
            "checks": "DocType:" + c.CREDENTIAL,
        }
        out["监管局报表"] = {
            ("bureau_checks" if k == "checks" else k): v
            for k, v in bureau.TITLES.items()
            if allowed.get(
                k, "DocType:Tongjianyun Meal Safety Check" if k in bureau.SAFETY else ""
            )
            not in ctx.denied
        }
    return out


def query(ctx, start, end, view):
    try:
        a, b = date.fromisoformat(start), date.fromisoformat(end)
    except (TypeError, ValueError):
        frappe.throw("请选择起止日期")
    c.require(0 <= (b - a).days < 93, "起止日期范围限 93 天")
    return frappe._dict(
        start=a,
        end=b,
        now=ctx.today,
        view=view,
        kind="checks" if view == "bureau_checks" else view,
        site=ctx.id,
        company=ctx.co,
        search="",
        number="",
        group="food",
        grain="month",
        supplier="",
        label="",
        category="",
        warehouse="",
        area="",
        status="",
        measure="qty",
    )


def money(value):
    return (
        str(Decimal(str(value)).quantize(Decimal(".01"), rounding=ROUND_HALF_UP))
        if value is not None
        else "—"
    )


def total(items):
    return sum(Decimal(str(i)) for i in items) if items and None not in items else None


def weeks(ctx, first, last):
    sites = business.kitchens(ctx)
    for w in frappe.get_list(
        c.WEEK,
        filters=dict(
            company=ctx.co,
            docstatus=1,
            week_start=("between", [window(first)[0], last]),
        ),
        fields=[
            "name",
            "company",
            "custom_tjy_canteen",
            "raw_material_warehouse",
            "kitchen_warehouse",
            "week_start",
            "material_request",
        ],
        order_by="week_start desc",
        limit_page_length=0,
    ):
        if board._menu_site(w, sites) == ctx.id:
            yield w


def cost_grid(days, view):
    rows = []
    supplement = any("estimate" in d for d in days)

    def estimate(value, people, missing):
        if not supplement:
            return []
        per_person = Decimal(str(value)) / people if value is not None and people else None
        return [money(value), money(per_person), missing]
    if view == "meal":
        headers = [
            "日期",
            "餐次",
            "周食谱",
            "计划人数",
            "计划食材成本",
            "计划每份",
            "计价依据",
            "待核价行",
        ]
        for d in days:
            for m in d["meals"]:
                amt = m["amount"] if not m["invalid"] and not m["missing"] else None
                rows.append(
                    [
                        d["day"],
                        m["slot"],
                        d["week"],
                        m["people"],
                        money(amt),
                        money(
                            Decimal(str(amt)) / m["people"]
                            if amt is not None and m["people"]
                            else None
                        ),
                        m["basis"],
                        m["missing"],
                    ] + estimate(m.get("estimate", amt), m["people"], m.get("estimate_missing", m["missing"]))
                )
    else:
        headers = [
            "月份" if view == "month" else "日期",
            "计划人次",
            "计划成本",
            "计划每人次",
            "已日结天数",
            "日结人次",
            "日结耗用成本",
            "实际每人次",
        ]
        grouped = defaultdict(list)
        for d in days:
            if d["meals"] or d["actual"] is not None:
                grouped[d["day"][:7] if view == "month" else d["day"]].append(d)
        for key, part in sorted(grouped.items(), reverse=True):
            n = sum(d["people"] for d in part)
            plan = total(
                [
                    d["planned"] if not d["missing"] and not d["invalid"] else None
                    for d in part
                ]
            )
            settled = [d for d in part if d["actual"] is not None]
            used = total([d["used"] for d in settled])
            actual = sum(d["actual"] for d in settled)
            rows.append(
                [
                    key,
                    n,
                    money(plan),
                    money(plan / n if plan is not None and n else None),
                    len({d["day"] for d in settled}),
                    actual if settled else "—",
                    money(used),
                    money(used / actual if used is not None and actual else None),
                ] + estimate(
                    total([d.get("estimate", d["planned"]) if not d["invalid"] else None for d in part]),
                    n, sum(d.get("estimate_missing", d["missing"]) for d in part),
                )
            )
    if supplement:
        headers.extend(["补价试算成本", "试算每人次", "仍待核价行"])
    return dict(headers=headers, rows=rows)


def inventory(ctx, q):
    priced = can(ctx, [r.FINANCE, r.STOCK], "Report:Tongjianyun Canteen Income Expense")
    school = dict(
        id=ctx.co,
        title=ctx.co,
        currency=ctx.currency,
        amount=priced,
        sites={k: v[0].canteen_name or k for k, v in business.kitchens(ctx).items()},
    )
    stores, notes = stock.source.warehouses(school)
    only = c.allowed_values("Warehouse") if not ctx.admin else set()
    stores = {
        k: v
        for k, v in stores.items()
        if v["site"] == ctx.id and (not only or k in only)
    }
    school["sites"] = {ctx.id: ctx.site.canteen_name or ctx.id}
    if not stores:
        return dict(
            headers=[],
            rows=[],
            notes=["没有可核对的本食堂仓库，请核对仓库绑定及权限。"],
        )
    projected = list(stock.selected(stock.load(school, stores, q.start, q.end), q))
    grid = stock.render(q, {ctx.co: school}, projected, priced)
    return dict(
        headers=grid["headers"],
        rows=[row["values"] for row in grid["rows"]],
        notes=["部分仓库未配置或重复绑定，已排除。"] if notes else [],
    )


def safety(ctx, q):
    school = dict(
        id=ctx.co,
        title=ctx.co,
        area="",
        rights={"ledgers", "bureau", "workers"},
        sites={ctx.id: ctx.site.canteen_name or ctx.id},
    )
    rows, notes = bureau.collect(q, {ctx.co: school}, {ctx.id: (ctx.site, {})})
    headers = ["日期", "食堂", *bureau.HEADERS[q.kind], "状态", "核对提示", "原始编号"]
    result = []
    for x in rows:
        if x["kind"] != q.kind or x["company"] != ctx.co or x["site"] != ctx.id:
            continue
        result.append(
            [
                x["date"],
                x["canteen"],
                *x["values"],
                x["status"],
                "、".join(x["flags"]),
                x["source"],
            ]
        )
    return dict(headers=headers, rows=result, notes=notes)


def generate(ctx, q):
    c.permission(
        any(q.view in kinds for kinds in catalog(ctx).values()), "本岗位未开放此报表"
    )
    if q.view in COST:
        days = []
        for w in weeks(ctx, q.start, q.end):
            doc = frappe.get_doc(c.WEEK, w.name)
            doc.check_permission("read")
            days.extend(
                meal_cost._week(doc, ctx.site, ctx.currency, q.start, q.end, True)
            )
        return dict(
            **cost_grid(days, q.view),
            notes=[
                "以学校本位币 "
                + ctx.currency
                + " 计价。计划按带量配方和计划人数，实际按已核实的日结耗用除以实际人次。月表仅汇总筛选范围，缺依据显示 —。补价试算仅对审核时缺价的食材按查询时可追溯价格估算，保留审核原值，不计入日结。"
            ],
        )
    c.require(q.end <= ctx.today, "实绩报表截止日期不能晚于今天")
    return inventory(ctx, q) if q.view in INV else safety(ctx, q)


@frappe.whitelist(methods=["GET"])
def read(company, canteen, view, start, end):
    ctx = context(company, canteen)
    q = query(ctx, start, end, view)
    return generate(ctx, q)


@frappe.whitelist(methods=["POST"])
def output(company, canteen, view, start, end, action):
    ctx = context(company, canteen)
    c.require(action in ("打印", "导出"), "无效操作")
    q = query(ctx, start, end, view)
    data = generate(ctx, q)
    directory._event(
        "本校报表" + action,
        ctx.id,
        f"{view} {start} 至 {end} · {len(data['rows'])} 行",
        ctx.co,
    )
    return data
