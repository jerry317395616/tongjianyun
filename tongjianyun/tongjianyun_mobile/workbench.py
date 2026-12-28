"""One school, one canteen, one mobile inbox. No cross-school aggregation of source documents."""

from datetime import timedelta

import frappe
from frappe.utils import getdate

from tongjianyun.canteen_ops import (
    common as c,
    inventory,
    meal_operations as ops,
    weekly_progress,
)
from tongjianyun.tongjianyun_cockpit.access import text
from tongjianyun.tongjianyun_patrol import access as patrol, alerts, reports
from tongjianyun.tongjianyun_supervision import directory
from . import (
    access as a,
    api,
    journal,
    management,
    office,
    preferences,
    regional,
    reviews,
    service,
    weekly,
    sourcing,
)

STAGES = {
    "plan": "today_menu",
    "publish": "publication",
    "request": "request",
    "order": "supply",
    "supplier": "supply",
    "delivery": "accept",
    "serve": "kitchen",
    "close": "closure",
    "feedback": "classes",
    "handover": "classes",
    "safety": "fix",
}
DOCTYPES = {
    c.SAMPLE: "sample",
    c.COMPANION: "visit",
    c.WEEK: "today_menu",
    c.DAY: "kitchen",
    c.DELIVERY: "supply",
    c.RECEIVING: "accept",
    c.STATEMENT: "funds",
    c.VOUCHER: "funds",
    c.CREDENTIAL: "warnings",
    c.FINDING: "fix",
    a.PO: "orders",
    a.MR: "request",
    a.ST: "history",
    a.SC: "count",
    ops.PUBLIC: "publication",
    ops.FEEDBACK: "classes",
    ops.HANDOVER: "classes",
    "Request for Quotation": "supply",
    reviews.QUOTE: "supply",
    c.TRAINING: "training",
    ops.SAFETY: "daily",
}
CHANNEL = {
    "reviews": "review",
    "sample": "sample",
    "inventory": "stock",
    "accept": "delivery",
    "supply": "delivery",
    "fix": "exception",
    "alarms": "alarm",
    "warnings": "health",
    "count": "stock",
    "history": "stock",
}


def _progress(ctx):
    model = weekly_progress.snapshot(
        ctx.id, str(ctx.day - timedelta(days=ctx.day.weekday()))
    )
    nodes, tasks = [], []
    allowed = {**ctx.features, **ctx.actions}
    for node in model.get("nodes", []):
        key = node["key"]
        default = STAGES.get(key)
        actions = []
        for task in node.get("mine", []) + node.get("waiting", []):
            action = task.get("action") or {}
            dt = action.get("doctype")
            if dt and "DocType:" + dt in ctx.denied:
                continue
            target = (
                default
                if key == "close" and dt == weekly.service_flow.SERVICE
                else DOCTYPES.get(dt, default)
            )
            if target not in allowed:
                target = "progress"
            row = dict(
                title=task["title"],
                info=task.get("detail") or "",
                day=str(task.get("date") or "")[:10],
                waiting=bool(task.get("waiting")),
                kind=target,
                stage=key,
                ref=action.get("name") or "",
                state=task.get("waiting_for")
                or ("需核对" if task.get("alert") else "待处理"),
                alert=bool(task.get("alert")),
                deadline=bool(task.get("deadline")),
            )
            if row["ref"]:
                if dt == c.DAY and target == "kitchen":
                    row["category"] = action.get("view") or task["title"]
                    if action.get("view") == "meals" and action.get("slot") in service.SLOTS:
                        row["meal_slot"] = action["slot"]
                        row["stop"] = action.get("label") == "确认停供"
                if (
                    target == "supply"
                    and dt == "Request for Quotation"
                    and sourcing.can_compare(ctx)
                ):
                    row["open_key"] = row["ref"]
                elif (
                    target == "funds"
                    and dt == c.STATEMENT
                    and reviews.accessible(ctx, dt)
                ):
                    row["open_key"] = "bill/" + row["ref"]
            actions.append(row)
            tasks.append(row)
        nodes.append(
            dict(
                key=key,
                title=node["title"],
                group=node["role"],
                day=str(node.get("planned") or "")[:10],
                state=node["state"],
                label=node["label"],
                issues=node.get("issues", []),
                actions=actions,
                focus=key == model.get("focus"),
                target=default if default in allowed else "",
                info=" · ".join(
                    x.get("instruction", "")
                    for x in node.get("groups", [])
                    if x.get("instruction")
                ),
            )
        )
    return dict(
        nodes=nodes,
        week=model.get("week"),
        end=model.get("end"),
        focus=model.get("focus"),
        tasks=tasks,
    )


def _warnings(ctx):
    rows = []
    if reviews.accessible(ctx, c.CREDENTIAL):
        for r in reviews._list(
            c.CREDENTIAL,
            dict(
                ctx.filters, docstatus=1, to_date=["<=", ctx.today + timedelta(days=30)]
            ),
            "name credential_type subject_kind to_date",
        ):
            due = getdate(r.to_date)
            rows.append(
                dict(
                    kind="warnings",
                    channel="health",
                    title=r.credential_type,
                    info=f"{r.subject_kind} · {r.name} · {due} 到期",
                    ref=r.name,
                    day=str(due),
                    state="已过期" if due < ctx.today else "即将到期",
                    alert=due <= ctx.today,
                )
            )
    if "inventory" in ctx.actions and ctx.stores:
        available, sources = inventory.lot_balances(
            inventory.live_movements(ctx.co, canteen=ctx.id)
        )
        visible = {}
        for (store, lot, origin), qty in available.items():
            r = sources[lot, origin]
            if (
                qty > 0
                and store in ctx.stores
                and r.expires_on
                and getdate(r.expires_on) <= ctx.today + timedelta(days=7)
            ):
                visible[(store, lot, origin)] = (r, qty)
        if visible:
            from .stock import catalog

            foods = catalog(ctx, list({r.item_code for r, _ in visible.values()}))
            for (store, lot, origin), (r, qty) in visible.items():
                if r.item_code not in foods:
                    continue
                item = foods[r.item_code]
                due = getdate(r.expires_on)
                rows.append(
                    dict(
                        kind="inventory",
                        channel="stock",
                        title=item["name"],
                        code=r.item_code,
                        info=f"{store} · 账面 {float(qty):g} {item['unit']} · {due} 到期",
                        warning="供餐可用量为零，请实盘并核对隔离去向" if due < ctx.today else "",
                        ref=a.digest(store, lot, origin)[:16],
                        day=str(due),
                        alert=due <= ctx.today,
                        state="已过期" if due < ctx.today else "今日到期" if due == ctx.today else "临期",
                    )
                )
    return sorted(rows, key=lambda x: x["day"])


def alarms(ctx, include_closed=False):
    site = patrol.context(ctx.id)
    c.permission(site.co == ctx.co)
    rows = reports.alarm_rows({ctx.id: site}, ctx.day - timedelta(days=29), ctx.day)
    return [
        dict(
            kind="alarms",
            channel="alarm",
            title=row["kind"],
            ref=row["id"],
            key=row["id"],
            day=row["time"][:10],
            info=" · ".join(
                str(x) for x in (row["label"], row["zone"], row["time"]) if x
            ),
            state=row["status"],
            alert=bool(row["overdue"] or row["status"] == "待确认"),
            images=row["images"],
        )
        for row in rows
        if include_closed or row["status"] not in ("误报", "已闭环", "已处理")
    ]


def _meal_tasks(values):
    """Keep the original actions on the weekly timeline, combine only daily inbox rows."""
    groups = {}
    result = []
    for row in values:
        if row.get("kind") != "kitchen" or not row.get("meal_slot"):
            result.append(row)
            continue
        key = (row["ref"], row["day"], row["waiting"])
        if key not in groups:
            summary = dict(row)
            groups[key] = (summary, {})
            result.append(summary)
        summary, slots = groups[key]
        slots[row["meal_slot"]] = row["stop"]
        summary["alert"] |= row["alert"]
        summary["deadline"] |= row["deadline"]
    for summary, slots in groups.values():
        summary.pop("meal_slot")
        summary.pop("stop")
        pending = [k for k in service.SLOTS if k in slots and not slots[k]]
        stopped = [k for k in service.SLOTS if slots.get(k)]
        summary["title"] = "逐餐供餐核对" if pending else "确认停供"
        summary["info"] = " · ".join(
            label + " " + "、".join(items)
            for label, items in (("待填人数", pending), ("待确认停供", stopped)) if items
        )
        summary["version"] = a.digest(pending, stopped, summary["waiting"])
    return result


def _events(ctx, values):
    events = {}
    for value in values:
        row = dict(value)
        row.setdefault("state", "待处理")
        row.setdefault("channel", CHANNEL.get(row["kind"], "todo"))
        row.setdefault("count", 1)
        row.setdefault("day", "")
        row["late"] = bool(
            row.get("deadline") and row["day"] and row["day"] < str(ctx.today)
        )
        ref = row.get("key") or row.get("ref") or row.get("title")
        event = a.digest(
            ctx.co,
            ctx.id,
            row["channel"],
            row["kind"],
            row.get("category"),
            ref,
            row["day"],
            row["state"],
            row.get("version"),
            row["count"],
        )[:24]
        events[event] = dict(row, event=event)
    return sorted(
        events.values(),
        key=lambda r: (
            bool(r.get("waiting")),
            not r["late"],
            not bool(r.get("alert")),
            r["kind"] != "reviews",
            r["day"] or "9999",
        ),
    )


def sync_task(ctx):
    """Only recently reported pending jobs. Never collect draft contents."""
    if ctx.regional or not frappe.db.table_exists(preferences.SYNC):
        return []
    devices = frappe.get_all(
        preferences.SYNC,
        filters=dict(
            ctx.filters, actor=ctx.actor, reported=[">=", ctx.now - timedelta(hours=1)]
        ),
        fields=["device", "pending", "uncertain"],
        order_by="device",
        limit_page_length=0,
    )
    counts = [
        (d.device, d.pending, d.uncertain) for d in devices if d.pending or d.uncertain
    ]
    if not counts:
        return []
    uncertain = sum(d[2] for d in counts)
    pending = sum(d[1] for d in counts)
    return [
        dict(
            kind="sync",
            channel="sync",
            title="核对离线记录",
            state="需核对" if uncertain else "待同步",
            alert=bool(uncertain),
            count=pending + uncertain,
            version=a.digest(counts),
            info=f"近一小时 {len(counts)} 台设备 · 待同步 {pending} 条，需核对 {uncertain} 条，请在原设备办理",
        )
    ]


def build(ctx, base=None):
    progress, values, incomplete = {}, [], []
    collected = reviews.inbox(ctx)
    values.extend(collected["rows"])
    incomplete.extend(collected["incomplete"])
    values.extend(sync_task(ctx))
    for k, label, getter in (
        ("progress", "周进度", _progress),
        ("warnings", "证照与库存", _warnings),
        ("forecast", "备料缺口", sourcing.alerts),
        ("alarms", "巡检报警", alarms),
        ("regional", "辖区巡查", regional.snapshot),
    ):
        if k not in ctx.features:
            continue
        try:
            info = getter(ctx)
        except (
            frappe.PermissionError,
            frappe.ValidationError,
            frappe.DoesNotExistError,
        ):
            frappe.clear_last_message()
            incomplete.append(label)
            continue
        if k == "progress":
            progress = info
        elif k == "regional":
            for r in info["rows"]:
                values.append(dict(r, kind=k, channel="exception", info=r["detail"]))
        else:
            if k == "warnings":
                for channel, label in (
                    ("stock", "库存效期提醒"),
                    ("health", "证照到期提醒"),
                ):
                    section = [r for r in info if r["channel"] == channel]
                    if not section:
                        continue
                    urgent = sum(bool(x["alert"]) for x in section)
                    expired = sum(x["day"] < str(ctx.today) for x in section)
                    values.append(
                        dict(
                            kind="warnings",
                            channel=channel,
                            title=label,
                            count=len(section),
                            day=section[0]["day"],
                            alert=bool(urgent),
                            state="需核对" if urgent else "即将到期",
                            info=f"{len(section)} 项 · 已过期 {expired} 项 · 今日到期 {urgent - expired} 项",
                            version=a.digest(
                                [(x["ref"], x["day"], x["state"]) for x in section]
                            ),
                        )
                    )
            else:
                values.extend(info)
    if base is None:
        base = api.pending(ctx) if not ctx.regional else []
    refs = {x["key"] for x in collected["rows"]}
    values.extend(dict(t, day=t.get("day") or str(ctx.day)) for t in base)
    for t in progress.pop("tasks", []):
        if t["ref"] and t["ref"] in refs:
            continue
        if t["kind"] in ("sample", "accept", "fix") and any(
            x["kind"] == t["kind"] for x in base
        ):
            continue
        values.append(t)
    return dict(
        now=str(ctx.now)[:19],
        week=progress,
        rows=_events(ctx, _meal_tasks(values)),
        incomplete=incomplete,
    )


@frappe.whitelist(methods=["GET"])
def feed(company, canteen, day=""):
    return build(a.context(company, canteen, day=day))


@frappe.whitelist(methods=["GET"])
def panel(
    company, canteen, kind, day="", key="", group="", slot="", period=7, offset=0
):
    ctx = a.context(company, canteen, day=day)
    if kind == "log":
        c.require(
            str(period) in ("1", "7", "30")
            and str(offset).isdecimal()
            and 0 <= int(offset) <= 100000,
            "请核对查询日期。",
        )
        return management.records(ctx, True, int(period), int(offset))
    a.require_feature(ctx, kind)
    if kind == "progress":
        return _progress(ctx)
    if kind == "reviews":
        return reviews.inbox(ctx)
    if kind == "regional":
        return regional.snapshot(ctx)
    if kind == "supply" and key:
        return sourcing.comparison(ctx, key)
    if kind == "staff" and key:
        return office.personnel(ctx, text(key, 140, True))
    if kind == "funds" and key:
        return office.statement(ctx, text(key, 170, True))
    if kind == "classes":
        return service.classes(ctx, text(group), text(slot))
    if kind == "credential":
        from tongjianyun.canteen_ops.credential_scan import choices
        return choices(ctx.co)
    if kind == "warnings":
        return dict(
            rows=_warnings(ctx),
            note="本食堂 30 日内到期证照及 7 日内到期在库批次，含已到期记录。",
        )
    if kind == "alarms":
        if not key:
            return dict(
                rows=alarms(ctx, True), note="近 30 日巡检报警，点击查看和办理。"
            )
        d = alerts.detail(ctx.id, text(key, 140, True))
        if ctx.regional:
            d.update(actions=[], can_submit=False, candidates=[])
        return {
            k: d.get(k)
            for k in (
                "id",
                "label",
                "zone",
                "time",
                "kind",
                "severity",
                "confidence",
                "status",
                "due",
                "version",
                "rectification",
                "actions",
                "images",
                "evidence",
                "candidates",
                "can_submit",
                "review_note",
            )
        }
    if kind == "places":
        return dict(
            rows=[dict(id=k, title=v) for k, v in ctx.policy.get("places", {}).items()]
        )
    if kind == "assistant":
        from .assistant import options

        return options(ctx)
    sources = {
        "nutrition": weekly.nutrition,
        "forecast": sourcing.forecast,
        "publication": weekly.publication,
        "closure": weekly.closure,
        "kitchen": service.kitchen_panel,
        "today_menu": service.menu,
        "staff": service.staff,
        "office": service.office,
        "supply": service.supply,
        "funds": service.funds,
    }
    c.permission(kind in sources)
    return sources[kind](ctx)


@frappe.whitelist(methods=["POST"])
def picture(company, canteen, key, version, proof="抓拍"):
    ctx = a.context(company, canteen)
    a.require_feature(ctx, "alarms")
    c.permission(proof in ("抓拍", "整改"))
    return alerts.picture(ctx.id, text(key, 140, True), text(version, 160, True), proof)


def _change(ctx, k, d):
    if k == "funds":
        return office.change_funds(ctx, d)
    if k == "staff":
        return office.change_personnel(ctx, d)
    if k == "publication":
        return weekly.change_publication(ctx, d)
    if k == "forecast":
        return sourcing.create_request(ctx, d)
    if k == "supply":
        return sourcing.change(ctx, d)
    if k == "classes":
        return service.change_classes(ctx, d)
    if k == "kitchen":
        return service.change_kitchen(ctx, d)
    c.permission(k == "alarms" and not ctx.regional)
    key = text(d.get("key"), 140, True)
    v = text(d.get("version"), 160, True)
    card = alerts.detail(ctx.id, key)
    c.require(card.get("version") == v, "预警已更新，请刷新。")
    op = text(d.get("op"), 20, True)
    note = text(d.get("note", ""), 300)
    if op == "提交整改":
        c.permission(card.get("can_submit"))
        image = text(d.get("photo"), 3000000, True).split(",", 1)[-1]
        alerts.submit(ctx.id, key, v, note, image)
    else:
        c.permission(op in card.get("actions", []))
        alerts.handle(
            ctx.id,
            key,
            v,
            op,
            note,
            text(d.get("assignee", "")),
            text(d.get("due", ""), 10),
        )
    return dict(id=key, type="AI巡检预警", state="已办理 · " + op)


@frappe.whitelist(methods=["POST"])
def act(data):
    d = directory._object(data)
    c.permission(d.get("user") == a.scoped_user(), "账号已切换，请重新打开。")
    directory._locked()
    ctx = a.context(d.get("company"), d.get("canteen"), day=d.get("day"))
    k = text(d.get("kind"), 40, True)
    a.require_feature(ctx, k)
    c.permission(
        k
        in (
            "classes",
            "kitchen",
            "alarms",
            "publication",
            "forecast",
            "supply",
            "staff",
            "funds",
        )
        and not ctx.regional
    )
    result = journal.run(ctx, k, d, _change)
    frappe.publish_realtime(
        "tjy_mobile_changed", {"day": str(ctx.day)}, user=ctx.actor, after_commit=True
    )
    return result
