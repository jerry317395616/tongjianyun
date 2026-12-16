"""Read-only regional dish register. The public Item identity is distinct from school BOMs."""

from collections import defaultdict
from datetime import timedelta
from decimal import Decimal
import re

import frappe
from frappe.utils import getdate

from tongjianyun import business_roles as roles, recipe_nutrition, standard_recipes as sr
from tongjianyun.canteen_ops.common import CANTEEN, permission, require
from tongjianyun.meal_planning import SLOT_FIELDS
from tongjianyun.nutrition_math import number, positive
from tongjianyun.tongjianyun_supervision import directory, dish_usage, regional_board as board

RECIPE_FIELDS = (
    "name company item quantity docstatus is_active is_default creation modified "
    f"{sr.AGE} {sr.CATEGORY} {sr.ALLERGENS} {sr.STATE}"
)
ITEM_FIELDS = (
    f"name item_name image stock_uom disabled {sr.DISH} {sr.DISH_CATEGORY} {sr.DISH_DEFAULT_AGE} "
    + " ".join(SLOT_FIELDS.values())
)
PRICE_DAYS = 90


def _scope():
    role, allowed = directory._actor()
    admin = role in directory.ADMIN
    permission(admin or role in roles.SUPERVISION_ROLES)
    records, _ = directory._records(role, allowed)
    schools = {
        r["company"]: dict(
            id=r["company"], title=r["school_name"], area=r["area_label"], cost="dish_cost" in r["rights"]
        )
        for r in records
        if r["company"] and not r["disabled"] and "dishes" in r["rights"]
    }
    permission(admin or schools, "请联系管理员按学校授权菜品监管。")
    return schools, admin


def _state(bom):
    if bom.docstatus == 2:
        return "已作废"
    if bom.docstatus == 1:
        return "已发布" if bom.is_active else "已停用"
    return "待审核" if bom.get(sr.STATE) == sr.PENDING else "草稿"


def _safe_image(value):
    # Only already public, same-site dish assets. Never expose a private file path.
    if (
        isinstance(value, str)
        and re.fullmatch(r"/(?:files|assets)/[^/\\][^?#\\]*\.(?:png|jpe?g|webp|avif)", value, re.I)
        and ".." not in value
        and "%" not in value
    ):
        return value
    return ""


def _dish(item):
    return dict(
        code=item.name,
        title=item.item_name or item.name,
        image=_safe_image(item.image),
        category=item.get(sr.DISH_CATEGORY) or "未分类",
        age=item.get(sr.DISH_DEFAULT_AGE) or "",
        unit=item.stock_uom,
        standard=bool(item.get(sr.DISH) and not item.disabled),
        disabled=bool(item.disabled),
        meals=[slot for slot, field in SLOT_FIELDS.items() if item.get(field)],
    )


def _nutrition(lines):
    metrics = recipe_nutrition._metrics(lines)
    for metric in metrics:
        if not metric["total"] or metric["total"] != metric["covered"]:
            metric["value"] = None
    return metrics


def _summary(bom, lines):
    metrics = _nutrition(lines)
    energy = next((m["value"] for m in metrics if m["key"] == "energy"), None)
    return dict(
        id=bom.name,
        company=bom.company,
        code=bom.item,
        state=_state(bom),
        category=bom.get(sr.CATEGORY) or "未分类",
        age=bom.get(sr.AGE) or "",
        default=bool(bom.is_default),
        modified=str(bom.modified),
        energy=energy,
        incomplete=any(m["value"] is None for m in metrics),
        estimated=any(m["estimated"] for m in metrics),
        materials=len(lines),
        allergens=bom.get(sr.ALLERGENS) or "",
    )


def _library(schools, admin):
    boms = (
        board._rows("BOM", {"company": board._inside(schools), sr.MARKER: 1}, RECIPE_FIELDS) if schools else []
    )
    boms = [b for b in boms if b.company in schools]
    codes = {b.item for b in boms}
    items = (
        {r.name: _dish(r) for r in board._rows("Item", {"name": board._inside(codes)}, ITEM_FIELDS)}
        if codes
        else {}
    )
    if admin:
        items.update({r.name: _dish(r) for r in board._rows("Item", {sr.DISH: 1, "disabled": 0}, ITEM_FIELDS)})
    boms = [b for b in boms if b.item in items]
    values = recipe_nutrition.recipe_values([b.name for b in boms])
    return list(items.values()), [_summary(b, values.get(b.name, [])) for b in boms]


@frappe.whitelist(methods=["GET"])
def overview(start=None, end=None):
    schools, admin = _scope()
    today = getdate()
    first, last = board._period(start, end, today)
    sites = (
        {
            s.name: s
            for s in board._rows(
                CANTEEN,
                dict(company=board._inside(schools), disabled=0),
                "name canteen_name company raw_warehouse kitchen_warehouse service_mode",
            )
            if s.company in schools
        }
        if schools
        else {}
    )
    items, recipes = _library(schools, admin)
    usage, external, notes = dish_usage.usage(sites, first, last)
    return dict(
        today=str(today),
        first=str(first),
        last=str(last),
        schools=list(schools.values()),
        admin=admin,
        sites=[dict(id=s.name, title=s.canteen_name or s.name, company=s.company) for s in sites.values()],
        items=items,
        recipes=recipes,
        usage=usage,
        external=external,
        notes=notes,
    )


def _authorized(schools, company, recipe):
    permission(isinstance(company, str) and company in schools and isinstance(recipe, str) and recipe)
    rows = board._rows(
        "BOM", {"company": company, "name": recipe, sr.MARKER: 1}, RECIPE_FIELDS + " " + sr.METHOD
    )
    permission(len(rows) == 1 and rows[0].company == company and rows[0].name == recipe)
    return rows[0]


def _timeline(bom):
    # Only return review state transitions, never the raw Version body or login account.
    versions = board._rows("Version", dict(ref_doctype="BOM", docname=bom.name), "creation owner data")
    events = []
    for v in versions:
        try:
            changes = (frappe.parse_json(v.data) or {}).get("changed", [])
        except (ValueError, TypeError, AttributeError):
            continue
        if not isinstance(changes, list):
            continue
        for line in changes:
            if not isinstance(line, (tuple, list)) or len(line) < 3:
                continue
            field, old, new = line[:3]
            event = None
            if field == sr.STATE:
                event = {
                    (sr.DRAFT, sr.PENDING): "提交审核",
                    (sr.PENDING, sr.PUBLISHED): "审核发布",
                    (sr.PENDING, sr.DRAFT): "撤回审核",
                }.get((str(old), str(new)))
            elif field == "docstatus" and str(new) == "2":
                event = "配方作废"
            elif field == "is_active" and str(new) == "0":
                event = "停用配方"
            if event:
                events.append((str(v.creation), event, v.owner))
    users = {user for _, _, user in events if user}
    names = (
        {r.name: r.full_name for r in board._rows("User", dict(name=board._inside(users)), "name full_name")}
        if users
        else {}
    )
    return [dict(time=t, action=a, person=names.get(u) or "未记录") for t, a, u in sorted(events, reverse=True)]


def _rates(lines):
    """Stock-unit weighted, pre-tax net rates in the order company's base currency."""
    buckets = defaultdict(lambda: [Decimal(0), Decimal(0)])
    for r in lines:
        qty, factor, rate = positive(r.stock_qty), positive(r.conversion_factor), positive(r.base_net_rate)
        if not all((qty, factor, rate, r.item_code, r.stock_uom)) or r.is_free_item or r.returned_qty:
            continue
        bucket = buckets[r.item_code, r.stock_uom]
        bucket[0] += qty
        bucket[1] += qty * rate / factor
    return {k: v / q for k, (q, v) in buckets.items()}


def _prices(company, as_of, codes):
    first = as_of - timedelta(days=PRICE_DAYS - 1)
    orders = board._rows(
        "Purchase Order",
        dict(
            company=company,
            docstatus=1,
            transaction_date=["between", [first, as_of]],
            custom_meal_week=["is", "set"],
        ),
        "name company custom_meal_week",
    )
    weeks = {o.custom_meal_week for o in orders if o.company == company and o.custom_meal_week}
    if not weeks or not codes:
        return {}
    valid = {
        r.name
        for r in board._rows(
            "Meal Planning Week", dict(name=board._inside(weeks), company=company, docstatus=1), "name company"
        )
        if r.company == company
    }
    parents = {o.name for o in orders if o.company == company and o.custom_meal_week in valid}
    if not parents:
        return {}
    filters = dict(
        parenttype="Purchase Order",
        parentfield="items",
        parent=board._inside(parents),
        item_code=board._inside(codes),
    )
    lines = board._rows(
        "Purchase Order Item",
        filters,
        "parent item_code stock_uom stock_qty conversion_factor base_net_rate returned_qty is_free_item",
    )
    return _rates(r for r in lines if r.parent in parents)


def _cost(lines, servings, prices, currency, as_of):
    values = []
    for r in lines:
        rate = positive(prices.get((r.item_code, r.stock_uom)))
        qty = positive(r.stock_qty)
        values.append(rate * qty / servings if rate and qty and servings else None)
    known = sum(v is not None for v in values)
    total = float(sum(values)) if values and currency and known == len(values) else None
    return dict(
        value=total, covered=known, total=len(values), currency=currency, as_of=str(as_of), days=PRICE_DAYS
    )


def _details(bom, rights, as_of, history=True):
    rows = frappe.get_all(
        "BOM Item",
        filters=dict(parent=bom.name, parentfield="items", parenttype="BOM"),
        fields=["item_code", "item_name", "qty", "uom", "stock_qty", "stock_uom", sr.NET_QTY],
        order_by="idx asc",
        limit_page_length=0,
    )
    servings = positive(bom.quantity)

    def amount(value):
        qty = number(value)
        return float(qty / servings) if qty and qty > 0 and servings else None

    ingredients = [
        dict(
            code=r.item_code,
            title=r.item_name or r.item_code,
            unit=r.uom,
            gross=amount(r.qty),
            net=amount(r.get(sr.NET_QTY)),
        )
        for r in rows
    ]
    cost = None
    if rights["cost"]:
        prices = _prices(bom.company, as_of, {r.item_code for r in rows})
        cost = _cost(
            rows, servings, prices, frappe.db.get_value("Company", bom.company, "default_currency"), as_of
        )
    lines = recipe_nutrition.recipe_values([bom.name]).get(bom.name, [])
    summary = _summary(bom, lines)
    metrics = _nutrition(lines)
    sources = [
        dict(
            food=r.get("food"),
            issue=r.get("issue") or "",
            estimated=[
                recipe_nutrition.NUTRIENTS[k][0]
                for k in r.get("estimated", [])
                if k in recipe_nutrition.NUTRIENTS
            ],
            source=r.get("source_reference") or "",
        )
        for r in lines
        if r.get("issue") or r.get("estimated")
    ]
    return dict(
        **summary,
        ingredients=ingredients,
        metrics=metrics,
        sources=sources,
        method=bom.get(sr.METHOD) or "",
        cost=cost,
        timeline=_timeline(bom) if history else [],
        created=str(bom.creation),
    )


@frappe.whitelist(methods=["GET"])
def detail(company, recipe, end=None):
    schools, _ = _scope()
    bom = _authorized(schools, company, recipe)
    as_of = min(getdate(), board._period(end, end, getdate())[1]) if end else getdate()
    return _details(bom, schools[company], as_of)


@frappe.whitelist(methods=["GET"])
def compare(left_company, left_recipe, right_company, right_recipe, end=None):
    schools, _ = _scope()
    left = _authorized(schools, left_company, left_recipe)
    right = _authorized(schools, right_company, right_recipe)
    require(left.company != right.company and left.item == right.item, "请选择不同学校的同一菜品编码。")
    require(
        all(_state(b) == sr.PUBLISHED for b in (left, right))
        and frappe.db.exists("Item", {"name": left.item, "disabled": 0}),
        "仅可对比启用菜品的在用配方。",
    )
    as_of = min(getdate(), board._period(end, end, getdate())[1]) if end else getdate()
    return [_details(b, schools[b.company], as_of, history=False) for b in (left, right)]
