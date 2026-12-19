"""Authorization and per-school food availability. No stock or ledger writes."""

import frappe
from tongjianyun import business_admin, business_roles as roles
from tongjianyun.canteen_ops.common import permission, require
from tongjianyun.tongjianyun_supervision import (
    directory,
    geography,
    regional_board as board,
)

FOLDER = "Tongjianyun Food Folder"
SETTING = "Tongjianyun Food Setting"
ACCESS = "Tongjianyun Food Library Access"
REQUEST = "Tongjianyun Food Proposal"


def local_schools():
    from tongjianyun.tongjianyun_supervision import menu_access

    user = frappe.session.user
    assigned = set(frappe.get_roles(user))
    if (
        user in ("Guest", "Administrator")
        or assigned.intersection(
            (*roles.PORTAL_ROLES, *roles.SUPERVISION_ROLES, roles.ADMIN)
        )
        or not assigned.intersection((roles.HEALTH, roles.BUYER, roles.DIRECTOR))
        or not frappe.db.table_exists(ACCESS)
        or not frappe.db.exists(
            "User", dict(name=user, enabled=1, user_type="System User")
        )
    ):
        return set()
    blocked, _ = menu_access.restrictions()
    allowed = (
        business_admin.allowed_companies(user)
        - blocked.get("Page:school-foods", set())
        - blocked.get("Library:Ingredient", set())
    )
    if not allowed:
        return set()
    enabled = set(
        frappe.get_all(
            ACCESS,
            filters={"company": board._inside(allowed), "enabled": 1},
            pluck="company",
        )
    )
    return enabled - set(
        frappe.get_all(
            geography.PROFILE,
            filters=dict(company=board._inside(allowed), disabled=1),
            pluck="company",
        )
    )


def scope(local=False):
    if local:
        allowed = local_schools()
        permission(allowed)
        return {
            c: dict(id=c, title=c, area="", rights=["foods"], areas=[])
            for c in sorted(allowed)
        }, False
    role, allowed = board._scope()
    admin = role in directory.ADMIN
    rows, _ = directory._records(role, allowed)
    visible = {
        r["company"]: r
        for r in rows
        if r["company"] and not r["disabled"] and "foods" in r["rights"]
    }
    permission(visible or admin, "请联系管理员开通所辖学校食材库权限。")
    locations = geography.locations(visible)
    result = {}
    if visible:
        for co in board._rows(
            "Company", dict(name=board._inside(visible), is_group=0), "name"
        ):
            r = visible[co.name]
            result[co.name] = dict(
                id=co.name,
                title=r["school_name"],
                area=r["area_label"],
                areas=locations.get(co.name, {}).get("codes", []),
                rights=[
                    a for a in r["rights"] if a.startswith("food") or a == "pricing"
                ],
            )
    return result, admin


def eligible(schools, company, right="foods"):
    permission(
        isinstance(company, str)
        and company in schools
        and right in schools[company]["rights"]
    )


def blocked_by(rows, companies):
    restricted = {
        r.item_code for r in rows if not r.company and r.use_state == "指定学校"
    }
    by_school = {c: set(restricted) for c in companies}
    for row in rows:
        if row.company not in by_school:
            continue
        if row.use_state == "停用":
            by_school[row.company].add(row.item_code)
        elif row.use_state == "启用":
            by_school[row.company].discard(row.item_code)
    return by_school


def unavailable(companies, codes=None):
    if not companies or not frappe.db.table_exists(SETTING):
        return {}
    filters = {"company": board._inside({*companies, ""})}
    if codes:
        filters["item_code"] = board._inside(codes)
    rows = board._rows(SETTING, filters, "company item_code use_state")
    result = blocked_by(rows, companies)
    from tongjianyun.ingredient_library import MARKER

    if frappe.db.has_column("Item", MARKER):
        inactive = {MARKER: 1, "disabled": 1}
        if codes:
            inactive["name"] = board._inside(codes)
        disabled = set(frappe.get_all("Item", filters=inactive, pluck="name"))
        for deny in result.values():
            deny.update(disabled)
    return result


def blocked(company):
    return unavailable([company]).get(company, set()) if company else set()


def require_available(companies, codes):
    codes = set(filter(None, codes))
    if not codes or not companies:
        return
    for restricted in unavailable(companies, codes).values():
        denied = sorted(codes.intersection(restricted))
        if denied:
            names = frappe.get_all(
                "Item", filters={"name": board._inside(denied[:5])}, pluck="item_name"
            )
            text = frappe.utils.escape_html("、".join(names or denied[:5]))
            frappe.throw(
                f"所选学校未启用食材「{text}」。请先调整食材，或在区域监管中心的学校食材管理中核对使用范围。"
            )


def procurement(doc, method=None):
    if doc.docstatus == 2 or (
        doc.doctype == "Material Request" and doc.material_request_type != "Purchase"
    ):
        return
    require_available([doc.company], [r.item_code for r in doc.items])


def restricted_recipes(company, names):
    denied = blocked(company)
    if not names or not denied:
        return {}
    # Trace nested preparations too. A BOM shared by several recipes is read only once.
    edges = {}
    pending = set(filter(None, names))
    while pending:
        nodes = pending
        pending = set()
        for name in nodes:
            edges[name] = []
        for row in board._rows(
            "BOM Item",
            dict(parenttype="BOM", parentfield="items", parent=board._inside(nodes)),
            "parent item_code bom_no",
        ):
            edges[row.parent].append((row.item_code, row.bom_no))
            if row.bom_no and row.bom_no not in edges:
                pending.add(row.bom_no)
    result = {}
    for root in names:
        seen = set()
        queue = [root]
        conflicts = set()
        while queue:
            node = queue.pop()
            if node in seen:
                continue
            seen.add(node)
            for code, nested in edges.get(node, []):
                if code in denied:
                    conflicts.add(code)
                if nested:
                    queue.append(nested)
        if conflicts:
            result[root] = conflicts
    return result


def verify_recipes(company, names):
    conflicts = restricted_recipes(company, names)
    if conflicts:
        require_available([company], set.union(*conflicts.values()))


def plan(doc, method=None):
    if doc.get("custom_meal_week") and doc.docstatus != 2:
        verify_recipes(doc.company, {r.bom_no for r in doc.po_items if r.bom_no})


def week(doc, method=None):
    from tongjianyun.meal_planning import _bound_plan

    names = {
        r.bom_no
        for meal in doc.meals
        if not meal.get("service_suspended")
        for r in _bound_plan(doc, meal).po_items
        if r.bom_no
    }
    verify_recipes(doc.company, names)


def adjustment(doc, method=None):
    if doc.service_suspended or doc.docstatus == 2:
        return
    co = frappe.db.get_value("Meal Planning Week", doc.meal_week, "company")
    require(co, "请选择有效的供餐周。")
    verify_recipes(co, {r.bom_no for r in doc.dishes if r.bom_no})
