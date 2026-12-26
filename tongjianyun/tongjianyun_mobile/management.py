"""Desk management, access codes and scoped mobile audit summaries."""

from datetime import timedelta
from urllib.parse import urlencode

import frappe
from frappe.utils import get_url

from tongjianyun import business_roles as r
from tongjianyun.canteen_ops import common as c
from tongjianyun.tongjianyun_cockpit import access as cockpit, devices
from . import access as a, preferences as p


WEIGHING = ("智能电子秤", "智能留样柜")


@frappe.whitelist(methods=["POST"])
def device(data):
    """Register mobile weighing and sample equipment in the existing device registry."""
    raw = p._object(data)
    ctx = a.context(raw.get("company"), raw.get("canteen"))
    p._guard(ctx, raw)
    current = registered(ctx)
    row = raw.get("row", {})
    c.require(
        isinstance(row, dict) and row.get("kind") in WEIGHING,
        "请选择智能电子秤或智能留样柜。",
    )
    key = raw.get("key", "")
    c.require(
        isinstance(key, str) and isinstance(row.get("enabled"), bool),
        "请核对设备状态。",
    )
    existing = next((d for d in current if d["id"] == key), None)
    if key:
        c.permission(
            existing
            and existing["kind"] == row["kind"]
            and existing["version"] == raw.get("version"),
            "设备已更新，请刷新。",
        )
    cfg = dict(
        kind=row["kind"],
        title=row.get("title"),
        zone=row.get("zone"),
        ttl=row.get("ttl"),
        enabled=int(row["enabled"]),
    )
    if existing:
        # Keep the map coordinates and temperature limits managed on the cockpit.
        doc = cockpit.get_scoped(cockpit.context(ctx.id, "manage"), cockpit.DEVICE, key)
        stored = frappe.parse_json(doc.payload)
        cfg.update(
            {k: stored[k] for k in ("x", "z", "min", "max", "wet") if k in stored}
        )
    return devices.configure(
        ctx.id,
        p.encode(cfg),
        key=key,
        version=raw.get("version", ""),
        rotate=int(raw.get("rotate") is True and bool(key)),
    )


def _matrix(value):
    import pyqrcode

    return pyqrcode.create(value, error="M").code


def origin():
    # The internal bench listening port may be appended by get_url on proxied sites.
    base = (
        frappe.conf.get("host_name")
        or frappe.conf.get("hostname")
        or get_url(allow_header_override=False)
    )
    if not base.startswith(("http://", "https://")):
        base = "https://" + base
    return base.rstrip("/")


def launch_url(ctx):
    return (
        origin() + "/mobile_work?" + urlencode({"company": ctx.co, "canteen": ctx.id})
    )


def records(ctx, own=False, period=1, offset=0, kind=""):
    filters = dict(
        ctx.filters,
        work_date=["between", [ctx.day - timedelta(days=period - 1), ctx.day]],
    )
    labels = p.all_apps()
    access = {**ctx.actions, **ctx.features}
    if not ctx.manager or own:
        filters["actor"] = ctx.actor
        labels = access
    if kind:
        c.permission(isinstance(kind, str) and kind in labels)
        filters["kind"] = kind
    elif labels:
        filters["kind"] = ["in", list(labels)]
    else:
        return dict(total=0, rows=[])
    data = frappe.get_all(
        a.DT,
        filters=filters,
        fields=["reference", "kind", "work_date", "creation", "actor", "record_type"],
        order_by="creation desc, name",
        limit_start=offset,
        limit_page_length=30,
    )
    people = _names(data)
    return dict(
        total=frappe.db.count(a.DT, filters),
        rows=[
            dict(
                title=labels[row.kind],
                kind=row.kind,
                actor=people.get(row.actor, "工作人员"),
                at=str(row.creation)[:19],
                day=str(row.work_date),
                ref=row.reference or "",
                self=row.actor == ctx.actor,
            )
            for row in data
        ],
    )


def _names(rows):
    actors = {row.actor for row in rows if row.actor}
    return (
        dict(
            frappe.get_all(
                "User",
                filters=dict(name=["in", list(actors)]),
                fields=["name", "full_name"],
                as_list=True,
            )
        )
        if actors
        else {}
    )


def sync(ctx):
    filters = dict(ctx.filters, reported=[">=", ctx.now - timedelta(days=7)])
    if not ctx.manager:
        filters["actor"] = ctx.actor
    rows = frappe.get_all(
        p.SYNC,
        filters=filters,
        fields="actor device pending uncertain drafts last_sync reported".split(),
        order_by="reported desc",
        limit_page_length=0,
    )
    names = _names(rows)
    return [
        dict(
            actor=names.get(r.actor, "工作人员"),
            device=r.device[-6:],
            pending=r.pending,
            uncertain=r.uncertain,
            drafts=r.drafts,
            last_sync=str(r.last_sync or "")[:19],
            reported=str(r.reported)[:19],
            stale=(ctx.now - r.reported > timedelta(hours=1)),
        )
        for r in rows
    ]


def registered(ctx):
    c.permission(
        ctx.manager
        and not ctx.regional
        and "Page:canteen-cockpit" not in ctx.denied
        and "devices" in ctx.actions
    )
    site = cockpit.context(ctx.id, "manage")
    c.permission(site.co == ctx.co)
    return [
        dict(
            id=d["id"],
            kind=d["kind"],
            title=d["title"],
            zone=d["zone"],
            at=d["at"][:19],
            state=d["state"],
            enabled=d["enabled"],
            version=d["version"],
            ttl=d["ttl"],
            x=d["x"],
            z=d["z"],
        )
        for d in devices.current(site)
    ]


@frappe.whitelist(methods=["GET"])
def label(company, canteen, kind="access", key=""):
    ctx = a.context(company, canteen)
    c.require(isinstance(key, str) and len(key) <= 140, "请核对编号。")
    if kind == "access":
        value, title = launch_url(ctx), "移动工作台"
    elif kind == "device":
        doc = next(
            (x for x in registered(ctx) if x["id"] == key and x["enabled"]), None
        )
        c.permission(doc)
        value, title = "TGY-DEVICE:" + key, doc["title"]
    elif kind == "place":
        c.permission(ctx.manager and key in ctx.policy.get("places", {}))
        value, title = "TGY-PLACE:" + key, ctx.policy["places"][key]
    elif kind == "food":
        from .stock import catalog

        c.permission(ctx.manager and "inventory" in ctx.actions)
        doc = catalog(ctx, [key]).get(key)
        c.permission(doc)
        value, title = "TGY-FOOD:" + key, doc["name"]
    elif kind == "sample":
        c.permission("sample" in ctx.actions)
        doc = a.checked(ctx, c.SAMPLE, key)
        doc.check_permission("print")
        c.permission(doc.docstatus == 1)
        value, title = "TGY-SAMPLE:" + key, doc.meal_type + " · " + key
    else:
        frappe.throw("请选择标签类型。")
    return dict(matrix=_matrix(value), title=title, value=value)


@frappe.whitelist(methods=["GET"])
def desk(company, canteen, page="", day="", period=1, offset=0, kind=""):
    ctx = a.context(company, canteen, day=day)
    c.permission(
        isinstance(page, str) and page in a.visible_routes(), "没有此项菜单权限。"
    )
    result = dict(
        manager=ctx.manager,
        admin=ctx.admin,
        regional=bool(ctx.regional),
        school_only=ctx.school_only,
        now=str(ctx.now)[:19],
        account=a.scoped_user(),
        title=ctx.site.canteen_name or ctx.id,
        site=ctx.id,
        launch=launch_url(ctx),
    )
    if page == "access":
        result["matrix"] = _matrix(result["launch"])
        return result
    if page in ("roles", "permissions", "messages", "devices", "shortcuts"):
        result.update(
            personal=p.present(ctx),
            available={**ctx.actions, **ctx.features},
            channels=p.CHANNELS,
        )
        if page == "messages":
            from .notifications import recent

            result["deliveries"] = recent(ctx)
        if ctx.manager:
            policy, version, _ = p._read(ctx, p.POLICY)
            result.update(
                policy=policy,
                version=version,
                labels=p.all_apps(),
                posts=[
                    dict(
                        job=k,
                        title=r.LABELS.get(k, k),
                        duty=r.DUTIES.get(k, ""),
                        restricted=k == r.ADMIN,
                        defaults=[i for i in apps.split() if i in p.all_apps()][:8],
                    )
                    for k, apps in p.DEFAULTS.items()
                    if ctx.admin or k != r.ADMIN
                ],
                focus=p.FOCUS,
            )
            if page == "devices":
                from .stock import catalog

                try:
                    result.update(
                        devices=registered(ctx),
                        can_register=True,
                        zones=cockpit.ZONES,
                        device_kinds=WEIGHING,
                    )
                except frappe.PermissionError:
                    frappe.clear_last_message()
                    result.update(devices=[], can_register=False)
                if "inventory" in ctx.actions:
                    result["foods"] = catalog(ctx)
        return result
    c.require(
        str(period) in ("1", "7", "30")
        and str(offset).isdecimal()
        and 0 <= int(offset) <= 100000,
        "请核对查询范围。",
    )
    if page in ("", "sync"):
        result["sync"] = sync(ctx)
    if page in ("", "operations"):
        result.update(records(ctx, period=int(period), offset=int(offset), kind=kind))
        result["labels"] = (
            p.all_apps() if ctx.manager else {**ctx.actions, **ctx.features}
        )
    if page == "":
        from .workbench import build

        tasks = build(ctx)
        result.update(
            personal=p.present(ctx),
            actions={**ctx.actions, **ctx.features},
            pending=tasks["rows"],
            incomplete=tasks["incomplete"],
            own=records(ctx, own=True)["total"] if ctx.manager else result["total"],
            matrix=_matrix(result["launch"]),
        )
    return result
