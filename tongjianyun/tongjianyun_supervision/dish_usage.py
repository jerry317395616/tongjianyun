"""Attribute a dish only to a scoped, effective meal plan and its verified daily close."""

from collections import defaultdict
from datetime import timedelta

import frappe
from frappe.utils import getdate

from tongjianyun import meal_adjustments, meal_ledger, weekly_menu_checks
from tongjianyun.canteen_ops import common as c, meal_operations as ops
from tongjianyun.meal_portions import SOURCE
from tongjianyun.nutrition_math import positive
from tongjianyun.standard_recipes import MARKER
from tongjianyun.tongjianyun_supervision import regional_board as board


def _actual(week, meals, days, site, notes):
    confirmed = {}
    if not days:
        return confirmed
    frozen = meal_ledger._week_proof(week, effective_meals=meals)
    seen = set()
    for day in days:
        when = str(day.meal_date)
        if (
            day.company != week.company
            or day.meal_week != week.name
            or day.source_warehouse != site.raw_warehouse
            or day.kitchen_warehouse != site.kitchen_warehouse
        ):
            continue
        proof = meal_ledger._day_proof(day, frozen)
        if not proof or (week.kitchen_reconciled and not frozen) or when in seen:
            confirmed[when] = {}
            notes.add(f"{when} 日结依据待核对")
        else:
            confirmed[when] = {m["meal_type"]: m.get("actual_headcount") for m in proof["actual_meals"]}
        seen.add(when)
    return confirmed


def _plan_index(sites, companies, first, last, notes):
    bindings = {}
    days = defaultdict(list)
    for day in board._rows(
        c.DAY,
        dict(company=companies, meal_date=["between", [first, last]], docstatus=1),
        "name company meal_week meal_date execution_snapshot source_warehouse kitchen_warehouse",
    ):
        days[day.meal_week].append(day)
    filters = dict(
        company=companies, week_start=["between", [first - timedelta(days=first.weekday()), last]], docstatus=1
    )
    for row in board._rows(
        c.WEEK, filters, "name company custom_tjy_canteen raw_material_warehouse kitchen_warehouse"
    ):
        site = board._menu_site(row, sites)
        if not site:
            continue
        week = frappe.get_doc(c.WEEK, row.name)
        if week.company != row.company or week.docstatus != 1:
            continue
        try:
            meals = meal_adjustments._effective_meals_from_doc(week)
            expected = weekly_menu_checks._expected(week, {(str(m.meal_date), m.meal_type): m for m in meals})
            actual = _actual(week, meals, days[row.name], sites[site][0], notes)
        except (frappe.ValidationError, KeyError, TypeError, ValueError):
            notes.add(f"{week.week_start} 周食谱或日结数据待核对")
            continue
        for m in meals:
            day = str(getdate(m.meal_date))
            if not first <= getdate(day) <= last or m.meal_type not in expected.get(day, []):
                continue
            if m.service_suspended or not m.production_plan or not positive(m.planned_headcount):
                continue
            ref = dict(
                company=row.company,
                site=site,
                week=row.name,
                day=day,
                meal=m.meal_type,
                planned=m.planned_headcount,
                actual=actual.get(day, {}).get(m.meal_type),
            )
            if m.production_plan in bindings:
                bindings[m.production_plan] = None
                notes.add("餐次计划关联重复，已排除")
            else:
                bindings[m.production_plan] = ref
    return {k: v for k, v in bindings.items() if v}


def _same_plan(plan, ref):
    return bool(
        ref
        and plan.company == ref["company"]
        and plan.custom_meal_week == ref["week"]
        and str(plan.custom_meal_date) == ref["day"]
        and plan.custom_meal_type == ref["meal"]
    )


def _match(line, ref, recipes):
    """An adjusted portion recipe must lead back to the same school's standard recipe."""
    bom = recipes.get(line.bom_no)
    if not bom or bom.company != ref["company"] or bom.item != line.item_code or bom.docstatus != 1:
        return None
    origin = recipes.get(bom.get(SOURCE)) if bom.get(SOURCE) else bom
    if not origin or origin.company != bom.company or origin.item != bom.item or not origin.get(MARKER):
        return None
    return origin.name


def _indoor(sites, companies, first, last, notes):
    refs = _plan_index(sites, companies, first, last, notes)
    if not refs:
        return []
    valid = {
        r.name: refs[r.name]
        for r in board._rows(
            "Production Plan",
            dict(company=companies, docstatus=1, name=board._inside(refs)),
            "name company custom_meal_week custom_meal_date custom_meal_type",
        )
        if _same_plan(r, refs.get(r.name))
    }
    if len(valid) != len(refs):
        notes.add("部分餐次计划无法核对，未计入菜品使用次数")
    if not valid:
        return []
    lines = board._rows(
        "Production Plan Item",
        dict(parenttype="Production Plan", parentfield="po_items", parent=board._inside(valid)),
        "parent item_code bom_no planned_qty",
    )
    fields = f"name item company docstatus {MARKER} {SOURCE}"

    def read(ids):
        return (
            {r.name: r for r in board._rows("BOM", dict(name=board._inside(ids), company=companies), fields)}
            if ids
            else {}
        )

    recipes = read({r.bom_no for r in lines if r.bom_no})
    recipes.update(read({r[SOURCE] for r in recipes.values() if r.get(SOURCE)} - recipes.keys()))
    seen = set()
    history = []
    for line in lines:
        ref = valid.get(line.parent)
        origin = _match(line, ref, recipes) if ref else None
        if not origin or positive(line.planned_qty) != positive(ref["planned"]):
            notes.add("部分菜品的配方归属或计划份数待核对，未计入统计")
            continue
        key = line.parent, line.item_code
        if key in seen:
            continue
        seen.add(key)
        history.append(dict(ref, code=line.item_code, recipe=origin, adjusted=origin != line.bom_no))
    return sorted(history, key=lambda r: (r["day"], r["site"], r["meal"], r["code"]), reverse=True)


def _outside(sites, companies, first, last):
    """Free-text external menus have no dish identifier. Do not merge by similar names."""
    external = {k: v for k, v in sites.items() if v[0].service_mode == "园外供餐"}
    if not external:
        return []
    filters = dict(company=companies, canteen=board._inside(external), docstatus=1)
    portions = defaultdict(int)
    for r in board._rows(
        ops.DELIVERY,
        dict(filters, service_date=["between", [first, last]], result="接收"),
        "publication company canteen service_date meal_type served_at portions",
    ):
        if (
            r.served_at
            and r.canteen in external
            and external[r.canteen][0].company == r.company
            and positive(r.portions)
        ):
            portions[r.publication, r.canteen, str(r.service_date), r.meal_type] += r.portions
    rows = []
    for pub in board._rows(
        ops.PUBLIC,
        dict(filters, week_start=["between", [first - timedelta(days=first.weekday()), last]]),
        "name company canteen public_menu meal_week",
    ):
        if pub.meal_week or pub.canteen not in external or external[pub.canteen][0].company != pub.company:
            continue
        for line in frappe.parse_json(pub.public_menu or "[]"):
            if line.get("stopped") or not line.get("date") or not first <= getdate(line["date"]) <= last:
                continue
            index = pub.name, pub.canteen, line["date"], line.get("slot")
            rows.append(
                dict(
                    company=pub.company,
                    site=pub.canteen,
                    day=line["date"],
                    meal=line.get("slot"),
                    menu=line.get("menu"),
                    actual=portions.get(index),
                )
            )
    return rows


def usage(sites, first, last):
    if not sites:
        return [], [], []
    pairs = {k: (s, None) for k, s in sites.items()}
    companies = board._inside({s.company for s in sites.values()})
    notes = set()
    return _indoor(pairs, companies, first, last, notes), _outside(pairs, companies, first, last), sorted(notes)
