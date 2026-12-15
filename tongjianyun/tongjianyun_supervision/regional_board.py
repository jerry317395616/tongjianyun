"""Read-only cross-school aggregates. No raw User, Student or GL records leave this module."""
from collections import defaultdict
from datetime import date, timedelta

import frappe
from frappe.utils import getdate, today

from tongjianyun import business_roles, meal_ledger, meal_population
from tongjianyun.canteen_ops import common as c

PUBLIC = "Tongjianyun Meal Publication"
OUTSIDE = "Tongjianyun Meal Delivery Handover"
WEEKLY = "Tongjianyun Weekly Meal Service"


def _rows(dt, filters, fields):
    # Regulators are deliberately not given general list/read permission on the
    # source DocTypes. All roots come from _scope, all descendants from those roots.
    return frappe.get_all(dt, filters=filters, fields=fields.split(), order_by="name asc", limit_page_length=0)


def _inside(names):
    return ("in", sorted(names))


def _scope():
    user = frappe.session.user
    if user == "Administrator":
        return "系统管理员", None
    if business_roles.is_app_admin(user):
        c.permission(frappe.db.exists("User", {"name": user, "enabled": 1, "user_type": "System User"})
                     and frappe.db.exists("Role", {"name": business_roles.ADMIN, "disabled": 0}))
        return business_roles.ADMIN, None
    role = business_roles.supervision_role(frappe.get_roles(user))
    c.permission(user != "Guest" and role and frappe.db.exists(
        "User", {"name": user, "enabled": 1, "user_type": "System User"}
    ) and frappe.db.exists("Role", {"name": role, "disabled": 0}), "请使用独立的区域监管账号。")
    # Only explicit all-document grants. Never expand descendants or interpret
    # a missing permission as unrestricted access. Mixed scopes are ambiguous.
    grants = _rows("User Permission", {"user": user}, "allow for_value apply_to_all_doctypes applicable_for")
    c.permission(all(g.allow == "Company" and g.apply_to_all_doctypes and not g.applicable_for for g in grants),
                 "监管账号仅支持按园所直接授权，请系统管理员核对用户权限。")
    return role, {g.for_value for g in grants if g.for_value}


def _period(start, end, now):
    monday = now - timedelta(days=now.weekday())
    if not start and not end:
        return monday, monday + timedelta(days=6)
    try:
        first, last = date.fromisoformat(start), date.fromisoformat(end)
    except (TypeError, ValueError):
        frappe.throw("请选择完整的起止日期。")
    c.require(0 <= (last - first).days <= 92, "请选择不超过 93 天的有效日期范围。")
    return first, last


def _schools(role, allowed):
    if allowed is not None and not allowed:
        return {}, {}
    filters = {"is_group": 0}
    if allowed is not None:
        filters["name"] = _inside(allowed)
    schools = {r.name: dict(name=r.name, currency=r.default_currency, students=None, sites=[],
                            purchases=[], prices=[], finance=None) for r in _rows("Company", filters, "name default_currency")}
    sites = {}
    if schools:
        for row in _rows(c.CANTEEN, {"company": _inside(schools), "disabled": 0},
                         "name company canteen_name service_mode region district raw_warehouse kitchen_warehouse"):
            site = dict(title=row.canteen_name or row.name, city=row.region or "", district=row.district or "",
                        external=row.service_mode == "园外供餐", menus=0, approved=0, published=0, orders=0,
                        drafts=0, received=0, due=0, on_time=0, inspected=0, accepted=0, rejected=0,
                        overdue=0, expected=0, closed=0, actual=None, meals=0, sampled=0, checks=0, findings=[],
                        nutrition=[], notes=[], missing=0, today_count=None, stock_only=0, food_cost=None)
            schools[row.company]["sites"].append(site)
            sites[row.name] = (row, site)
    # District names alone need not be unique nationwide. Refuse ambiguous
    # geographical assignments rather than returning a partial city total.
    if role in business_roles.SUPERVISION_ROLES[:2] and schools:
        areas = {(s["city"], s["district"] if role == "区县监管员" else "") for school in schools.values()
                 for s in school["sites"]}
        c.permission(len(areas) == 1 and all(s["sites"] for s in schools.values())
                     and all(city and (district or role == "市级监管员") for city, district in areas),
                     "所授权学校的市或区县未填写完整或跨辖区，请系统管理员核对食堂档案和授权范围。")
    return schools, sites


def _enrollment(schools, now):
    if not all(frappe.db.exists("DocType", dt) for dt in ("Student", "Student Batch Name")):
        return
    field = meal_population.STUDENT_BATCH_FIELD
    if not frappe.get_meta("Student").has_field(field):
        return
    groups = {r.name: r.company for r in _rows("Student Batch Name", {"company": _inside(schools), "disabled": 0},
                                               "name company start_date end_date")
              if (not r.start_date or getdate(r.start_date) <= now) and (not r.end_date or getdate(r.end_date) >= now)}
    if not groups:
        return
    for company in set(groups.values()):
        schools[company]["students"] = 0
    for student in _rows("Student", {field: _inside(groups), "enabled": 1, "alumni": 0},
                         f"{field} enabled alumni docstatus joining_date date_of_leaving"):
        if meal_population._active(student, now):
            schools[groups[student[field]]]["students"] += 1


def _finance(schools, sites, first, last):
    policies = defaultdict(list)
    for p in _rows(c.POLICY, {"company": _inside(schools), "canteen": _inside(sites), "docstatus": 1,
                              "from_date": ("<=", last), "to_date": (">=", first)},
                   "company canteen cost_center from_date to_date"):
        if p.cost_center and sites[p.canteen][0].company == p.company:
            policies[p.company, p.cost_center].append((getdate(p.from_date), getdate(p.to_date)))
    if not policies:
        return
    roots = {(a.company, a.name): a.root_type for a in _rows("Account", {"company": _inside(schools),
             "root_type": ("in", ["Income", "Expense"]), "is_group": 0}, "company name root_type")}
    if not roots:
        return
    rows = _rows("GL Entry", {"company": _inside(schools), "cost_center": _inside({k[1] for k in policies}),
                 "is_cancelled": 0, "posting_date": ("between", [first, last]), "account": _inside({k[1] for k in roots})},
                 "company posting_date cost_center account debit credit")
    for row in rows:
        root = roots.get((row.company, row.account))
        if not root or not any(a <= getdate(row.posting_date) <= b for a, b in policies[row.company, row.cost_center]):
            continue
        school = schools[row.company]
        if school["finance"] is None:
            school["finance"] = dict(income=c.ZERO, expense=c.ZERO)
        debit = c.decimal(row.debit) - c.decimal(row.credit)
        if root == "Income":
            school["finance"]["income"] -= debit
        else:
            school["finance"]["expense"] += debit


def _site(sites, row):
    pair = sites.get(row.canteen)
    if pair and pair[0].company == row.company:
        return pair[1]
    return None


def _activity(sites, scope, span, now):
    for row in _rows("Tongjianyun Meal Safety Check", dict(scope, service_date=span, docstatus=1), "company canteen"):
        if site := _site(sites, row):
            site["checks"] += 1
    for row in _rows(c.FINDING, dict(scope, progress=("!=", "已销项"), docstatus=("<", 2)),
                     "company canteen category progress due_date"):
        if site := _site(sites, row):
            site["findings"].append(dict(category=row.category, status=row.progress, due=row.due_date,
                                         late=bool(row.due_date and getdate(row.due_date) < now)))
    week_range = ("between", [span[1][0] - timedelta(days=span[1][0].weekday()), span[1][1]])
    for row in _rows(WEEKLY, dict(scope, week_start=week_range, docstatus=("<", 2)), "company canteen stock_route"):
        if (site := _site(sites, row)) and row.stock_route == "全周已备齐":
            site["stock_only"] += 1


def _service(site, when, people, now, sampled):
    site["actual"] = (site["actual"] or 0) + people
    if when == now and people:
        site["today_count"] = (site["today_count"] or 0) + people
    if people:
        site["meals"] += 1
        site["sampled"] += int(sampled)


def _external(sites, scope, span, now, samples):
    handovers = _rows(OUTSIDE, dict(scope, service_date=span, docstatus=1),
                      "company canteen name result served_at service_date portions meal_type")
    for row in handovers:
        site = _site(sites, row)
        if not site or not site["external"]:
            continue
        site["expected"] += 1
        if row.result == "接收" and row.served_at:
            site["closed"] += 1
            _service(site, getdate(row.service_date), row.portions, now,
                     (row.canteen, row.name, str(row.service_date), row.meal_type) in samples)
        else:
            site["missing"] += 1


def _nutrition(week, meals, expected):
    """Compare frozen per-child recipe quantities against the approved standard.
    Count whole menu weeks, never mix current ingredient profiles into prior weeks.
    """
    from tongjianyun import preschool_nutrition as preschool, recipe_nutrition, weekly_menu_checks

    ref = (frappe.parse_json(week.population_snapshot) or {}).get(preschool.SNAPSHOT)
    if not ref or not ref.get("standard"):
        return None
    fixed = frappe.parse_json(week.get(recipe_nutrition.SNAPSHOT)) or {}
    plans = {m.production_plan: m for m in meals if m.meal_type in expected.get(str(m.meal_date), [])
             and m.production_plan and m.planned_headcount}
    if not plans:
        return None
    valid = {r.name for r in _rows("Production Plan", {"name": _inside(plans), "company": week.company,
             "custom_meal_week": week.name, "docstatus": 1}, "name custom_meal_date custom_meal_type")
             if str(r.custom_meal_date) == str(plans[r.name].meal_date) and r.custom_meal_type == plans[r.name].meal_type}
    if valid != set(plans):
        return None
    changed = {r.replacement_plan: frappe.parse_json(r.get(recipe_nutrition.SNAPSHOT)) or {}
               for r in _rows("Meal Plan Adjustment", {"meal_week": week.name, "docstatus": 1},
                              "replacement_plan " + recipe_nutrition.SNAPSHOT)}
    details, seen = [], set()
    for item in _rows("Production Plan Item", {"parenttype": "Production Plan", "parentfield": "po_items",
                     "parent": _inside(plans)}, "parent bom_no"):
        meal = plans[item.parent]
        lines = changed.get(item.parent, fixed).get(item.bom_no)
        if not lines:
            return None
        seen.add(item.parent)
        details.extend(dict(meal_date=meal.meal_date, meal_type=meal.meal_type, plan_name=item.parent,
                            bom_no=item.bom_no, ingredient_code=line["code"], uom=line["unit"],
                            per_child_qty=line["gross"]) for line in lines)
    if seen != valid:
        return None
    totals = recipe_nutrition.weekly_totals(details, sorted(expected), fixed, changed)
    standard = ref["standard"]
    if standard.get("template"):
        if not set(expected) <= set(ref["roster"]):
            return None
        result = preschool.evaluate(totals, expected, ref["roster"], standard["mode"])
    else:
        result = weekly_menu_checks._compliance(totals, standard, expected)
    return result["week"]["rate"]

def _costs(sites, entries):
    # Only posted consumption referenced by verified kitchen closes, never
    # procurement totals divided by meals. Omit the metric for incomplete books.
    names = {name for vouchers in entries.values() for name in vouchers}
    ledger = defaultdict(dict)
    if names:
        rows = _rows("Stock Ledger Entry", {"voucher_type": "Stock Entry", "is_cancelled": 0,
                     "voucher_no": _inside(names), "company": _inside({s.company for s, _ in sites.values()})},
                     "company warehouse voucher_no stock_value_difference")
        for r in rows:
            values = ledger[r.company, r.warehouse]
            values[r.voucher_no] = values.get(r.voucher_no, c.ZERO) - c.decimal(r.stock_value_difference)
    for key, vouchers in entries.items():
        info, site = sites[key]
        values = ledger[info.company, info.kitchen_warehouse]
        if vouchers <= values.keys():
            site["food_cost"] = sum((values[name] for name in vouchers), c.ZERO)


def _menus(sites, scope, span, now):
    from tongjianyun import meal_adjustments, weekly_menu_checks

    first, last = span[1]
    weeks = {}
    entries = defaultdict(set)
    samples = {(r.canteen, r.meal_day or r.external_handover, str(r.meal_date), r.meal_type)
               for r in _rows(c.SAMPLE, dict(scope, meal_date=span, docstatus=1),
                              "company canteen meal_date meal_day external_handover meal_type") if _site(sites, r)}
    _external(sites, scope, span, now, samples)
    week_range = ("between", [first - timedelta(days=first.weekday()), last])
    for row in _rows(PUBLIC, dict(scope, week_start=week_range, docstatus=1), "company canteen"):
        if site := _site(sites, row):
            site["published"] += 1
    filters = {"company": scope["company"], "week_start": week_range, "docstatus": ("<", 2)}
    days = defaultdict(list)
    for day in _rows(c.DAY, {"company": scope["company"], "meal_date": span, "docstatus": 1},
                     "name company meal_week meal_date execution_snapshot source_warehouse kitchen_warehouse"):
        days[day.meal_week].append(day)
    for row in _rows(c.WEEK, filters, "company name docstatus custom_tjy_canteen raw_material_warehouse kitchen_warehouse"):
        key = _menu_site(row, sites)
        if not key:
            continue
        info, site = sites[key]
        site["menus"] += 1
        if not row.docstatus:
            continue
        site["approved"] += 1
        weeks[row.name] = key
        week = frappe.get_doc(c.WEEK, row.name)
        try:
            meals = meal_adjustments._effective_meals_from_doc(week)
            expected = weekly_menu_checks._expected(week, {(str(m.meal_date), m.meal_type): m for m in meals})
        except (frappe.ValidationError, KeyError, TypeError, ValueError):
            site["notes"].append(f"{week.week_start} 周食谱数据待核对")
            continue
        try:
            rate = _nutrition(week, meals, expected)
            if rate is not None:
                site["nutrition"].append(rate)
        except (frappe.ValidationError, KeyError, TypeError, ValueError):
            site["notes"].append(f"{week.week_start} 营养快照待核对")
        due = {getdate(day) for day, slots in expected.items() if slots and first <= getdate(day) <= min(last, now)}
        site["expected"] += len(due)
        closed = set()
        frozen = meal_ledger._week_proof(week, effective_meals=meals)
        for day in days[row.name]:
            when = getdate(day.meal_date)
            if (day.company != row.company or day.source_warehouse != info.raw_warehouse
                    or day.kitchen_warehouse != info.kitchen_warehouse or when not in due or when in closed):
                continue
            proof = meal_ledger._day_proof(day, frozen)
            if not proof or (week.kitchen_reconciled and not frozen):
                site["notes"].append(f"{when} 日结依据待核对")
                continue
            closed.add(when)
            entries[key].update(r["name"] for r in proof["stock_entries"] if r["action"] == "耗用")
            for m in proof["actual_meals"]:
                _service(site, when, m["actual_headcount"], now, (key, day.name, str(when), m["meal_type"]) in samples)
        site["closed"] += len(closed)
        site["missing"] += sum(d < now for d in due - closed)
    _costs(sites, entries)
    return weeks


def _menu_site(row, sites):
    if row.custom_tjy_canteen:
        target = sites.get(row.custom_tjy_canteen)
        return row.custom_tjy_canteen if target and target[0].company == row.company else None
    matches = [key for key, (info, _) in sites.items() if info.company == row.company
               and info.raw_warehouse and info.raw_warehouse == row.raw_material_warehouse
               and (not row.kitchen_warehouse or row.kitchen_warehouse == info.kitchen_warehouse)]
    return matches[0] if len(matches) == 1 else None


def _orders(schools, sites, scope, span, weeks, now):
    fields = ("name company supplier supplier_name custom_meal_week docstatus transaction_date base_grand_total "
              "per_received status schedule_date custom_meal_quote_snapshot")
    base = dict(company=scope["company"], docstatus=("<", 2))
    # Transactions, meal weeks and delivery schedules can fall in different periods.
    orders = {r.name: r for r in _rows("Purchase Order", dict(base, transaction_date=span,
              custom_meal_week=("is", "set")), fields)}
    if weeks:
        orders.update({r.name: r for r in _rows("Purchase Order", dict(base, custom_meal_week=_inside(weeks)), fields)})
    batches = _rows(c.DELIVERY, dict(scope, docstatus=1, expected_on=span),
                    "name purchase_order company canteen expected_on progress progress_at supplier")
    extra = {b.purchase_order for b in batches if b.purchase_order} - orders.keys()
    if extra:
        orders.update({r.name: r for r in _rows("Purchase Order", dict(base, name=_inside(extra)), fields)})
    outside = {r.custom_meal_week for r in orders.values() if r.custom_meal_week} - weeks.keys()
    lookup = dict(weeks)
    if outside:
        for w in _rows(c.WEEK, dict(company=scope["company"], name=_inside(outside), docstatus=1),
                       "name company custom_tjy_canteen raw_material_warehouse kitchen_warehouse"):
            lookup[w.name] = _menu_site(w, sites)
    eligible, purchases = {}, {}
    first, last = span[1]
    for order in orders.values():
        key = lookup.get(order.custom_meal_week)
        if not key or sites[key][0].company != order.company:
            continue
        site = sites[key][1]
        if not order.docstatus:
            site["drafts"] += 1
            continue
        eligible[order.name] = (order, key)
        site["orders"] += 1
        complete = (order.per_received or 0) >= 100
        site["received"] += int(complete)
        if (not complete and order.status not in {"Closed", "Completed"} and order.schedule_date
                and getdate(order.schedule_date) <= min(last, now)):
            site["notes"].append(f"采购订单 {order.name} 尚未收齐，预计到货 {order.schedule_date}")
        if first <= getdate(order.transaction_date) <= last:
            try:
                snapshot = frappe.parse_json(order.custom_meal_quote_snapshot) or {}
            except ValueError:
                snapshot = {}
            purchases[order.name] = dict(date=order.transaction_date, supplier=order.supplier_name or order.supplier,
                                         code=order.supplier, amount=order.base_grand_total, confirmed=bool(
                                             isinstance(snapshot, dict) and snapshot.get("confirmed") is True),
                                         inquiry=False)
            schools[order.company]["purchases"].append(purchases[order.name])
    _deliveries(sites, scope, eligible, batches, now)
    if purchases:
        _prices(schools, eligible, purchases)


def _prices(schools, eligible, purchases):
    lines = _rows("Purchase Order Item", {"parenttype": "Purchase Order", "parentfield": "items",
                  "parent": _inside(purchases)}, "parent item_code item_name stock_uom stock_qty base_net_rate "
                  "conversion_factor supplier_quotation material_request_item returned_qty is_free_item")
    # Count inquiries only when the order line is linked to an actual RFQ.
    requests = {r.material_request_item for r in lines if r.material_request_item}
    rfqs = _rows("Request for Quotation Item", {"parenttype": "Request for Quotation",
                 "material_request_item": _inside(requests), "docstatus": 1},
                 "parent material_request_item item_code") if requests else []
    sources = {r.parent for r in rfqs}
    companies = {r.name: r.company for r in _rows("Request for Quotation", {"name": _inside(sources),
                 "company": _inside(schools), "docstatus": 1}, "name company")} if sources else {}
    linked = {(companies[r.parent], r.material_request_item, r.item_code) for r in rfqs if r.parent in companies}
    buckets = {}
    for r in lines:
        order, _ = eligible[r.parent]
        if (order.company, r.material_request_item, r.item_code) in linked:
            purchases[r.parent]["inquiry"] = True
        if r.returned_qty:
            purchases[r.parent]["returned"] = True
        qty, factor = c.decimal(r.stock_qty), c.decimal(r.conversion_factor)
        if not r.item_code or not r.stock_uom or qty <= 0 or factor <= 0 or r.is_free_item or not r.base_net_rate:
            continue
        k = (order.company, r.item_code, r.stock_uom)
        bucket = buckets.setdefault(k, dict(code=r.item_code, title=r.item_name or r.item_code, unit=r.stock_uom,
                                            qty=c.ZERO, value=c.ZERO))
        bucket["qty"] += qty
        bucket["value"] += qty * c.decimal(r.base_net_rate) / factor
    for (company, _, _), row in buckets.items():
        schools[company]["prices"].append(row)


def _deliveries(sites, scope, eligible, batches, now):
    valid = {}
    for b in batches:
        site = _site(sites, b)
        if not site or b.purchase_order not in eligible:
            continue
        order, key = eligible[b.purchase_order]
        if key != b.canteen or order.supplier != b.supplier:
            continue
        if b.progress == "拒接":
            site["rejected"] += 1
        elif getdate(b.expected_on) <= now:
            valid[b.name] = b
            site["due"] += 1
    if not valid:
        return
    receipts = {r.name: r for r in _rows(c.RECEIVING, dict(scope, delivery=_inside(valid), docstatus=1),
                "name delivery company canteen supplier arrived_at received_at")
                if (r.company, r.canteen, r.supplier) == (valid[r.delivery].company, valid[r.delivery].canteen,
                                                          valid[r.delivery].supplier)}
    checks = defaultdict(list)
    if receipts:
        for row in _rows("Tongjianyun Canteen Receiving Item", {"parenttype": c.RECEIVING, "parent": _inside(receipts)},
                         "parent accepted_qty rejected_qty expected_qty"):
            checks[row.parent].append(row)
    by_batch = defaultdict(list)
    for receipt in receipts.values():
        by_batch[receipt.delivery].append(receipt)
    for name, b in valid.items():
        site = sites[b.canteen][1]
        arrivals = [getdate(r.arrived_at) for r in by_batch[name] if r.arrived_at]
        if not arrivals and b.progress == "到货" and b.progress_at:
            arrivals.append(getdate(b.progress_at))
        site["on_time"] += int(bool(arrivals and min(arrivals) <= getdate(b.expected_on)))
        if not arrivals and getdate(b.expected_on) < now:
            site["overdue"] += 1
        lines = [line for r in by_batch[name] for line in checks[r.name]]
        if lines:
            site["inspected"] += 1
            site["accepted"] += int(all(not line.rejected_qty and line.accepted_qty
                                        and line.accepted_qty >= line.expected_qty for line in lines))


@frappe.whitelist(methods=["GET"])
def board(start=None, end=None):
    role, allowed = _scope()
    now = getdate(today())
    first, last = _period(start, end, now)
    schools, sites = _schools(role, allowed)
    if schools:
        _enrollment(schools, now)
    if sites:
        scope = dict(company=_inside(schools), canteen=_inside(sites))
        span = ("between", [first, last])
        _activity(sites, scope, span, now)
        weeks = _menus(sites, scope, span, now)
        _orders(schools, sites, scope, span, weeks, now)
        _finance(schools, sites, first, last)
    return dict(role=role, today=now, start=first, end=last, schools=list(schools.values()))
