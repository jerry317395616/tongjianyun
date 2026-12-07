"""Assignable roles owned by Tongjianyun."""

import frappe

ADMIN = "童健云管理员"
DIRECTOR = "园务负责人"
HEALTH = "保健与食品安全员"
BUYER = "采购经办员"
RECEIVER = "现场验收员"
STOCK = "库存主管"
KITCHEN = "厨房经办员"
TEACHER = "班级教师"
FINANCE = "财务经办员"
SUPPLIER = "供应商门户"

ADMIN_ROLES = (ADMIN, DIRECTOR)
SCHOOL_ROLES = (ADMIN, DIRECTOR, HEALTH, BUYER, RECEIVER, STOCK, KITCHEN, TEACHER, FINANCE)
APP_ROLES = (*SCHOOL_ROLES, SUPPLIER)


def ensure_roles():
    frappe.only_for("System Manager")
    for role in APP_ROLES:
        desk_access = int(role != SUPPLIER)
        existing = frappe.db.get_value("Role", role, ["desk_access", "disabled"], as_dict=True)
        if existing is None:
            frappe.get_doc(doctype="Role", role_name=role, desk_access=desk_access).insert()
        elif existing.disabled or existing.desk_access != desk_access:
            doc = frappe.get_doc("Role", role)
            doc.update({"disabled": 0, "desk_access": desk_access})
            doc.save()


def is_school_user(user=None):
    user = user or frappe.session.user
    return user not in ("Administrator", "Guest") and bool(set(SCHOOL_ROLES) & set(frappe.get_roles(user)))
