"""Re-evaluate current school, canteen, source menus and grants on each request."""

import frappe
from frappe.utils.modules import is_module_visible

from tongjianyun import business_roles as roles
from tongjianyun.canteen_ops import common as c
from tongjianyun.tongjianyun_school import access as school
from tongjianyun.tongjianyun_supervision import menu_access
from .setup import MODULE, SHELL, PAGE

DT = "Tjy Intelligence Record"
MONITOR = {"", "risk", "report"}
LOCAL = MONITOR | {
    "agents",
    "abilities",
    "tasks",
    "runs",
    "scenario",
    "menu",
    "stock",
    "cost",
    "check",
    "funds",
    "trace",
    "knowledge",
    "experience",
    "feedback",
    "scenes",
    "schedule",
    "rules",
    "services",
    "tools",
    "usage",
    "audit",
}


def scoped():
    user = frappe.session.user
    if (
        not user
        or user == "Guest"
        or frappe.flags.in_install
        or frappe.flags.in_migrate
        or not frappe.db.table_exists(DT)
        or not is_module_visible(MODULE)
    ):
        return {}
    actual = set(frappe.get_roles(user))
    denied = menu_access.restrictions()[0].get("Page:" + PAGE, ())
    if roles.supervision_role(actual):
        from tongjianyun.tongjianyun_patrol import access as patrol

        try:
            sources = patrol.scoped()
        except frappe.PermissionError:
            return {}
        return {
            k: frappe._dict(id=k, co=v.co, title=v.title, regional=True, patrol=v)
            for k, v in sources.items()
            if v.co not in denied and not v.local
        }
    assigned, admin = school.identity()
    if not admin and (
        roles.DIRECTOR not in assigned
        or any(
            c.allowed_values(dt) for dt in ("Student Batch Name", "Employee", c.CANTEEN)
        )
    ):
        return {}
    return {
        k: frappe._dict(
            id=k,
            co=co,
            title=v.canteen_name or k,
            regional=False,
            filters=dict(company=co, canteen=k),
        )
        for co, sites in school.schools().items()
        if co not in denied
        for k, v in sites.items()
    }


def visible_routes(sites=None):
    sites = scoped() if sites is None else sites
    if not sites:
        return set()
    return MONITOR if next(iter(sites.values())).regional else LOCAL


def context(site):
    c.permission(isinstance(site, str) and site)
    ctx = scoped().get(site)
    c.permission(ctx and not ctx.regional)
    return ctx


def filter_boot(bootinfo):
    sidebars = bootinfo.get("module_sidebars") or {}
    side = sidebars.get(SHELL)
    if not side and not any(
        r.get("link_to") == SHELL
        for r in (bootinfo.get("dock") or {}).get("tongjianyun", [])
    ):
        return
    tabs = visible_routes()
    if side:
        items = [
            r
            for r in side.get("items", [])
            if r.get("link_to") == PAGE and (r.get("route") or "") in tabs
        ]
        bootinfo["module_sidebars"] = {
            **sidebars,
            SHELL: frappe._dict({**side, "items": items}),
        }
    if not tabs:
        dock = bootinfo.get("dock") or {}
        bootinfo["dock"] = {
            **dock,
            "tongjianyun": [
                r for r in dock.get("tongjianyun", []) if r.get("link_to") != SHELL
            ],
        }
