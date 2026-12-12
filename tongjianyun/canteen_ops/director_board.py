"""Permission-scoped, read-only operating measures for one canteen and one period."""
from collections import Counter, defaultdict
from datetime import timedelta

import frappe
from frappe.utils import getdate

from tongjianyun.canteen_ops import (
    briefing, common as c, home_tasks, meal_operations as ops, operations_center as oc, reports,
    school_briefing, service_flow,
)


DAY = timedelta(days=1)
PERIODS = ("day", "week", "month", "term")


def _period(board, period):
    day = board.day
    if period == "day":
        return day, day
    if period == "week":
        return board.start, board.start + 6 * DAY
    if period == "month":
        first = day.replace(day=1)
        return first, (first + 32 * DAY).replace(day=1) - DAY
    if not frappe.has_permission(c.TERM, "read"):
        return None
    filters = dict(board.scope, docstatus=1, from_date=["<=", day], to_date=[">=", day])
    projects = home_tasks.visible(c.TERM, filters, ("name", "from_date", "to_date"))
    board.listing(c.TERM, "核对学期项目", filters)
    dates = {(getdate(p.from_date), getdate(p.to_date)) for p in projects}
    if len(dates) == 1:
        return dates.pop()
    return None


def _metric(label, value, unit=""):
    return dict(label=label, value=value, unit=unit)


def _trend(rows, first, last, period, external):
    """Missing days and unverified days stay blank. Use monthly totals for a term."""
    def key(d):
        return d.strftime("%Y-%m" if period == "term" else "%m-%d")

    bins = {}
    for i in range((last - first).days + 1):
        label = key(first + i * DAY)
        bins[label] = dict(label=label, actual=None, planned=None, pending=0, counted=0)
    for row in rows:
        point = bins[key(getdate(row["date"]))]
        if not external and period != "term" and row.get("source") and row.get("source_type") == c.DAY:
            # operations_report only supplies a reference after checking the original document.
            point["source"] = row["source"] if not (point["counted"] or point["pending"]) else None
        if row["stage"] != "已日结":
            point["pending"] += 1
            continue
        point["counted"] += 1
        point["actual"] = (point["actual"] or 0) + row["actual"]
        if not external:
            point["planned"] = (point["planned"] or 0) + row["planned"]
    return list(bins.values())


def _attendance(rows, roster):
    statuses = defaultdict(set)
    for row in rows:
        if row.student in roster and row.student_batch == roster[row.student]:
            statuses[(row.student, str(row.date))].add(row.status)
    if not statuses:
        return {}
    counts = Counter(next(iter(s)) if len(s) == 1 else None for s in statuses.values())
    known = counts["Present"] + counts["Absent"] + counts["Leave"] + counts["On Leave"]
    stats = {"有点名记录天数": len({d for _, d in statuses}), "状态待核人日": len(statuses) - known}
    if known:
        stats.update({"出勤人日": counts["Present"], "缺勤人日": counts["Absent"],
                      "请假人日": counts["Leave"] + counts["On Leave"]})
    return stats


def _campus_sources():
    # Only expose company-wide metrics to users with the corresponding native read grant.
    return {dt for dt in ("Fees", "Asset", "Attendance") if frappe.db.exists("DocType", dt)
            and frappe.has_permission(dt, "read")}


def _fee_metrics(rows):
    metrics = [_metric("已提交收费单", len(rows))]
    if not rows:
        return metrics
    if any(row.get("outstanding_amount") is None or not row.get("currency") for row in rows):
        return metrics + [_metric("当前未收余额", None)]
    currencies = sorted({r["currency"] for r in rows})
    for currency in currencies:
        charges = [row["outstanding_amount"] for row in rows if row["currency"] == currency]
        metrics.append(_metric("当前未收余额", round(sum(x for x in charges if x > 0), 2), currency))
        if any(x < 0 for x in charges):
            metrics.append(_metric("待核负余额单", sum(x < 0 for x in charges)))
    return metrics


class Analysis:
    def __init__(self, site, day, period, dates):
        self.site, self.day, self.period = site, day, period
        self.first, self.last = dates
        self.between = ["between", [self.first, self.last]]
        self.scope = dict(company=site.company, canteen=site.name)
        self.filters = dict(self.scope, from_date=self.first, to_date=self.last)
        self.ctx = reports.Context(self.filters)
        self.external = site.service_mode == "园外供餐"
        self.trend, self.sections = [], []

    def section(self, name, title, topic, fn):
        board = briefing.Brief(self.site, topic, self.day)
        available = bool(topic) and briefing.permitted(topic)
        try:
            metrics, note = fn(board)
        except (frappe.PermissionError, frappe.ValidationError):
            metrics, note = [], "无法核对资料或读取权限，请从原单检查。"
        self.sections.append(dict(id=name, title=title, topic=topic if available else None,
                                  metrics=metrics, note=note, actions=board.sources))

    def service(self, board):
        if self.external:
            if not frappe.has_permission(ops.DELIVERY, "read"):
                return [], "当前账号无园外成品交接读取权限。"
            filters = dict(self.scope, service_date=self.between, docstatus=1)
            arrivals = home_tasks.visible(ops.DELIVERY, filters, ("service_date", "result", "portions"))
            board.listing(ops.DELIVERY, "核对成品交接", filters)
            if not arrivals:
                return [], "未见已提交的到园成品交接。"
            accepted = [dict(date=r.service_date, stage="已日结" if r.portions is not None else "待核", actual=r.portions)
                        for r in arrivals if r.result == "接收"]
            self.trend = _trend(accepted, self.first, self.last, self.period, True)
            complete = accepted and all(r["actual"] is not None for r in accepted)
            return [_metric("已接收份数", sum(r["actual"] for r in accepted) if complete else None),
                    _metric("接收批次", len(accepted)),
                    _metric("拒收批次", sum(r.result == "拒收" for r in arrivals))], "仅统计成品接收，不能推算实际就餐人数。"

        if not all(frappe.has_permission(dt, "read") for dt in (c.DAY, c.WEEK)):
            return [], "无供餐执行单或周食谱读取权限。"
        rows = reports.operations_report(self.ctx)[1]
        board.report("Tongjianyun Canteen Operations Report", "逐日供餐与成本", self.filters)
        if not rows:
            if not board.sources:
                board.listing(c.WEEK, "核对周食谱", dict(company=self.site.company, custom_tjy_canteen=self.site.name,
                                                       week_start=["between", [service_flow.monday_of(self.first),
                                                                              service_flow.monday_of(self.last)]]))
            return [], "未见当期供餐记录，请核对周食谱和日结进度。"
        closed = [r for r in rows if r["stage"] == "已日结"]
        totals = briefing.cost_totals(rows, "")
        currency = next((r.get("currency") for r in closed if r.get("currency")), "")
        self.trend = _trend(rows, self.first, self.last, self.period, False)
        if len(rows) == 1 and closed and closed[0].get("source"):
            day = c.linked(c.DAY, closed[0]["source"])
            board.link(c.DAY, day, "打开当日执行单")
            if self.period == "day":
                self.trend = [dict(label=m.meal_type, actual=m.actual_headcount if m.actual_confirmed else None,
                                   planned=m.planned_headcount, pending=int(not m.actual_confirmed),
                                   counted=int(bool(m.actual_confirmed))) for m in day.meals]
        elif not board.sources and (self.period == "term" or not closed):
            for row in rows[:3]:
                if row.get("source"):
                    board.link(c.DAY, frappe._dict(name=row["source"]), str(row["date"]) + " 执行单")
        metrics = [_metric("实际人次", totals.get("就餐人次")),
                   _metric("计划人次", sum(r["planned"] for r in closed) if closed else None),
                   _metric("每餐成本", totals.get("每餐成本"), currency),
                   _metric("已日结天数", totals["已日结天数"]), _metric("待核天数", totals["待核对天数"]),
                   _metric("食材耗用", totals.get("食材耗用"), currency),
                   _metric("损耗金额", totals.get("损耗金额"), currency)]
        return metrics, "人次与成本只算核验过的日结。每餐成本用食材耗用总额除以实际人次，缺少成本依据时留空。"

    def school(self, board):
        if not briefing.permitted("school"):
            return [], "当前岗位无班级名册读取权限。"
        groups, roster = school_briefing._roster(board)
        if not groups:
            return [], "所选日未见有效班级，请核对班级有效期。"
        metrics = [_metric("所选日在册", len(roster)), _metric("适用班级", len(groups))]
        if frappe.has_permission("Employee", "read"):
            filters = dict(company=self.site.company, status="Active")
            metrics.append(_metric("当前在职教职工", len(home_tasks.visible("Employee", filters))))
            board.listing("Employee", "在职档案", filters)
        note = "按所选日可见归班名册核对期间已提交点名。同一学生同日只计一次，未登记不推定缺勤。"
        stats = {}
        if roster and frappe.has_permission("Student Attendance", "read"):
            filters = {"date": self.between, "docstatus": 1, "student_batch": ["in", list(groups)]}
            rows = home_tasks.visible("Student Attendance", {**filters, "student": ["in", list(roster)]},
                                      ("student", "student_batch", "status", "date"))
            stats = _attendance(rows, roster)
            board.listing("Student Attendance", "点名记录", filters)
        else:
            note = "缺少适用名册或点名读取权限，出勤人日无法核对。"
        if not stats:
            metrics.append(_metric("出勤人日", None))
        metrics.extend(_metric(k, v) for k, v in stats.items())
        return metrics, note

    def menu(self, board):
        bounds = ["between", [service_flow.monday_of(self.first), service_flow.monday_of(self.last)]]
        dt = ops.PUBLIC if self.external else c.WEEK
        if not frappe.has_permission(dt, "read"):
            return [], "无食谱读取权限。"
        filters = dict(company=self.site.company, week_start=bounds, docstatus=["<", 2])
        filters["canteen" if self.external else "custom_tjy_canteen"] = self.site.name
        rows = home_tasks.visible(dt, filters, ("docstatus", "week_start"))
        board.listing(dt, "本期周食谱", filters)
        if not rows:
            return [], "未见关联本食堂的周食谱。"
        metrics = [_metric("已发布公示" if self.external else "已审食谱", sum(r.docstatus == 1 for r in rows)),
                   _metric("食谱草稿", sum(r.docstatus == 0 for r in rows))]
        if self.external:
            return metrics, "园外供餐按食谱公示统计，请向供餐方核对营养资料。"
        note = "食谱份数按与期间相交的整周统计。"
        if briefing.permitted("menu") and any(getdate(r.week_start) == board.start for r in rows):
            board.menu()
            metrics.extend(_metric(label, board.facts.get(key), unit) for key, label, unit in (
                ("周营养达标率（%）", "当周营养达标率", "%"), ("待补或待编排指标", "待补指标", ""),
                ("含估算指标", "含估算指标", ""), ("周内重复菜品种数", "当周重复菜品", "种")))
            note += f" 营养与重菜只核对 {board.start} 起的一周，草稿为试算。"
            if "周营养达标率（%）" not in board.facts:
                note += " 营养依据未齐，请查看原食谱。"
        else:
            note += " 所选周的营养依据不可用。"
        return metrics, note

    def purchases(self, board):
        metrics = []
        if frappe.has_permission(c.DISPATCH, "read"):
            filters = dict(self.scope, needed_by=self.between, docstatus=1)
            dispatch = home_tasks.visible(c.DISPATCH, filters)
            board.listing(c.DISPATCH, "采购任务", filters)
            if dispatch:
                metrics.append(_metric("按需用日派单", len(dispatch)))
        if not all(frappe.has_permission(dt, "read") for dt in
                   ("Material Request", "Purchase Order", "Purchase Receipt", "Production Plan", c.WEEK)):
            return metrics, "采购来源读取权限不完整，未合计订单与收货。"
        board.report("Tongjianyun Canteen Ingredient Purchases", "食材采购明细", self.filters)
        rows = reports.ingredient_purchases(self.ctx)[1]
        if not rows:
            return metrics, "未见可追溯至本食堂食谱的订单或入库明细。"
        orders = [r for r in rows if r["stage"] == "已下单"]
        metrics.extend([_metric("采购订单", len({r["source"] for r in orders})),
                        _metric("仍待收货行", sum(r["pending_qty"] > 0 for r in orders)),
                        _metric("验收入库单", len({r["source"] for r in rows if r["stage"] == "已验收"})),
                        _metric("采购退货单", len({r["source"] for r in rows if r["stage"] == "采购退货"}))])
        if not any(s["kind"] == "report" for s in board.sources):
            for row in orders[:2]:
                board.link("Purchase Order", frappe._dict(name=row["source"]), row["source"])
        return metrics, "按原始单据日期去重。待收货行按期间订单的当前剩余量统计。"

    def inventory(self, board):
        if self.external:
            return [], "园外供餐不汇总园内原料仓。"
        if not all(frappe.has_permission(dt, "read") for dt in ("Bin", "Warehouse")):
            return [], "无仓库或库存读取权限。"
        board.report("Tongjianyun Canteen Inventory Batches", "库存与批次", self.scope)
        if not board.sources and not briefing.permitted("stock"):
            return [], "无食堂批次分析权限。"
        rows = reports.inventory_batches(self.ctx)[1]
        if not rows:
            return [], "未见当前库存批次，不能据此判断存量。"
        if not board.sources:
            board.listing("Bin", "原料仓库存", {"warehouse": self.site.raw_warehouse})
        stages = [r["stage"] for r in rows]
        return [_metric("库存食材", len({r["item_code"] for r in rows}), "种"),
                _metric("临期批次", sum(s.endswith("临期") for s in stages)),
                _metric("已过期批次", sum(s.endswith("已过期") for s in stages)),
                _metric("隔离仓记录", sum(s.startswith("隔离") for s in stages))], (
            f"按 {getdate()} 实时库存逐仓统计，隔离批次也计入效期检查。")

    def suppliers(self, board):
        if not frappe.has_permission(c.DELIVERY, "read"):
            return [], "无供应商配送批次读取权限。"
        filters = dict(self.scope, expected_on=self.between, docstatus=1)
        deliveries = home_tasks.visible(c.DELIVERY, filters, ("name", "supplier", "expected_on"))
        board.listing(c.DELIVERY, "配送批次", filters)
        if not deliveries:
            return [], "未见当期预计到货的已提交配送批次。"
        metrics = [_metric("供应商", len({d.supplier for d in deliveries if d.supplier}), "家"),
                   _metric("应到批次", len(deliveries))]
        if not frappe.has_permission(c.RECEIVING, "read"):
            return metrics, "按预计到货日筛选。无验收读取权限，无法核对到货时间。"
        filters = dict(self.scope, delivery=["in", [d.name for d in deliveries]], docstatus=1)
        receipts = home_tasks.visible(c.RECEIVING, filters, ("delivery", "arrived_at"))
        by_delivery = {r.delivery: r.arrived_at for r in receipts}
        late = Counter(d.supplier for d in deliveries if by_delivery.get(d.name)
                       and getdate(by_delivery[d.name]) > getdate(d.expected_on))
        pending = sum(getdate(d.expected_on) < getdate() and not by_delivery.get(d.name) for d in deliveries)
        metrics.extend([_metric("已提交验收", len(by_delivery)), _metric("确认迟到", sum(late.values())),
                        _metric("逾期未核实到货", pending), _metric("多次迟到供应商", sum(v > 1 for v in late.values()))])
        for r in deliveries:
            if r.supplier in late and by_delivery.get(r.name) and getdate(by_delivery[r.name]) > getdate(r.expected_on):
                board.link(c.DELIVERY, r, "核对迟到批次 · " + str(r.expected_on))
                break
        return metrics, "以预计到货日归期，按已提交验收单的实际到货日判断迟到。缺少到货记录单独列示。"

    def safety(self, board):
        metrics = []
        for dt, field, label in ((c.SAMPLE, "meal_date", "留样"), (ops.SAFETY, "service_date", "安全检查")):
            if not frappe.has_permission(dt, "read"):
                continue
            filters = {**self.scope, field: self.between, "docstatus": ["<", 2]}
            rows = home_tasks.visible(dt, filters, ("docstatus",))
            board.listing(dt, label + "记录", filters)
            metrics.extend([_metric(label + "已提交", sum(r.docstatus == 1 for r in rows)),
                            _metric(label + "草稿", sum(r.docstatus == 0 for r in rows))])
        if frappe.has_permission(c.FINDING, "read"):
            filters = dict(self.scope, category="食品安全", due_date=self.between, docstatus=["<", 2])
            rows = home_tasks.visible(c.FINDING, filters, ("progress", "due_date"))
            board.listing(c.FINDING, "核对食安整改", filters)
            pending = [r for r in rows if r.progress in ("待整改", "待复核")]
            metrics.extend([_metric("期内待销项", len(pending)),
                            _metric("其中已逾期", sum(getdate(r.due_date) < getdate() for r in pending))])
        return metrics, "留样与检查按登记业务日，整改按期限统计当前状态。零条记录不能证明合规或违规。"

    def campus(self, board):
        records = _campus_sources()
        metrics = []
        base = dict(company=self.site.company, docstatus=1)
        if "Fees" in records:
            filters = dict(base, posting_date=self.between)
            rows = home_tasks.visible("Fees", filters, ("name", "currency", "outstanding_amount"))
            metrics.extend(_fee_metrics(rows))
            board.listing("Fees", "查看本期收费单", filters)
        if "Asset" in records:
            filters = dict(base, purchase_date=self.between)
            metrics.append(_metric("本期购置资产", len(home_tasks.visible("Asset", filters)), "项"))
            board.listing("Asset", "本期资产档案", filters)
        if "Attendance" in records:
            filters = dict(base, attendance_date=self.between)
            records = home_tasks.visible("Attendance", filters, ("employee", "attendance_date", "status"))
            actual = {(r.employee, str(r.attendance_date)) for r in records if r.status == "Present" and r.employee}
            metrics.append(_metric("员工出勤人日", len(actual)))
            board.listing("Attendance", "已提交员工考勤", filters)
        return metrics, ("按园所和所选期间统计授权记录。收费按入账日选单，余额取当前未收，按币种分列。"
                         "员工按出勤状态去重，不计半天。以上数据与食堂收支分别核算。")

    def finance(self, board):
        metrics = []
        board.report("Tongjianyun Canteen Income Expense", "食堂收支", self.filters)
        if board.sources:
            rows = reports.income_expense(self.ctx)[1]
            if len(rows) == 1:
                row = rows[0]
                metrics.extend(_metric(label, round(row[k], 2), row.get("currency"))
                               for k, label in (("income", "收入"), ("expense", "费用"), ("surplus", "收支差额"))
                               if row.get(k) is not None)
        note = "收支仅含食堂成本中心总账。对账按期间交集，结算金额按已提交发票去重。"
        if frappe.has_permission(c.STATEMENT, "read"):
            board.report("Tongjianyun Canteen Supplier Accounts", "对账与发票", self.filters)
            rows = reports.supplier_accounts(self.ctx)[1]
            if rows:
                facts = briefing.account_totals(rows)
                metrics.extend(_metric(k, facts[k]) for k in ("涉及对账单", "待开票明细", "暂缓对账明细", "可见已提交发票"))
                currency = next((r.get("settlement_currency") for r in rows
                                 if r.get("source_type") == "Purchase Invoice" and r.get("due") is not None), "")
                if facts.get("发票结算币种数", 0) > 1:
                    note += " 结算币种不一致，未合计金额。"
                metrics.extend(_metric(k, facts.get(k), currency) for k in ("应付金额", "应付未结", "累计已结"))
                if not any(s.get("report") == "Tongjianyun Canteen Supplier Accounts" for s in board.sources):
                    board.listing(c.STATEMENT, "本期对账单", dict(self.scope, from_date=["<=", self.last],
                                                              to_date=[">=", self.first], docstatus=["<", 2]))
        return metrics, note


@frappe.whitelist()
def board(canteen, date=None, period="month"):
    site = oc.scope(canteen)
    c.permission(oc.can_analyze())
    c.require(period in PERIODS, "请选择日、周、月或学期。")
    day = oc.period_date(date)
    header = briefing.Brief(site, "week", day)
    dates = _period(header, period)
    data = dict(canteen=site.name, date=str(day), period=period, site=site.canteen_name or site.name,
                external=site.service_mode == "园外供餐", sources=header.sources, sections=[], trend=[])
    if not dates:
        return dict(data, notice="没有唯一可读的学期范围。请核对覆盖所选日的已提交学期供餐项目。")
    analysis = Analysis(site, day, period, dates)
    for key, title, topic in (("service", "园外成品接收" if analysis.external else "供餐与成本", "kitchen"),
                              ("school", "园务与出勤", "school"), ("menu", "食谱与营养", "menu"),
                              ("purchases", "采购与入库", "buy"), ("inventory", "当前库存", "stock"),
                              ("safety", "食品安全", "safety"), ("suppliers", "供应商履约", "delivery"),
                              ("finance", "财务与对账", "accounts")):
        analysis.section(key, title, topic, getattr(analysis, key))
    if _campus_sources():
        analysis.section("campus", "园所收费、资产与考勤", None, analysis.campus)
    return dict(data, start=str(dates[0]), end=str(dates[1]), sections=analysis.sections, trend=analysis.trend)
