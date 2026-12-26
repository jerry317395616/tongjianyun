"""Desk, camera and recipient scopes. Device credentials have no Desk privileges."""

import json
from hashlib import sha256

import frappe
from frappe.utils.modules import is_module_visible

from tongjianyun import business_admin, business_roles as roles
from tongjianyun.canteen_ops import common as c
from tongjianyun.tongjianyun_cockpit import access as cockpit
from tongjianyun.tongjianyun_supervision import directory, menu_access, geography, regional_video as video
from . import rules
from .setup import MODULE, PAGE, SHELL

POLICY = "Tjy Patrol Policy"
TASK = "Tjy Patrol Task"
CHANNEL = "Tjy Patrol Channel"
USAGE = "Tjy Patrol Usage"
ALERT = "Tjy Patrol Alert"
CONFIG = {"policy", "rules", "notify", "usage", "cameras"}


def encode(obj):
    return json.dumps(obj, ensure_ascii=False, allow_nan=False, default=str, separators=(",", ":"))


def key(*parts):
    return sha256(encode(parts).encode()).hexdigest()


def data(raw, cap=65536):
    if isinstance(raw, str):
        c.require(len(raw) <= cap, "内容过长。")
        raw = frappe.parse_json(raw)
    c.require(isinstance(raw, dict), "参数无效。")
    return raw


def scoped():
    c.permission(
        not frappe.flags.in_install and not frappe.flags.in_migrate and is_module_visible(MODULE)
    )
    user = frappe.session.user
    assigned = set(frappe.get_roles(user))
    admin = user == "Administrator" or roles.is_app_admin(user)
    c.permission(admin or not assigned.intersection(roles.PORTAL_ROLES))
    result = {}
    for ctx in cockpit.scope(page=PAGE).values():
        grants = set(ctx.rights)
        if "alarms" not in grants:
            continue
        if ctx.local:
            grants.add("alarm_handle")
            if roles.DIRECTOR in assigned:
                grants.add("alarm_review")
        manage = admin or (
            ctx.local and roles.DIRECTOR in assigned and not c.allowed_values(c.CANTEEN, user)
        )
        ctx.can = dict(
            images="alarm_image" in grants,
            video="video" in grants,
            live={"video", "video_live"} <= grants,
            manage=manage,
            handle={"alarm_image", "alarm_handle"} <= grants,
            review={"alarm_image", "alarm_review"} <= grants,
            patrol=admin
            or (ctx.local and "alarm_image" in grants)
            or {"alarm_image", "video", "video_patrol"} <= grants,
        )
        ctx.filters = dict(company=ctx.co, canteen=ctx.id)
        result[ctx.id] = ctx
    return result


def visible_routes(sites=None):
    if (
        frappe.flags.in_install
        or frappe.flags.in_migrate
        or not frappe.db.table_exists(POLICY)
        or (
            frappe.session.user != "Administrator"
            and not set(frappe.get_roles()).intersection(
                (roles.ADMIN, roles.DIRECTOR, roles.SAFETY, *roles.SUPERVISION_ROLES)
            )
        )
    ):
        return set()
    try:
        sites = scoped() if sites is None else sites
    except frappe.PermissionError:
        return set()
    if not sites:
        return set()
    tabs = {"", "alarms", "follow", "false", "stats", "risk"}
    if any(ctx.can["images"] for ctx in sites.values()):
        tabs.update(("records", "tasks"))
    if any(ctx.can["live"] for ctx in sites.values()):
        tabs.add("live")
    if any(ctx.can["manage"] for ctx in sites.values()):
        tabs.update(CONFIG | {"test", "reports"})
    elif any(ctx.local for ctx in sites.values()):
        tabs.add("test")
    return tabs


def filter_boot(bootinfo):
    sidebars = bootinfo.get("module_sidebars") or {}
    side = sidebars.get(SHELL)
    if not side and not any(
        r.get("link_to") == SHELL for r in (bootinfo.get("dock") or {}).get("tongjianyun", [])
    ):
        return
    tabs = visible_routes()
    if side:
        items = [
            r
            for r in side.get("items", [])
            if r.get("link_to") == PAGE and (r.get("route") or "") in tabs
        ]
        bootinfo["module_sidebars"] = {**sidebars, SHELL: frappe._dict({**side, "items": items})}
    if not tabs:
        dock = bootinfo.get("dock") or {}
        bootinfo["dock"] = {
            **dock,
            "tongjianyun": [r for r in dock.get("tongjianyun", []) if r.get("link_to") != SHELL],
        }


def context(site, right=None):
    c.permission(isinstance(site, str) and site)
    ctx = scoped().get(site)
    c.permission(ctx and (not right or ctx.can[right]), "当前账号无此食堂的巡检权限。")
    return ctx


def school_sites(co):
    return dict(
        frappe.get_all(
            c.CANTEEN, filters=dict(company=co, disabled=0), fields=["name", "canteen_name"], as_list=True
        )
    )


def cameras(co, sites):
    return video._points({co: dict(sites=sites)})


def valid_point(camera, lock=False):
    c.permission(isinstance(camera, str) and 1 <= len(camera) <= 140)
    p = frappe.db.get_value(video.POINT, camera, video.FIELDS.split(), as_dict=True, for_update=lock)
    c.permission(
        p and not p.disabled and valid_site(p.company, p.canteen), "请检查点位、学校和食堂是否已启用。"
    )
    return p


def valid_site(company, site):
    return frappe.db.exists(
        c.CANTEEN, dict(company=company, name=site, disabled=0)
    ) and not frappe.db.exists(geography.PROFILE, dict(company=company, disabled=1))


def get_policy(co, lock=False):
    if lock:
        # Serialize first creation and all reservations using the same existing school row.
        c.permission(frappe.db.get_value("Company", co, "name", for_update=True))
    name = frappe.db.get_value(POLICY, dict(company=co), "name", for_update=lock)
    doc = frappe.get_doc(POLICY, name, for_update=lock) if name else None
    return doc, json.loads(doc.config) if doc else rules.defaults()


def recipients(co):
    users = frappe.get_all(
        "User Permission",
        filters=dict(allow="Company", for_value=co, apply_to_all_doctypes=1),
        pluck="user",
    )
    result = []
    if users:
        for row in frappe.get_all(
            "User",
            filters={"name": ["in", users], "enabled": 1, "user_type": "System User"},
            fields=["name", "full_name"],
        ):
            grants = set(frappe.get_roles(row.name))
            # Notices cover a school, never send to accounts restricted to a single kitchen.
            if (
                grants & {roles.SAFETY, roles.DIRECTOR}
                and not grants.intersection((*roles.PORTAL_ROLES, *roles.SUPERVISION_ROLES))
                and co in business_admin.allowed_companies(row.name)
                and not c.allowed_values(c.CANTEEN, row.name)
                and co not in menu_access.restrictions(row.name)[0].get("Page:" + PAGE, ())
            ):
                result.append(dict(id=row.name, title=row.full_name or row.name))
    return result


def devices():
    user = frappe.session.user
    sources = frappe.conf.get("tjy_patrol_sources")
    ids = sources.get(user) if isinstance(sources, dict) else None
    c.permission(
        user not in ("Administrator", "Guest")
        and (frappe.get_request_header("Authorization") or "").lower().startswith("token ")
        and not set(frappe.get_roles(user)).intersection(
            (
                "System Manager",
                roles.ADMIN,
                *roles.SUPERVISION_ROLES,
                *roles.SCHOOL_ROLES,
                *roles.PORTAL_ROLES,
            )
        )
        and isinstance(ids, list)
        and ids,
        "请使用已绑定的专用采集账号。",
    )
    return ids


def audit(ctx, action, target, summary=""):
    directory._event("智能巡检·" + action, target, summary, ctx.co)


def signal():
    # An unscoped refresh hint contains no school, alarm or image data.
    frappe.publish_realtime("tjy_patrol_refresh", {}, after_commit=True)


def settings(ctx):
    c.permission(ctx.can["manage"])
    doc, cfg = get_policy(ctx.co)
    points = cameras(ctx.co, school_sites(ctx.co))
    cfg["cameras"] = {k: v for k, v in cfg["cameras"].items() if k in points}
    return dict(
        config=cfg,
        revision=doc.revision if doc else "",
        enabled=bool(doc and doc.enabled),
        cameras=[video._card(p, dict(video_manage=True), "") for p in points.values()],
        recipients=recipients(ctx.co),
        default_camera=rules.camera_defaults(),
    )


@frappe.whitelist(methods=["POST"])
def save_policy(site, config, revision="", enabled=0, consent=""):
    directory._locked()
    ctx = context(site, "manage")
    doc, previous = get_policy(ctx.co, True)
    c.require((doc.revision if doc else "") == revision, "配置已更新，请刷新后重试。")
    c.require(str(enabled) in ("0", "1"), "授权状态无效。")
    active = int(enabled)
    points = cameras(ctx.co, school_sites(ctx.co))
    try:
        cfg = rules.normalize(data(config, 500000), {k: v.zone for k, v in points.items()})
    except ValueError as err:
        frappe.throw(str(err))
    if active and (
        not doc
        or not doc.enabled
        or cfg["cameras"] != previous["cameras"]
        or (cfg["cross_reports"] and not previous.get("cross_reports"))
    ):
        c.require(consent == "本校同意发送巡检图片至DeepSeek", "请确认图片发送范围及使用费用。")
    allowed = {x["id"] for x in recipients(ctx.co)} if cfg["alert_users"] else set()
    if not active:
        cfg["alert_users"] = [u for u in cfg["alert_users"] if u in allowed]
    c.require(
        not active
        or not cfg["alert_users"]
        or "Alert" in frappe.get_hooks("notification_skip_email_types"),
        "请先确认系统提醒仅通过站内信发送。",
    )
    c.require(set(cfg["alert_users"]) <= allowed, "请核对本校接收人及其岗位权限。")
    old = bool(doc and doc.enabled)
    if not doc:
        doc = frappe.get_doc(dict(doctype=POLICY, company=ctx.co, notices="{}"))
    doc.enabled = active
    doc.config = encode(cfg)
    doc.revision = frappe.generate_hash(length=24)
    doc.save(ignore_permissions=True)
    audit(
        ctx,
        "开启授权" if active and not old else "撤回授权" if old and not active else "修改策略",
        doc.name,
        f"版本 {doc.revision} · 每日 {cfg['daily']} 元 · 每月 {cfg['monthly']} 元 · {len(cfg['rules'])} 项",
    )
    signal()
    return settings(ctx)


@frappe.whitelist(methods=["POST"])
def revoke(site, revision):
    """Stop external processing even when a previous setting or recipient is no longer valid."""
    directory._locked()
    ctx = context(site, "manage")
    doc, _ = get_policy(ctx.co, True)
    c.require(doc and doc.enabled and doc.revision == revision, "授权已变化，请刷新后重试。")
    doc.enabled = 0
    doc.revision = frappe.generate_hash(length=24)
    doc.save(ignore_permissions=True)
    audit(ctx, "撤回授权", doc.name, "已关闭本校所有点位外发")
    signal()
    return True


@frappe.whitelist(methods=["POST"])
def save_camera(site, label, zone, channel, disabled=0, camera="", version=""):
    directory._locked()
    ctx = context(site, "manage")
    sites = {ctx.id: ctx.title}
    result = video._save_point(
        {ctx.co: dict(sites=sites, video_manage=True)},
        ctx.co,
        ctx.id,
        label,
        zone,
        channel,
        disabled,
        camera,
        version,
    )
    if camera:
        doc, _ = get_policy(ctx.co, True)
        if doc:
            doc.db_set("revision", frappe.generate_hash(length=24))
    return result
