"""Read-only, deterministic evidence for comparing two weekly draft arrangements.

Only the existing recommendation endpoint can fill a draft. Recipe IDs sent back by
the client are rechecked against the current catalog and restrictions on that path.
"""
from collections import Counter, defaultdict
from datetime import timedelta
from decimal import Decimal
import re

from tongjianyun.nutrition_math import positive, summarize


MODES = (("rotation", "菜品轮换"), ("supply", "备料与预算"))
ZERO = Decimal(0)


def preferences(raw):
    if not isinstance(raw, dict) or set(raw) - {"budget", "seasonal", "local", "avoid"}:
        raise ValueError("请重新填写试排偏好。")
    budget = raw.get("budget")
    if budget not in ("", None):
        if not re.fullmatch(r"[0-9]{1,5}(?:\.[0-9]{1,2})?", str(budget)) or not positive(budget):
            raise ValueError("人均每餐预算请填正数，最多两位小数。")
    avoid = raw.get("avoid", {})
    if (not isinstance(avoid, dict) or len(avoid) > 300
            or any(not isinstance(v, str) or len(v) > 140 for v in avoid.values())):
        raise ValueError("请重新选择需要换菜的餐次。")
    result = dict(budget=positive(budget), avoid=avoid)
    for key in ("seasonal", "local"):
        value = raw.get(key, "")
        if not isinstance(value, str) or len(value) > 100:
            raise ValueError("每组优先食材请控制在 100 字以内。")
        result[key] = {term for term in re.split(r"[,，、;；\s]+", value) if term}
    return result


def _read_menu(week, meals):
    from tongjianyun.weekly_menu_editor import _calendar_dishes

    rows = [row for row in meals if row.menu and not row.service_suspended]
    dishes = _calendar_dishes(week, rows)
    if any(not dishes.get(row.production_plan) for row in rows):
        return None
    return {f"{row.meal_date}|{row.meal_type}": dishes[row.production_plan] for row in rows}


def _previous(week):
    import frappe
    from frappe.utils import getdate
    from tongjianyun import weekly_menu_checks as checks
    from tongjianyun.meal_adjustments import get_effective_meals

    if not week.get("custom_tjy_canteen"):
        return None
    filters = {"company": week.company, "custom_tjy_canteen": week.custom_tjy_canteen,
               "week_start": getdate(week.week_start) - timedelta(days=7), "docstatus": ["<", 2]}
    names = frappe.get_list("Meal Planning Week", filters=filters, pluck="name", page_length=2)
    if len(names) != 1 or not frappe.has_permission("Meal Planning Week", "read", doc=names[0]):
        return None
    prev = frappe.get_doc("Meal Planning Week", names[0])
    rows = get_effective_meals(prev) if prev.docstatus else prev.meals
    expected = checks._expected(prev, {(str(r.meal_date), r.meal_type): r for r in rows})
    meals = _read_menu(prev, [r for r in rows if r.meal_type in expected.get(str(r.meal_date), [])])
    return {dish["item"] for meal in meals.values() for dish in meal} if meals else None


def _materials(week, recipes):
    import frappe
    from tongjianyun.meal_procurement import POLICY_PURCHASE, POLICY_WATER
    from tongjianyun.weekly_menu_editor import _catalog_read_scope

    visible = frappe.get_list("BOM", filters={"company": week.company, "quantity": 1, "docstatus": 1,
        "name": ["in", sorted(recipes)]}, or_filters=_catalog_read_scope("BOM"), pluck="name", limit_page_length=0)
    if not visible:
        return {}, {}, set()
    lines = frappe.get_all("BOM Item", filters={"parent": ["in", visible], "parenttype": "BOM", "parentfield": "items"},
                           fields=["parent", "item_code", "stock_qty", "bom_no"])
    codes = sorted({row.item_code for row in lines})
    items = {r.name: r for r in frappe.get_list("Item", filters={"name": ["in", codes], "disabled": 0},
             or_filters=_catalog_read_scope("Item"),
             fields=["name", "item_name", "stock_uom", "variant_of", "custom_meal_procurement_policy"],
             limit_page_length=0)} if codes else {}
    result, incomplete = defaultdict(Counter), set()
    for row in lines:
        item = items.get(row.item_code)
        if item and item.custom_meal_procurement_policy == POLICY_WATER:
            continue
        if not item or item.custom_meal_procurement_policy != POLICY_PURCHASE or row.bom_no or not positive(row.stock_qty):
            incomplete.add(row.parent)
            continue
        result[row.parent][row.item_code] += positive(row.stock_qty)
    return {k: v for k, v in result.items() if k not in incomplete}, items, set(visible)


def _prices(week, items, days):
    import frappe
    from tongjianyun.ingredient_library import configured_conversion, conversion_rows

    if not items or not frappe.has_permission("Company", "read", doc=week.company):
        return "", {}
    currency = frappe.db.get_value("Company", week.company, "default_currency")
    price_list = frappe.db.get_single_value("Buying Settings", "buying_price_list")
    result = {}
    if currency and days and getattr(week, "name", None):
        from frappe.utils import getdate
        from tongjianyun.tongjianyun_supervision import supply_pricing
        pool = supply_pricing.candidates(
            week.company, currency, getdate(min(days)), getdate(max(days)), week.get("custom_tjy_canteen")
        )
        for (code, unit), offers in pool.items():
            if code not in items or items[code].stock_uom != unit:
                continue
            for day in days:
                rate = supply_pricing.select(offers, getdate(day))
                if rate:
                    result[day, code] = positive(rate.unit_rate)
    if not currency or not price_list or not frappe.has_permission("Item Price", "read"):
        return currency, result
    filters = {"buying": 1, "price_list": price_list, "currency": currency,
               "item_code": ["in", sorted(items)], "supplier": ["is", "not set"], "customer": ["is", "not set"]}
    if frappe.get_meta("Item Price").has_field("batch_no"):
        filters["batch_no"] = ["is", "not set"]
    rows = frappe.get_list("Item Price", filters=filters,
        fields=["item_code", "price_list_rate", "uom", "valid_from", "valid_upto"],
        order_by="valid_from desc, modified desc, name asc", limit_page_length=0)
    factors = conversion_rows(items.values())
    for row in rows:
        factor = positive(configured_conversion(items[row.item_code], row.uom, factors))
        rate = positive(row.price_list_rate)
        if not factor or not rate:
            continue
        for day in days:
            if (not row.valid_from or str(row.valid_from) <= day) and (not row.valid_upto or str(row.valid_upto) >= day):
                result.setdefault((day, row.item_code), rate / factor)
    return currency, result


def _lots(week, items):
    """Use the stock report's live chains, bounded by physical claims and reservations."""
    import frappe
    from frappe.utils import cint, getdate
    from tongjianyun.canteen_ops import common, inventory
    from tongjianyun.meal_stock_claims import build_claim_context, physical_pools

    site, warehouse = week.get("custom_tjy_canteen"), week.raw_material_warehouse
    report = "Tongjianyun Canteen Inventory Batches"
    if not (items and site and warehouse and frappe.has_permission(common.CANTEEN, "read", doc=site)
            and frappe.has_permission("Warehouse", "read", doc=warehouse)
            and frappe.has_permission("Stock Ledger Entry", "read") and frappe.has_permission("Bin", "read")
            and frappe.has_permission("Report", "read", doc=report) and frappe.get_doc("Report", report).is_permitted()):
        return None
    canteen = frappe.get_doc(common.CANTEEN, site)
    if canteen.company != week.company or canteen.raw_warehouse != warehouse:
        return None
    bins = {(row.item_code, warehouse): row for row in frappe.get_list("Bin",
        filters={"warehouse": warehouse, "item_code": ["in", sorted(items)]},
        fields=["item_code", "actual_qty", "reserved_qty", "reserved_qty_for_production",
                "reserved_qty_for_sub_contract", "reserved_qty_for_production_plan"], limit_page_length=0)}
    if not bins:
        return None
    today = getdate()
    codes = {code for code, _ in bins}
    balances, lots = inventory.lot_balances(inventory.live_movements(
        week.company, canteen=site, item_codes=codes, until=today))
    if not lots:
        return None
    claims = build_claim_context(week, codes, [warehouse])
    own, free, _ = physical_pools(claims, bins)
    policy = common.active_policy(site, today, required=False)
    warn = today + timedelta(days=cint(policy.stock_warning_days) if policy else 7)
    stock = defaultdict(list)
    for origin, lot in lots.items():
        qty = balances[warehouse, *origin]
        if qty > ZERO and getdate(lot.manufactured_on) <= today <= getdate(lot.expires_on):
            stock[lot.item_code].append((str(lot.expires_on), getdate(lot.expires_on) <= warn, qty))
    for code, batches in stock.items():
        key = (code, warehouse)
        # Leave the oldest quantities out first when claims cannot be linked to an individual lot.
        capacity = own[key] + free[key]
        available = []
        for expires, near, qty in sorted(batches, reverse=True):
            if capacity <= ZERO:
                break
            available.append((expires, near, min(capacity, qty)))
            capacity -= min(capacity, qty)
        stock[code] = sorted(available)
    return dict(stock)


def _optional(fn, *args):
    import frappe

    try:
        return fn(*args)
    except (frappe.ValidationError, frappe.PermissionError, frappe.DoesNotExistError):
        # Missing historic proof or access must not turn into zero cost or free inventory.
        frappe.clear_last_message()
        return None


def load(week, active_days, pool, options):
    from tongjianyun import meal_planning as planning
    from frappe.utils import cint, getdate

    rows = [r for r in week.meals if str(r.meal_date) in active_days]
    existing = _read_menu(week, rows)
    recipes = {d["bom"] for d in pool} | {d["bom"] for meal in (existing or {}).values() for d in meal if d["bom"]}
    materials, items, visible = _materials(week, recipes)
    currency, rates = _optional(_prices, week, items, active_days) or ("", {})
    counts = {f"{r.meal_date}|{r.meal_type}": cint(r.base_student_count) - cint(r.excluded_count) for r in rows}
    if not week.meals and active_days:
        population = _optional(planning._initial_population_snapshot, week, {getdate(d) for d in active_days})
        if population:
            counts = {f"{day}|{slot}": population["dates"][day]["total"] for day in active_days for slot in planning.SLOTS}
    return Evidence(options, existing, _optional(_previous, week), materials, items, rates, currency,
                    _optional(_lots, week, items), counts, visible)


class Evidence:
    def __init__(self, options, existing, previous, materials, items, rates, currency, stock, counts, visible):
        self.options, self.existing, self.previous = options, existing, previous
        self.materials, self.rates, self.currency = materials, rates, currency
        self.stock, self.counts, self.visible = stock, counts, visible
        self.labels = {code: row.item_name for code, row in items.items()}
        self.preferences = {key: {code for code, name in self.labels.items()
                                 if any(term in (name or "") for term in options[key])}
                            for key in ("seasonal", "local")}
        self.cache = {}
        self.mode = MODES[0][0]

    def basis(self, day, bom):
        if (day, bom) in self.cache:
            return self.cache[day, bom]
        quantities = self.materials.get(bom, {})
        cost = None
        if quantities and all((day, code) in self.rates for code in quantities):
            cost = sum(qty * self.rates[day, code] for code, qty in quantities.items())
        available, near = set(), set()
        for code in quantities:
            for expiry, expiring, qty in (self.stock or {}).get(code, ()):
                if expiry >= day and qty > ZERO:
                    available.add(code)
                    if expiring:
                        near.add(code)
        matches = {k: codes.intersection(quantities) for k, codes in self.preferences.items()}
        value = dict(cost=cost, near=near, available=available, **matches)
        self.cache[day, bom] = value
        return value

    def rank(self, day, part, dish, chosen, use, base):
        b = self.basis(day, dish["bom"])
        budget = self.options["budget"]
        prior = [self.basis(day, d.get("bom"))["cost"] for d in chosen] if budget else []
        known = b["cost"] is not None and None not in prior
        over = max(ZERO, sum(prior) + b["cost"] - budget) if budget and known else ZERO
        change = self.options["avoid"].get(part) == dish["bom"]
        repeat = (dish["item"] in (self.previous or ()), use[dish["label"]])
        supply = (-len(b["near"]), -len(b["seasonal"] | b["local"]), -len(b["available"]))
        economy = (not known, b["cost"] or ZERO)
        preference = (*repeat, *supply) if self.mode == "rotation" else (*supply, *economy, *repeat)
        return (change, max(0, base[0]), bool(budget and not known), over, *base, *preference)

    def reasons(self, day, dish):
        b = self.basis(day, dish["bom"])
        if self.previous and dish["item"] not in self.previous:
            yield "上周未排"
        for field, label in (("seasonal", "应季偏好"), ("local", "本地供应偏好"), ("near", "临期可核对")):
            if b[field]:
                yield label + " " + "、".join(sorted(self.labels[c] for c in b[field])[:2])
        if b["cost"] is not None:
            yield f'每人约 {b["cost"]:.2f} {self.currency}'

    def summary(self, cells, recipes):
        meals = dict(self.existing or {})
        for cell in cells:
            if cell["status"] == "可填入":
                meals[cell["key"]] = [part["selected"] for part in cell["dishes"]]
        if self.existing is None or not meals:
            return None
        usage, names = Counter(), {}
        totals, out, unpriced = Counter(), set(), set()
        missing, estimated, cost, over = False, False, ZERO, 0
        stock = {code: [list(row) for row in batches] for code, batches in (self.stock or {}).items()}
        near, codes, preferred = set(), set(), set()
        complete, counted = True, True
        for key, dishes in sorted(meals.items()):
            day = key.split("|")[0]
            usage.update(sorted({d["item"] for d in dishes}))
            names.update({d["item"]: d.get("label") or d.get("name") for d in dishes})
            boms = [d["bom"] for d in dishes]
            if all(recipes.get(b) for b in boms):
                lines = [r for b in boms for r in recipes[b]]
                estimated |= any({"energy", "protein"}.intersection(r.get("estimated", ())) for r in lines)
                metrics = summarize(lines)
                for field in ("energy", "protein"):
                    if metrics[field]["covered"] == len(lines):
                        totals[field] += metrics[field]["value"]
                        totals[field + "_count"] += 1
            costs = [self.basis(day, b)["cost"] for b in boms]
            if None in costs:
                missing = True
            else:
                cost += sum(costs)
                if self.options["budget"] and sum(costs) > self.options["budget"]:
                    over += 1
            for bom in boms:
                if bom not in self.materials:
                    complete = False
                for code, qty in self.materials.get(bom, {}).items():
                    codes.add(code)
                    if (day, code) not in self.rates:
                        unpriced.add(code)
                    if any(code in pref for pref in self.preferences.values()):
                        preferred.add(code)
                    count = self.counts.get(key)
                    if not count or count <= 0:
                        counted = False
                        continue
                    remaining = qty * count
                    for lot in stock.get(code, ()):
                        if lot[0] < day or lot[2] <= ZERO or remaining <= ZERO:
                            continue
                        used = min(lot[2], remaining)
                        lot[2] -= used
                        remaining -= used
                        if lot[1]:
                            near.add(code)
                    if remaining > ZERO:
                        out.add(code)
        n = len(meals)
        overlap = usage.keys() & self.previous if self.previous is not None else None
        repeated = [key for key, count in usage.most_common() if count > 1]
        stock_known = self.stock is not None and complete and counted
        return dict(meals=n, repeated=len(repeated), repeats=[names[k] for k in repeated[:6]],
                    overlap=len(overlap) if overlap is not None else None,
                    shared=sorted(names[k] for k in overlap)[:6] if overlap else [],
                    energy=round(float(totals["energy"] / n), 1) if totals["energy_count"] == n else None,
                    protein=round(float(totals["protein"] / n), 2) if totals["protein_count"] == n else None,
                    estimated=estimated, currency=self.currency, cost=None if missing else round(float(cost / n), 2),
                    over=None if missing or not self.options["budget"] else over,
                    ingredients=len(codes) if complete else None,
                    unpriced=sorted(self.labels[c] for c in unpriced)[:6],
                    preferred=sorted(self.labels[c] for c in preferred)[:6],
                    shortage=len(out) if stock_known else None,
                    needed=sorted(self.labels[c] for c in out)[:6] if stock_known else [],
                    near=sorted(self.labels[c] for c in near)[:6] if stock_known else [])
