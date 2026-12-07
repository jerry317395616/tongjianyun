"""Weekly closure reads the source documents. The checklist never posts or approves them."""
import hashlib
import json
from collections import defaultdict
from datetime import timedelta

import frappe
from frappe.utils import getdate

from tongjianyun.canteen_ops import common as c, meal_operations as ops, weekly_settlement as finance
from tongjianyun.canteen_ops.term_schedule import KINDS, term_weeks

# Every business menu has an owner, evidence rule and applicability. Reports inherit their
# source checks, so opening a report is never an approval step.
RULES = (
    ("term", "园务负责人", "有效学期项目和本周供餐日历", "学期膳食项目"),
    ("site", "园务负责人", "食堂档案、经营方式和供餐来源", "食堂资质与场所档案"),
    ("policy", "采购经办员 · 园务负责人", "逐供餐日匹配已提交的地方规则", "地方采购与财务流程"),
    ("credential", "保健与食品安全员", "经营资质及当班人员健康证覆盖业务日", "食堂证照与健康证|食堂证照到期提醒"),
    ("roster", "园务负责人", "适用岗位的排班和实际到岗覆盖", "食堂岗位配置|人员配置分析"),
    ("training", "园务负责人", "逐项核对培训计划及合格结果", "从业人员培训记录"),
    ("tasks", "任务负责人", "本学期本周适用任务已办结", "每周膳食任务"),
    ("menu", "园务负责人", "本周已审核有效菜单及其配方食材", "自定义周食谱|标准菜品库|标准食材库|周食谱报表"),
    ("public", "保健与食品安全员 · 园务负责人", "本周有效菜单已公示", "食谱公示"),
    ("procure", "采购经办员 · 供应商门户 · 园务负责人", "食谱需求及其关联采购申请和订单", "采购申请|采购订单"),
    ("receive", "供应商门户 · 现场验收员 · 库存主管", "订单行实收、拒收差异和补送", "供应商配送批次|食材扫码验收|食材采购报表"),
    ("kitchen", "厨房经办员 · 库存主管", "应供日日结、批次库存与厨房周核销", "逐餐供餐与日结|实时库存与效期|食堂盘点报表|食材批次流转|食材采购与消耗分析"),
    ("outside", "现场验收员", "按餐核对计划、减餐和累计实收份数", "到园成品交接"),
    ("sample", "厨房经办员", "按适用规则核对每餐每道成品及留样处置", "食品留样"),
    ("companion", "保健与食品安全员", "按适用规则核对实际供餐的陪餐凭据", "陪餐登记与评价"),
    ("feedback", "班级教师", "按当期规则、应反馈班级和餐次核对", "班级进餐反馈"),
    ("diet", "保健与食品安全员 · 班级教师", "按有效安排逐人逐餐核对特殊餐交接", "特殊膳食安排|特殊餐交接"),
    ("safety", "保健与食品安全员", "按当期计划核对日管控、周排查及到期月调度", "食品安全检查"),
    ("issues", "保健与食品安全员 · 园务负责人", "本周反馈已答复、关联问题已复核销项", "家长膳食意见|监管整改|监管数据质量"),
    ("billing", "财务经办员 · 园务负责人", "逐收货行扣退货对账，园外按合同与接收份数核价", "供应商对账单"),
    ("payment", "财务经办员", "有效发票与对应业务相符，往来款已结清", "供应商对账与结算"),
    ("journal", "财务经办员 · 园务负责人", "当周凭证申请已对应已过账的会计凭证", "食堂会计凭证申请|食堂账务记录|食堂经营报表|食堂收支报表"),
    ("summary", "园务负责人", "汇总已核实的供餐、执行和随餐来源", "膳食台账|膳食质量指标"),
)


class Checklist:
    def __init__(self):
        self.rows = {}
        self.facts = set()
        self.sources = {}

    def check(self, key, issues=(), applicable=True, absent="本周无适用业务"):
        problems = list(dict.fromkeys(issues))
        self.rows[key] = dict(status="待办理" if problems else "已核实" if applicable else "不适用",
                              missing=len(problems), detail=problems[:4] if problems else [] if applicable else [absent])

    @property
    def complete(self):
        return all(key in self.rows and not self.rows[key]["missing"] for key, *_ in RULES)

    def digest(self):
        content = [sorted(self.facts, key=str), [(k, r["status"]) for k, r in sorted(self.rows.items())]]
        return hashlib.sha256(json.dumps(content, ensure_ascii=False, default=str).encode()).hexdigest()

    def public_rows(self):
        return [dict(key=key, role=role, rule=rule, features=features.split("|"), **self.rows[key])
                for key, role, rule, features in RULES]


def rows(dt, names, fields):
    return frappe.get_all(dt, filters={"name": ("in", names)}, fields=fields, limit_page_length=0) if names else []


def period_docs(dt, scope, fields, **criteria):
    return frappe.get_all(dt, filters={**scope, **criteria}, fields=fields, limit_page_length=0)


def service_meals(week, days, accepted):
    from tongjianyun.canteen_ops.safety import sample_scope_dishes

    meals = []
    for day in days:
        if day.docstatus == 1:
            for slot in day.meals:
                if slot.actual_confirmed and slot.actual_headcount > 0:
                    dishes = sample_scope_dishes(day, week, slot.meal_type)
                    meals.append((getdate(day.meal_date), slot.meal_type, day.name, dishes))
    for src in accepted:
        pub = frappe.get_doc(ops.PUBLIC, src.publication)
        dishes = {r.menu for r in pub.meals if getdate(r.service_date) == getdate(src.service_date)
                  and r.meal_type == src.meal_type and r.menu}
        meals.append((getdate(src.service_date), src.meal_type, src.name, dishes))
    return meals


def meal_checks(result, links, meals, policies, term, week, scope, monday, end):
    from tongjianyun.meal_population import get_population_snapshot

    sample = {(r.meal_day or r.external_handover, r.meal_type, r.dish or r.external_dish): r
              for r in rows(c.SAMPLE, links[c.SAMPLE], ["name", "docstatus", "meal_day", "external_handover",
                         "meal_type", "dish", "external_dish", "disposed_at"]) if r.docstatus == 1}
    companion = {(r.meal_day or r.external_handover, r.meal_type) for r in rows(c.COMPANION, links[c.COMPANION],
                 ["meal_day", "external_handover", "meal_type", "docstatus"]) if r.docstatus == 1}
    handovers = {(r.arrangement, getdate(r.service_date), r.meal_type) for r in rows(ops.HANDOVER, links[ops.HANDOVER],
                ["arrangement", "service_date", "meal_type", "docstatus"]) if r.docstatus == 1}
    feedback = {(r.student_group, getdate(r.service_date), r.meal_type) for r in rows(ops.FEEDBACK, links[ops.FEEDBACK],
                ["student_group", "service_date", "meal_type", "docstatus"]) if r.docstatus == 1}
    diets = period_docs(ops.DIET, scope, ["name", "student_group", "from_date", "to_date"], docstatus=1,
                        from_date=("<=", end), to_date=(">=", monday))
    dates = json.loads(week.population_snapshot or "{}").get("dates", {}) if week else {}
    needed = defaultdict(set)
    problems = defaultdict(list)
    for diet in diets:
        result.facts.add((ops.DIET, diet.name, str(diet.from_date), str(diet.to_date), diet.student_group))
    for date, slot, source, dishes in meals:
        policy = policies.get(date)
        label = f"{date} {slot}"
        if policy and policy.sample_required:
            needed["sample"].add(source)
            if not dishes:
                problems["sample"].append(label + " 缺少应留样成品清单")
            for dish in sorted(dishes):
                row = sample.get((source, slot, dish))
                if not row or not row.disposed_at:
                    problems["sample"].append(label + " " + dish + (" 待处置" if row else " 待留样"))
        if policy and policy.companion_required:
            needed["companion"].add(source)
            if (source, slot) not in companion:
                problems["companion"].append(label + " 缺陪餐确认")
        if policy and policy.get("custom_tjy_class_feedback"):
            needed["feedback"].add(source)
            if term.target_group:
                groups = {term.target_group}
            else:
                if str(date) not in dates and not week:
                    dates[str(date)] = get_population_snapshot(term.company, date)
                groups = {r["student_batch"] for r in dates.get(str(date), {}).get("classes", []) if r.get("count")}
            if not groups:
                problems["feedback"].append(label + " 请核对应反馈班级")
            for group in groups:
                if (group, date, slot) not in feedback:
                    problems["feedback"].append(label + " 缺班级反馈 · " + group)
        for diet in diets:
            if (not term.target_group or diet.student_group == term.target_group) and getdate(diet.from_date) <= date <= getdate(diet.to_date):
                needed["diet"].add((date, slot, diet.name))
                if (diet.name, date, slot) not in handovers:
                    problems["diet"].append(label + " 缺特殊餐交接 · " + diet.name)
    for key in ("sample", "companion", "feedback", "diet"):
        result.check(key, problems[key], bool(needed[key]), "本周有效安排及实际供餐未触发此项")


def inspection_checks(result, days, schedule, policies, scope, links):
    days = sorted(days)
    actual = {(r.period, getdate(r.service_date)) for r in rows(ops.SAFETY, links[ops.SAFETY],
               ["docstatus", "period", "service_date"]) if r.docstatus == 1}
    missing = []
    months = set()
    week_check = False
    term_days = [d for data in schedule.values() for d in data["days"]]
    for date in days:
        policy = policies.get(date)
        plan = (policy.get("custom_tjy_safety_schedule") or "日管控、周排查、月调度") if policy else ""
        if "日管控" in plan and ("日管控", date) not in actual:
            missing.append(f"{date} 缺日管控记录")
        week_check |= "周排查" in plan
        if "月调度" in plan:
            months.add((date.year, date.month))
    if week_check and not any(period == "周排查" for period, _ in actual):
        missing.append("本周缺周排查记录")
    for year, month in months:
        last = max((d for d in term_days if (d.year, d.month) == (year, month)), default=None)
        if last and days and days[0] - timedelta(days=days[0].weekday()) <= last <= days[-1] + timedelta(days=6-days[-1].weekday()):
            first = last.replace(day=1)
            from calendar import monthrange
            if not frappe.db.exists(ops.SAFETY, {**scope, "docstatus": 1, "period": "月调度",
                     "service_date": ("between", [first, first.replace(day=monthrange(year, month)[1])])}):
                missing.append(f"{year}-{month:02d} 缺月调度记录")
    missing += ["专项检查尚为草稿" for r in rows(ops.SAFETY, links[ops.SAFETY], ["docstatus"]) if not r.docstatus]
    result.check("safety", missing, bool(days or actual))


def staffing_checks(result, site, days, scope, monday, end, policy_by_date, duties):
    from tongjianyun import canteen_staffing as staff

    creds = period_docs(c.CREDENTIAL, scope, ["subject_kind", "credential_type", "employee", "from_date", "to_date", "name"],
                        docstatus=1, from_date=("<=", end), to_date=(">=", monday))
    def covered(kind, date, employee=None):
        matches = [r for r in creds if r.subject_kind == kind and (not employee or r.employee == employee)
                   and (not employee or "健康" in (r.credential_type or ""))
                   and getdate(r.from_date) <= date <= getdate(r.to_date)]
        for r in matches:
            result.facts.add((c.CREDENTIAL, r.name, str(r.from_date), str(r.to_date)))
        return bool(matches)
    credentials = [f"{d} 请核实有效食堂资质" for d in sorted(days) if not covered("食堂", d)]
    rules = frappe.get_all(staff.RULE, filters={"docstatus": 1, "company": site.company, "canteen_name": site.canteen_name,
                    "start_date": ("<=", end), "end_date": (">=", monday)}, pluck="name")
    required_days = {date for date in days if site.service_mode != "园外供餐" or
                     (policy_by_date.get(date) and policy_by_date[date].get("weekly_roster_mode") == "要求核对到岗")}
    covered_days = set()
    staffing = []
    if rules:
        roster = staff.Roster(site.company, monday, end, frappe.utils.now_datetime(), weekly_evidence=True)
        for name in rules:
            rule = frappe.get_doc(staff.RULE, name)
            for date in sorted(days):
                if not getdate(rule.start_date) <= date <= getdate(rule.end_date) or (rule.day_scope == staff.WEEKDAYS and date.weekday() >= 5):
                    continue
                line = roster.coverage(rule, date).data
                covered_days.add(date)
                result.facts.add((staff.RULE, name, str(date), str(line["present"]), str(line["required"]),
                                  str(sorted(line["attendance"]))))
                if line["actual_gap"] != 0 or line["plan_gap"] != 0:
                    staffing.append(f"{date} {rule.designation} 排班或实际到岗未核实")
                for ref in line["attendance"]:
                    employee = frappe.db.get_value("Attendance", ref, "employee")
                    if employee and not covered("从业人员", date, employee):
                        credentials.append(f"{date} 当班人员健康证待核实")
    staffing.extend(f"{date} 缺少适用岗位及到岗记录" for date in sorted(required_days - covered_days))
    result.check("roster", staffing, bool(rules or required_days), "本周无适用的已提交岗位配置")
    result.check("credential", credentials, bool(days))
    training = period_docs(c.TRAINING, scope, ["name", "result", "docstatus", "employee", "training_date", "topic"],
                           training_date=("between", [monday, end]), docstatus=("<", 2))
    submittable = frappe.get_meta(c.TRAINING).is_submittable
    passed = set()
    problems = []
    for r in training:
        result.facts.add((c.TRAINING, r.name, r.docstatus, r.result, r.topic, r.employee, str(r.training_date)))
        if r.result == "合格" and (not submittable or r.docstatus == 1):
            passed.add((getdate(r.training_date), r.employee, r.topic))
        else:
            problems.append("本周培训待完成 · " + r.name)
    scheduled = [r for r in duties if r.kind == "培训"]
    for r in scheduled:
        if (getdate(r.due_date), r.employee, r.reference) not in passed:
            problems.append(f"{r.due_date} 培训计划缺少合格记录 · {r.reference}")
    result.check("training", problems, bool(training or scheduled))


def purchasing_checks(result, week, links, external):
    from tongjianyun.canteen_ops.service_flow import ORDER, REQUEST, RECEIPT

    if external:
        for key in ("procure", "receive"):
            result.check(key, applicable=False, absent="供餐方负责采购，园方按成品交接")
        return
    issues, shipping = [], []
    requests = rows(REQUEST, links[REQUEST], ["name", "docstatus", "status"])
    orders = rows(ORDER, links[ORDER], ["name", "docstatus", "status"])
    issues += [f"{r.name} 采购申请待提交" for r in requests if not r.docstatus]
    for r in requests:
        request = frappe.get_doc(REQUEST, r.name)
        for item in request.items:
            if request.status != "Stopped" and c.decimal(item.ordered_qty) < c.decimal(item.stock_qty):
                issues.append(f"{r.name} 第 {item.idx} 行采购需求待处理")
    issues += [r.name + " 订单待提交" for r in orders if not r.docstatus]
    for r in orders:
        if r.docstatus != 1 or r.status == "Closed":
            continue
        for item in frappe.get_doc(ORDER, r.name).items:
            if c.decimal(item.received_qty) < c.decimal(item.qty):
                shipping.append(f"{r.name} 第 {item.idx} 行尚待补送或关闭余量")
    deliveries = rows(c.DELIVERY, links[c.DELIVERY], ["name", "docstatus"])
    accepted = rows(c.RECEIVING, links[c.RECEIVING], ["name", "delivery", "docstatus", "purchase_receipt"])
    done = {r.delivery for r in accepted if r.docstatus == 1}
    shipping += [r.name + " 配送或验收待完成" for r in deliveries if r.docstatus != 1 or r.name not in done]
    for r in accepted:
        if not r.docstatus or (r.purchase_receipt and frappe.db.get_value(RECEIPT, r.purchase_receipt, "docstatus") != 1):
            shipping.append(r.name + " 待核实验收及入库")
    if week and week.material_request and not requests:
        issues.append("食谱的采购申请已失效")
    result.check("procure", issues, bool(requests or orders), "本周无关联采购，备料由厨房周核销复核")
    result.check("receive", shipping, bool(deliveries or orders), "本周无订单配送，核对已有库存来源")


def assess(doc, site):
    from tongjianyun.canteen_ops.service_flow import weekly_links, RECEIPT
    from tongjianyun.canteen_ops.outside_meals import evidence
    from tongjianyun.canteen_ops.service_calendar import effective_dates, confirmed_suspension_dates, online_dates
    from tongjianyun.canteen_ops.week_execution_scope import historical_pending, historical_proof
    from tongjianyun.meal_kitchen import verify_week_kitchen_reconciled

    monday = getdate(doc.week_start)
    end = monday + timedelta(days=6)
    scope = dict(company=site.company, canteen=site.name)
    term = frappe.get_doc(c.TERM, doc.term_project)
    schedule = term_weeks(term)
    result = Checklist()
    links = weekly_links(site, monday)
    result.sources = links
    external = site.service_mode == "园外供餐"
    for dt, names in links.items():
        # Monthly statements and invoices can cover another week. Their relevant lines
        # and settlement amounts are tracked by the financial checks below.
        if dt in (doc.doctype, c.STATEMENT, "Purchase Invoice"):
            continue
        for r in rows(dt, names, ["name", "modified", "docstatus"]):
            result.facts.add((dt, r.name, str(r.modified), r.docstatus))
    result.check("term", [] if term.docstatus == 1 and term.canteen == site.name and term.company == site.company
                 and monday in schedule else ["学期供餐日历未覆盖本周"])
    result.check("site", [] if not site.disabled and (not external or (site.service_supplier and site.service_contract))
                 else ["请核对食堂及供餐合同"])
    week = frappe.get_doc(c.WEEK, links[c.WEEK][0]) if links[c.WEEK] else None
    publications = [r for r in rows(ops.PUBLIC, links[ops.PUBLIC], ["name", "docstatus"]) if r.docstatus == 1]
    result.check("public", [] if len(publications) == 1 else ["请提交本周唯一有效的食谱公示"])
    result.check("menu", [] if external or (week and week.docstatus == 1) else ["本周食谱待独立审核"],
                 not external, "园外按供餐方食谱公示核验")
    days = [frappe.get_doc(c.DAY, name) for name in links[c.DAY]]
    accepted = [frappe.get_doc(ops.DELIVERY, r.name) for r in rows(ops.DELIVERY, links[ops.DELIVERY],
                           ["name", "docstatus", "result"]) if r.docstatus == 1 and r.result == "接收"]
    kitchen_issues, outside_issues = [], []
    historical_dates = set()
    if external:
        from tongjianyun.canteen_ops.outside_meals import delivery_evidence
        pub, portions = delivery_evidence(site.company, site.name, monday)
        expected = set(portions)
        dates = {d for d, _ in expected}
        if not pub or not expected:
            outside_issues.append("请确定本周应接收的餐次")
        outside_issues += [f"{d} {slot} {note}" for (d, slot), note in sorted(portions.items()) if note]
        for r in rows(ops.DELIVERY, links[ops.DELIVERY], ["name", "docstatus"]):
            if not r.docstatus:
                outside_issues.append(r.name + " 交接草稿待处理")
    else:
        dates = effective_dates(week) if week and week.docstatus == 1 else set(schedule.get(monday, {}).get("days", []))
        closed = {getdate(d.meal_date) for d in days if d.docstatus == 1}
        active_dates = online_dates(week, dates, service=doc)
        kitchen_issues += [f"{d} 待日结" for d in sorted(active_dates - closed)]
        if dates - active_dates:
            historical_dates = dates - active_dates
            pending = historical_pending(doc, dates, lock=False, week=week)
            kitchen_issues += [f"{d} 历史供餐待核实，请在周总单核对当日记录" for d in sorted(pending)]
            proof = historical_proof(doc)
            result.facts.add(("历史供餐依据", json.dumps(proof, ensure_ascii=False, default=str, sort_keys=True)))
            stopped = {getdate(row["date"]) for row in proof.get("history", []) if row["status"] == "未供餐"}
            dates = dates - (stopped - pending)
        if week and week.docstatus == 1 and week.kitchen_reconciled and not kitchen_issues:
            try:
                verify_week_kitchen_reconciled(week, lock=False)
            except frappe.ValidationError:
                frappe.clear_last_message()
                kitchen_issues.append("厨房周核销原单已变更，请重新核对")
        else:
            kitchen_issues.append("待厨房周核销")
    result.check("kitchen", kitchen_issues, not external, "园外按成品接收份数核验")
    result.check("outside", outside_issues, external, "园内按厨房日结核验")
    rule_dates = dates | historical_dates or (confirmed_suspension_dates(week) if not external else set())
    policies = {d: c.active_policy(site.name, d, required=False) for d in rule_dates}
    result.check("policy", [f"{d} 缺少生效规则" for d in sorted(rule_dates) if not policies[d]] or
                 ([] if rule_dates else ["供餐日待确定"]))
    for p in policies.values():
        if p:
            result.facts.add((c.POLICY, p.name, str(p.modified)))
    expected_tasks = {"食谱审核", "逐餐供餐与日结"} if external else set(KINDS)
    actual_tasks = {r.task_kind for r in rows(c.TASK, links[c.TASK], ["term_project", "task_kind", "docstatus"])
                    if r.term_project == term.name and r.docstatus == 1}
    if term.get("separate_week_tasks") and monday in schedule:
        from tongjianyun.canteen_ops.term_projects import _progress
        steps = _progress(term, {monday: schedule[monday]})[0]["steps"]
        present = {r.task_kind for r in rows(c.TASK, links[c.TASK], ["term_project", "task_kind", "docstatus"])
                   if r.term_project == term.name and r.docstatus != 2}
        result.check("tasks", [s["kind"] + "：" + (s["status"] if s["kind"] in present else "缺少对应任务")
                               for s in steps if not s["complete"] or s["kind"] not in present])
    else:
        result.check("tasks", [kind + "任务待完成" for kind in sorted(expected_tasks - actual_tasks)])
    purchasing_checks(result, week, links, external)
    meals = service_meals(week, days, accepted)
    meal_checks(result, links, meals, policies, term, week, scope, monday, end)
    inspection_dates = {d for d, _, _, _ in meals}
    inspection_dates.update(d for d in dates if not external and d not in {getdate(day.meal_date) for day in days if day.docstatus == 1})
    inspection_dates.update(dates if external else [])
    inspection_checks(result, inspection_dates, schedule, policies, scope, links)
    active_policies = period_docs(c.POLICY, scope, ["name"], docstatus=1, from_date=("<=", end), to_date=(">=", monday))
    duties = frappe.get_all("Tongjianyun Weekly Duty", filters={"parenttype": c.POLICY, "parentfield": "weekly_duties",
        "parent": ("in", [p.name for p in active_policies]), "due_date": ("between", [monday, end])},
        fields=["parent", "kind", "due_date", "reference", "employee"]) if active_policies else []
    for duty in duties:
        result.facts.add((c.POLICY, duty.parent, duty.kind, str(duty.due_date), duty.reference, duty.employee))
    staffing_checks(result, site, inspection_dates, scope, monday, end, policies, duties)

    findings = rows(c.FINDING, links[c.FINDING], ["name", "progress", "source", "source_type"])
    handled = {(r.source_type, r.source) for r in findings if r.progress == "已销项"}
    issues = [r.name + " 待复核销项" for r in findings if r.progress != "已销项"]
    for r in rows(ops.OPINION, links[ops.OPINION], ["name", "docstatus", "category"]):
        if not r.docstatus:
            issues.append(r.name + " 家长意见待答复")
        if r.category == "食品安全" and (ops.OPINION, r.name) not in handled:
            issues.append(r.name + " 食品安全意见待整改复核")
    for r in rows(c.COMPANION, links[c.COMPANION], ["name", "evaluation", "docstatus"]):
        if r.docstatus == 1 and r.evaluation != "满意" and (c.COMPANION, r.name) not in handled:
            issues.append("陪餐评价问题待整改复核")
    for r in rows(ops.SAFETY, links[ops.SAFETY], ["name", "docstatus", "finding"]):
        if r.docstatus == 1 and any(x.result == "异常" for x in frappe.get_doc(ops.SAFETY, r.name).checks):
            if (ops.SAFETY, r.name) not in handled:
                issues.append("安全检查异常待整改复核")
    result.check("issues", issues, bool(issues or findings or links[ops.OPINION]))
    bills, payments = [], []
    finance.receipt_issues(links[RECEIPT], bills, payments, result.facts)
    finance.external_issues(accepted, bills, payments, result.facts)
    applicable = bool(links[RECEIPT] or accepted)
    result.check("billing", bills, applicable, "本周无合格收货或园外接收份数")
    if bills and applicable and not payments:
        payments.append("先核实应对账的收货或接收明细")
    result.check("payment", payments, applicable, "本周无对应应付业务")
    journals = rows(c.VOUCHER, links[c.VOUCHER], ["name", "journal_entry", "docstatus", "posting_date", "external_reference"])
    pending = [r.name + " 待审核或过账" for r in journals if r.docstatus != 1 or not r.journal_entry
               or frappe.db.get_value("Journal Entry", r.journal_entry, "docstatus") != 1]
    references = {(getdate(r.posting_date), r.external_reference) for r in journals}
    scheduled_journals = [r for r in duties if r.kind == "会计凭证"]
    for r in scheduled_journals:
        if (getdate(r.due_date), r.reference) not in references:
            pending.append(f"{r.due_date} 缺少计划凭证申请 · {r.reference}")
    result.check("journal", pending, bool(journals or scheduled_journals), "本周无另行申请的会计凭证")
    summary_sources = {"public": "食谱公示", "outside": "成品交接", "kitchen": "厨房周核销",
                       "sample": "食品留样", "companion": "陪餐", "feedback": "班级反馈", "diet": "特殊餐交接"}
    pending_sources = [label for key, label in summary_sources.items() if result.rows[key]["missing"]]
    result.check("summary", ["完成" + "、".join(pending_sources) + "后，系统会自动核实汇总。"] if pending_sources else [])
    return result


@frappe.whitelist(methods=["GET"])
def checklist(name=None, canteen=None, week=None, term_project=None):
    from tongjianyun.canteen_ops.service_flow import SERVICE, resources, site_for_user

    if name:
        doc = c.linked(SERVICE, name)
        site = site_for_user(doc.canteen)
        c.permission(site.company == doc.company)
    else:
        # A manager may inspect the proposed closure against real records before rollout.
        frappe.only_for("System Manager")
        site = site_for_user(canteen)
        if not term_project:
            result = Checklist()
            for key, *_ in RULES:
                result.check(key, ["请先提交覆盖本周的学期膳食项目"] if key == "term" else ["确定学期后可核实适用范围"])
            return dict(rows=[dict(row, links=[]) for row in result.public_rows()], ready=False, changed=False)
        term = c.linked(c.TERM, term_project)
        day = getdate(week)
        c.require(day.weekday() == 0 and term.company == site.company and term.canteen == site.name
                  and term.docstatus == 1 and day in term_weeks(term), "请从覆盖本周的已提交学期查看。")
        doc = frappe._dict(doctype=SERVICE, company=site.company, canteen=site.name, week_start=day, term_project=term.name)
    result = assess(doc, site)
    visible = {r["label"]: r for group in resources() for r in group["items"]}
    from tongjianyun.canteen_ops.service_flow import LABELS
    relevant = {
        "term": (c.TERM,), "tasks": (c.TASK,), "menu": (c.WEEK,), "public": (ops.PUBLIC,),
        "procure": ("Material Request", "Purchase Order"), "receive": (c.DELIVERY, c.RECEIVING),
        "kitchen": (c.DAY,), "outside": (ops.DELIVERY,), "sample": (c.SAMPLE,), "companion": (c.COMPANION,),
        "feedback": (ops.FEEDBACK,), "diet": (ops.HANDOVER,), "safety": (ops.SAFETY,),
        "issues": (ops.OPINION, c.FINDING), "billing": (c.STATEMENT,), "payment": ("Purchase Invoice",),
        "journal": (c.VOUCHER,),
    }
    data = result.public_rows()
    for row in data:
        row["links"] = [visible[n] for n in row["features"] if n in visible]
        if row["key"] == "policy":
            row["links"] = [dict(link, filters={"company": doc.company, "canteen": site.name})
                            if link["kind"] == "DocType" else link for link in row["links"]]
        if row["key"] == "public" and row["missing"] and name:
            from tongjianyun.canteen_ops.family_menu import pending_publication
            menus = result.sources.get(c.WEEK) or []
            action = pending_publication(site, doc.week_start, menus[0] if len(menus) == 1 else None)
            if action and action["kind"] == "new":
                row["create"] = action
            elif not action:
                row["detail"] = ["请有食谱公示权限的负责人打开本周清单，核对并发布家长可见的食谱。"]
        row["records"] = []
        for dt in relevant.get(row["key"], ()):
            names = result.sources.get(dt)
            if names and frappe.has_permission(dt, "read"):
                candidates = frappe.get_list(dt, filters={"name": ("in", names)}, pluck="name", limit_page_length=3)
                row["records"].extend(dict(doctype=dt, name=n, label=LABELS[dt]+" · "+n) for n in candidates
                                      if frappe.has_permission(dt, "read", doc=n))
        if row["missing"] and not row["links"]:
            row["detail"] = ["请由该环节负责人核对原单"]
        elif row["missing"] and "System Manager" not in c.roles() and row["key"] in {
                "procure", "receive", "billing", "payment", "journal", "issues", "roster", "feedback", "diet"}:
            # Identifiers in aggregate checks may refer to HR, finance or class-specific records.
            # Ordinary users drill into the document links filtered for their account.
            row["detail"] = [f"{row['missing']} 项依据待补齐，请按本组要求核对原单。"]
    return dict(rows=data, ready=result.complete, changed=bool(doc.get("archive_proof") and
                (not result.complete or doc.archive_proof != result.digest())))


@frappe.whitelist(methods=["POST"])
def acknowledge_recheck(name):
    from tongjianyun.canteen_ops.service_flow import SERVICE, site_for_user

    doc = c.linked(SERVICE, name, lock=True)
    site = site_for_user(doc.canteen)
    c.permission(doc.company == site.company and doc.docstatus == 1 and doc.workflow_state == "已归档"
                 and "园务负责人" in c.roles() and doc.owner != frappe.session.user)
    c.lock_company(doc.company)
    result = assess(doc, site)
    c.require(result.complete and doc.archive_proof == result.digest(), "当前依据与原归档有差异，请办理修订。")
    if doc.archive_recheck:
        doc.db_set("archive_recheck", 0, update_modified=False)
        doc.add_comment("Info", "已重新核对归档后的业务变更，原归档依据仍然有效。")
