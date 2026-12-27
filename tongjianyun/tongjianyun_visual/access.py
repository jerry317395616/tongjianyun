"""Server-side boundaries shared by visual review pages and dedicated ingestion."""

import json
import secrets

import frappe
from frappe.utils import getdate, now_datetime
from frappe.utils.modules import is_module_visible

from tongjianyun import business_roles as roles
from tongjianyun import student_presence as presence
from tongjianyun.canteen_ops import common as c, meal_operations as ops
from tongjianyun.tongjianyun_patrol import access as patrol
from tongjianyun.tongjianyun_school import access as school
from tongjianyun.tongjianyun_supervision import menu_access, directory
from . import rules as r
from .setup import MODULE, SHELL, PAGE

POLICY = "Tjy Visual Policy"
CHANNEL = "Tjy Visual Channel"
EVENT = "Tjy Visual Event"
DECISION = "Tjy Visual Decision"
DASH = {"", "pending", "history", "accuracy"}
STAFF = {"staff", "events", "staff-issues", "month", "staff-stats"}
MEALS = {"meals", "classes", "slots", "gaps", "meal-stats"}
SETTINGS = {"cameras", "zones", "rules", "schedule", "privacy"}
TERMINALS = {"phone", "devices", "online", "captures"}
MEDIA = {"photos", "videos", "exceptions"}
ADMIN = MEDIA | {"storage"} | SETTINGS | {"usage"} | TERMINALS
encode = patrol.encode
key = patrol.key
parse = patrol.data
ROLE_SET = (roles.ADMIN, roles.DIRECTOR, roles.SAFETY, roles.HEALTH, roles.TEACHER)


def guard(fn, *args, **kw):
    try:
        return fn(*args, **kw)
    except (ValueError, TypeError, OverflowError, KeyError) as exc:
        message = str(exc)
        if (
            type(exc) is ValueError
            and message
            and not message.isascii()
            and len(message) <= 120
            and "<" not in message
        ):
            frappe.throw(message)
        frappe.throw("参数格式不正确，请检查后重试。")


def scope():
    c.permission(is_module_visible(MODULE))
    assigned, admin = school.identity()
    c.permission(admin or assigned.intersection(ROLE_SET))
    deny = menu_access.restrictions()[0]
    teacher_only = not admin and not assigned.intersection((roles.DIRECTOR, roles.HEALTH, roles.SAFETY))
    permitted_batches = None if admin else c.allowed_values(presence.BATCH)
    if teacher_only and not permitted_batches:
        return {}
    result = {}
    for co, sites in school.schools().items():
        if co in deny.get("Page:" + PAGE, ()):
            continue
        manage = admin or (
            roles.DIRECTOR in assigned
            and not c.allowed_values(c.CANTEEN)
            and not permitted_batches
            and not c.allowed_values("Employee")
        )
        people = manage and co not in deny.get("DocType:Employee", ())
        meals = co not in deny.get("DocType:" + ops.FEEDBACK, ()) and co not in deny.get(
            "DocType:" + presence.BATCH, ()
        )
        tabs = (
            DASH
            | (STAFF if people else set())
            | (MEALS if meals else set())
            | (ADMIN if manage and people and meals else set())
        )
        if not people and not meals:
            continue
        for site, doc in sites.items():
            if permitted_batches and not frappe.db.exists(
                presence.BATCH, {"name": ["in", list(permitted_batches)], "company": co, "disabled": 0}
            ):
                continue
            result[site] = frappe._dict(
                id=site,
                co=co,
                title=doc.canteen_name or site,
                site=doc,
                allowed=permitted_batches,
                manage="privacy" in tabs,
                staff=people,
                meals=meals,
                tabs=tabs,
                review_meals=meals and (manage or bool(assigned.intersection((roles.SAFETY, roles.HEALTH)))),
                kitchen=co not in deny.get("DocType:" + c.DAY, ()) and frappe.has_permission(c.DAY, "read"),
                filters=dict(company=co, canteen=site),
                user=frappe.session.user,
            )
    return result


def visible_routes():
    if (
        frappe.flags.in_install
        or frappe.flags.in_migrate
        or not frappe.db.table_exists(POLICY)
        or (frappe.session.user != "Administrator" and not set(frappe.get_roles()).intersection(ROLE_SET))
    ):
        return set()
    try:
        return set().union(*(ctx.tabs for ctx in scope().values()))
    except frappe.PermissionError:
        return set()


def filter_boot(bootinfo):
    sidebars = bootinfo.get("module_sidebars") or {}
    dock = bootinfo.get("dock") or {}
    if SHELL not in sidebars and not any(i.get("link_to") == SHELL for i in dock.get("tongjianyun", [])):
        return
    tabs = visible_routes()
    if SHELL in sidebars:
        side = sidebars[SHELL]
        items = [
            i for i in side.get("items", []) if i.get("link_to") == PAGE and (i.get("route") or "") in tabs
        ]
        bootinfo["module_sidebars"] = {**sidebars, SHELL: frappe._dict({**side, "items": items})}
    if not tabs:
        bootinfo["dock"] = {
            **dock,
            "tongjianyun": [i for i in dock.get("tongjianyun", []) if i.get("link_to") != SHELL],
        }


def context(site, tab="", sites=None):
    c.permission(isinstance(site, str) and isinstance(tab, str))
    ctx = (sites if sites is not None else scope()).get(site)
    c.permission(ctx and tab in ctx.tabs, "无权查看此学校、食堂或核验项目。")
    return ctx


def policy(ctx, lock=False):
    if lock:
        c.permission(
            frappe.db.get_value(
                c.CANTEEN, {**{"name": ctx.id, "company": ctx.co}, "disabled": 0}, "name", for_update=True
            )
        )
    name = frappe.db.get_value(POLICY, ctx.filters, "name", for_update=lock)
    obj = frappe.get_doc(POLICY, name, for_update=lock) if name else None
    return obj, json.loads(obj.config) if obj else r.defaults()


def groups(ctx, day=None):
    if not ctx.meals:
        return {}
    f = dict(company=ctx.co, disabled=0)
    if ctx.allowed:
        f["name"] = ["in", list(ctx.allowed)]
    return {
        row.name: row.batch_name or row.name
        for row in frappe.get_all(
            presence.BATCH,
            filters=f,
            fields=["name", "batch_name", "disabled", "start_date", "end_date"],
            order_by="name",
        )
        if day is None or presence.covers(row, day)
    }


def employees(ctx):
    if not ctx.staff:
        return {}
    return {
        row.name: row
        for row in frappe.get_all(
            "Employee",
            filters=dict(company=ctx.co, status="Active"),
            fields=[
                "name",
                "employee_name",
                "designation",
                "user_id",
                "default_shift",
                "date_of_joining",
                "relieving_date",
                "holiday_list",
            ],
            order_by="employee_name,name",
        )
    }


def points(ctx):
    return {k: p for k, p in patrol.cameras(ctx.co, {ctx.id: ctx.title}).items() if not p.disabled}


def audit(ctx, action, subject, note=""):
    directory._event("视觉核验·" + action, subject, note, ctx.co)


def signal():
    frappe.publish_realtime("tjy_visual_update", {}, user=frappe.session.user, after_commit=True)


def settings(ctx):
    from tongjianyun.tongjianyun_patrol.provider import ready

    doc, cfg = policy(ctx)
    roster = employees(ctx)
    sources = points(ctx)
    phones = {row.camera: not row.disabled for row in frappe.get_all(
        "Tjy Visual Terminal",filters=ctx.filters,fields=["camera","disabled"]
    )}
    # The desk needs only a yes/no indicator. Do not reveal gateway accounts or another school's keys.
    mapping = frappe.conf.get("tjy_visual_sources")
    paired = {
        code
        for codes in (mapping.values() if isinstance(mapping, dict) else ())
        if isinstance(codes, list)
        for code in codes
        if isinstance(code, str) and code in sources
    }
    today = getdate()
    assigned = set()
    if roster:
        assigned = {
            row.employee
            for row in frappe.get_all(
                "Shift Assignment",
                filters=dict(
                    company=ctx.co,
                    employee=["in", list(roster)],
                    docstatus=1,
                    status="Active",
                    start_date=["<=", today],
                ),
                fields=["employee", "end_date"],
            )
            if not row.end_date or getdate(row.end_date) >= today
        }
    last = {
        row.camera: row
        for row in frappe.get_all(
            CHANNEL, filters=ctx.filters, fields=["camera", "health", "heartbeat", "pending", "last_shot"]
        )
    }

    def health(row):
        if not row or not row.heartbeat:
            return "未连接"
        if (now_datetime() - row.heartbeat).total_seconds() > 120:
            return "离线"
        return row.health

    return dict(
        cfg=cfg,
        revision=doc.revision if doc else "",
        approval=json.loads(doc.approval or "{}") if doc else {},
        people=[
            dict(
                id=k,
                label=p.employee_name or k,
                duty=p.designation or "",
                shift=p.default_shift or "",
                assigned=k in assigned,
            )
            for k, p in roster.items()
        ],
        groups=groups(ctx, getdate()),
        ready=ready(),
        cameras=[
            dict(
                id=k,
                label=p.point_label,
                zone=p.zone,
                phone=k in phones,
                paired=phones.get(k,k in paired),
                health="终端停用" if k in phones and not phones[k] else health(last.get(k)),
                last=last[k].last_shot if k in last else None,
                heartbeat=last[k].heartbeat if k in last else None,
            )
            for k, p in sources.items()
        ],
    )


def persist(ctx, doc, cfg, approval, action):
    if not doc:
        doc = frappe.get_doc(dict(doctype=POLICY, **ctx.filters))
    doc.update(
        dict(
            enabled=int(cfg["staff"] or cfg["meal"]),
            revision=secrets.token_hex(12),
            config=encode(cfg),
            approval=encode(approval),
        )
    )
    doc.save(ignore_permissions=True)
    from .media import prune

    prune(dict(company=ctx.co, canteen=ctx.id), cfg, approval, now_datetime())
    audit(
        ctx, action, doc.name, f"策略 {doc.revision} · 教职工 {int(cfg['staff'])} · 就餐 {int(cfg['meal'])}"
    )
    signal()


@frappe.whitelist(methods=["POST"])
def save(site, revision, config, consent=""):
    directory._locked()
    ctx = context(site, "privacy")
    doc, old = policy(ctx, True)
    c.require((doc.revision if doc else "") == revision, r.STALE)
    raw = dict(parse(config, 160000))
    raw.pop("archive", None)
    cfg = guard(r.policy, raw, points(ctx), groups(ctx))
    if "archive" in old:
        cfg["archive"] = old["archive"]
    cfg["roster"] = old["roster"]
    approval = json.loads(doc.approval or "{}") if doc else {}
    if cfg["staff"] or cfg["meal"]:
        from tongjianyun.tongjianyun_patrol.provider import ready

        c.require(ready(), "请先配置并启用 Flow 中的 DeepSeek 服务。")
        grant = parse(consent)
        proof = guard(r.text, grant.get("proof"), 80)
        expiry = guard(r.day_value, grant.get("until"))
        c.require(getdate() <= expiry and (expiry - getdate()).days <= 365, "授权有效期应在一年内。")
        c.require(
            grant.get("approved") is True and (not cfg["staff"] or grant.get("staff") is True),
            "请先完成影响评估、用途核对、授权与相应的保护措施。",
        )
        if cfg["staff"]:
            from .vision import MAX_REFS

            eligible = employees(ctx)
            c.require(
                1
                <= sum(k in eligible and item["until"] >= str(getdate()) for k, item in cfg["roster"].items())
                <= MAX_REFS,
                f"请在考勤规则中登记 1 至 {MAX_REFS} 名授权有效的教职工。",
            )
        approval = dict(proof=proof, until=str(expiry), operator=ctx.user, at=str(now_datetime()))
    else:
        approval = {}
    persist(ctx, doc, cfg, approval, "保存策略")
    return settings(ctx)


@frappe.whitelist(methods=["POST"])
def authorize(site, revision, employee, proof="", until="", withdraw=0, confirm=""):
    directory._locked()
    ctx = context(site, "rules")
    doc, cfg = policy(ctx, True)
    c.require((doc.revision if doc else "") == revision, r.STALE)
    c.permission(isinstance(employee, str) and employee)
    today = getdate()
    if str(withdraw) == "1":
        c.require(employee in cfg["roster"], "没有对应的授权。")
        del cfg["roster"][employee]
        if not cfg["roster"]:
            cfg["staff"] = False
        action = "撤回员工授权"
    else:
        c.permission(employee in employees(ctx))
        expiry = guard(r.day_value, until)
        c.require(today <= expiry and (expiry - today).days <= 365, "请核对授权到期日。")
        c.require(confirm == "已核实本人单独同意与云端传输授权", "请完成人员授权核对。")
        cfg["roster"][employee] = dict(
            proof=guard(r.text, proof, 80),
            until=str(expiry),
            ref=secrets.token_hex(12),
            at=str(now_datetime()),
            operator=ctx.user,
        )
        # Adding a new data subject must never silently extend live capture.
        cfg["staff"] = False
        action = "登记员工授权"
    persist(ctx, doc, cfg, json.loads(doc.approval or "{}") if doc else {}, action)
    return settings(ctx)


@frappe.whitelist(methods=["POST"])
def disable(site, revision):
    directory._locked()
    ctx = context(site, "privacy")
    doc, cfg = policy(ctx, True)
    c.require(doc and doc.revision == revision, r.STALE)
    cfg.update(staff=False, meal=False)
    persist(ctx, doc, cfg, {}, "暂停全部核验")
    return settings(ctx)


@frappe.whitelist(methods=["POST"])
def register_camera(site, label, zone, channel):
    directory._locked()
    ctx = context(site, "cameras")
    return patrol.video._save_point(
        {ctx.co: dict(sites={ctx.id: ctx.title}, video_manage=True)}, ctx.co, ctx.id, label, zone, channel
    )
