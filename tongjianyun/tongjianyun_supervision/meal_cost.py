"""Regional menu costing. Prices freeze with approval, invoices and kitchen evidence stay separate."""

import hashlib
import json
from collections import defaultdict
from datetime import timedelta
from decimal import Decimal

import frappe
from frappe.utils import getdate, today

from tongjianyun import (
    meal_adjustments,
    meal_ledger,
    meal_planning,
    recipe_nutrition,
    weekly_menu_checks,
)
from tongjianyun.canteen_ops.common import permission, require
from tongjianyun.nutrition_math import positive
from tongjianyun.tongjianyun_supervision import directory, meal_prices as prices, regional_board as board

SNAPSHOT = "Tongjianyun Menu Price Snapshot"
ADJUST = "Meal Plan Adjustment"
KEYS = ("energy", "protein", "fat", "carbohydrate", "calcium", "iron", "zinc", "sodium")


def _scope(company=None):
    role, allowed = board._scope()
    records, _ = directory._records(role, allowed)
    admin = role in directory.ADMIN
    permitted = {
        r["company"]: r for r in records if r["company"] and not r["disabled"] and "meal_cost" in r["rights"]
    }
    permission(admin or permitted, "请联系管理员逐校开通食谱成本与营养监管。")
    if company is not None:
        permission(isinstance(company, str) and company in permitted)
        permitted = {company: permitted[company]}
    schools = {}
    for co in (
        board._rows("Company", dict(name=board._inside(permitted), is_group=0), "name default_currency")
        if permitted
        else []
    ):
        row = permitted[co.name]
        schools[co.name] = dict(
            id=co.name, title=row["school_name"], area=row["area_label"], currency=co.default_currency
        )
    return schools, admin


def _total(values):
    vals = list(values)
    return sum(vals, Decimal(0)) if vals and None not in vals else None


def _key(week, origin):
    return hashlib.sha256(json.dumps([week, origin]).encode()).hexdigest()


def _amount(row, servings, people):
    # Use the original BOM conversion, not a rounded procurement pack size or edible net weight.
    qty, factor = positive(row.qty), positive(row.conversion_factor)
    return qty * factor * people / servings if qty and factor and people and servings else None


def _meals(week):
    meals = meal_adjustments._effective_meals_from_doc(week)
    expected = weekly_menu_checks._expected(week, {(str(m.meal_date), m.meal_type): m for m in meals})
    return meals, [
        m for m in meals if m.meal_type in expected.get(str(m.meal_date), []) and not m.service_suspended
    ]


def _nutrition(week, meals, boms):
    if not week.docstatus:
        return {"": recipe_nutrition.recipe_values(boms)}
    fixed = {"": frappe.parse_json(week.get(recipe_nutrition.SNAPSHOT)) or {}}
    changes = {m.adjustment for m in meals if m.adjustment}
    if changes:
        for doc in board._rows(
            ADJUST,
            dict(name=board._inside(changes), meal_week=week.name, docstatus=1),
            "name " + recipe_nutrition.SNAPSHOT,
        ):
            fixed[doc.name] = frappe.parse_json(doc.get(recipe_nutrition.SNAPSHOT)) or {}
    return fixed


def _live(week, meals, book):
    if not meals:
        return {}
    ids = {m.production_plan for m in meals if m.production_plan}
    plans = prices._indexed(
        "Production Plan",
        ids,
        "company custom_meal_week custom_meal_date custom_meal_type",
        company=week.company,
        custom_meal_week=week.name,
        docstatus=week.docstatus,
    )
    dishes = defaultdict(list)
    codes = set()
    for line in (
        board._rows(
            "Production Plan Item",
            dict(parenttype="Production Plan", parentfield="po_items", parent=board._inside(plans)),
            "parent item_code bom_no planned_qty idx",
        )
        if plans
        else []
    ):
        dishes[line.parent].append(line)
        codes.add(line.bom_no)
    boms = prices._indexed("BOM", codes, "company item item_name quantity", company=week.company, docstatus=1)
    ingredients = defaultdict(list)
    for row in (
        board._rows(
            "BOM Item",
            dict(parenttype="BOM", parentfield="items", parent=board._inside(boms)),
            "parent item_code item_name qty conversion_factor stock_uom idx",
        )
        if boms
        else []
    ):
        ingredients[row.parent].append(row)
    nutrition = _nutrition(week, meals, boms)
    output = {}
    for m in meals:
        plan = plans.get(m.production_plan)
        day = str(m.meal_date)
        people = positive(m.planned_headcount)
        lines = []
        valid = bool(
            plan
            and people
            and plan.company == week.company
            and plan.custom_meal_week == week.name
            and str(plan.custom_meal_date) == day
            and plan.custom_meal_type == m.meal_type
        )
        nutrients = []
        missing_nutrition = False
        for dish in sorted(dishes[m.production_plan], key=lambda r: r.idx):
            bom = boms.get(dish.bom_no)
            if (
                not valid
                or not bom
                or bom.item != dish.item_code
                or bom.company != week.company
                or not ingredients[bom.name]
                or positive(dish.planned_qty) != people
            ):
                valid = False
                break
            facts = nutrition.get(m.adjustment or "", {}).get(bom.name)
            if facts:
                nutrients.extend(facts)
            else:
                missing_nutrition = True
            for r in sorted(ingredients[bom.name], key=lambda r: r.idx):
                qty = _amount(r, positive(bom.quantity), people)
                price = book.lookup(r.item_code, r.stock_uom, day, plan.name)
                lines.append(
                    dict(
                        dish=bom.item_name or bom.item,
                        bom=bom.name,
                        code=r.item_code,
                        title=r.item_name or r.item_code,
                        qty=str(qty) if qty else None,
                        unit=r.stock_uom,
                        **price,
                    )
                )
        metrics = {}
        if valid and nutrients and not missing_nutrition:
            for metric in recipe_nutrition._metrics(nutrients):
                if metric["key"] in KEYS:
                    metrics[metric["key"]] = dict(
                        value=metric["value"] if metric["covered"] == metric["total"] else None,
                        estimated=bool(metric["estimated"]),
                    )
        output[m.production_plan] = dict(
            day=day,
            meal=m.meal_type,
            people=int(people or 0),
            lines=lines if valid else [],
            metrics=metrics,
            priced_on=str(book.as_of),
        )
    return output


def freeze(doc, method=None):
    """Internal submit hook, same transaction as the approved menu or its replacement meal."""
    if doc.docstatus != 1 or doc.doctype not in (board.c.WEEK, ADJUST):
        return
    adjustment = doc.doctype == ADJUST
    week = frappe.get_doc(board.c.WEEK, doc.meal_week) if adjustment else doc
    if week.docstatus != 1:
        return
    origin = doc.name if adjustment else ""
    _, meals = _meals(week)
    meals = [m for m in meals if (m.adjustment or "") == origin]
    if not meals:
        return
    currency = frappe.db.get_value("Company", week.company, "default_currency")
    book = prices.PriceBook(
        week.company, week.name, currency, getdate(today()), getdate(week.week_start), getdate(week.week_end),
        site=week.get("custom_tjy_canteen"),
    )
    payload = _live(week, meals, book)
    frappe.get_doc(
        dict(
            doctype=SNAPSHOT,
            snapshot_key=_key(week.name, origin),
            company=week.company,
            currency=currency,
            meal_week=week.name,
            origin=origin or week.name,
            priced_on=book.as_of,
            payload=json.dumps(payload, ensure_ascii=False, allow_nan=False),
        )
    ).insert(ignore_permissions=True)


def _frozen(week, currency):
    result = {}
    if week.docstatus != 1:
        return result
    for row in board._rows(
        SNAPSHOT, dict(company=week.company, meal_week=week.name), "name origin currency payload"
    ):
        origin = "" if row.origin == week.name else row.origin
        require(
            row.name == _key(week.name, origin) and row.currency == currency, "快照或本位币不一致，请核对食谱。"
        )
        result[origin] = frappe.parse_json(row.payload)
    return result


def _meal(m, data, basis):
    people = int(positive(m.planned_headcount) or 0)
    valid = (
        data
        and data.get("day") == str(m.meal_date)
        and data.get("meal") == m.meal_type
        and data.get("people") == people
    )
    lines = [dict(line) for line in data["lines"]] if valid else []
    for r in lines:
        rate, qty = positive(r["rate"]), positive(r["qty"])
        r["amount"] = rate * qty if rate and qty else None
    return dict(
        slot=m.meal_type,
        plan=m.production_plan,
        people=people,
        adjusted=bool(m.adjustment),
        basis=basis,
        priced_on=data.get("priced_on") if valid else None,
        lines=lines,
        metrics=data.get("metrics", {}) if valid else {},
        amount=_total(r["amount"] for r in lines),
        missing=sum(r["amount"] is None for r in lines),
        invalid=not lines,
    )


def _actual(week, site, all_meals, first, last):
    if week.docstatus != 1:
        return {}
    days = board._rows(
        board.c.DAY,
        dict(company=week.company, meal_week=week.name, docstatus=1, meal_date=("between", [first, last])),
        "name company meal_week meal_date execution_snapshot source_warehouse kitchen_warehouse",
    )
    if not days:
        return {}
    frozen = meal_ledger._week_proof(week, effective_meals=all_meals)
    if week.kitchen_reconciled and not frozen:
        return {}
    amounts = {}
    for day in days:
        when = str(day.meal_date)
        if when in amounts:
            amounts[when] = None
            continue
        if (
            day.company != week.company
            or day.meal_week != week.name
            or day.source_warehouse != site.raw_warehouse
            or day.kitchen_warehouse != site.kitchen_warehouse
        ):
            continue
        proof = meal_ledger._day_proof(day, frozen)
        if not proof:
            continue
        actual = sum(m["actual_headcount"] for m in proof["actual_meals"])
        entries = {r["name"] for r in proof["stock_entries"] if r["action"] == "耗用"}
        stats = {"food_cost": None}
        if entries:
            board._costs({site.name: (site, stats)}, {site.name: entries})
        elif not actual:
            stats["food_cost"] = 0
        amounts[when] = dict(actual=actual, used=stats["food_cost"], voucher=day.name)
    return amounts


def _reprice(data, book, meal):
    """Copy frozen ingredients and quantities. Only the price basis may change."""
    if not data:
        return data
    lines = []
    for line in data["lines"]:
        price = book.lookup(line["code"], line["unit"], str(meal.meal_date), meal.production_plan)
        lines.append({**line, **price})
    return {**data, "lines": lines, "priced_on": str(book.as_of)}


def _estimate_missing(entry, book, meal):
    """Supplement only gaps. Keep the original amount, price source and audit snapshot intact."""
    values = []
    for line in entry["lines"]:
        amount = line["amount"]
        if amount is None and positive(line["qty"]):
            price = book.lookup(line["code"], line["unit"], str(meal.meal_date), meal.production_plan)
            rate = positive(price["rate"])
            amount = rate * positive(line["qty"]) if rate else None
            line["estimate_price"] = dict(price, amount=amount, as_of=str(book.as_of))
        values.append(amount)
    entry["estimate"] = _total(values)
    entry["estimate_missing"] = sum(v is None for v in values)


def _week(week, site, currency, first, last, details, trial=False):
    original, meals = _meals(week)
    meals = [m for m in meals if first <= getdate(m.meal_date) <= last]
    fixed = _frozen(week, currency)
    live = [m for m in meals if (m.adjustment or "") not in fixed]
    book = prices.PriceBook(
        week.company, week.name, currency, getdate(today()), getdate(week.week_start), getdate(week.week_end),
        site=week.get("custom_tjy_canteen"),
    )
    current = _live(week, live, book)
    actual = _actual(week, site, original, first, last)
    groups = defaultdict(list)
    for m in sorted(meals, key=lambda r: meal_planning.SLOTS.index(r.meal_type)):
        source = fixed.get(m.adjustment or "")
        mode = "审核快照" if source is not None else ("历史回算" if week.docstatus == 1 else "草稿预估")
        data = (source if source is not None else current).get(m.production_plan)
        if trial:
            if source is not None:
                data = _reprice(data, book, m)
            mode = "现价试算" if source is not None else "现价试算（回算配方）"
        entry = _meal(m, data, mode)
        if source is not None and entry["missing"] and not trial:
            _estimate_missing(entry, book, m)
        groups[str(m.meal_date)].append(entry)
    orders = defaultdict(list)
    for line in book.orders:
        if line["week"] == week.name and first <= getdate(line["day"]) <= last:
            orders[line["day"]].append({k: v for k, v in line.items() if k != "week"})
    results = []
    for day in sorted(groups.keys() | orders.keys() | actual.keys()):
        entries = groups[day]
        closed = actual.get(day) or {}
        ordered = orders[day]
        row = dict(
            company=week.company,
            site=site.name,
            week=week.name,
            day=day,
            currency=currency,
            draft=not week.docstatus,
            people=sum(m["people"] for m in entries),
            planned=_total(m["amount"] for m in entries),
            missing=sum(m["missing"] for m in entries),
            invalid=not entries or any(m["invalid"] for m in entries),
            lines=sum(len(m["lines"]) for m in entries),
            orders=len(ordered),
            purchased=_total(r["amount"] for r in ordered) if not book.unlinked else None,
            unlinked=bool(book.unlinked),
            used=closed.get("used"),
            actual=closed.get("actual"),
            meals=[{**m, "dishes": list(dict.fromkeys(r["dish"] for r in m["lines"]))} for m in entries],
        )
        if any("estimate" in m for m in entries):
            row["estimate"] = _total(m.get("estimate", m["amount"]) for m in entries)
            row["estimate_missing"] = sum(m.get("estimate_missing", m["missing"]) for m in entries)
        if details:
            row.update(purchases=ordered, voucher=closed.get("voucher"))
        else:
            for m in row["meals"]:
                del m["lines"]
        results.append(row)
    return results


def _query(start, end, company, site, draft, week_id=None, trial=False):
    schools, admin = _scope(company)
    now = getdate(today())
    first, last = board._period(start, end, now)
    sites = (
        {
            r.name: (r, None)
            for r in board._rows(
                board.c.CANTEEN,
                dict(company=board._inside(schools), disabled=0),
                "name company canteen_name service_mode raw_warehouse kitchen_warehouse",
            )
            if r.company in schools and r.service_mode != "园外供餐"
        }
        if schools
        else {}
    )
    if site:
        permission(isinstance(site, str) and site in sites)
    rows = []
    notes = []
    if schools and sites:
        filters = dict(
            company=board._inside(schools),
            docstatus=0 if draft else 1,
            week_start=("between", [first - timedelta(days=first.weekday()), last]),
        )
        if week_id:
            filters["name"] = week_id
        for w in board._rows(
            board.c.WEEK, filters, "name company custom_tjy_canteen raw_material_warehouse kitchen_warehouse"
        ):
            match = board._menu_site(w, sites)
            if not match or (site and match != site) or w.company not in schools:
                continue
            week = frappe.get_doc(board.c.WEEK, w.name)
            permission(
                week.company == w.company
                and week.docstatus == filters["docstatus"]
                and board._menu_site(week, sites) == match
            )
            try:
                rows.extend(
                    _week(week, sites[match][0], schools[w.company]["currency"], first, last, bool(week_id), trial=trial)
                )
            except (frappe.ValidationError, ValueError, TypeError, KeyError):
                if week_id:
                    frappe.throw("食谱、价格或日结依据不完整，请核对原单。")
                notes.append(dict(company=w.company, week=w.name))
    return dict(
        schools=list(schools.values()),
        admin=admin,
        today=str(now),
        start=str(first),
        end=str(last),
        sites=[dict(id=s.name, title=s.canteen_name or s.name, company=s.company) for s, _ in sites.values()],
        rows=rows,
        notes=notes,
    )


@frappe.whitelist(methods=["GET"])
def overview(start=None, end=None, company=None, site=None, stage="approved"):
    require(stage in ("approved", "draft", "trial"), "请选择食谱状态。")
    return _query(start, end, company, site, stage == "draft", trial=stage == "trial")


@frappe.whitelist(methods=["GET"])
def detail(company, site, week, day, stage="approved"):
    permission(
        all(isinstance(v, str) and v for v in (company, site, week, day)) and stage in ("approved", "draft", "trial")
    )
    rows = _query(day, day, company, site, stage == "draft", week, trial=stage == "trial")["rows"]
    permission(
        len(rows) == 1 and rows[0]["week"] == week and rows[0]["company"] == company and rows[0]["site"] == site
    )
    return rows[0]


@frappe.whitelist(methods=["GET"])
def guide_list(start=None, end=None):
    schools, admin = _scope()
    now = getdate(today())
    first, last = board._period(start, end, now)
    rates = prices.guides(schools, first, last)
    catalog = prices.admin_items() if admin else []
    names = {r["code"]: r["title"] for r in catalog}
    if rates and not admin:
        names = {
            r.name: r.item_name
            for r in board._rows(
                "Item", dict(name=board._inside({r.item_code for r in rates})), "name item_name"
            )
        }
    return dict(
        rows=[dict(r, title=names.get(r.item_code)) for r in rates if r.company in schools],
        items=catalog,
        schools=list(schools.values()),
        admin=admin,
        today=str(now),
        start=str(first),
        end=str(last),
    )


@frappe.whitelist(methods=["POST"])
def publish_guide(company, code, rate, first, last, source):
    schools, admin = _scope(company)
    permission(admin and company in schools)
    frappe.throw("请在教育局价格指导中提交文件，经另一人审核后再发布。")


@frappe.whitelist(methods=["POST"])
def withdraw_guide(company, name):
    schools, admin = _scope(company)
    permission(admin and company in schools and isinstance(name, str) and name)
    row = frappe.get_doc(prices.GUIDE, name, for_update=True)
    permission(row.company == company and row.name == name and not row.voided)
    directory._event("撤销旧指导价",name,company=company)
    row.voided = 1
    row.save(ignore_permissions=True)
    return True
