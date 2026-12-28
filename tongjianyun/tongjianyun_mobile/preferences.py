"""Canteen-specific display & delivery preferences. No setting grants a business permission."""

import json
import re

import frappe

from tongjianyun import business_roles as roles
from tongjianyun.canteen_ops import common as c
from tongjianyun.tongjianyun_supervision import directory
from . import access as a

POLICY = "Tjy Mobile Policy"
PROFILE = "Tjy Mobile Profile"
SYNC = "Tjy Mobile Sync"
DELIVERY = "Tjy Mobile Delivery"
CHANNELS = {
    "todo": "工作待办",
    "review": "审批与复核",
    "delivery": "配送与到货",
    "sample": "留样到期",
    "health": "证照到期",
    "stock": "库存与效期",
    "alarm": "巡检报警",
    "exception": "异常与整改",
    "sync": "离线同步",
}
FEATURES = {
    "reviews": "审批中心",
    "progress": "本周业务进度",
    "today_menu": "今日食谱",
    "nutrition": "营养分析",
    "publication": "食谱公示",
    "closure": "周办结清单",
    "forecast": "备料缺口",
    "kitchen": "供餐与日结",
    "classes": "班级餐务",
    "supply": "采购与配送",
    "funds": "财务核对",
    "alarms": "巡检预警",
    "warnings": "证照与库存提醒",
    "credential": "证照识别",
    "office": "学校事务",
    "assistant": "作业助手",
    "places": "场所检查",
    "staff": "人员与岗位",
    "scan": "扫一扫",
    "regional": "辖区巡查",
}
DEFAULTS = {
    roles.ADMIN: "reviews progress staff alarms warnings funds supply kitchen devices",
    roles.DIRECTOR: "reviews progress warnings alarms kitchen fix funds monthly",
    roles.HEALTH: "today_menu nutrition checks sample visit publication fix progress",
    roles.SAFETY: "daily checks sample fix weekly alarms places 清洗消毒",
    roles.BUYER: "request supply orders inventory forecast progress warnings",
    roles.RECEIVER: "accept orders history inventory devices warnings",
    roles.STOCK: "dispatch in out return inventory count issue loss",
    roles.KITCHEN: "today_menu issue kitchen sample mealphoto visit request 清洗消毒",
    roles.TEACHER: "classes today_menu progress",
    roles.FINANCE: "funds reviews progress supply",
    roles.CASHIER: "funds reviews",
    roles.OFFICE: "office staff",
    roles.ACADEMIC: "office classes",
}
FOCUS = {"todo": "优先显示待办", "quick": "优先显示常用", "progress": "优先显示周进度"}
MAX_SHORTCUTS = 8


def encode(value):
    return json.dumps(
        value, ensure_ascii=False, separators=(",", ":"), allow_nan=False, default=str
    )


def all_apps():
    return {**a.LABELS, **FEATURES}


def jobs(ctx):
    if ctx.get("regional"):
        return [ctx.regional]
    if ctx.admin:
        return [roles.ADMIN]
    return [job for job in DEFAULTS if job in ctx.roles]


def _strings(values, allowed, limit):
    c.require(
        isinstance(values, list)
        and len(values) <= limit
        and all(isinstance(v, str) and v in allowed for v in values)
        and len(set(values)) == len(values),
        "请核对所选项目或数量。",
    )
    return values


def _boolean(value):
    c.require(isinstance(value, bool), "请核对开关设置。")
    return value


def _object(raw):
    raw = directory._object(raw)
    c.require(len(encode(raw)) <= 45000, "设置内容过长。")
    return raw


def _scope(ctx, dt, device=""):
    return a.digest(dt, ctx.co, ctx.id, "" if dt == POLICY else ctx.actor, device)


def _read(ctx, dt, lock=False):
    key = _scope(ctx, dt)
    entry = frappe.db.get_value(
        dt,
        {"identifier": key},
        ["name", "revision", "config" if dt == POLICY else "prefs"],
        as_dict=True,
        for_update=lock,
    )
    return (
        (
            json.loads(entry.get("config") or entry.get("prefs") or "{}"),
            entry.revision,
            entry.name,
        )
        if entry
        else ({}, "", None)
    )


def _write(ctx, dt, revision, state):
    old, previous, name = _read(ctx, dt, lock=True)
    c.require(revision == previous, "设置已更新，请刷新后重新核对。")
    if state == old:
        return previous
    token = frappe.generate_hash(length=24)
    body = {"revision": token, "config" if dt == POLICY else "prefs": encode(state)}
    if name:
        frappe.db.set_value(dt, name, body)
    else:
        if dt == PROFILE:
            body["actor"] = ctx.actor
        frappe.get_doc(
            dict(doctype=dt, identifier=_scope(ctx, dt), **ctx.filters, **body)
        ).insert(ignore_permissions=True)
    return token


def policy(ctx):
    return _read(ctx, POLICY)[0]


def blocked(ctx):
    # A dual-post user may only use tools already permitted by the underlying school role.
    # An explicit mobile restriction on either post takes precedence.
    prefs = ctx.policy.get("roles", {})
    return (
        {key for job in jobs(ctx) for key in prefs.get(job, {}).get("hidden", [])}
        if not ctx.admin
        else set()
    )


def present(ctx, tasks=()):
    prefs, version, _ = _read(ctx, PROFILE)
    assigned = jobs(ctx)
    by_role = ctx.policy.get("roles", {})
    allowed = {**ctx.actions, **ctx.features}
    focus = next((by_role[j]["focus"] for j in assigned if j in by_role), "todo")
    if focus == "progress" and "progress" not in ctx.features:
        focus = "todo"
    lists = [
        by_role.get(j, {}).get("shortcuts")
        or DEFAULTS.get(j, "regional alarms").split()
        for j in assigned
    ]
    # Round-robin keeps secondary positions visible on a small screen.
    suggested = [lst[n] for n in range(MAX_SHORTCUTS) for lst in lists if len(lst) > n]
    pins = prefs.get("shortcuts", [])
    candidates = pins + suggested + [t["kind"] for t in tasks] + list(allowed)
    hot = list(dict.fromkeys(k for k in candidates if k in allowed and k != "scan"))[
        :MAX_SHORTCUTS
    ]
    muted = set(ctx.policy.get("muted", ()))
    for job in assigned:
        muted.update(by_role.get(job, {}).get("muted", ()))
    return dict(
        revision=version,
        jobs=[roles.LABELS.get(j, j) for j in assigned],
        focus=focus,
        hot=hot,
        pins=[k for k in pins if k in allowed],
        channels={k: v for k, v in CHANNELS.items() if k not in muted},
        muted=[k for k in prefs.get("muted", []) if k not in muted],
        seen=prefs.get("seen", [])[-240:],
        desktop=bool(prefs.get("desktop")),
        ding=bool(prefs.get("ding") and ctx.policy.get("ding") and not ctx.regional),
        ding_available=bool(
            ctx.policy.get("ding") and not ctx.regional and ctx.actor != "Administrator"
        ),
    )


def _guard(ctx, raw):
    c.permission(raw.get("user") == a.scoped_user(), "账号已切换，请刷新页面。")
    c.require(
        raw.get("company") == ctx.co and raw.get("canteen") == ctx.id,
        "请核对学校和食堂。",
    )


@frappe.whitelist(methods=["POST"])
def personalize(data):
    raw = _object(data)
    ctx = a.context(raw.get("company"), raw.get("canteen"))
    _guard(ctx, raw)
    directory._locked()
    prefs, version, _ = _read(ctx, PROFILE, lock=True)
    if "seen" in raw:
        ids = raw["seen"]
        c.require(
            isinstance(ids, list)
            and len(ids) <= 240
            and all(
                isinstance(t, str) and re.fullmatch("[a-f0-9]{24}", t) for t in ids
            ),
            "消息编号无效。",
        )
        prefs["seen"] = list(dict.fromkeys(prefs.get("seen", []) + ids))[-240:]
    else:
        c.require(raw.get("revision") == version, "个人偏好已更新，请刷新。")
        prefs["shortcuts"] = _strings(
            raw.get("shortcuts"), {**ctx.actions, **ctx.features}, MAX_SHORTCUTS
        )
        prefs["muted"] = _strings(raw.get("muted"), CHANNELS, len(CHANNELS))
        prefs["desktop"] = _boolean(raw.get("desktop", False))
        prefs["ding"] = _boolean(raw.get("ding", False))
        c.permission(
            not prefs["ding"] or ctx.actor != "Administrator",
            "系统账号无法接收个人钉钉提醒。",
        )
        if prefs["ding"]:
            c.permission(ctx.policy.get("ding") and not ctx.regional)
            from .notifications import ding_target

            c.require(bool(ding_target(ctx)), "本校还没有当前账号已核实的钉钉关联。")
    _write(ctx, PROFILE, version, prefs)
    return present(ctx)


def _checked_role(value):
    c.require(
        isinstance(value, dict) and value.get("focus") in FOCUS,
        "请选择岗位首页展示方式。",
    )
    keys = all_apps()
    hidden = _strings(value.get("hidden", []), keys, len(keys))
    shortcuts = _strings(value.get("shortcuts", []), keys, MAX_SHORTCUTS)
    c.require(not set(hidden).intersection(shortcuts), "常用功能包含已关闭的菜单。")
    return dict(
        focus=value["focus"],
        hidden=hidden,
        shortcuts=shortcuts,
        muted=_strings(value.get("muted", []), CHANNELS, len(CHANNELS)),
    )


def _places(values, previous):
    c.require(isinstance(values, list) and len(values) <= 60, "最多配置 60 个检查点。")
    names, result = set(), {}
    for place in values:
        c.require(isinstance(place, dict), "检查点资料无效。")
        title = place.get("title")
        c.require(
            isinstance(title, str)
            and 0 < len(title.strip()) <= 50
            and title.strip() not in names,
            "检查点名称须填写且不能重复。",
        )
        key = place.get("id")
        c.require(
            isinstance(key, str) and (not key or key in previous) and key not in result,
            "检查点已变化。",
        )
        key = key or frappe.generate_hash(length=22)
        result[key] = title.strip()
        names.add(title.strip())
    return result


@frappe.whitelist(methods=["POST"])
def configure(data):
    raw = _object(data)
    directory._locked()
    ctx = a.context(raw.get("company"), raw.get("canteen"))
    c.permission(ctx.manager and not ctx.regional, "仅限本食堂管理人员。")
    _guard(ctx, raw)
    policy, version, _ = _read(ctx, POLICY, lock=True)
    c.require(raw.get("revision") == version, "其他人已更新设置，请刷新。")
    area = raw.get("area")
    if area == "role":
        job = raw.get("job")
        c.require(isinstance(job, str) and job in DEFAULTS, "岗位无效。")
        entry = _checked_role(raw.get("entry"))
        c.permission(
            job != roles.ADMIN or (ctx.admin and not entry["hidden"]),
            "管理员岗位仅本人可调整显示偏好。",
        )
        policy.setdefault("roles", {})[job] = entry
    elif area == "places":
        policy["places"] = _places(raw.get("places"), policy.get("places", {}))
    elif area == "notify":
        policy["muted"] = _strings(raw.get("muted"), CHANNELS, len(CHANNELS))
        policy["ding"] = _boolean(raw.get("ding", False))
        agent = raw.get("agent_id", "")
        hour = raw.get("hour", 8)
        c.require(
            isinstance(agent, str)
            and (not agent or re.fullmatch(r"[1-9][0-9]{0,18}", agent))
            and type(hour) is int
            and 0 <= hour <= 23,
            "请核对钉钉 AgentId 和提醒时间。",
        )
        if policy["ding"]:
            from tongjianyun.tongjianyun_integrations import directory as integration

            doc = integration._row(ctx.co)
            c.require(
                doc and doc.app_key and doc.checked_at and agent,
                "请先在第三方集成中心接入钉钉并填写本校应用 AgentId。",
            )
        policy.update(agent_id=agent, hour=hour)
    elif area == "assistant":
        c.permission(ctx.admin, "仅童健云管理员可设置辅助识别。")
        policy["vision"] = _boolean(raw.get("vision", False))
        policy["speech"] = _boolean(raw.get("speech", False))
    else:
        frappe.throw("请选择设置项目。")
    result = _write(ctx, POLICY, version, policy)
    if result != version:
        section = {
            "role": "岗位与菜单",
            "places": "场所检查点",
            "notify": "消息渠道",
            "assistant": "辅助识别",
        }[area]
        directory._event(
            "移动工作台设置",
            ctx.id,
            section + (" · " + raw["job"] if area == "role" else ""),
            ctx.co,
        )
    return dict(revision=result)


@frappe.whitelist(methods=["POST"])
def report_sync(data):
    """Counts only. Never send local drafts or images to a supervisor."""
    raw = _object(data)
    ctx = a.context(raw.get("company"), raw.get("canteen"))
    _guard(ctx, raw)
    token = raw.get("device")
    c.require(
        isinstance(token, str) and re.fullmatch(r"[A-Za-z0-9_-]{16,72}", token),
        "请重新打开移动工作台。",
    )
    values = {k: raw.get(k) for k in ("pending", "drafts", "uncertain")}
    c.require(
        all(type(n) is int and 0 <= n <= 5000 for n in values.values()),
        "请核对本机暂存数量。",
    )
    device = a.digest(ctx.actor, token)[:20]
    identifier = _scope(ctx, SYNC, device)
    name = frappe.db.get_value(
        SYNC, {"identifier": identifier}, "name", for_update=True
    )
    values["reported"] = ctx.now
    if raw.get("uploaded") is True:
        values["last_sync"] = ctx.now
    if name:
        frappe.db.set_value(SYNC, name, values)
    else:
        c.require(
            frappe.db.count(SYNC, dict(ctx.filters, actor=ctx.actor)) < 64,
            "关联的浏览器较多，请联系管理员清理过期终端。",
        )
        frappe.get_doc(
            dict(
                doctype=SYNC,
                identifier=identifier,
                actor=ctx.actor,
                device=device,
                **ctx.filters,
                **values,
            )
        ).insert(ignore_permissions=True)
    return dict(time=str(ctx.now)[:19])
