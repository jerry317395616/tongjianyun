"""Project existing confirmed documents. No duplicate accounting or operational posting."""

import base64
import json
from collections import defaultdict
from decimal import Decimal

import frappe
from frappe.utils import getdate
from tongjianyun import (
    meal_ledger,
    recipe_nutrition as nutrition,
    standard_recipes as recipes,
)
from tongjianyun.canteen_ops import common as c
from tongjianyun.tongjianyun_supervision import (
    directory,
    regional_board as board,
    regional_funds,
    regional_expenses,
    meal_cost,
    order_history,
    receipts,
    vendor_scope,
    workforce,
)
from .access import context, match, window, text
from .registry import entries

NUTRIENTS = "energy protein fat carbohydrate calcium iron vitamin_c".split()
# WS/T 554—2017, table 1. Whole-day values. Never apply these to preschool cohorts.
REFERENCE = {
    "6–8": ((1700, 1550), (40, 40), 750, 12, 60),
    "9–11": ((2100, 1900), (50, 50), 850, 14, 75),
    "12–14": ((2450, 2100), (65, 60), 950, 18, 95),
    "15–17": ((2900, 2350), (75, 60), 800, 18, 100),
}


def references():
    result = {}
    for band, (energy, protein, ca, fe, vit) in REFERENCE.items():
        for sex, idx in [("男", 0), ("女", 1)]:
            result[band + " 岁 · " + sex] = dict(
                energy=energy[idx],
                protein=protein[idx],
                calcium=ca,
                iron=fe,
                vitamin_c=vit,
            )
    return result


def kitchens(ctx):
    return {
        r.name: (r, {})
        for r in board._rows(
            c.CANTEEN,
            dict(company=ctx.co, disabled=0),
            "name company canteen_name service_mode raw_warehouse kitchen_warehouse",
        )
    }


def schools(ctx, sites):
    return {
        ctx.co: dict(
            id=ctx.co,
            title=ctx.co,
            currency=ctx.currency,
            rights=ctx.rights,
            sites={k: r[0].canteen_name or k for k, r in sites.items()},
        )
    }


def money(ctx, q):
    result = {}
    targets = schools(ctx, kitchens(ctx))
    for action, source, k in (
        ("funds", regional_funds, "income"),
        ("expenses", regional_expenses, "expense"),
    ):
        if action in ctx.rights:
            totals = source._collect(q, targets, getdate())[1][0]
            result[k] = totals[k] if not totals["issues_text"] else None
            result[k + "Note"] = " · ".join(totals["issues_text"])
    return result


def suppliers(ctx):
    if "vendors" not in ctx.rights:
        return {}
    # Older schools linked suppliers through accounts, credentials and restrictions.
    # Resolve those links with the same rules as the regional vendor register.
    reg = frappe._dict(schools={ctx.co: dict(title=ctx.co)}, admin=False)
    result = {}
    for key, partner in vendor_scope.partners(reg).items():
        agreement = partner.agreements.get(ctx.co)
        sites = json.loads(agreement.sites or "[]") if agreement else []
        if sites and ctx.id not in sites:
            continue
        if not agreement and ctx.local and c.allowed_values(c.CANTEEN):
            # A kitchen-only grant must not expand a company-wide archive.
            if not frappe.db.exists(
                c.CREDENTIAL,
                dict(ctx.filters, supplier=key, subject_kind="供应商", docstatus=1),
            ):
                continue
        result[key] = dict(
            id=key,
            title=partner.doc.supplier_name or key,
            legal=partner.profile.get("legal_person"),
            contact=partner.profile.get("contact_name"),
            phone=partner.profile.get("phone"),
            contract=agreement.contract_no if agreement else None,
            start=agreement.starts_on if agreement else None,
            end=agreement.ends_on if agreement else None,
            scope=agreement.supply_scope if agreement else None,
            stage=agreement.stage if agreement else "未登记合作协议",
            documents=[],
        )
    if not result:
        return result
    if "vendor_cert" in ctx.rights:
        for d in board._rows(
            c.CREDENTIAL,
            dict(
                ctx.filters,
                docstatus=1,
                subject_kind="供应商",
                supplier=board._inside(result),
            ),
            "name supplier credential_type from_date to_date evidence",
        ):
            result[d.supplier]["documents"].append(
                dict(
                    id=d.name,
                    title=d.credential_type,
                    start=d.from_date,
                    end=d.to_date,
                    cert=True,
                    image=bool(d.evidence and "vendor_proof" in ctx.rights),
                )
            )
        for info in entries(ctx, ["供应商补充资料"], state="在用"):
            if info["vendor"] in result:
                if "manage" not in ctx.rights:
                    info.pop("history")
                    for field in ["健康证编号", "联系电话", "送货人"]:
                        if field in info["attributes"]:
                            info["attributes"][field] = "已登记"
                info["image"] = info["image"] and "vendor_proof" in ctx.rights
                result[info["vendor"]]["documents"].append(info)
    return result


@frappe.whitelist(methods=["POST"])
def certificate(site, key):
    ctx = context(site, "vendor_proof")
    allowed = {
        d["id"]
        for p in suppliers(ctx).values()
        for d in p["documents"]
        if d.get("cert") and d["image"]
    }
    c.permission(text(key) in allowed)
    f = frappe.db.get_value(c.CREDENTIAL, key, "evidence")
    c.permission(f and f.startswith("/private/files/"))
    file = frappe.db.get_value(
        "File",
        dict(
            attached_to_doctype=c.CREDENTIAL,
            attached_to_name=key,
            is_private=1,
            file_url=f,
        ),
        "name",
    )
    c.permission(file)
    raw = frappe.get_doc("File", file).get_content()
    c.require(len(raw) <= workforce.MAX_BYTES, "证照文件过大")
    directory._event("驾驶舱查看证照", key, "供应商", ctx.co)
    return dict(mime=workforce._mime(raw), content=base64.b64encode(raw).decode())


def trace(ctx, q, overview=False):
    sites = kitchens(ctx)
    target = schools(ctx, sites)
    args = frappe._dict(
        start=q.start,
        end=q.end,
        order="",
        supplier="",
        site=ctx.id,
        posted_only=True,
        warehouse="",
        item="",
        receipt="",
    )
    lines = []
    if "orders" in ctx.rights:
        docs = {
            d.name: d
            for d in order_history._headers(args, target, sites)
            if d.docstatus == 1 and (not q.supplier or q.supplier == d.supplier)
        }
        created = (
            {
                r.name: str(r.creation)[:19]
                for r in board._rows(
                    "Purchase Order",
                    dict(company=ctx.co, name=board._inside(docs)),
                    "name creation",
                )
            }
            if docs
            else {}
        )
        for r in (
            board._rows(
                "Purchase Order Item",
                dict(
                    parenttype="Purchase Order",
                    parentfield="items",
                    parent=board._inside(docs),
                ),
                "parent item_code item_name qty uom base_net_amount schedule_date",
            )
            if docs
            else []
        ):
            d = docs[r.parent]
            lines.append(
                dict(
                    day=str(d.transaction_date),
                    time=created.get(d.name),
                    id=d.name,
                    kind="采购",
                    vendor=d.supplier,
                    supplier=d.supplier_name,
                    title=r.item_name or r.item_code,
                    code=r.item_code,
                    qty=r.qty,
                    unit=r.uom,
                    amount=r.base_net_amount,
                    expected=r.schedule_date,
                )
            )
    if not overview and "receipts" in ctx.rights:
        for d in receipts._batches(args, target, sites):
            if q.supplier and q.supplier != d.supplier:
                continue
            for r in d.lines:
                if r.site != ctx.id:
                    continue
                lines.append(
                    dict(
                        day=str(d.posting_date),
                        time=str(d.posting_date) + " " + str(d.posting_time),
                        id=d.name,
                        kind="入库",
                        vendor=d.supplier,
                        supplier=d.supplier_name,
                        title=r.item_name or r.item_code,
                        code=r.item_code,
                        qty=r.qty,
                        unit=r.uom,
                        amount=r.base_net_amount
                        if "receipt_amount" in ctx.rights
                        else None,
                        person="、".join(
                            {
                                e["inspector"]
                                for e in d.receiving
                                if e.get("inspector") and e.get("site") == ctx.id
                            }
                        ),
                        reference=r.purchase_order,
                    )
                )
    codes = {r["code"] for r in lines}
    groups = (
        {
            r.name: r.item_group
            for r in board._rows(
                "Item", dict(name=board._inside(codes)), "name item_group"
            )
        }
        if codes
        else {}
    )
    for r in lines:
        r["group"] = groups.get(r["code"])
    rows = [r for r in lines if match(q, r)]

    def total(day):
        return (
            round(
                sum(
                    float(r["amount"] or 0)
                    for r in lines
                    if r["kind"] == "采购" and (not day or r["day"] == str(day))
                ),
                2,
            )
            if "orders" in ctx.rights
            else None
        )

    return dict(
        rows=sorted(rows, key=lambda r: r["time"], reverse=True),
        categories=len(
            {r["group"] for r in lines if r["group"] and r["kind"] == "采购"}
        )
        if "orders" in ctx.rights
        else None,
        daily=total(q.end),
        total=total(None),
    )


def _facts(lines):
    return {
        m["key"]: dict(
            value=m["value"] if m["total"] and m["total"] == m["covered"] else None,
            estimated=bool(m["estimated"]),
        )
        for m in nutrition._metrics(lines)
        if m["key"] in NUTRIENTS
    }


def _week(ctx, w, first, last):
    plan = frappe.get_doc(c.WEEK, w.name)
    c.permission(
        plan.company == ctx.co
        and plan.docstatus == 1
        and board._menu_site(plan, kitchens(ctx)) == ctx.id
    )
    meals, active = meal_cost._meals(plan)
    fixed = meal_cost._nutrition(plan, active, [])
    by_plan = {m.production_plan: fixed.get(m.adjustment or "", {}) for m in active}
    days = meal_cost._week(plan, ctx.site, ctx.currency, first, last, True)
    ids = {r["bom"] for d in days for meal in d["meals"] for r in meal["lines"]}
    meta = (
        {
            r.name: r
            for r in board._rows(
                "BOM",
                dict(name=board._inside(ids), company=ctx.co),
                "name " + recipes.CATEGORY + " " + recipes.METHOD,
            )
        }
        if ids
        else {}
    )
    result = []
    for day in days:
        for m in day["meals"]:
            dishes = defaultdict(list)
            for r in m["lines"]:
                dishes[r["bom"]].append(r)
            for key, lines in dishes.items():
                bom = meta.get(key, {})
                ingredients = by_plan[m["plan"]].get(key, [])
                amt = (
                    sum(Decimal(str(r["amount"])) for r in lines)
                    if all(r["amount"] is not None for r in lines)
                    else None
                )
                raw = []
                for i in ingredients:
                    grams = (
                        Decimal(i["gross"]) * Decimal(i["grams_per_unit"])
                        if i.get("grams_per_unit")
                        else None
                    )
                    raw.append(
                        i["food"]
                        + " "
                        + (f"{grams:.2f} g" if grams else i["gross"] + i["unit"])
                    )
                result.append(
                    dict(
                        id=plan.name,
                        day=day["day"],
                        slot=m["slot"],
                        title=lines[0]["dish"],
                        kind=bom.get(recipes.CATEGORY),
                        method=bom.get(recipes.METHOD),
                        people=m["people"],
                        price=float(amt / m["people"])
                        if amt is not None and m["people"]
                        else None,
                        amount=float(amt) if amt is not None else None,
                        ingredients="、".join(raw),
                        basis=m["basis"],
                        metrics=_facts(ingredients),
                    )
                )
    frozen = meal_ledger._week_proof(plan, effective_meals=meals)
    actual = []
    for d in board._rows(
        c.DAY,
        dict(
            company=ctx.co,
            meal_week=w.name,
            docstatus=("in", [0, 1]),
            meal_date=("between", [first, last]),
        ),
        "name company meal_week meal_date execution_snapshot source_warehouse kitchen_warehouse docstatus modified",
    ):
        if (
            d.source_warehouse != ctx.site.raw_warehouse
            or d.kitchen_warehouse != ctx.site.kitchen_warehouse
            or (plan.kitchen_reconciled and not frozen)
        ):
            continue
        if not d.docstatus:
            actual.extend(
                dict(
                    id=d.name,
                    day=str(d.meal_date),
                    slot=r.meal_type,
                    people=r.actual_headcount,
                    time=str(d.modified),
                    state="逐餐确认",
                )
                for r in board._rows(
                    "Meal Kitchen Meal",
                    dict(
                        parenttype=c.DAY,
                        parent=d.name,
                        parentfield="meals",
                        actual_confirmed=1,
                    ),
                    "meal_type actual_headcount",
                )
                if r.actual_headcount is not None
            )
            continue
        proof = meal_ledger._day_proof(d, frozen)
        if proof:
            actual.extend(
                dict(
                    day=str(d.meal_date),
                    slot=r["meal_type"],
                    people=r["actual_headcount"],
                    id=d.name,
                    time=str(d.modified),
                    state="已日结",
                )
                for r in proof["actual_meals"]
            )
    return result, actual, any(m["invalid"] for d in days for m in d["meals"])


def menus(ctx, q, overview=False):
    first, last = (q.start, q.end) if overview else window(q.end)
    data = []
    actual = []
    missing = []
    sites = kitchens(ctx)
    for w in board._rows(
        c.WEEK,
        dict(
            company=ctx.co,
            docstatus=1,
            week_start=("between", [window(first)[0], last]),
        ),
        "name company custom_tjy_canteen raw_material_warehouse kitchen_warehouse",
    ):
        if board._menu_site(w, sites) != ctx.id:
            continue
        try:
            rows, counts, bad = _week(ctx, w, first, last)
            data.extend(rows)
            actual.extend(counts)
            if bad:
                missing.append(w.name)
        except (ValueError, KeyError, TypeError, frappe.ValidationError):
            missing.append(w.name)
    if ctx.site.service_mode == "园外供餐":
        actual = [
            dict(
                day=str(r.service_date),
                slot=r.meal_type,
                people=r.portions,
                id=r.name,
                time=str(r.served_at),
                state="园外已供餐份数",
            )
            for r in board._rows(
                board.OUTSIDE,
                dict(
                    ctx.filters,
                    docstatus=1,
                    result="接收",
                    service_date=("between", [first, last]),
                ),
                "name service_date meal_type portions served_at",
            )
            if r.served_at
        ]
    selected = [r for r in data if match(q, r)]
    from .population import reference

    confirmed = sorted(
        [r for r in actual if not q.slot or r["slot"] == q.slot],
        key=lambda r: r["day"],
        reverse=True,
    )
    counts = [r["people"] for r in confirmed]
    return dict(
        rows=selected,
        actual=sum(counts) if counts and ctx.site.service_mode != "园外供餐" else None,
        served=sum(counts) if counts and ctx.site.service_mode == "园外供餐" else None,
        confirmed=confirmed,
        reference=None if overview else reference(ctx, q.end),
        issues=missing,
        meals=len({(r["day"], r["slot"]) for r in data}),
        dishes=len({r["title"] for r in data}),
        nutrients=len(
            {k for r in data for k, d in r["metrics"].items() if d["value"] is not None}
        ),
    )
