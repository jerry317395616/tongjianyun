"""Seven-day, read-only supply outlook. Only explicit POSTs can create native drafts."""
import hashlib
import json
from collections import defaultdict
from datetime import timedelta

import frappe
from frappe.utils import getdate

from tongjianyun import business_roles, meal_kitchen, meal_procurement as procurement
from tongjianyun.business_admin import allowed_companies
from tongjianyun.canteen_ops import common as c, home_tasks, inventory, purchasing, service_flow, supply_scores, supplier_progress
from tongjianyun.canteen_ops.service_calendar import effective_dates, online_dates
from tongjianyun.canteen_ops.task_menus import WeekMenus
from tongjianyun.canteen_ops.week_preparation import _buyer

DAY = timedelta(days=1)
ZERO = c.ZERO
CHANGED = "供餐、库存或采购记录已更新，请刷新后重新核对草稿。"


def is_allowed():
    user = frappe.session.user
    if user == "Administrator":
        return True
    roles = c.roles()
    return (user != "Guest" and business_roles.SUPPLIER not in roles
            and bool(roles.intersection((*business_roles.ADMIN_ROLES, business_roles.BUYER, business_roles.STOCK)))
            and bool(frappe.db.exists("User", {"name": user, "enabled": 1, "user_type": "System User"}))
            and frappe.has_permission(c.CANTEEN, "read") and frappe.has_permission(c.WEEK, "read"))


def _scope(canteen, date):
    c.permission(is_allowed())
    site = service_flow.site_for_user(canteen)
    if frappe.session.user != "Administrator":
        sites = c.allowed_values(c.CANTEEN)
        c.permission(site.company in allowed_companies() and (not sites or site.name in sites))
    c.require(site.service_mode != "园外供餐", "园外供餐请在成品交接中核对配送。")
    start = getdate(date or getdate())
    c.require(start and 1 < start.year < 9999, "请选择有效的预测开始日期。")
    return site, start, start + 6 * DAY


def _weeks(site, start, end, *, lock=False):
    mondays = sorted({service_flow.monday_of(day) for day in (start, end)})
    menus = WeekMenus(site.company, mondays, lock=lock)
    for monday in mondays:
        match, _ = menus.match(site.name, monday)
        if not match or match.docstatus != 1 or not frappe.has_permission(c.WEEK, "read", doc=match.name):
            continue
        week = c.linked(c.WEEK, match.name, lock=lock)
        c.permission(week.company == site.company and week.docstatus == 1
                     and week.raw_material_warehouse == site.raw_warehouse
                     and service_flow._menu_scope(week) == (site.name, monday))
        yield week


def _fingerprint(site, *basis):
    payload = [frappe.session.user, site.company, site.name, *basis]
    return hashlib.sha256(json.dumps(payload, default=str, sort_keys=True, allow_nan=False).encode()).hexdigest()


def _demand(week, today, end, days):
    # Closed days no longer consume the current ledger. Retain earlier open days
    # before the selected window so later meals cannot spend their stock again.
    records = frappe.get_all(c.DAY, filters=dict(company=week.company, meal_week=week.name, docstatus=("<", 2)),
                             fields=["name", "meal_date", "docstatus"])
    closed = {getdate(row.meal_date) for row in records if row.docstatus == 1}
    planned = online_dates(week, effective_dates(week))
    scoped = procurement._may_read_meal_sources(week)
    result = {}
    for day, info in days.items():
        if service_flow.monday_of(day) == getdate(week.week_start):
            info["status"] = ("已日结" if day in closed else "已过期" if day < today else
                              "待备料" if day in planned else "无线上供餐")
    for day in sorted(planned - closed):
        if today <= day <= end:
            result[day] = meal_kitchen._effective_day(week, day, check_plan_read=not scoped)[1]
    return result, {row.name: getdate(row.meal_date) for row in records if not row.docstatus}


def _issued(site, week, open_days, moves):
    prepared = defaultdict(lambda: ZERO)
    if not open_days:
        return prepared
    entries = frappe.get_all("Stock Entry", filters=dict(company=site.company, custom_meal_week=week.name,
                             custom_meal_kitchen_day=("in", list(open_days)), docstatus=1),
                             fields=["name", "custom_meal_kitchen_day", "custom_meal_action"])
    by_name = {e.name: e for e in entries}
    for move in moves:
        entry = by_name.get(move.source) if move.source_type == inventory.STOCK else None
        if not entry:
            continue
        day = open_days[entry.custom_meal_kitchen_day]
        if not getdate(move.manufactured_on) <= day <= getdate(move.expires_on):
            continue
        if entry.custom_meal_action == "领用" and move.to_warehouse == site.kitchen_warehouse:
            prepared[day, move.item_code] += c.decimal(move.quantity)
        elif entry.custom_meal_action in ("损耗", "退料") and move.from_warehouse == site.kitchen_warehouse:
            prepared[day, move.item_code] -= c.decimal(move.quantity)
    return prepared


def _commitments(site, context, today):
    # Only match the original order line. Its conversion factor converts the delivery UOM to stock UOM.
    sources = {i.name: i for i in context["purchase_orders"] if i.purchase_order}
    promised = defaultdict(list)
    if not sources or not frappe.has_permission(c.DELIVERY, "read"):
        return promised
    scope = dict(company=site.company, canteen=site.name, docstatus=("<", 2),
                 purchase_order=("in", sorted({i.purchase_order for i in sources.values()})),
                 expected_on=(">=", today), progress=("in", supplier_progress.STAGES))
    visible = [b for b in home_tasks.visible(c.DELIVERY, scope, ["name", "purchase_order", "expected_on", "progress"])
               if frappe.has_permission(c.DELIVERY, "read", doc=b.name)]
    recorded = home_tasks.deliveries_with_receipts(site, [b.name for b in visible], 1)
    batches = {b.name: b for b in visible if b.name not in recorded}
    lines = supplier_progress._children(c.DELIVERY, list(batches.values()), ["order_item", "item_code", "quantity"])
    for name, items in lines.items():
        batch = batches[name]
        for line in items:
            row = sources.get(line.order_item)
            if not row or batch.purchase_order != row.purchase_order or row.item_code != line.item_code:
                continue
            qty = c.decimal(line.quantity) * c.decimal(row.conversion_factor or 1)
            if qty > 0:
                promised[row.name].append(dict(date=getdate(batch.expected_on), qty=qty, status=batch.progress))
    for values in promised.values():
        values.sort(key=lambda d: (d["date"], -supplier_progress.STAGES.index(d["status"])))
    return promised


def _incoming(pool, commitments, need, day):
    # The original PO allocation remains authoritative. Shipment evidence only describes that allocation.
    before = [s["qty"] for s in pool]
    expected = procurement._take(pool, need, day)
    amounts = defaultdict(lambda: ZERO)
    for original, order in zip(before, pool):
        used = original - order["qty"]
        for batch in commitments.get(order["source"], []):
            if used <= ZERO:
                break
            if batch["date"] > day:
                continue
            take = min(batch["qty"], used)
            amounts[batch["status"]] += take
            batch["qty"] -= take
            used -= take
    confirmed = sum(amounts.values(), ZERO)
    return expected, dict(confirmed=float(confirmed), unconfirmed=float(expected - confirmed),
                          transit=float(amounts["配送"]), arrived=float(amounts["到货"]))


def _allocate(week, needs, prepared, stock, context, today, notes):
    """Allocate each unit once, with the same verified PO/MR pools as native procurement."""
    warehouse = week.raw_material_warehouse
    # Do not exclude week.material_request here. The native *creation* preview excludes
    # it when rebuilding the signed basis. This live forecast must count its open balance.
    physical, orders, requests = procurement._prepare_supply(context, today, [], exclude_request=None)
    own = context.get("own_stock_remaining", {})
    if (context.get("claims") or {}).get("advance"):
        notes.append("提前采购不预支旧周结余。")
    for key in physical:
        physical[key] = max(own.get(key, ZERO), physical[key] - stock["free_used"][key])
    precision = procurement._quantity_precision()
    surplus = defaultdict(lambda: ZERO)
    result = []
    for day, lines in sorted(needs.items()):
        for line in lines:
            code = line["item_code"]
            key = (code, warehouse)
            item = context["items"][code]
            required = c.decimal(line["planned_qty"])
            issued = min(required, max(ZERO, prepared[day, code]))
            budget = min(required - issued, physical.get(key, ZERO))
            _, unused = inventory.allocate(stock["balances"], stock["lots"], warehouse, code, budget,
                                           day, allowed=stock["eligible"])
            used = budget - unused
            owned = min(used, own.get(key, ZERO))
            own[key] = own.get(key, ZERO) - owned
            stock["free_used"][key] += used - owned
            physical[key] = physical.get(key, ZERO) - used
            need = required - issued - used
            expected, status = _incoming(orders[key], context.get("commitments", {}), need, day)
            requested = procurement._take(requests[key], need - expected, day)
            # An unopened suggestion is not supply. Rounding surplus offsets later
            # suggested purchases, but never hides a real uncovered requirement.
            shortage = need - expected - requested
            if shortage <= inventory.EPSILON:
                shortage = ZERO
            carried = min(shortage, surplus[key])
            surplus[key] -= carried
            net = shortage - carried
            uom, factor = procurement._conversion(item)
            quantity = None
            if factor:
                quantity = procurement._purchase_quantity(net, factor, precision, context["whole_uoms"].get(uom))
                surplus[key] += quantity * factor - net
            result.append(dict(date=str(day), item_code=code, item_name=item.item_name or code, uom=line["stock_uom"],
                               required=float(required), available=float(issued + used), issued=float(issued),
                               expected=float(expected), requested=float(requested), surplus=float(carried),
                               shortage=float(shortage), purchase_qty=float(quantity) if quantity is not None else None,
                               purchase_uom=uom, review=not factor, **status))
    return result


def _forecast(site, weeks, start, end, today, days, notes):
    plans, codes = [], set()
    for week in weeks:
        needs, open_days = _demand(week, today, end, days)
        ingredients = {line["item_code"] for items in needs.values() for line in items}
        if ingredients:
            plans.append((week, needs, open_days, ingredients))
            codes.update(ingredients)
    if not codes:
        return []
    moves = inventory.live_movements(site.company, canteen=site.name, item_codes=sorted(codes), until=today)
    balances, lots = inventory.lot_balances(moves)
    # Share remaining lot balances across both calendar weeks, including unclaimed stock.
    eligible = {(m.lot_key, m.receiving) for m in moves if m.source_type == inventory.RECEIPT
                and m.to_warehouse == site.raw_warehouse and getdate(m.posting_date) <= today}
    stock = dict(balances=balances, lots=lots, eligible=eligible, free_used=defaultdict(lambda: ZERO))
    rows = []
    for week, needs, open_days, ingredients in plans:
        sources = [{"native": dict(item_code=code, warehouse=site.raw_warehouse)} for code in sorted(ingredients)]
        context = procurement._load_context(week, sources)
        context["commitments"] = _commitments(site, context, today)
        prepared = _issued(site, week, open_days, moves)
        rows.extend(_allocate(week, needs, prepared, stock, context, today, notes))
    return [row for row in rows if row["date"] >= str(start)]


def _draft(site, week, today):
    draft = dict(week=week.name, start=str(week.week_start), end=str(week.week_end), items=[], lines=0,
                 existing=None, can_create=False, fingerprint=None, reason="")
    if week.material_request:
        if (frappe.db.exists(purchasing.REQUEST, dict(name=week.material_request, company=site.company,
                                                     material_request_type="Purchase", docstatus=("<", 2)))
                and frappe.has_permission(purchasing.REQUEST, "read", doc=week.material_request)):
            draft["existing"] = week.material_request
        draft["reason"] = "本周已关联采购申请，请核对原单及未下单余量。"
    elif not week.stock_reviewed or week.kitchen_reconciled or getdate(week.week_end) < today:
        draft["reason"] = "仅可为已核对库存、尚未核销且有未过期需求的供餐周创建申请。"
    elif not _buyer(site.company):
        draft["reason"] = "请由有权限的采购经办人核对整周采购申请。"
    elif frappe.db.exists("Meal Plan Adjustment", dict(meal_week=week.name, docstatus=1)):
        draft["reason"] = "本周存在单餐变更，请先核对变更单及其补购申请。"
    else:
        preview = procurement.get_procurement_preview(week.name)
        items = [dict(date=str(row["meal_date"]), item_code=row["item_code"], item_name=row["item_name"],
                      qty=float(row["purchase_qty"]), uom=row["purchase_uom"])
                 for row in preview["rows"] if row["status"] == "purchase" and getdate(row["meal_date"]) >= today
                 and c.decimal(row["purchase_qty"]) > ZERO]
        draft.update(items=items, lines=len(items))
        if preview["blockers"]:
            draft["reason"] = "周食谱采购依据有待核对项，请先打开采购需求预览。"
        elif not items:
            draft["reason"] = "整周采购核算暂无可申请行。如仍缺合格库存，请核对实物、批次及效期。"
        else:
            draft.update(can_create=True, fingerprint=_fingerprint(site, week.name, preview["basis_hash"], items),
                         reason="按整周已审核采购依据生成未过期需求草稿，可能包含预测区间以外的日期。")
    return draft


@frappe.whitelist(methods=["POST"])
def create_draft(canteen, date, fingerprint):
    site, start, end = _scope(canteen, date)
    c.permission(_buyer(site.company))
    c.require(isinstance(fingerprint, str) and len(fingerprint) == 64, CHANGED)
    c.lock_company(site.company)
    for week in _weeks(site, start, end, lock=True):
        draft = _draft(site, week, getdate())
        if draft["can_create"] and draft["fingerprint"] == fingerprint:
            result = procurement.create_material_request(week.name)
            c.require(result.get("name"), CHANGED)
            return dict(doctype=purchasing.REQUEST, name=result["name"], created=result["created"])
    frappe.throw(CHANGED)


def _delivery_plan(site, order, start, end, *, lock=False):
    if purchasing.order_site(order, strict=lock) != site.name:
        return []
    remaining = list(purchasing.remaining_delivery_items(order))
    if not remaining:
        return []
    first, _ = purchasing.next_delivery(remaining, order.schedule_date)
    groups = defaultdict(list)
    for line, qty in remaining:
        day = getdate(line.schedule_date or first)
        if start <= day <= end or (day == first and day < start):
            groups[day].append(dict(order_item=line.name, item_code=line.item_code,
                                    item_name=line.item_name or line.item_code, qty=float(qty), uom=line.uom))
    pending = frappe.db.get_value(c.DELIVERY, dict(purchase_order=order.name, docstatus=0,
                                  progress=("!=", "拒接")), "name", for_update=lock)
    visible = pending if pending and frappe.has_permission(c.DELIVERY, "read", doc=pending) else None
    allowed = not pending and frappe.has_permission(c.DELIVERY, "create")
    return [dict(order=order.name, supplier=order.supplier, date=str(day), lines=lines,
                 pending=visible if day == first else None, can_create=bool(allowed and day == first),
                 fingerprint=_fingerprint(site, order.name, order.supplier, day, lines) if day == first else None)
            for day, lines in sorted(groups.items())]


def _deliveries(site, weeks, start, end):
    if not weeks or not frappe.has_permission(c.DELIVERY, "read"):
        return []
    filters = dict(company=site.company, custom_meal_week=("in", [week.name for week in weeks]),
                   docstatus=1, status=("not in", list(purchasing.FINAL_ORDER_STATES)))
    rows = []
    for row in home_tasks.visible(purchasing.ORDER, filters):
        if frappe.has_permission(purchasing.ORDER, "read", doc=row.name):
            order = frappe.get_doc(purchasing.ORDER, row.name)
            rows.extend(_delivery_plan(site, order, start, end))
    return sorted(rows, key=lambda row: (row["date"], row["order"]))


@frappe.whitelist(methods=["POST"])
def create_delivery(canteen, date, order, fingerprint, agreed_day=None):
    site, start, end = _scope(canteen, date)
    c.permission(frappe.has_permission(c.DELIVERY, "create") and frappe.has_permission(c.DELIVERY, "read"))
    c.require(isinstance(order, str) and 0 < len(order) <= 140 and isinstance(fingerprint, str)
              and len(fingerprint) == 64, CHANGED)
    c.lock_company(site.company)
    weeks = {w.name for w in _weeks(site, start, end, lock=True)}
    doc = c.linked(purchasing.ORDER, order, lock=True)
    c.permission(doc.company == site.company and doc.custom_meal_week in weeks)
    c.require(doc.docstatus == 1 and doc.status not in purchasing.FINAL_ORDER_STATES, CHANGED)
    plan = _delivery_plan(site, doc, start, end, lock=True)
    c.require(plan and plan[0]["fingerprint"] == fingerprint, CHANGED)
    first = plan[0]
    c.require(first["pending"] or first["can_create"], CHANGED)
    name = first["pending"] or purchasing.create_delivery(order, agreed_day)
    return dict(doctype=c.DELIVERY, name=name, created=not first["pending"])


def _facts(days, rows, suppliers, deliveries):
    # Only this projection is suitable for a Flow prompt. Do not aggregate unlike units.
    return {
        "已核对需求天数": sum(bool(d["items"]) for d in days),
        "无已审核依据天数": sum(d["status"] == "暂无已审核食谱" for d in days),
        "需用食材品种": len({r["item_code"] for r in rows}),
        "预测缺口天数": sum(bool(d["shortages"]) for d in days),
        "预测缺口品种": len({r["item_code"] for r in rows if r["shortage"]}),
        "已接单未入库行": sum(bool(r.get("confirmed")) for r in rows),
        "待确认配送行": sum(bool(r.get("unconfirmed")) for r in rows),
        "依赖预计到货行": sum(d["expected"] for d in days),
        "依赖已提交申请行": sum(d["requested"] for d in days),
        "采购单位待核对行": sum(d["review"] for d in days),
        "待配送订单": len({d["order"] for d in deliveries}),
        "按日待送批次": len(deliveries),
        "近90天有评分供应商": sum(s["score"] is not None for s in suppliers),
        "近90天五项依据齐全供应商": sum(all(s["samples"].get(k) for k in supply_scores.DEFAULT_WEIGHTS) for s in suppliers),
    }


@frappe.whitelist(methods=["GET", "POST"])
def preview(canteen, date=None, weights=None):
    site, start, end = _scope(canteen, date)
    today = getdate()
    factors = supply_scores.weights(weights)
    weeks = list(_weeks(site, start, end))
    days = {day: dict(date=str(day), status="暂无已审核食谱", items=0, shortages=0, expected=0, requested=0, review=0, unconfirmed=0)
            for day in (start + i * DAY for i in range(7))}
    notes = [
        "按已审核食谱和生效变更逐日分配。可用量为当日已领和未过期的可追溯库存，日结和过去日期不重复扣减。",
        "预计到货与已提交未下单申请按需用日抵扣，均未计入实物。采购单位向上取整，预计余量仅抵扣本周后续建议。",
        "预计到货中仅按对应订单行统计需用日前已接单、在途和到货待验量。未确认量可能缺少可见批次，须跟进。",
        "申请按完整供餐周核算。每张订单仅可创建最早待送日的配送草稿，发货后可继续安排余下日期。",
        "近90天按可见记录评分。完整报价与同次询价中位价比较，质量按实收合格率，数量按送足率，"
        "准时按有到货时间的批次，异常按已登记处理结果的比例。缺失指标不计入总分。",
    ]
    rows = _forecast(site, weeks, start, end, today, days, notes)
    for row in rows:
        day = days[getdate(row["date"])]
        day["items"] += 1
        day["shortages"] += int(row["shortage"] > 0)
        for key in ("expected", "requested", "review", "unconfirmed"):
            day[key] += int(bool(row[key]))
    for day in days.values():
        if day["status"] == "待备料":
            day["status"] = ("有缺口" if day["shortages"] else "待核对" if day["review"] else
                             "跟进到货" if day["expected"] or day["requested"] else "已覆盖" if day["items"] else "无需领料")
    drafts = [_draft(site, week, today) for week in weeks]
    suppliers = supply_scores.evaluate(site, factors, today)
    deliveries = _deliveries(site, weeks, start, end)
    days = list(days.values())
    return dict(start=str(start), end=str(end), week=weeks[0].name if weeks else None,
                days=days, rows=rows, shortages=[r for r in rows if r["shortage"]], weights=factors,
                suppliers=suppliers, deliveries=deliveries, drafts=drafts, draft=drafts[0] if drafts else None,
                facts=_facts(days, rows, suppliers, deliveries), notes=list(dict.fromkeys(notes)))
