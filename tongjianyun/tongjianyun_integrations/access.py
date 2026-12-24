"""School and role gates shared by Desk navigation and the read-only API."""

import frappe
from frappe.utils.modules import is_module_visible

from tongjianyun import business_roles as roles
from tongjianyun.tongjianyun_school import access as school
from tongjianyun.tongjianyun_supervision import menu_access

PAGE = "integration-center"
MODULE = "Tongjianyun Integrations"


def scope():
    if frappe.flags.in_install or frappe.flags.in_migrate or not is_module_visible(MODULE):
        return False, []
    assigned, admin = school.identity()
    if not admin and not assigned.intersection((roles.DIRECTOR, roles.OFFICE)):
        return False, []
    blocked = menu_access.restrictions()[0].get("Page:" + PAGE, ())
    return admin, sorted(co for co in school.schools() if co not in blocked)


def can_open():
    admin, schools = scope()
    return admin or bool(schools)


def filter_dock(bootinfo):
    """Desk filters sidebar links by Page role but the rail checks only the module."""
    shell = "第三方集成中心"
    sidebar = (bootinfo.get("module_sidebars") or {}).get(shell, {})
    if any(row.get("link_to") == PAGE and not row.get("hidden") for row in sidebar.get("items", [])):
        return
    dock = bootinfo.get("dock") or {}
    rows = dock.get("tongjianyun", [])
    visible = [row for row in rows if not (row.get("link_type") == "Sidebar" and row.get("link_to") == shell)]
    if len(rows) != len(visible):
        # Only change this boot response. Never save a user's arrangement or change shared rows.
        bootinfo["dock"] = {**dock, "tongjianyun": visible}
