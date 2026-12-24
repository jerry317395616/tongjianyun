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
