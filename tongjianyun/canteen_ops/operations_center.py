"""Daily operating checks and scoped follow-up. Reading never writes business documents."""
from collections import Counter
from datetime import timedelta

import frappe
from frappe.utils import getdate, now_datetime

from tongjianyun import business_roles as roles
from tongjianyun.canteen_ops import (
    common as c, credential_opening as credentials, home_tasks, meal_operations as ops,
    service_flow as flow,
)

DAY = timedelta(days=1)
READY, REVIEW, BLOCKED, LATER, SKIP = "已核对", "待核对", "需处理", "未到时间", "无需办理"
TABS = {"readiness": "供餐准备", "issues": "异常中心", "director": "经营分析", "forecast": "库存与采购"}
DUTIES = {"采购与验收": roles.BUYER, "库存": roles.STOCK, "供餐": roles.KITCHEN,
          "人员与证照": roles.DIRECTOR, "食品安全": roles.HEALTH, "财务": roles.FINANCE}


def scope(canteen):
    from tongjianyun.canteen_ops import flow_assistant

    c.permission(frappe.has_permission(c.CANTEEN, "read"))
    return flow_assistant._scope(canteen)


def dashboard_tabs(site):
    from tongjianyun.canteen_ops import supply_outlook

    indoor = site.service_mode != "园外供餐"
    tabs = {"readiness": TABS["readiness"], "issues": TABS["issues"]}
    if indoor and supply_outlook.is_allowed():
        tabs["forecast"] = TABS["forecast"]
    if (indoor and frappe.has_permission(c.WEEK, "read") and frappe.has_permission(c.DAY, "read")
            and c.roles().intersection((*roles.ADMIN_ROLES, roles.STOCK, roles.KITCHEN, roles.HEALTH, "System Manager"))):
        tabs["station"] = "厨房工作台"
    if can_analyze():
        from tongjianyun.canteen_ops import settlement_preview
        if settlement_preview.is_allowed():
            tabs["settlement"] = "对账草稿"
        tabs["director"] = TABS["director"]
    return tabs


def can_analyze():
    return bool(frappe.session.user == "Administrator" or
                c.roles().intersection((*roles.ADMIN_ROLES, roles.FINANCE)))


def period_date(value):
    day = getdate(value or getdate())
    c.require(day and abs((day - getdate()).days) <= 3660, "请选择十年内的业务日期。")
    return day


def _list(dt, label, filters):
    if frappe.has_permission(dt, "read"):
        return dict(kind="list", doctype=dt, filters=filters, label=label)


def _component(key, day, label):
    return dict(kind="control", view=key, date=str(day), label=label)


def check(key, title, state, note, role, action=None):
    return dict(key=key, title=title, state=state, note=note, role=role, action=action)


def staff_checks(site, day):
    """Count actual shift coverage for this date, without exposing employee names."""
    from tongjianyun import canteen_staffing as staff

    if not credentials.visible_at(site):
        return []
    rule_link = _list(staff.RULE, "检查岗位配置", dict(company=site.company, canteen_name=site.canteen_name))
    cert_link = _list(c.CREDENTIAL, "核对健康证", dict(company=site.company, canteen=site.name, subject_kind="从业人员"))
    rules = frappe.get_all(staff.RULE, filters={
        "company": site.company, "canteen_name": site.canteen_name, "docstatus": 1,
        "start_date": ("<=", day), "end_date": (">=", day),
    }, fields=["name", "start_date", "end_date", "day_scope", "shift_type", "shift_location",
               "designation", "department", "coverage_start", "coverage_end", "minimum_staff"])
    rules = [r for r in rules if r.day_scope != staff.WEEKDAYS or day.weekday() < 5]
    people, gap, unknown = set(), 0, True
    if rules and frappe.db.exists("DocType", staff.SHIFT):
        roster = staff.Roster(site.company, day, day, now_datetime(), weekly_evidence=True)
        matched = {slot.assignment.name: slot.assignment.employee for slots in roster.slots.values() for slot in slots}
        unknown = False
        for rule in rules:
            line = roster.coverage(rule, day).data
            if line.get("plan_gap") is None:
                unknown = True
                continue
            gap += max(0, line["plan_gap"])
            people.update(matched[name] for name in line["assignments"] if matched.get(name))
    state = BLOCKED if gap else REVIEW if unknown or not people else READY
    text = f"已匹配 {len(people)} 人，岗位缺口 {gap} 人次" if rules else "未见当日生效的岗位配置，请先确认适用日。"
    if unknown and rules:
        text += "，部分班次缺少排班依据"
    result = [check("shifts", "厨房排班", state, text, roles.DIRECTOR, rule_link)]
    if people:
        records = credentials._documents(site, "从业人员", viewer=True)
        missing = len(credentials._missing_people(people, records, day))
        result.append(check("health", "从业人员健康证", REVIEW if missing or unknown or gap else READY,
                            f"已匹配排班 {len(people)} 人，其中 {missing} 人未见有效凭证。请核对证照及排班范围。",
                            roles.HEALTH, cert_link))
    else:
        shift_link = _list(staff.SHIFT, "安排班次", dict(company=site.company)) if rules and (
            frappe.db.exists("DocType", staff.SHIFT) and frappe.has_permission(staff.SHIFT, "read")
        ) else rule_link
        result.append(check("health", "从业人员健康证", REVIEW,
                            "暂无可核对的当日排班。请先确认岗位和班次，再按上岗名单核对健康证。",
                            roles.DIRECTOR, shift_link))
    return result


def forecast_check(line):
    if line["shortages"]:
        return BLOCKED, f'{line["shortages"]} 行仍有缺口，先核对采购申请和到货计划。'
    if line.get("unconfirmed"):
        return REVIEW, f'{line["unconfirmed"]} 行预计到货尚未匹配足量、按期的接单批次，请核对供应商和补送安排。'
    if line["review"]:
        return REVIEW, f'{line["review"]} 行计量或资料待核对。'
    if line["requested"] or line["expected"]:
        return REVIEW, f'{line["items"]} 行需求中，{line["requested"]} 行依赖申请，{line["expected"]} 行依赖预计到货。请核对实收。'
    if line["status"] == "已覆盖" and line["items"]:
        return READY, f'{line["items"]} 行需求已由库存或已领用量覆盖。'
    return REVIEW, line["status"] + "，请核对食谱与领用依据。"


def _overview(site, day):
    from tongjianyun.canteen_ops import home

    load = home._external if site.service_mode == "园外供餐" else home._internal
    days, menu, note, closed = load(site, flow.monday_of(day), [str(day)], str(getdate()))
    return days[str(day)], menu, note, str(day) in closed


def _delivery_check(site, day, filters, *, scheduled_only=False):
    from tongjianyun.canteen_ops import supplier_progress
    names = [r.name for r in home_tasks.visible(c.DELIVERY, filters)]
    if scheduled_only and not names:
        return None
    receipts = home_tasks.visible(c.RECEIVING, dict(company=site.company, canteen=site.name,
                                    delivery=("in", names), docstatus=1)) if names else []
    rows = flow.readable({c.DELIVERY: names, c.RECEIVING: [r.name for r in receipts]}, tracking=True)
    rows.update({flow.ORDER: [], flow.RFQ: [], flow.QUOTE: []})
    supplier_progress.enrich(rows, site, summary=True)
    groups = supplier_progress.grouped(rows, now_datetime())
    batches = [b for g in groups for b in g["batches"]]
    pending = sum(not b["arrived"] and b["status"] != "拒接" for b in batches)
    waiting = sum(b["arrived"] and not b["stocked"] for b in batches)
    risks = Counter(risk for b in batches for risk in b["risks"])
    state = REVIEW
    if risks or (pending and day < getdate()):
        state = BLOCKED
    elif pending and day > getdate():
        state = LATER
    elif batches and all(b["stocked"] for b in batches):
        state = READY
    note = (f"可见 {len(batches)} 批，{pending} 批待到货，{waiting} 批到货待核对入库。"
            if batches else "未见该日配送批次，请结合库存确认是否需要配送。")
    if risks:
        note += "、".join(f"{key} {count} 批" for key, count in risks.items()) + "，请跟进处置或补送。"
    return check("delivery", "供应商配送", state, note, roles.BUYER, _list(c.DELIVERY, "查看批次", filters))


def checks(site, day):
    from tongjianyun.canteen_ops import briefing, supply_outlook, term_schedule

    result = []
    indoor = site.service_mode != "园外供餐"
    base = dict(company=site.company, canteen=site.name)
    can_menu = frappe.has_permission(c.WEEK if indoor else ops.PUBLIC, "read")
    meal_rows, link, note, closed = _overview(site, day) if can_menu else ([], None, "", False)
    active = [r for r in meal_rows if r["status"] not in ("已停供", "未安排", "无供餐", "未编排")]
    week_link = dict(kind="week-flow", week=str(flow.monday_of(day)), canteen=site.name, label="核对本周流程")
    if can_menu:
        suspended = any(r["status"] in ("已停供", "无供餐") for r in meal_rows)
        if not active and (suspended or term_schedule.off_service_day(site, day)):
            text = "所选日期没有需执行的餐次。" if suspended else "学期供餐日历当日不供餐，无需核对食谱或备餐。"
            result.append(check("menu", "供餐安排", SKIP, text, roles.HEALTH, link or week_link))
            if indoor and frappe.has_permission(c.DELIVERY, "read"):
                filters = dict(base, expected_on=str(day), docstatus=["<", 2])
                delivery = _delivery_check(site, day, filters, scheduled_only=True)
                if delivery:
                    result.append(delivery)
            return result
        missing = sum(not r.get("menu") or r["status"] in ("待编排", "待核对") for r in active)
        approved = not indoor or bool(link and frappe.db.get_value(c.WEEK, link["name"], "docstatus") == 1)
        state = REVIEW if not active else BLOCKED if missing or not approved else READY
        text = (f"计划 {len(active)} 餐，{missing} 餐待补或待核对。" + ("食谱尚未审核。" if not approved else "")
                if active else note or "未见当日供餐计划，请确认供餐日历或停供安排。")
        action = link or week_link
        if not indoor:
            rejected = [r for r in active if r["status"] in ("已拒收", "部分拒收")]
            pending = [r for r in active if r["status"] == "待交接"]
            if rejected or pending:
                text += f"园外供餐有 {len(rejected)} 餐拒收或部分拒收，{len(pending)} 餐待交接。"
                if rejected or missing or day < getdate():
                    state = BLOCKED
                else:
                    state = LATER if day > getdate() else REVIEW
                action = (rejected or pending)[0].get("action") or action
        result.append(check("menu", "食谱与供餐计划", state, text, roles.HEALTH, action))
        if not active and link:
            return result
        if active:
            counts = [r.get("planned") for r in active]
            ref = "、".join(f'{r["slot"]} {r.get("planned") if r.get("planned") is not None else "待核"}' for r in active)
            can_check_school = briefing.permitted("school")
            uncertain = not all(n and n > 0 for n in counts) or not can_check_school
            if can_check_school:
                school = briefing.describe(site, "school", day)["facts"]
                empty = school.get("未见在册学生班级", 0)
                ref += f'。可见在册 {school.get("当日可见在册学生", "待核")} 人，{empty} 个班未见在册档案。'
                enrolled = school.get("当日可见在册学生")
                uncertain |= bool(empty or not enrolled)
                from tongjianyun.student_presence import kitchen_population
                population = kitchen_population(site.company, day) if enrolled and not empty else None
                if population and population["enrolled"] == enrolled:
                    expected = population["expected"]
                    ref += f'整日请假 {population["leave"]} 人，应到 {expected} 人。'
                    differences = [f'{r["slot"]} {r["planned"] - expected:+d}' for r in active
                                   if r.get("planned") and r["planned"] != expected]
                    if differences:
                        ref += "计划与应到相差（人）：" + "、".join(differences) + "。请核对分餐和陪餐人数。"
                        uncertain = True
                elif enrolled and not empty:
                    ref += "无法核对全校请假人数，请核对班级和在册范围。"
                    uncertain = True
            else:
                ref += "。本岗位仅显示计划人数，请由园方核对名册。"
            result.append(check("population", "就餐计划人数", REVIEW if uncertain else READY, ref, roles.DIRECTOR, link or week_link))
            if indoor and briefing.permitted("menu"):
                nutrition = briefing.describe(site, "menu", day)["facts"]
                rate = nutrition.get("周营养达标率（%）")
                estimated = nutrition.get("含估算指标", 0)
                state = READY if rate == 100 and not estimated and not nutrition.get("待补或待编排指标") else REVIEW
                text = f"周指标达标率 {rate}%，含估算 {estimated} 项。" if rate is not None else "尚未取得可核对的周营养快照。"
                result.append(check("nutrition", "周营养校验", state, text, roles.HEALTH, link or week_link))
    hold = None
    if (not closed and indoor and active and day <= getdate() and getattr(site, "kitchen_warehouse", None)
            and frappe.has_permission(c.DAY, "read")):
        from tongjianyun.meal_kitchen import planned_stock_hold
        hold = planned_stock_hold(site.company, site.kitchen_warehouse, day)
        if hold:
            target = home_tasks.form(c.DAY, hold["day_name"], "核对日结", view="close") if hold["day_name"] else None
            result.append(check("execution", "厨房日结与领用", BLOCKED, hold["message"], roles.KITCHEN, target))
    if not closed and indoor and supply_outlook.is_allowed() and day >= getdate():
        snapshot = supply_outlook.preview(site.name, str(day))
        state, text = forecast_check(snapshot["days"][0])
        result.append(check("stock", "账面库存覆盖" if hold else "食材备料", state, text, roles.STOCK, _component("forecast", day, "核对缺口")))
    if indoor and briefing.permitted("buy"):
        summary = briefing.describe(site, "buy", day)
        facts = summary["facts"]
        gaps, pending = facts.get("需核对报价渠道的询价单", 0), facts["待下单明细"]
        if pending or gaps:
            source = next((s for s in summary["sources"] if s.get("doctype") == flow.RFQ), None)
            result.append(check("buy", "采购与报价", BLOCKED if gaps else REVIEW,
                                f"本周 {pending} 行待下单，{gaps} 份询价单需核对报价渠道。", roles.BUYER,
                                source or next(iter(summary["sources"]), week_link)))
    if indoor and frappe.has_permission(c.DELIVERY, "read"):
        filters = dict(base, expected_on=str(day), docstatus=["<", 2])
        result.append(_delivery_check(site, day, filters))
    if frappe.has_permission(ops.DIET, "read"):
        filters = dict(base, from_date=["<=", str(day)], to_date=[">=", str(day)], docstatus=1)
        plans = home_tasks.visible(ops.DIET, filters)
        state = SKIP if not plans else LATER if day > getdate() else REVIEW
        result.append(check("diet", "特殊膳食", state, f"可见 {len(plans)} 份生效安排。" + ("请按餐次核对替代餐及交接。" if plans else ""),
                            roles.HEALTH, _list(ops.DIET, "核对特殊餐", filters)))
    if indoor and not closed:
        result.extend(staff_checks(site, day))
    return result


def summarize(rows):
    counts = Counter(r["state"] for r in rows)
    return dict(total=len(rows), ready=counts[READY], review=counts[REVIEW], blocked=counts[BLOCKED],
                later=counts[LATER], skipped=counts[SKIP])


@frappe.whitelist(methods=["GET", "POST"])
def readiness(canteen, date=None):
    site = scope(canteen)
    day = period_date(date or getdate() + DAY)
    rows = checks(site, day)
    priority = {BLOCKED: 0, REVIEW: 1, LATER: 2, READY: 3, SKIP: 4}
    return dict(date=str(day), rows=sorted(rows, key=lambda r: priority[r["state"]]), counts=summarize(rows))
