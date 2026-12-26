"""Read only statistics from scoped, real patrols. Exclude tests, questions and model failures from normal rates."""

import json
import re
from collections import Counter, defaultdict
from datetime import timedelta

import frappe
from frappe.utils import getdate

from tongjianyun.canteen_ops import common as c
from tongjianyun.tongjianyun_supervision import regional_alarms as existing
from . import access as a, capture, rules as r


def alarm_rows(sites, start, end):
    if not sites:
        return []
    selected = {}
    for ctx in sites.values():
        selected.setdefault(ctx.co, dict(title=ctx.co, sites={}))["sites"][ctx.id] = ctx.title
    links = frappe.get_all(
        a.ALERT,
        filters=dict(day=["between", [start, end]], canteen=["in", list(sites)]),
        fields=["company", "canteen", "alarm", "task", "camera", "repeated", "recent"],
        limit_page_length=0,
    )
    if not links:
        return []
    index = {x.alarm: x for x in links if sites[x.canteen].co == x.company}
    out = []
    for row in existing._load(frappe._dict(start=str(start), end=str(end)), selected):
        ln = index.get(row["id"])
        if not ln or (ln.company, ln.camera) != (row["company"], row["camera"]):
            continue
        ctx = sites[ln.canteen]
        row.update(
            site_id=ln.canteen, repeated=ln.repeated, recent=str(ln.recent)[:19], images=ctx.can["images"]
        )
        if not ctx.can["images"]:
            for k in ("finding", "owner"):
                row.pop(k, None)
        out.append(row)
    return sorted(out, key=lambda row: row["time"], reverse=True)


def counts(sites, start, end):
    result = defaultdict(Counter)
    if not sites:
        return result
    rows = frappe.db.sql(
        """select company,canteen,day,state,count(*) qty from `tabTjy Patrol Task`
        where company in %(cos)s and canteen in %(sites)s and day between %(start)s and %(end)s
        and kind in %(kinds)s group by company,canteen,day,state""",
        dict(
            cos=tuple({s.co for s in sites.values()}),
            sites=tuple(sites),
            start=start,
            end=end,
            kinds=r.CAPTURES,
        ),
        as_dict=True,
    )
    for row in rows:
        if row.company == sites[row.canteen].co:
            result[row.canteen, str(row.day)][row.state] += int(row.qty)
    return result


def metrics(counter, alarms):
    summary = existing._summary(alarms)
    done = sum(counter[k] for k in ("正常", "已预警", "待核查", "人工核查"))
    normal = counter["正常"]
    return dict(
        planned=sum(counter.values()),
        done=done,
        normal=normal,
        skipped=counter["不适用"],
        rate=round(normal * 100 / done, 1) if done else None,
        running=sum(counter[k] for k in r.ACTIVE),
        errors=counter["失败"] + counter["已超时"] + counter["已取消"],
        held=counter["预算暂停"],
        unknown=counter["待核查"],
        alarms=summary["count"],
        confirmed=summary["confirmed"],
        pending=summary["pending"],
        high=summary["high"],
        closed=summary["closed"],
        false=summary["false"],
        late=summary["late"],
        repeated=sum(x["repeated"] for x in alarms),
        review=summary["review"],
    )


def summarize(sites, start, end, alarms=None):
    alarms = alarm_rows(sites, start, end) if alarms is None else alarms
    cnt = counts(sites, start, end)
    all_counts = Counter()
    by_company = defaultdict(Counter)
    by_day = defaultdict(Counter)
    daily = defaultdict(list)
    schools = defaultdict(list)
    for s in sites.values():
        by_company[s.co] = Counter()
    for (site, day), counters in cnt.items():
        all_counts.update(counters)
        by_company[sites[site].co].update(counters)
        by_day[day].update(counters)
    for row in alarms:
        daily[row["time"][:10]].append(row)
        schools[row["company"]].append(row)
    days = [
        str(getdate(start) + timedelta(days=d)) for d in range((getdate(end) - getdate(start)).days + 1)
    ]
    active = [x for x in alarms if x["status"] != "误报"]
    confirmed = [x for x in active if x["status"] != "待确认"]
    return dict(
        summary=metrics(all_counts, alarms),
        days=[dict(day=day, **metrics(by_day[day], daily[day])) for day in days],
        schools=[dict(company=co, **metrics(n, schools[co])) for co, n in sorted(by_company.items())],
        types=Counter(x["kind"] for x in active).most_common(),
        zones=Counter(x["zone"] for x in active).most_common(20),
        recurring=[
            dict(company=co, point=point, kind=k, count=n)
            for (co, point, k), n in Counter(
                (x["company"], x["label"], x["kind"]) for x in confirmed
            ).most_common(20)
            if n >= 2
        ],
    )


def anonymous(facts, start, end):
    x = facts["summary"]
    return dict(
        开始=str(start),
        结束=str(end),
        完成巡检=x["done"],
        正常=x["normal"],
        无应检人员=x["skipped"],
        待核查=x["unknown"],
        技术异常或取消=x["errors"],
        预算暂停=x["held"],
        待确认=x["pending"],
        确认违规=x["confirmed"],
        已闭环=x["closed"],
        误报=x["false"],
        整改逾期=x["late"],
        高风险含待确认=x["high"],
        预警类型含待确认=_categories(facts["types"]),
    )


def issue(co, site, policy, kind, start, end, *, user="", question="", scheduled=False):
    c.require(policy and policy.enabled, "本校未授权 DeepSeek 巡检分析。")
    scope = {site: frappe._dict(id=site, co=co, title=site, can={"images": False})}
    facts = summarize(scope, start, end)
    if not facts["summary"]["planned"]:
        if scheduled:
            return
        frappe.throw("所选期间尚无正式巡检任务。试测图片不纳入报告。")
    context = anonymous(facts, start, end)
    context["目标"] = question or (kind + "，概述检查覆盖、预警和建议")
    seed = a.key("report", co, site, kind, str(start), str(end))
    event = seed if scheduled else a.key(seed, user, context, policy.revision)
    event, previous = _prior(event, scheduled)
    if previous:
        return previous
    task = capture.new_task(
        co, site, kind, policy, [], event=event, user=user, context=dict(facts=context)
    )
    task.day = end  # date filters on reports refer to coverage, not the generation time
    return capture.put(task)


def date_range(start, end):
    today = getdate()
    first = getdate(start) if start else today
    last = getdate(end) if end else today
    c.require(first <= last <= today and (last - first).days < 93, "请选择截至今天、最长 93 天的期间。")
    return first, last


@frappe.whitelist(methods=["POST"])
def generate(site, kind, start, end, question=""):
    ctx = a.context(site, "manage")
    c.require(kind in r.SINGLE, "请选择日报、周报或问答。")
    start, end = date_range(start, end)
    c.require(kind == "问答" or (end - start).days <= (0 if kind == "日报" else 6), "请核对报告日期。")
    policy, _ = a.get_policy(ctx.co, True)
    if kind == "问答":
        question = _question(question, {ctx.co})
    else:
        question = ""
    name = issue(ctx.co, site, policy, kind, start, end, question=question, user=frappe.session.user)
    a.audit(ctx, "生成" + kind, name, f"{start} 至 {end}")
    return name


def scheduled(policy, cfg, now):
    if not cfg["reports"] or now.hour != 6:
        return
    yesterday = now.date() - timedelta(days=1)
    for site in a.school_sites(policy.company):
        if not a.valid_site(policy.company, site):
            continue
        issue(policy.company, site, policy, "日报", yesterday, yesterday, scheduled=True)
        if now.weekday() == 0:
            issue(
                policy.company,
                site,
                policy,
                "周报",
                yesterday - timedelta(days=6),
                yesterday,
                scheduled=True,
            )


def _prior(seed, scheduled=False):
    """Reuse only identical snapshots. Retrying a failed report also has a stable idempotency key."""
    for _ in range(30):
        previous = frappe.db.get_value(
            a.TASK, dict(event_key=seed), ["name", "state"], as_dict=True, for_update=True
        )
        if not previous:
            return seed, None
        if scheduled or previous.state in (*r.ACTIVE, "已完成"):
            return seed, previous.name
        seed = a.key(seed, previous.name)
    frappe.throw("重试次数过多，请先核查巡检服务。")


def _categories(items):
    # User-defined rule titles may contain point or school names. Send only the shipped vocabulary.
    known = {label for _, label, _ in r.BUILTINS}
    totals = Counter()
    for title, count in items:
        totals[title if title in known else "自定义检查项"] += count
    return dict(totals)


def _question(value, schools):
    try:
        value = r.field(value, 180)
    except ValueError as err:
        frappe.throw(str(err))
    c.require(
        not re.search(r"@|\d{7}|身份证|电话|姓名|住址|幼儿园|小学|中学", value)
        and not any(co in value for co in schools),
        "请仅提问汇总数据，勿提交个人信息或校名。",
    )
    return value


def _comparison_scope(sites):
    eligible = {s.co for s in sites.values() if s.can["manage"] and s.can["images"]}
    if not eligible:
        return {}, {}, ""
    policies = frappe.get_all(
        a.POLICY,
        filters=dict(company=["in", sorted(eligible)], enabled=1),
        fields=["company", "config", "revision"],
        limit_page_length=0,
    )
    grants = {p.company: p.revision for p in policies if json.loads(p.config).get("cross_reports")}
    labels = {f"S{i:03d}": co for i, co in enumerate(sorted(grants), 1)}
    chosen = {k: v for k, v in sites.items() if v.co in grants and v.can["manage"] and v.can["images"]}
    # Do not store the participating schools on a task owned by the billing school.
    token = a.key(sorted(grants.items()), sorted((k, v.co) for k, v in chosen.items()))
    return chosen, labels, token


def comparison_options(sites):
    scoped, labels, _ = _comparison_scope(sites)
    first = {}
    for row in scoped.values():
        first.setdefault(row.co, row.id)
    return [dict(company=co, id=first[co]) for co in labels.values()]


def validate_comparison(task):
    c.permission(task.kind == r.CROSS and task.request_user == frappe.session.user)
    sites, labels, token = _comparison_scope(a.scoped())
    c.permission(
        task.canteen in sites
        and sites[task.canteen].co == task.company
        and len(labels) >= 2
        and json.loads(task.result).get("scope") == token,
        "授权范围发生变化，请重新查询。",
    )
    return labels


@frappe.whitelist(methods=["POST"])
def compare(site, start, end, question):
    """Only explicitly participating schools and managers. The chosen school pays for the single call."""
    start, end = date_range(start, end)
    ctx = a.context(site, "manage")
    policy, _ = a.get_policy(ctx.co, True)
    all_sites = a.scoped()
    sites, labels, token = _comparison_scope(all_sites)
    c.permission(
        site in sites and len(labels) >= 2 and policy and policy.enabled,
        "至少需要两所学校单独授权跨校汇总。",
    )
    question = _question(question, {s.co for s in all_sites.values()})
    result = summarize(sites, start, end)
    c.require(result["summary"]["planned"], "所选期间尚无正式巡检任务。")
    facts = anonymous(result, start, end)
    facts["目标"] = question
    school_rows = {s["company"]: s for s in result["schools"]}
    facts["各校"] = {
        key: {
            k: school_rows[co][k]
            for k in (
                "done",
                "normal",
                "skipped",
                "unknown",
                "pending",
                "confirmed",
                "closed",
                "false",
                "late",
                "high",
            )
        }
        for key, co in labels.items()
    }
    facts["口径"] = (
        "按学校代号作答。各校数据依次为完成、正常、无应检人员、待核查、待确认、确认违规、闭环、误报、逾期、高风险含待确认。完成为零不表示安全。"
    )
    c.require(len(a.encode(facts).encode()) < 60000, "学校过多，请缩小授权范围后再分析。")
    event, previous = _prior(a.key("comparison", ctx.id, token, facts, frappe.session.user))
    if previous:
        return previous
    task = capture.new_task(
        ctx.co,
        site,
        r.CROSS,
        policy,
        [],
        event=event,
        user=frappe.session.user,
        context=dict(facts=facts, scope=token),
    )
    ident = capture.put(task)
    a.audit(ctx, "跨校问答", ident, f"{start} 至 {end} · 共 {len(labels)} 所学校")
    return ident
