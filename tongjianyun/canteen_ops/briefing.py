"""Permission-scoped desk summaries. Only numeric, server-labelled totals go to Flow."""
from collections import Counter
from datetime import timedelta
import json
import re

import frappe
from frappe.utils import flt, getdate, now_datetime

from tongjianyun import business_roles as roles
from tongjianyun.canteen_ops import common as c, home_tasks, meal_operations as ops, reports, service_flow as flow

# Each view checks its sources again on every request, including result retrieval.
TOPICS = {
    "readiness": ("供餐准备", ("Tongjianyun Canteen",), "起草供餐准备简报。按需处理、待核对和未到时间分类，给出岗位建议。"),
    "issues": ("异常跟进", ("Tongjianyun Canteen",), "起草岗位跟进清单，区分核实、整改和复核，不把待核实事项视为违规。"),
    "forecast": ("七天预测", ("Tongjianyun Canteen",), "根据七天库存与已申请覆盖情况，起草补缺与配送跟进步骤。"),
    "today": ("我的工作", (), "按紧急程度整理当前待办，说明谁需要跟进。"),
    "week": ("膳食周报", (c.TASK,), "起草本周膳食简报，区分已提交、草稿、待我办理、等待交接和风险。按环节列出下一步，不能推断没有数据的环节。"),
    "menu": ("食谱与营养", (c.WEEK, "Production Plan"), "起草一份减少重复菜品的周食谱调整建议。资料不足时只给编排步骤，须由保健员核对。"),
    "stock": ("供餐备料", (c.WEEK, "Production Plan", "Bin"), "判断供餐备料风险，区分已申请、预计到货和实物库存，列出核对顺序。"),
    "buy": ("采购跟进", ("Material Request", c.DISPATCH), "起草采购跟进清单和简短的询价跟进文案，禁止承诺价格或交期。"),
    "delivery": ("配送与验收", (c.DELIVERY, c.RECEIVING), "分析近30天配送及验收风险，说明未确认到货与确定迟到的区别。"),
    "kitchen": ("供餐日结", (c.DAY,), "起草本日供餐与日结交接清单，指出待核对事项。"),
    "safety": ("食品安全", (c.SAMPLE,), "起草留样与整改检查清单，不要把缺记录解释为安全或违规。"),
    "school": ("班级与园务", ("Student Batch Name", "Student"), "列出班级名册与就餐人数核对步骤，不推断学生个人情况。"),
    "campus": ("园务巡检", (), "按班级、人员、收费、付款和资产归纳待核对事项，列出岗位和下一步。只使用已列数字，不推测缺勤、欠费原因或付款结论。"),
    "accounts": ("对账与结算", (c.STATEMENT,), "起草月度对账核对清单，区分未对账、暂缓、发票与实际结算，不能据此直接付款。"),
    "cost": ("月度成本", (c.DAY, "Stock Ledger Entry"), "比较两个月每餐成本、人次和损耗。仅给有数据支持的差异，原因推测应列为待核实。"),
}
WORDS = {
    "readiness": "供餐准备|准备情况|开餐|正常供餐|准备好|明日简报|明天能否供餐",
    "issues": "异常中心|异常处理|处理异常|异常跟进|风险清单|有哪些异常|有什么异常",
    "forecast": "库存预测|补充采购|补缺|安排.*配送|配送计划|供应商评[分价]|[七7]天.*(库存|备料|采购)",
    "campus": "园务巡检|园务核对|欠费|收费单|应付到期|到期应付|资产调拨|付款草稿",
    "accounts": "对账|票款|应付|付款|发票|结算",
    "cost": "成本|财务|收支|月报|损耗|餐费",
    "delivery": "配送|迟到|延迟|验收|履约",
    "stock": "库存|够不够|备料|缺料|缺口|效期|过期",
    "safety": "食品安全|食安|整改|留样|巡检",
    "school": "班级|学生|名册|在园|考勤|教职工",
    "menu": "菜品|食谱|菜单|营养|排餐",
    "buy": "采购|询价|报价|下单|催单|供应商",
    "kitchen": "厨房|日结|就餐|供餐|剩余",
    "week": "周报|周总结|周工作|本周|下周",
    "today": "待办|我该|今天|今日|工作|审核|开园",
}
DAY = timedelta(days=1)


def permitted(topic):
    if not frappe.has_permission(c.CANTEEN, "read"):
        from tongjianyun.canteen_ops import class_desk
        return (topic in ("today", "school") and class_desk.enabled()
                and (topic == "today" or frappe.has_permission("Student", "read")))
    if topic not in TOPICS or not all(frappe.has_permission(dt, "read") for dt in TOPICS[topic][1]):
        return False
    if topic == "campus":
        return frappe.session.user == "Administrator" or bool(c.roles().intersection((*roles.ADMIN_ROLES, roles.FINANCE)))
    if topic == "forecast":
        from tongjianyun.canteen_ops import supply_outlook
        return supply_outlook.is_allowed()
    if topic in ("cost", "school", "accounts") and frappe.session.user != "Administrator":
        allowed = (*roles.ADMIN_ROLES, roles.FINANCE) if topic in ("cost", "accounts") else (*roles.ADMIN_ROLES, roles.TEACHER)
        return bool(c.roles().intersection(allowed))
    return True


def check_access(topic):
    c.permission(isinstance(topic, str) and permitted(topic), "当前岗位无法查看这类资料，请选择其他主题或联系园务负责人。")


def options():
    return {k: v[0] for k, v in TOPICS.items() if permitted(k)}


def resolve(topic, date, question):
    c.require(isinstance(question, str) and len(question) <= 160, "请用 160 字以内描述要查询的业务。")
    question = question.strip()
    today = getdate()
    day = getdate(date or today)
    if question:
        if re.search(r"膳食周报|供餐周报|膳食总结|供餐总结|本周工作总结", question):
            topic = "week"
        else:
            topic = next((key for key, pattern in WORDS.items() if re.search(pattern, question)), None)
        c.require(topic, "暂未识别查询主题。请从下方选择业务，或输入“明天备料是否充足”等问题。")
        match = re.search(r"\d{4}-\d{2}-\d{2}", question)
        if match:
            day = getdate(match.group())
        else:
            for phrase, delta in (("下周", 7), ("上周", -7), ("本周", 0), ("这周", 0), ("后天", 2),
                                  ("明天", 1), ("明日", 1), ("昨天", -1), ("今天", 0), ("今日", 0),
                                  ("本月", 0), ("近期", 0), ("最近", 0)):
                if phrase in question:
                    day = today + delta * DAY
                    if phrase.endswith("周"):
                        day = flow.monday_of(day)
                    break
    check_access(topic)
    c.require(day and abs((day - today).days) < 3660, "请选择有效的查询日期。")
    return topic, today if topic == "today" else day


class Brief:
    def __init__(self, site, topic, day):
        self.site, self.topic, self.day = site, topic, day
        self.start = flow.monday_of(day)
        self.scope = dict(company=site.company, canteen=site.name)
        self.period = str(day)
        self.facts, self.sources, self.lines = {}, [], []
        self.note = ""

    def visible(self, dt, filters, *fields):
        return home_tasks.visible(dt, {**self.scope, **filters}, ("name", *fields))

    def link(self, dt, row, label):
        if row and len(self.sources) < 14 and frappe.has_permission(dt, "read", doc=row.name):
            self.sources.append(home_tasks.form(dt, row.name, label))

    def listing(self, dt, label, filters):
        if frappe.has_permission(dt, "read"):
            self.sources.append(dict(kind="list", doctype=dt, filters=filters, label=label))

    def report(self, name, label, filters):
        if frappe.has_permission("Report", "read", doc=name) and frappe.get_doc("Report", name).is_permitted():
            self.sources.append(dict(kind="report", report=name, label=label, filters=filters))

    def weeks(self):
        matches = home_tasks.visible(c.WEEK, {"company": self.site.company, "custom_tjy_canteen": self.site.name,
                                            "week_start": self.start, "docstatus": ("<", 2)}, ("name", "docstatus"))
        return [row for row in matches if frappe.has_permission(c.WEEK, "read", doc=row.name)]

    def readiness(self):
        from tongjianyun.canteen_ops import operations_center as oc

        data = oc.readiness(self.site.name, str(self.day))
        counts = data["counts"]
        self.facts.update({"可核对项目": counts["total"], "已核对": counts["ready"], "需处理": counts["blocked"],
                           "待核对": counts["review"], "未到时间": counts["later"], "无需办理": counts["skipped"]})
        for r in data["rows"]:
            self.lines.append(f'{r["title"]} · {r["state"]} · {r["role"]} · {r["note"]}')
            if r["state"] in (oc.BLOCKED, oc.REVIEW):
                self.facts[r["title"] + "需处理或核对"] = 1
        self.sources.append(oc._component("readiness", self.day, "查看准备项和办理入口"))
        self.note = "选择日期后逐项核对。未到办理时间和资料缺失均不能推定已经就绪。"

    def issues(self):
        from tongjianyun.canteen_ops import issue_center, operations_center as oc

        data = issue_center.issues(self.site.name, str(self.day))
        active = [r for r in data["rows"] if r["state"] != "已销项"]
        self.facts.update({"需跟进事项": len(active), "待复核": sum(r["state"] == "待复核" for r in active),
                           "逾期整改": sum(bool(r.get("overdue")) for r in active)})
        for category in oc.DUTIES:
            self.facts[category + "待跟进"] = sum(r["category"] == category for r in active)
        self.lines = [f'{r["title"]} · {r["state"]} · {r["role"]}' for r in active[:12]]
        self.sources.append(oc._component("issues", self.day, "查看异常并安排整改"))
        self.note = "含所选日准备事项、近30日业务线索和未销项整改。待核对项须核实原单。"

    def forecast(self):
        from tongjianyun.canteen_ops import operations_center as oc, supply_outlook

        data = supply_outlook.preview(self.site.name, str(self.day))
        self.period = f'{data["start"]} 至 {data["end"]}'
        self.facts.update(data["facts"])
        self.lines = [f'{r["date"]} · {r["status"]} · {r["shortages"]} 行缺口' for r in data["days"]]
        self.sources.append(oc._component("forecast", self.day, "核对补缺与分日配送草稿"))
        self.note = "按已审核食谱和可追溯库存测算。采购申请与预计到货未计为实物，草稿须在预览后单独确认。"

    def today(self):
        from tongjianyun.canteen_ops import home

        board = home.dashboard(**self.scope)
        todo = board["todos"]
        self.facts.update({"本人待办": len(todo), "等待他人": len(board["waiting"]),
                           "已过截止日": sum(bool(r.get("deadline") and r["date"] and r["date"] < board["today"]) for r in todo),
                           "近期已办": len(board["completed"])})
        for label, group in (("采购", "buying"), ("对账", "accounts"), ("库存与验收", "stock"), ("厨房与供餐", "kitchen"),
                             ("食安", "safety"), ("食谱", "schedule"), ("历史排期", "history")):
            total = sum(r.get("group") == group for r in todo)
            if total:
                self.facts[label + "待办"] = total
        self.facts["今日到期"] = sum(bool(r.get("deadline") and r["date"] == board["today"]) for r in todo)
        opening = board.get("opening") or {}
        if opening:
            self.facts["开园待确认项"] = sum(isinstance(step, dict) and "done" in step and not step["done"]
                                            for step in opening.values())
        if board.get("coverage"):
            self.facts["未配专岗角色数"] = sum(not r["count"] for r in board["coverage"])
        for row in todo + board["waiting"]:
            if row.get("action") and len(self.sources) < 8:
                self.sources.append(dict(row["action"], label=row["title"]))
        self.note = board.get("class_note") or "显示当前食堂的业务待办。开园准备单独列在工作台。"

    def week(self):
        self.period = f"{self.start} 至 {self.start + DAY * 6}"
        from tongjianyun.canteen_ops import weekly_progress
        site, monday, rows, facts, steps, mine, waiting = flow._week_evidence(self.site.name, self.start)
        progress = weekly_progress.for_site(self.site, monday, rows, facts, steps, mine, waiting)
        for node in progress["nodes"]:
            if node["state"] == "unknown":
                continue
            title = node["title"]
            if node["key"] == "supplier":
                self.facts["可见配送供应商数"] = node["supplier_count"]
                self.facts["已到货批次"] = node.get("done", 0)
                self.facts["待到货批次"] = node.get("total", 0) - node.get("done", 0)
            if node["key"] == "order":
                self.facts["询价已报价家次"] = sum(q["replies"] for q in node["inquiries"])
            self.lines.append(f'{title} · {node["label"]} · {node["role"]}')
            if node["state"] == "done":
                self.facts[title + "已完成"] = 1
            for category, label in (("mine", "待我办理"), ("waiting", "等待交接"), ("issues", "提醒")):
                if node[category]:
                    self.facts[title + label] = len(node[category])
        for dt, label in ((c.WEEK, "周食谱"), (c.TASK, "周任务"), (flow.REQUEST, "申请"), (flow.ORDER, "订单"),
                          (c.DELIVERY, "配送"), (c.RECEIVING, "验收"), (c.DAY, "厨房日结"), (c.SAMPLE, "留样")):
            if frappe.has_permission(dt, "read"):
                items = rows.get(dt, [])
                self.facts[label + "可见记录"] = len(items)
                if items and frappe.get_meta(dt).is_submittable:
                    self.facts[label + "已提交"] = sum(int(r.docstatus == 1) for r in items)
        self.sources.append(dict(kind="week-flow", label="查看全周进度与责任岗位", canteen=self.site.name, week=str(self.start)))
        self.note = "仅统计本周流程关联且当前账号可读的单据。零条记录不代表工作未完成。"

    def menu(self):
        from tongjianyun.canteen_ops import menu_briefing

        previous = Brief(self.site, self.topic, self.start - DAY * 7)
        menu_briefing.populate(self, previous)

    def stock(self):
        from tongjianyun.meal_procurement import get_procurement_preview

        weeks = self.weeks()
        self.facts["可见周食谱"] = len(weeks)
        if len(weeks) == 1:
            self.link(c.WEEK, weeks[0], "核对周食谱与采购需求")
            week = c.linked(c.WEEK, weeks[0].name)
            data = get_procurement_preview(week.name)
            if week.material_request:
                self.facts["本周已关联采购申请"] = 1
                self.link("Material Request", frappe._dict(name=week.material_request), "查看已有申请与到货进度")
            rows = [r for r in data["rows"] if str(r["meal_date"]) == str(self.day) and r["status"] != "kitchen_water"]
            gaps = {r["item_code"]: r["item_name"] for r in rows if flt(r["purchase_qty"]) > 0}
            self.facts.update({"当日需求行": len(rows), "当日食材品种": len({r["item_code"] for r in rows}),
                               "依赖预计到货品种": len({r["item_code"] for r in rows if flt(r["expected_receipt_qty"]) > 0}),
                               "需采购覆盖品种": len(gaps),
                               "待核对行": sum(r["status"] != "purchase" for r in rows),
                               "依赖预计到货行": sum(flt(r["expected_receipt_qty"]) > 0 for r in rows),
                               "依赖已申请数量行": sum(flt(r["already_requested_qty"]) > 0 for r in rows)})
            self.lines.extend("采购需求 · " + (label or code) for code, label in list(gaps.items())[:12])
        filters = dict(self.scope, only_anomalies=1)
        lots = reports.inventory_batches(reports.Context(filters))[1]
        self.facts.update({"当前临期批次": sum(r["stage"] == "临期" for r in lots),
                           "当前已过期批次": sum(r["stage"] == "已过期" for r in lots)})
        self.report("Tongjianyun Canteen Inventory Batches", "查库存与效期", filters)
        self.note = "需求行按餐次统计，品种按当日食材去重。请核对原单，避免重复申购。已申请和预计到货均非实收。"

    def buy(self):
        from tongjianyun.canteen_ops import request_progress as rp

        self.period = f"{self.start} 至 {self.start + DAY * 6}"
        weekly = flow.weekly_links(self.site, self.start)
        names = weekly.get(flow.REQUEST, [])
        requests = home_tasks.visible(rp.MR, {"company": self.site.company, "name": ["in", list(names)]},
                                      rp.REQUEST_FIELDS) if names else []
        stages = rp._progress(requests)
        self.facts.update({"可见采购申请": len(stages), "待下单明细": sum(p["pending_rows"] for p in stages if p["group"] == "active"),
                           "等待报价申请": sum(p["stage"] == "等待供应商报价" for p in stages),
                           "可见已确认报价": sum(p["confirmed_quotes"] for p in stages),
                           "已下单申请": sum(p["group"] == "done" for p in stages)})
        pending = {p["links"]["inquiry"] for p in stages if p["stage"] == "等待供应商报价" and p["links"]["inquiry"]}
        if pending and frappe.has_permission(rp.RFQ, "read"):
            readable = home_tasks.visible(rp.RFQ, {"company": self.site.company, "name": ["in", list(pending)], "docstatus": 1})
            gaps = home_tasks.portal_gaps([r.name for r in readable])
            self.facts["需核对报价渠道的询价单"] = len(gaps)
            self.lines.extend(f"{name} · {count} 家供应商需核对门户或邀请邮箱，也可确认线下报价方式"
                              for name, count in sorted(gaps.items())[:8])
        if frappe.has_permission(flow.ORDER, "read"):
            alerts = list(reports.price_alerts(self.site, reports.Context(self.scope)))
            scoped = set(weekly.get(flow.ORDER, []))
            alerts = [r for r in alerts if r["source"] in scoped]
            self.facts["草稿订单价格待复核行"] = len(alerts)
            self.lines.extend(f'{r["item_code"]} · {r["fact"]}' for r in alerts[:6])
            for name in list(dict.fromkeys(r["source"] for r in alerts))[:3]:
                self.link(flow.ORDER, frappe._dict(name=name), "复核订单价格")
        for stage in stages:
            self.link(rp.MR, frappe._dict(stage), f'{stage["name"]} · {stage["stage"]}')
            if stage["links"]["inquiry"]:
                self.link(rp.RFQ, frappe._dict(name=stage["links"]["inquiry"]), "查看询价与供应商报价")
        if self.site.service_mode != "园外供餐" and permitted("forecast"):
            self.sources.append(dict(kind="control", view="forecast", date=str(self.start), label="预览采购及配送计划"))
        self.note = "按供餐周汇总，明细行可能包含同一食材的多次需求。这里只生成文案，不会联系供应商。"

    def delivery(self):
        end = min(self.day, getdate())
        start = end - DAY * 29
        self.period = f"{start} 至 {end}"
        filters = {"expected_on": ["between", [start, end]], "docstatus": 1}
        batches = self.visible(c.DELIVERY, filters, "supplier", "progress", "expected_on", "progress_at")
        accepted = self.visible(c.RECEIVING, {"delivery": ["in", [b.name for b in batches]], "docstatus": ["<", 2]},
                                "delivery", "docstatus", "arrived_at") if batches else []
        receipts = {r.delivery: r for r in accepted}
        late, unknown = Counter(), 0
        for b in batches:
            receipt = receipts.get(b.name)
            when = (receipt and receipt.arrived_at) or (b.progress == "到货" and b.progress_at)
            if when and getdate(when) > getdate(b.expected_on):
                late[b.supplier] += 1
            if not when and getdate(b.expected_on) < getdate():
                unknown += 1
        self.facts.update({"已发货批次": len(batches), "已记录迟到批次": sum(late.values()), "多次迟到供应商": sum(n > 1 for n in late.values()),
                           "到期未确认到货时间": unknown, "已提交验收批次": sum(r.docstatus == 1 for r in receipts.values()),
                           "验收草稿": sum(not r.docstatus for r in receipts.values())})
        self.lines = [f"{supplier} · 迟到 {count} 批" for supplier, count in late.most_common(10)]
        self.listing(c.DELIVERY, "查看配送批次", dict(self.scope, **filters))
        self.listing(c.RECEIVING, "打开扫码验收", self.scope)
        self.note = "按预计到货日统计近 30 天已提交批次。优先用验收登记到货时间，其次用配送到货登记时间。日期晚于预计日计迟到。"

    def kitchen(self):
        rows = reports.operations_report(reports.Context(dict(self.scope, from_date=self.day, to_date=self.day)))[1]
        self.facts.update({"可见供餐记录": len(rows), "已日结": sum(r["stage"] == "已日结" for r in rows)})
        closed = [row for row in rows if row["stage"] == "已日结"]
        if closed:
            self.facts.update({"计划人次": sum(r["planned"] for r in closed), "实际人次": sum(r["actual"] for r in closed)})
        if frappe.has_permission(c.SAMPLE, "read"):
            self.facts["已提交留样"] = len(self.visible(c.SAMPLE, {"meal_date": self.day, "docstatus": 1}))
            self.listing(c.SAMPLE, "核对当日留样", dict(self.scope, meal_date=self.day))
        for row in rows:
            if row.get("source"):
                self.link(c.DAY, frappe._dict(name=row["source"]), "查看逐餐记录与日结检查")
        self.sources.append(dict(kind="week-flow", label="核对本周供餐交接", canteen=self.site.name, week=str(self.start)))
        self.note = "人数只汇总已核对的日结依据。未日结请先核对每餐、留样和异常记录。"

    def safety(self):
        samples = self.visible(c.SAMPLE, {"meal_date": self.day, "docstatus": ["<", 2]}, "docstatus")
        active = self.visible(c.SAMPLE, {"docstatus": 1, "disposed_at": ["is", "not set"],
                                         "dispose_after": ["<=", now_datetime()]})
        self.facts.update({"当日留样草稿": sum(not r.docstatus for r in samples),
                           "当日已提交留样": sum(r.docstatus == 1 for r in samples), "当前到期待处置": len(active)})
        for row in active[:3]:
            self.link(c.SAMPLE, row, f"{row.name} · 核对到期留样")
        self.listing(c.SAMPLE, "查看留样与处置", self.scope)
        if frappe.has_permission(ops.SAFETY, "read"):
            checked = self.visible(ops.SAFETY, {"service_date": self.day, "docstatus": 1})
            self.facts["当日已提交安全检查"] = len(checked)
            self.listing(ops.SAFETY, "核对当日检查", dict(self.scope, service_date=self.day))
        if frappe.has_permission(c.FINDING, "read"):
            rows = self.visible(c.FINDING, {"progress": ["in", ["待整改", "待复核"]], "docstatus": ["<", 2]}, "due_date", "progress")
            self.facts.update({"当前待整改": sum(r.progress == "待整改" for r in rows),
                               "当前待复核": sum(r.progress == "待复核" for r in rows),
                               "当前逾期未闭环": sum(bool(r.due_date and getdate(r.due_date) < getdate()) for r in rows)})
            self.listing(c.FINDING, "查看整改期限与责任人", self.scope)
        self.note = "当日检查与留样按所选日期统计，处置与整改为当前状态。请核实应检餐次和现场记录。"

    def school(self):
        from tongjianyun.canteen_ops import school_briefing

        school_briefing.populate(self)

    def campus(self):
        from tongjianyun.canteen_ops import campus_review
        campus_review.populate(self)

    def accounts(self):
        start = self.day.replace(day=1)
        end = (start + DAY * 32).replace(day=1) - DAY
        self.period = f"{start} 至 {end}"
        filters = dict(self.scope, from_date=start, to_date=end)
        rows = reports.supplier_accounts(reports.Context(filters))[1]
        self.facts.update(account_totals(rows))
        self.report("Tongjianyun Canteen Supplier Accounts", "查看对账与发票明细", filters)
        seen = set()
        for row in rows:
            name = row["reconciliation"]
            if name not in seen:
                self.link(c.STATEMENT, frappe._dict(name=name), f'{name} · 核对明细')
                seen.add(name)
            if len(seen) >= 6:
                break
        if start <= getdate() <= end:
            from tongjianyun.canteen_ops import reconciliation_tasks

            if (frappe.has_permission(c.STATEMENT, "create") and frappe.has_permission(c.RECEIVING, "read")
                    and frappe.has_permission("Purchase Receipt", "read")):
                groups = reconciliation_tasks.open_groups(self.site, str(getdate()))
                self.facts["当前未对账入库明细"] = sum(len(g.lines) for g in groups)
                for group in groups[:6]:
                    self.lines.append(f"{group.supplier} · {group.start} 至 {group.end} · 待核对 {len(group.lines)} 行")
                    self.link("Purchase Receipt", frappe._dict(name=group.lines[0]["purchase_receipt"]), "核对验收入库来源")
        self.note = ("按本月有交集的对账单统计，金额按可读的已提交发票去重。混合币种不合计。"
                     "当前未对账入库含以前期次，请从工作台核对后生成对账草稿。付款和记账须另行审核。")

        from tongjianyun.canteen_ops import settlement_preview
        if settlement_preview.is_allowed():
            self.sources.insert(0, dict(kind="control", view="settlement", date=str(self.day), label="预览本月对账草稿"))

    def cost(self):
        start = self.day.replace(day=1)
        prior = (start - DAY).replace(day=1)
        end = (start + DAY * 32).replace(day=1) - DAY
        self.period = f"{start:%Y-%m} 与 {prior:%Y-%m}"
        for label, first, last in (("所选月", start, end), ("上月", prior, start - DAY)):
            filters = dict(self.scope, from_date=first, to_date=last)
            rows = reports.operations_report(reports.Context(filters))[1]
            self.facts.update(cost_totals(rows, label))
            self.report("Tongjianyun Canteen Operations Report", label + "经营报表", filters)
        if "所选月每餐成本" in self.facts and "上月每餐成本" in self.facts:
            self.facts["每餐成本变化"] = round(self.facts["所选月每餐成本"] - self.facts["上月每餐成本"], 2)
        else:
            self.lines.append("两个月的已日结成本或人次依据不完整，暂不计算环比。")
        self.note = "按本位币统计。每餐成本为已日结食材耗用成本合计除以实际就餐总人次。缺少成本依据不按零计，未完月份请注意天数差异。"


def account_totals(rows):
    facts = {"涉及对账单": len({r["reconciliation"] for r in rows}),
             "暂缓对账明细": sum(r["stage"] == "本单暂缓" for r in rows),
             "待开票明细": sum(r["stage"] == "待开票" for r in rows),
             "待供应商确认明细": sum(r["stage"] == "待供应商确认" for r in rows),
             "供应商已确认待园方复核明细": sum(r["stage"] == "供应商已确认，待园方复核" for r in rows)}
    invoices = {r["source"]: r for r in rows if r.get("source_type") == "Purchase Invoice" and r.get("due") is not None}
    facts["可见已提交发票"] = len(invoices)
    if invoices:
        currencies = {r.get("settlement_currency") for r in invoices.values()}
        facts["发票结算币种数"] = len(currencies)
        if len(currencies) == 1 and all(currencies):
            for key, label in (("due", "应付金额"), ("outstanding", "应付未结"), ("paid", "累计已结")):
                if all(r.get(key) is not None for r in invoices.values()):
                    facts[label] = round(sum(flt(r[key]) for r in invoices.values()), 2)
    return facts


def cost_totals(rows, label):
    closed = [r for r in rows if r["stage"] == "已日结"]
    facts = {label + "已日结天数": len(closed), label + "待核对天数": len(rows) - len(closed)}
    if closed:
        persons = sum(r["actual"] for r in closed)
        facts[label + "就餐人次"] = persons
        for field, metric in (("used_value", "食材耗用"), ("loss_value", "损耗金额")):
            if all(r[field] is not None for r in closed):
                amount = sum(flt(r[field]) for r in closed)
                facts[label + metric] = round(amount, 2)
                if field == "used_value" and persons:
                    facts[label + "每餐成本"] = round(amount / persons, 2)
    return facts


def describe(site, topic, date=None, question=""):
    topic, day = resolve(topic, date, question)
    board = Brief(site, topic, day)
    getattr(board, topic)()  # resolve checked the fixed topic allowlist.
    return dict(topic=topic, date=str(day), period=board.period, title=TOPICS[topic][0], facts=board.facts,
                sources=board.sources, lines=board.lines, note=board.note)


def prompt(report):
    projection = report["facts"]
    c.require(all(type(value) in (int, float) for value in projection.values()), "请先核对统计依据。")
    return (TOPICS[report["topic"]][2] + " 仅根据以下可见汇总作答，未列出不代表零。只写纯文本，不超过350字。"
            + "期间：" + report["period"] + "。汇总：" + json.dumps(projection, ensure_ascii=False, allow_nan=False))
