"""Read and publication boundaries for the nutrition and price panels."""

import frappe

from tongjianyun import business_admin, business_roles as roles
from tongjianyun.canteen_ops.common import permission, require
from tongjianyun.nutrition_math import positive
from tongjianyun.tongjianyun_supervision import (
    directory,
    geography,
    meal_cost,
    menu_access,
    regional_board as board,
)

POLICY = "Tongjianyun Diet Policy"
BULLETIN = "Tongjianyun Guidance Bulletin"
SCHOOL = "school-meal-reference"


def policies(companies):
    if not companies:
        return {}
    return {
        r.company: r
        for r in board._rows(
            POLICY,
            {"company": board._inside(companies)},
            "name company warn_at high_at buyer_view health_view modified",
        )
        if r.company in companies
    }


def school_views():
    user = frappe.session.user
    assigned = set(frappe.get_roles(user))
    empty = (set(), set())
    if (
        user in ("Administrator", "Guest")
        or not assigned.intersection((roles.HEALTH, roles.BUYER))
        or assigned.intersection((*roles.PORTAL_ROLES, *roles.SUPERVISION_ROLES, roles.ADMIN))
    ):
        return empty
    if not frappe.db.table_exists(POLICY) or not frappe.db.exists(
        "User", dict(name=user, enabled=1, user_type="System User")
    ):
        return empty
    blocked, _ = menu_access.restrictions()
    companies = business_admin.allowed_companies(user) - blocked.get("Page:" + SCHOOL, set())
    permitted = policies(companies)
    if not permitted:
        return empty
    disabled = set(
        frappe.get_all(
            geography.PROFILE, filters={"disabled": 1, "company": board._inside(permitted)}, pluck="company"
        )
    )
    return tuple(
        {co for co, row in permitted.items() if row.get(key) and co not in disabled}
        if role in assigned and frappe.db.exists("Role", dict(name=role, disabled=0))
        else set()
        for key, role in (("buyer_view", roles.BUYER), ("health_view", roles.HEALTH))
    )


def view(kind, school):
    if not school:
        return meal_cost._scope()
    buyers, health = school_views()
    permitted = buyers if kind == "prices" else health if kind == "compliance" else set()
    permission(permitted)
    return {
        r.name: dict(id=r.name, title=r.name, currency=r.default_currency)
        for r in board._rows(
            "Company", dict(name=board._inside(permitted), is_group=0), "name default_currency"
        )
    }, False


@frappe.whitelist(methods=["GET"])
def school_tabs():
    buyer, health = school_views()
    permission(buyer or health)
    return [k for k, v in (("prices", buyer), ("compliance", health)) if v]


def jurisdictions(schools, admin):
    """Editors may cover an area only if they hold explicit rights to every enabled recipient."""
    role, allowed = board._scope()
    if not admin and role not in roles.SUPERVISION_ROLES[:2]:
        return {}
    if not admin:
        rows, _ = directory._records(role, allowed)
        permitted = {r["company"] for r in rows if "guide_editor" in r["rights"] and not r["disabled"]}
    else:
        permitted = set(schools)
    if not permitted:
        return {}
    areas = geography.paths()
    groups = {}
    for row in board._rows(geography.PROFILE, {"disabled": 0}, "company area"):
        place = areas.get(row.area)
        if not row.company or not place or place["disabled"]:
            continue
        for code in place["codes"][1:3]:
            area = areas[code]
            if area["disabled"] or (not admin and (area["level"] == "市级") != (role == "市级监管员")):
                continue
            groups.setdefault(code, set()).add(row.company)
    return {
        code: dict(code=code, title=areas[code]["label"], level=areas[code]["level"], schools=sorted(group))
        for code, group in groups.items()
        if group <= permitted and group <= set(schools)
    }


def limits(policy):
    return (float(policy.warn_at), float(policy.high_at)) if policy else (5, 15)


@frappe.whitelist(methods=["POST"])
def save_policy(company, warn, high, version="", buyer=0, health=0):
    directory._locked()
    schools, admin = meal_cost._scope(company)
    permission(company in schools)
    if not admin:
        permission(
            any(company in area["schools"] for area in jurisdictions(meal_cost._scope()[0], admin).values())
        )
    warn, high = positive(warn), positive(high)
    require(
        warn and high and warn < high <= 1000 and min(warn.as_tuple().exponent, high.as_tuple().exponent) >= -2,
        "请填写两位小数以内的正百分比，关注阈值须小于预警阈值，最高 1000%。",
    )
    old = frappe.db.get_value(POLICY, {"company": company}, ["name", "modified"], as_dict=True, for_update=True)
    require((str(old.modified) if old else "") == version, "设置已更新，请刷新后再试。")
    doc = frappe.get_doc(POLICY, old.name) if old else frappe.new_doc(POLICY)
    doc.update(dict(company=company, warn_at=str(warn), high_at=str(high)))
    if admin:
        require(str(buyer) in ("0", "1") and str(health) in ("0", "1"), "请核对学校端查看权限。")
        doc.update(dict(buyer_view=int(buyer), health_view=int(health)))
    doc.save(ignore_permissions=True)
    directory._event(
        "更新膳食监管设置",
        company,
        f"关注 {warn}% / 预警 {high}% · 采购 {int(doc.buyer_view or 0)} · 保健 {int(doc.health_view or 0)}",
        company,
    )
    return True
