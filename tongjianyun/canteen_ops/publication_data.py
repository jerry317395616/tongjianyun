"""Public projections are frozen on publication. Guest views never read the live recipe or roster."""
from collections import defaultdict
from datetime import timedelta
import json
import re
import secrets

import frappe
from frappe.utils import getdate, now, today

from tongjianyun.canteen_ops import common as c, meal_operations as ops

CHANNEL = "Tongjianyun Menu Channel"
EDITION = "Tongjianyun Menu Edition"
MODES = ("关闭", "仅本周", "本周优先，可预告下周")
INFO = ("operator_name", "origins", "additives")
IMAGE = re.compile(r"/(?:assets/tongjianyun/|files/)[\w./ -]+\.(?:jpe?g|webp|png|gif|avif)", re.I)


def safe_image(value):
    if value and IMAGE.fullmatch(value) and ".." not in value:
        return value
    return None


# Display matching recipe words separately from confirmed allergen declarations.
TERMS = ("鸡蛋", "鸭蛋", "鹌鹑蛋", "牛奶", "酸奶", "奶粉", "乳酪", "干酪", "小麦", "面粉",
         "大豆", "黄豆", "豆腐", "豆浆", "花生", "虾仁", "鲜虾", "鱼肉", "鳕鱼", "鲈鱼", "核桃", "芝麻")


def ingredient_hints(name):
    return {word for word in TERMS if word in (name or "")}


def additions(doc):
    if not doc.meal_week:
        return {}
    from tongjianyun import meal_planning, recipe_nutrition
    from tongjianyun.meal_adjustments import get_effective_meals
    from tongjianyun.standard_recipes import ALLERGENS
    from tongjianyun.weekly_menu_checks import _terms

    week = ops.week_for(doc)
    meals = get_effective_meals(week)
    details = meal_planning._details(week, meals=meals, check_frozen=True)
    if not details:
        return {}
    dates = sorted({r["meal_date"] for r in details})
    totals = recipe_nutrition.for_week(dict(details=details, dates=dates, source=dict(week_name=week.name)))
    daily = {}
    for day in totals["days"]:
        daily[day["date"]] = [
            dict(title=m["label"], value=round(m["value"], 1), unit=m["unit"], estimated=bool(m.get("estimated")))
            for m in day["metrics"] if m["key"] in ("energy", "protein", "calcium")
            and m["total"] and m["total"] == m["covered"] and m["value"] is not None
        ]
    recipes = {r.name: r for r in frappe.get_all("BOM", filters={"company": doc.company,
               "name": ["in", list({x["bom_no"] for x in details})]}, fields=["name", "item", ALLERGENS])}
    pictures = dict(frappe.get_all("Item", filters={"name": ["in", [r.item for r in recipes.values()]]},
                                    fields=["name", "image"], as_list=True)) if recipes else {}
    dishes, allergens, hints = defaultdict(dict), defaultdict(set), defaultdict(set)
    for line in details:
        recipe = recipes.get(line["bom_no"])
        if not recipe:
            continue
        date = line["meal_date"]
        key = date + "|" + line["meal_type"]
        image = safe_image(pictures.get(recipe.item))
        dishes[key][line["dish_name"]] = image
        hints[date].update(ingredient_hints(line["ingredient_name"]))
        for term in _terms(recipe.get(ALLERGENS)):
            if len(term) <= 24 and term not in ("无", "未知", "待核实", "不含"):
                allergens[date].add(term)
    return dict(daily=daily, images=dict(dishes),
                ingredients={d: sorted(labels) for d, labels in hints.items()},
                allergens={d: sorted(labels) for d, labels in allergens.items()})


def get_edition(name, lock=False):
    return frappe.db.get_value(EDITION, name, ["published_at", "views", "extras", "history", "withdrawal"],
                               as_dict=True, for_update=lock) or frappe._dict()


def save_edition(doc, **fields):
    if frappe.db.exists(EDITION, doc.name):
        frappe.db.set_value(EDITION, doc.name, fields)
    else:
        frappe.get_doc(dict(doctype=EDITION, publication=doc.name, **fields)).insert(ignore_permissions=True)


def published(doc, method=None):
    save_edition(doc, published_at=now(), views=0, extras=frappe.as_json(additions(doc)), history="[]")


def changes(before, after):
    def index(lines):
        groups = defaultdict(list)
        for r in lines:
            groups[(r["date"], r["slot"])].append("本餐停供" if r.get("stopped") else r.get("menu") or "未列菜品")
        return {k: "、".join(v) for k, v in groups.items()}
    old, new = index(before), index(after)
    return [dict(day=k[0], slot=k[1], before=old.get(k, "—"), after=new.get(k, "—"))
            for k in sorted(old.keys() | new.keys()) if old.get(k) != new.get(k)]


def revised(doc, lines, notice):
    edition = get_edition(doc.name, lock=True)
    history = json.loads(edition.history or "[]")
    number = (doc.public_revision or 1) + 1
    history.append(dict(version=number, at=now()[:16], notice=notice,
                        changes=changes(json.loads(doc.public_menu or "[]"), lines)))
    save_edition(doc, history=frappe.as_json(history), extras=frappe.as_json(additions(doc)))
    doc.db_set(dict(public_menu=frappe.as_json(lines), public_revision=number, change_notice=notice))


def channel(canteen, lock=False):
    return frappe.db.get_value(CHANNEL, canteen, ["company", "access_mode", "url_key", "modified", "audit", *INFO],
                               as_dict=True, for_update=lock) or frappe._dict()


def defaults(site):
    settings = channel(site.name)
    values = {k: settings.get(k) or "" for k in INFO} if settings.company == site.company else dict.fromkeys(INFO, "")
    if not values["operator_name"]:
        supplier = site.get("service_supplier")
        values["operator_name"] = (frappe.db.get_value("Supplier", supplier, "supplier_name") if supplier else None) or site.canteen_name
    return values


def prepare(week, method=None):
    """Only newly approved indoor weeks get a draft. Never publish or backfill on upgrade."""
    if not week.get("custom_tjy_canteen") or week.docstatus != 1:
        return
    site = frappe.get_doc(c.CANTEEN, week.custom_tjy_canteen)
    if site.company != week.company or site.disabled or site.service_mode == "园外供餐":
        return
    c.lock_company(site.company)
    scope = dict(company=site.company, canteen=site.name, week_start=week.week_start)
    if frappe.db.exists(ops.PUBLIC, dict(scope, docstatus=["<", 2])):
        return
    if not frappe.has_permission(c.WEEK, "read", doc=week.name):
        return
    draft = frappe.get_doc(dict(doctype=ops.PUBLIC, meal_week=week.name, **scope, **defaults(site)))
    if ops.permitted(draft):
        draft.insert(ignore_permissions=True)


def resolve_channel(key):
    config = frappe.db.get_value(CHANNEL, {"url_key": key}, ["canteen", "company", "access_mode", "url_key"], as_dict=True)
    if not config or config.access_mode not in MODES[1:] or not secrets.compare_digest(config.url_key, key):
        return None
    scope = dict(canteen=config.canteen, company=config.company, docstatus=1)
    if not frappe.db.exists(c.CANTEEN, dict(name=config.canteen, company=config.company, disabled=0)):
        return None
    day = getdate(today())
    monday = day - timedelta(days=day.weekday())
    for date in [monday] + ([monday + timedelta(days=7)] if config.access_mode == MODES[2] else []):
        name = frappe.db.get_value(ops.PUBLIC, dict(scope, week_start=date), "name")
        if name:
            return name
    return None
