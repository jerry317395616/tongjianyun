"""Replace the application's retired roles without deleting business records."""

import frappe

from tongjianyun.business_roles import BUYER, DIRECTOR, HEALTH, KITCHEN, RECEIVER, SUPPLIER, TEACHER, ensure_roles

REPLACEMENTS = {
    "童健云业务管理员": DIRECTOR,
    "膳食园方负责人": DIRECTOR,
    "膳食管理员": DIRECTOR,
    "标准配方审核员": DIRECTOR,
    "食谱审核员": DIRECTOR,
    "食谱编排员": HEALTH,
    "膳食保健员": HEALTH,
    "膳食安全员": HEALTH,
    "膳食班级教师": TEACHER,
    "膳食供应商": SUPPLIER,
    "膳食业务经办员": BUYER,
}
REGULATORS = ("膳食教育监管", "膳食食品安全监管", "膳食财政监管")
RETIRED = (
    *REPLACEMENTS,
    *REGULATORS,
    "I-ONE User", "I-ONE Manager", "I-ONE AI Operator", "I-ONE Auditor", "I-ONE AI Employee",
)
OPERATOR = "膳食业务经办员"


def execute():
    ensure_roles()
    legacy = {"role": ["in", RETIRED]}
    _update_workflows()
    for row in frappe.get_all("Has Role", legacy, ["name", "parent", "parenttype", "parentfield", "role", "idx"]):
        _replace_role_link(row)
    for doctype in ("DocPerm", "Custom DocPerm"):
        frappe.db.delete(doctype, legacy)
    for role in RETIRED:
        if frappe.db.exists("Role", role):
            frappe.delete_doc("Role", role, ignore_permissions=True)
    frappe.clear_cache()


def _replace_role_link(row):
    role = REPLACEMENTS.get(row.role)
    roles = (role,) if role else ()
    if row.role == OPERATOR and row.parenttype in ("User", "Role Profile"):
        roles = (BUYER, RECEIVER, KITCHEN)
    key = {field: row[field] for field in ("parent", "parenttype", "parentfield")}
    for role in roles:
        if not frappe.db.exists("Has Role", {**key, "role": role}):
            frappe.get_doc({"doctype": "Has Role", **key, "role": role, "idx": row.idx}).db_insert()
    frappe.db.delete("Has Role", {"name": row.name})


def _update_workflows():
    for doctype, field in (("Workflow Document State", "allow_edit"), ("Workflow Transition", "allowed")):
        rows = frappe.get_all(doctype, {field: ["in", list(REPLACEMENTS)]}, ["name", field])
        for row in rows:
            frappe.db.set_value(doctype, row.name, field, REPLACEMENTS[row[field]], update_modified=False)
    for row in frappe.get_all("Workflow", fields=["name", "workflow_data"]):
        canvas = row.workflow_data or ""
        updated = canvas
        for old, role in REPLACEMENTS.items():
            updated = updated.replace(old, role)
        if updated != canvas:
            frappe.db.set_value("Workflow", row.name, "workflow_data", updated, update_modified=False)
