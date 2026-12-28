"""Desk endpoints. Never accept roles, company filters or asserted totals from a browser."""

from datetime import date
import json

import frappe
from frappe.utils import getdate, now_datetime, get_system_timezone

from tongjianyun import business_roles as roles, native_flow
from tongjianyun.canteen_ops import common as c
from tongjianyun.tongjianyun_patrol.access import data
from tongjianyun.tongjianyun_school import access as school
from . import access, records, rules, sources

OVERVIEW = ["director", "vision", "patrol", "safety", "stock", "menu", "funds"]
READ = {
    "": OVERVIEW,
    "check": ["vision", "kitchen"],
    "menu": ["menu"],
    "stock": ["stock", "buyer"],
    "cost": ["cost"],
    "funds": ["funds", "cost"],
    "scenario": ["cost"],
    "trace": ["delivery"],
    "report": list(rules.BY_ID),
    "risk": OVERVIEW + ["cost", "buyer"],
    "abilities": list(rules.BY_ID),
}
HISTORY = {
    "runs": ["run"],
    "audit": ["audit"],
    "tasks": ["task"],
    "": ["run", "task"],
    **{k: [k] for k in records.BOOKS},
}


def selected(value):
    try:
        d = date.fromisoformat(value) if value else getdate()
        if 2000 <= d.year <= 2100:
            return d
    except (TypeError, ValueError):
        pass
    frappe.throw("请选择有效的业务日期。")


def flow_brief(company, canteen, day):
    sites = [
        v
        for v in access.scoped().values()
        if not v.regional
        and (not company or v.co == company)
        and (not canteen or v.id == canteen)
    ]
    if len(sites) != 1:
        return {"提示": "请指定本人有管理权限的一所学校和食堂。"}
    ctx = sites[0]
    cfg = records.policy(ctx)[0]
    codes = [k for k in OVERVIEW if k not in cfg["disabled"]]
    facts = sources.metrics(sources.collect(ctx, day, codes))
    return {
        "日期": str(day),
        "汇总": {rules.BY_ID[k][2]: v for k, v in facts.items()},
        "触发项": [x["label"] for x in rules.findings(facts, cfg)],
        "口径": "食谱按周，备料看未来七天，对账按月。视觉仅供人工核实。缺项不能解释为零。",
        "入口": "/desk/ai-center",
    }


def profiles():
    return [
        dict(
            code=code,
            title=title,
            role=roles.LABELS.get(getattr(roles, role), getattr(roles, role)),
            subject=subject,
            desc=desc,
            tab=tab,
            tests=rules.SIGNALS.get(code, ()),
        )
        for code, role, title, subject, desc, tab in rules.PROFILES
    ]


def flow_usage():
    # Native Flow has no reliable school attribution. Never sum it into school-level spending.
    first = getdate().replace(day=1)
    result = {"本人本月运行": 0, "有用量记录": 0, "输入 Token": 0, "输出 Token": 0}
    for row in frappe.db.sql(
        """select r.usage from `tabFlow Run` r
        join `tabFlow Session` s on s.name=r.session
        where s.owner=%s and r.owner=%s and s.agent=%s and r.creation>=%s""",
        (frappe.session.user, frappe.session.user, native_flow.AGENT, first),
        as_dict=True,
    ):
        result["本人本月运行"] += 1
        x = frappe.parse_json(row.usage) if row.usage else {}
        if isinstance(x, dict) and all(
            type(x.get(k)) is int for k in ("input_tokens", "output_tokens")
        ):
            result["有用量记录"] += 1
            result["输入 Token"] += x["input_tokens"]
            result["输出 Token"] += x["output_tokens"]
    if not result["有用量记录"]:
        result["输入 Token"] = result["输出 Token"] = None
    return result


@frappe.whitelist(methods=["POST"])
def view(site="", tab="", day="", search=""):
    sites = access.scoped()
    c.permission(sites and isinstance(tab, str) and tab in access.visible_routes(sites))
    c.permission(isinstance(site, str) and (not site or site in sites))
    ctx = sites[site or next(iter(sites))]
    day = selected(day)
    result = dict(
        site=ctx.id,
        regional=ctx.regional,
        day=str(day),
        now=now_datetime(),
        tab=tab,
        sites=[dict(id=x.id, co=x.co, title=x.title) for x in sites.values()],
        timezone=get_system_timezone(),
        flow=sources.flow(),
    )
    if ctx.regional:
        result.update(
            regions=sources.regional(sites, day),
            data={"patrol": sources.topic(ctx, "patrol", day)},
        )
        return result
    cfg, revision, _ = records.policy(ctx)
    result.update(config=cfg, revision=revision, profiles=profiles())
    if tab in READ:
        details = sources.collect(ctx, day, READ[tab])
        result.update(
            data=details,
            findings=rules.findings(sources.metrics(details), cfg),
            visual=bool(ctx.visual),
            patrol=bool(ctx.patrol),
        )
        if tab == "stock" and "stock" in sources.metrics(details):
            result["materials"] = sources.stock(ctx, day)
        if tab == "trace":
            c.require(isinstance(search, str) and len(search) <= 100, "检索条件过长。")
            result["receipts"] = sources.trace(ctx, day, search.strip())
    if tab in HISTORY:
        if not tab:
            rows = records.fetch(ctx, ["task"], "待跟进", 0) + records.fetch(
                ctx, ["run"], limit=3
            )
        else:
            rows = records.fetch(ctx, HISTORY[tab], limit=0 if tab == "tasks" else 100)
        allowed = sources.accessible(ctx) if rows and tab in ("", "tasks") else set()
        result["rows"] = []
        for row in rows:
            row.payload = json.loads(row.payload)
            if row.kind == "task" and row.payload["code"] not in allowed:
                continue
            if row.kind == "run":
                row.payload.pop("snapshot", None)
            result["rows"].append(row)
        if tab in ("", "tasks"):
            inactive = records.sample_reminder_status(ctx.co, ctx.id, result["rows"])
            for row in result["rows"]:
                if row.name in inactive:
                    row.state = inactive[row.name]
            if not tab:
                result["rows"] = [r for r in result["rows"] if r.name not in inactive]
    if tab in ("", "services", "tools", "usage", "schedule"):
        from .setup import JOB

        result["services"] = sources.services(ctx)
        result["registered"] = bool(
            frappe.db.exists("Scheduled Job Type", dict(method=JOB, stopped=0))
        )
        if result["flow"] and tab == "usage":
            result["personal"] = flow_usage()
    if tab in ("menu", "stock", "cost", "funds", "trace", "check", "risk", "report"):
        library = records.fetch(ctx, ["knowledge", "experience", "feedback"], "已采纳")
        result["library"] = [
            dict(label=x.label, text=json.loads(x.payload)["text"]) for x in library
        ]
    return result


@frappe.whitelist(methods=["POST"])
def change(site, action, args):
    ctx = access.context(site)
    x = data(args, 15000)
    if action == "configure":
        records.configure(ctx, x.get("revision"), x.get("config"))
    elif action == "run":
        k = x.get("code", "")
        c.require(
            isinstance(k, str) and (not k or k in rules.BY_ID), "请选择要运行的助手。"
        )
        return records.run(ctx, getdate(), [k] if k else None)
    elif action == "snapshot":
        doc = records.get_record(ctx, x.get("name"))
        c.permission(doc.kind == "run")
        old = json.loads(doc.payload).get("snapshot", {})
        allowed = sources.accessible(ctx)
        current = sources.metrics(
            sources.collect(ctx, getdate(doc.day), [k for k in old if k in allowed])
        )
        # Do not reveal another operator's personal queue, removed fields or revoked metrics.
        return {
            k: dict(facts={a: b for a, b in fields.items() if a in current[k]})
            for k, fields in old.items()
            if k in current and (k != "director" or doc.actor == frappe.session.user)
        }
    elif action == "submit":
        records.submit(ctx, x.get("kind"), x.get("label"), x.get("text"))
    elif action == "review":
        records.review(ctx, x.get("name"), x.get("state"), x.get("reason"))
    elif action == "simulate":
        try:
            return rules.forecast(
                *(x.get(k) for k in ("persons", "meals", "price", "change", "waste"))
            )
        except ValueError:
            frappe.throw("请核对人数、餐次、单价、价格变化和损耗率。")
    else:
        frappe.throw("操作无效。")
    return True


@frappe.whitelist(methods=["POST"])
def follow(site, name, note):
    c.permission(isinstance(site, str) and isinstance(name, str))
    actual = next((v[site] for v in school.schools().values() if site in v), None)
    c.permission(actual and name in {x["name"] for x in records.personal(actual)})
    ctx = frappe._dict(filters=dict(company=actual.company, canteen=actual.name))
    c.permission(records.get_record(ctx, name).kind == "task")
    ctx.staff_follow = True
    records.review(ctx, name, "已跟进", note)
    return True
