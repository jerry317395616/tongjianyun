"""School-scoped administration of Tongjianyun business documents."""
import frappe

from tongjianyun.business_roles import (
    ACADEMIC, ADMIN, ADMIN_ROLES, APP_ROLES, BUYER, CASHIER, DIRECTOR, FINANCE, HEALTH, KITCHEN,
    OFFICE, RECEIVER, SAFETY, STOCK, TEACHER, is_app_admin, is_school_user,
)

ROLE = DIRECTOR


def is_business_admin(user=None):
    user = user or frappe.session.user
    return user not in ("Administrator", "Guest") and bool(set(ADMIN_ROLES).intersection(frappe.get_roles(user)))


def manages_roster(user=None):
    return is_business_admin(user) or ACADEMIC in frappe.get_roles(user or frappe.session.user)


def allowed_companies(user=None):
    """Only the app administrator spans schools. Other roles require direct assignments."""
    user = user or frappe.session.user
    if is_app_admin(user):
        return set(frappe.get_all("Company", filters={"is_group": 0}, pluck="name"))
    return set(frappe.get_all("User Permission", filters={
        "user": user, "allow": "Company", "apply_to_all_doctypes": 1,
    }, pluck="for_value"))


def can_manage(company=None, user=None):
    if not is_school_user(user):
        return False
    companies = allowed_companies(user)
    return bool(companies) if company is None else company in companies


# Supplier drafts, internal execution snapshots and historical archives are excluded.
CANTEEN_FORMS = (
    "Tongjianyun Canteen", "Tongjianyun Canteen Policy", "Tongjianyun Canteen Credential",
    "Tongjianyun Canteen Training", "Tongjianyun Canteen Staffing Rule", "Tongjianyun Meal Term Project",
    "Tongjianyun Meal Weekly Task", "Tongjianyun Weekly Meal Service", "Tongjianyun Canteen Purchase Dispatch",
    "Tongjianyun Canteen Price Review", "Tongjianyun Canteen Delivery", "Tongjianyun Canteen Receiving",
    "Tongjianyun Canteen Reconciliation", "Tongjianyun Canteen Finance Request", "Tongjianyun Food Sample",
    "Tongjianyun Meal Companion", "Tongjianyun Meal Safety Check", "Tongjianyun Meal Family Opinion",
    "Tongjianyun Canteen Finding", "Tongjianyun Meal Class Feedback", "Tongjianyun Meal Diet Arrangement",
    "Tongjianyun Meal Diet Handover", "Tongjianyun Meal Delivery Handover", "Tongjianyun Meal Publication",
    "Meal Planning Week", "Meal Plan Adjustment", "Meal Kitchen Day",
)


STOCK_MOVEMENT = "Tongjianyun Canteen Stock Lot Movement"
MENU_RULE = "Tongjianyun Menu Recommendation Rule"
NUTRITION = "Tongjianyun Food Nutrition Profile"
ADJUSTMENT = "Meal Plan Adjustment"
SCHOOL_DOCTYPES = (*CANTEEN_FORMS, STOCK_MOVEMENT, MENU_RULE, NUTRITION)
SCHOOL_QUERIES = dict.fromkeys(SCHOOL_DOCTYPES, "tongjianyun.business_admin.school_query")
SCHOOL_HAS_PERMISSION = dict.fromkeys(SCHOOL_DOCTYPES, "tongjianyun.business_admin.school_permission")


def school_query(user=None, doctype=None):
    if not is_school_user(user):
        return ""
    companies = allowed_companies(user)
    if not companies or doctype not in SCHOOL_QUERIES:
        return "1=0"
    table = f"`tab{doctype}`"
    schools = ", ".join(frappe.db.escape(company) for company in sorted(companies))
    if doctype == ADJUSTMENT:
        return (f"{table}.meal_week IN (SELECT name FROM `tabMeal Planning Week` "
                f"WHERE company IN ({schools}))")
    if doctype == NUTRITION:
        # These profiles belong to the shared standard ingredient catalogue.
        return f"{table}.item_code IN (SELECT name FROM `tabItem` WHERE custom_tjy_standard_ingredient=1)"
    return f"{table}.company IN ({schools})"


def _within_scope(doctype, value, companies):
    if not value:
        return False
    if doctype == ADJUSTMENT:
        return frappe.db.get_value("Meal Planning Week", value, "company") in companies
    if doctype == NUTRITION:
        return bool(frappe.db.exists("Item", {"name": value, "custom_tjy_standard_ingredient": 1}))
    return value in companies


def school_permission(doc, user=None, **kwargs):
    if not is_school_user(user):
        return True
    companies = allowed_companies(user)
    if not companies or doc.doctype not in SCHOOL_HAS_PERMISSION:
        return False
    field = {ADJUSTMENT: "meal_week", NUTRITION: "item_code"}.get(doc.doctype, "company")
    proposed = doc.get(field)
    if not _within_scope(doc.doctype, proposed, companies):
        return False
    if doc.is_new():
        return True
    stored = frappe.db.get_value(doc.doctype, doc.name, field)
    # Check the stored ownership as well as editable form values.
    return stored == proposed or _within_scope(doc.doctype, stored, companies)


def _grant(doctype, rights, *, role=ROLE):
    from frappe.core.doctype.doctype.doctype import validate_permissions_for_doctype
    from frappe.permissions import add_permission, setup_custom_perms

    meta = frappe.get_meta(doctype)
    needed = set(rights.split())
    if not meta.is_submittable:
        needed -= {"submit", "amend", "cancel"}
    row = next((p for p in meta.permissions if p.role == role and not p.permlevel and not p.if_owner), None)
    if row and all(row.get(key) for key in needed):
        return
    setup_custom_perms(doctype)
    name = frappe.db.get_value("Custom DocPerm", {"parent": doctype, "role": role, "permlevel": 0, "if_owner": 0})
    if not name:
        name = add_permission(doctype, role, ptype="read" if "read" in needed else "select")
    if not name:
        frappe.throw(f"无法配置 {doctype} 的童健云岗位权限。")
    grant = frappe.get_doc("Custom DocPerm", name)
    for key in needed:
        grant.set(key, 1)
    grant.save()
    validate_permissions_for_doctype(doctype)
    frappe.clear_cache(doctype=doctype)


def _report_access():
    from frappe.core.doctype.custom_role.custom_role import get_custom_allowed_roles
    reports = frappe.get_all("Report", filters={"module": ["in", ["Tongjianyun", "膳食与食堂"]], "disabled": 0}, pluck="name")
    for name in reports:
        report = frappe.get_doc("Report", name)
        existing = get_custom_allowed_roles("report", name) or [r.role for r in report.roles]
        if not existing:
            continue
        declared = [row.role for row in report.roles if row.role in APP_ROLES]
        missing = set(declared).union(ADMIN_ROLES)
        missing.difference_update(existing)
        if not missing:
            continue
        previous = frappe.db.exists("Custom Role", {"report": name})
        setting = frappe.get_doc("Custom Role", previous) if previous else frappe.new_doc("Custom Role")
        setting.report = name
        if not setting.roles:
            for role in existing:
                setting.append("roles", {"role": role})
        for role in sorted(missing):
            setting.append("roles", {"role": role})
        setting.save()


def _limit_previous_grant(doctype, role, former):
    """Retire only rights shipped by the old installer at the base permission level."""
    row = frappe.db.get_value("Custom DocPerm", {
        "parent": doctype, "role": role, "permlevel": 0, "if_owner": 0,
    }, ["name", "write", "create", "submit", "cancel", "amend"], as_dict=True)
    if row:
        remove = {k: 0 for k in ("write", "create", "submit", "cancel", "amend")
                  if row.get(k) and k in former.split()}
        if remove:
            frappe.db.set_value("Custom DocPerm", row.name, remove)
            frappe.clear_cache(doctype=doctype)


def _school_grants():
    from tongjianyun.business_admin_scope import NATIVE_GRANTS

    grants = {doctype: "read write create submit report print" for doctype in CANTEEN_FORMS}
    grants["Tongjianyun Weekly Meal Service"] += " amend"
    grants.update({
        "Tongjianyun Canteen Stock Lot Movement": "read report",
        "Tongjianyun Menu Recommendation Rule": "read",
        "Tongjianyun Food Nutrition Profile": "read write create submit report",
        "UOM": "read", "Item Group": "read", "Price List": "read",
        "Designation": "select", "Shift Type": "select", "Shift Location": "select",
        "Currency": "read", "Supplier Group": "read", "Fiscal Year": "read", "Mode of Payment": "read",
        "Payment Terms Template": "read", "Party Type": "read", "Tax Category": "read",
        "Academic Year": "read", "Academic Term": "read", "Student Batch Name": "select", "Assignment Type": "read",
    })
    grants.update(NATIVE_GRANTS)
    grants["Student"] = "read write create"
    return grants


def install():
    """Install school administration grants without assigning roles to users."""
    from tongjianyun.education_fees import install_fields as install_education_fee_fields
    from tongjianyun.education_grading import ensure_assignment_types

    frappe.only_for("System Manager")
    install_education_fee_fields()
    ensure_assignment_types()
    for doctype, rights in _school_grants().items():
        if frappe.db.exists("DocType", doctype):
            _grant(doctype, rights, role=DIRECTOR)
    _report_access()
    _sync_standard_school_permissions()
    _install_operating_permissions()
    for dt in ("Tongjianyun Meal Safety Check", "Tongjianyun Canteen Finding"):
        _limit_previous_grant(dt, HEALTH, "write create submit")
    install_app_admin()


def _sync_standard_school_permissions():
    """Apply the packaged school roles on sites that already use Custom DocPerm."""
    modules = frappe.get_all("Module Def", {"app_name": "tongjianyun"}, pluck="name")
    doctypes = frappe.get_all("DocType", {"module": ["in", modules], "istable": 0}, pluck="name")
    for name in doctypes:
        if not frappe.db.exists("Custom DocPerm", {"parent": name}):
            continue
        for entry in frappe.get_all("DocPerm", filters={"parent": name, "role": ["in", APP_ROLES]}, fields=["*"]):
            key = {field: entry[field] for field in ("parent", "role", "permlevel", "if_owner")}
            if frappe.db.exists("Custom DocPerm", key):
                continue
            values = {key: value for key, value in entry.items()
                      if key not in ("name", "doctype", "creation", "modified", "modified_by", "owner")}
            frappe.get_doc({"doctype": "Custom DocPerm", **values}).insert()
        frappe.clear_cache(doctype=name)


def _operating_grants():
    from tongjianyun.business_admin_scope import EDIT, POST

    links = ("Item", "BOM", "Warehouse", "Company", "UOM", "Currency", "Item Group", "Price List")
    common = dict.fromkeys(links, "read")
    roles = {
        HEALTH: {"BOM": "read", "Item": "read", "Production Plan": "read",
                 "Academic Year": "read", "Academic Term": "read"},
        BUYER: {**dict.fromkeys(("Material Request", "Purchase Order", "Supplier Quotation"), EDIT),
                "Request for Quotation": EDIT + " submit", "Production Plan": "read",
                "Supplier": EDIT, "Supplier Group": "read", "Account": "read",
                "Cost Center": "read", "Payment Terms Template": "read"},
        OFFICE: {"Company": "read", "Asset": "read write", "Asset Movement": EDIT, "Asset Repair": EDIT,
                 "Location": "select", "Asset Category": "select", "Department": "select"},
        ACADEMIC: {"Company": "read", "Student": EDIT, "Student Batch Name": EDIT,
                   "Student Applicant": EDIT, "Admission Register": EDIT, "Course": EDIT,
                   "Academic Year": "read", "Academic Term": "read", "Fee Term": "read"},
        SAFETY: {"Company": "read", "Tongjianyun Canteen": "read", "Tongjianyun Canteen Policy": "read",
                 "Tongjianyun Meal Safety Check": EDIT + " submit", "Tongjianyun Canteen Finding": EDIT,
                 "Tongjianyun Canteen Credential": EDIT, "Tongjianyun Canteen Training": EDIT,
                 "Tongjianyun Food Sample": "read", "Tongjianyun Meal Weekly Task": "read"},
        CASHIER: {"Company": "read", "Tongjianyun Canteen": "read", "Tongjianyun Canteen Reconciliation": "read",
                  "Supplier": "read", "Purchase Invoice": "read", "Payment Entry": EDIT,
                  "Account": "read", "Cost Center": "read", "Currency": "read", "Mode of Payment": "read",
                  "Fiscal Year": "read", "Party Type": "read"},
        RECEIVER: {"Purchase Order": "read", "Purchase Receipt": "read", "Supplier": "read"},
        STOCK: {"Stock Entry": POST, "Production Plan": POST, "Bin": "read", "Stock Ledger Entry": "read", "Purchase Receipt": POST,
                "Purchase Order": "read", "Supplier": "read", "Account": "read", "Cost Center": "read"},
        KITCHEN: {"Stock Entry": EDIT, "Production Plan": "read", "Bin": "read", "Stock Ledger Entry": "read"},
        TEACHER: {"Student": "read", "Student Group": "read", "Student Attendance": f"{EDIT} submit"},
        FINANCE: {"Supplier": "read", "Purchase Order": "read", "Purchase Receipt": "read",
                  "Purchase Invoice": EDIT, "Payment Entry": "read", "Journal Entry": EDIT,
                  "Account": "read", "Cost Center": "read", "Fee Term": EDIT, "Fee Category": EDIT,
                  "Fiscal Year": "read", "Party Type": "read", "Mode of Payment": "read",
                  "Payment Terms Template": "read", "Tax Category": "read"},
    }
    for role, grants in roles.items():
        if role not in (OFFICE, ACADEMIC, SAFETY, CASHIER):
            grants = common | grants
        yield role, grants


def _install_operating_permissions():
    for role, grants in _operating_grants():
        for doctype, rights in grants.items():
            if frappe.db.exists("DocType", doctype):
                _grant(doctype, rights, role=role)


def app_admin_grants():
    """Union of internal business capabilities. Never inherit framework or portal roles."""
    grants = _school_grants()
    grants["Student Leave Application"] = "read"
    for _, position in _operating_grants():
        for dt, rights in position.items():
            grants[dt] = grants.get(dt, "") + " " + rights
    for dt in CANTEEN_FORMS:
        grants[dt] += " delete cancel amend export"
    # Keep stock history, audit records and derived snapshots on their controlled paths.
    for dt in ("Student", "Student Batch Name", "Item", "BOM", "Supplier", "Material Request",
               "Request for Quotation", "Supplier Quotation", "Purchase Order", "Purchase Receipt",
               "Purchase Invoice", "Stock Entry", "Journal Entry", "Payment Entry", NUTRITION, STOCK_MOVEMENT):
        grants[dt] += " report print export"
    return {dt: " ".join(sorted(set(rights.split()))) for dt, rights in grants.items()}


def install_app_admin():
    """Idempotent upgrade, also used for targeted deployments on existing schools."""
    from tongjianyun import app_admin_scope
    from tongjianyun.canteen_ops.weekly_workflow_setup import sync_admin_transitions

    frappe.only_for("System Manager")
    for doctype, rights in app_admin_grants().items():
        if frappe.db.exists("DocType", doctype):
            _grant(doctype, rights, role=ADMIN)
    sync_admin_transitions()
    app_admin_scope.sync_all()
