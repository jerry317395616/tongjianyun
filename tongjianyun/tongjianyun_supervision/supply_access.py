"""Price access is independent of supplier maintenance, and scoped again at every operation."""

import frappe

from tongjianyun import business_admin, business_roles as roles
from tongjianyun.canteen_ops import common as c
from tongjianyun.tongjianyun_supervision import (
    directory,
    geography,
    menu_access,
    regional_board as board,
    vendor_scope,
)

ACCESS = "Tongjianyun Supply Access"
RATE = "Tongjianyun Supply Rate"
PAGE = "school-supply-rates"
MODES = ("关闭", "查看", "申请")


def policies(companies):
    if not companies or not frappe.db.table_exists(ACCESS):
        return {}
    return {
        r.company: r
        for r in board._rows(
            ACCESS, dict(company=board._inside(companies)), "name company buyer_mode portal_mode modified"
        )
        if r.company in companies
    }


def _enabled(companies, key):
    rows = policies(companies)
    if not rows:
        return {}
    hidden = set(
        frappe.get_all(
            geography.PROFILE, filters=dict(company=board._inside(rows), disabled=1), pluck="company"
        )
    )
    return {co: r[key] for co, r in rows.items() if co not in hidden and r[key] in MODES[1:]}


def buyers():
    user = frappe.session.user
    assigned = set(frappe.get_roles(user))
    if (
        user in ("Guest", "Administrator")
        or roles.BUYER not in assigned
        or assigned.intersection((*roles.PORTAL_ROLES, *roles.SUPERVISION_ROLES, roles.ADMIN))
        or not frappe.db.exists("User", dict(name=user, enabled=1, user_type="System User"))
        or not frappe.db.exists("Role", dict(name=roles.BUYER, disabled=0))
    ):
        return {}
    blocked, _ = menu_access.restrictions()
    companies = business_admin.allowed_companies(user) - blocked.get("Page:" + PAGE, set())
    return _enabled(companies, "buyer_mode")


def portal(vendor):
    from tongjianyun import meal_supplier_portal as service

    if not vendor or not c.restricted_supplier() or vendor not in c.allowed_values("Supplier"):
        return {}
    service._supplier_scope(vendor)
    from tongjianyun.tongjianyun_supplier.access import rights
    if "quote" not in rights(vendor):
        return {}
    companies = c.allowed_values("Company")
    return _enabled(
        companies.intersection(vendor_scope.affiliations([vendor]).get(vendor, set())), "portal_mode"
    )


def _rights(row):
    actions = set(row["rights"])
    return dict(
        id=row["company"],
        title=row["school_name"],
        write="rate_write" in actions,
        review="rate_review" in actions,
        export="rate_export" in actions,
        guide="meal_cost" in actions,
        orders="orders" in actions,
    )


def scope(mode="region", vendor=""):
    c.require(mode in ("region", "buyer", "portal") and isinstance(vendor, str), "请选择正确的供货价入口。")
    admin = False
    if mode == "region":
        role, allowed = board._scope()
        rows, _ = directory._records(role, allowed)
        admin = role in directory.ADMIN
        schools = {
            r["company"]: _rights(r)
            for r in rows
            if r["company"] and not r["disabled"] and "rates" in r["rights"]
        }
        if admin:
            rules = policies(schools)
            for co, s in schools.items():
                rule = rules.get(co)
                s.update(
                    buyer=rule.buyer_mode if rule else MODES[0],
                    portal=rule.portal_mode if rule else MODES[0],
                    version=str(rule.modified) if rule else "",
                )
    else:
        local = buyers() if mode == "buyer" else portal(vendor)
        schools = {
            co: dict(
                id=co, title=co, write=rule == "申请", review=False, export=False, guide=False, orders=False
            )
            for co, rule in local.items()
        }
    c.permission(schools or admin, "未开通供货价查看权限。")
    if schools:
        currency = {
            r.name: r.default_currency
            for r in board._rows(
                "Company", dict(name=board._inside(schools), is_group=0), "name default_currency"
            )
        }
        schools = {co: dict(s, currency=currency[co]) for co, s in schools.items() if currency.get(co)}
    reg = frappe._dict(schools=schools, admin=admin, mode=mode)
    vendors = vendor_scope.partners(reg, vendor if mode == "portal" else None)
    reg.vendors = {key: o for key, o in vendors.items() if o.visible}
    if mode == "portal":
        c.permission(vendor in reg.vendors)
        reg.schools = {k: s for k, s in schools.items() if k in reg.vendors[vendor].visible}
    return reg


def pair(reg, company, vendor, action=None):
    c.permission(
        isinstance(vendor, str)
        and isinstance(company, str)
        and vendor in reg.vendors
        and company in reg.schools
        and company in reg.vendors[vendor].visible
    )
    if action:
        c.permission(reg.schools[company][action])
    return reg.vendors[vendor]


@frappe.whitelist(methods=["POST"])
def configure(company, buyer, portal_mode, version=""):
    directory._locked()
    reg = scope()
    c.permission(reg.admin and isinstance(company, str) and company in reg.schools)
    c.require(buyer in MODES and portal_mode in MODES, "请核对查看或申请权限。")
    stored = policies([company]).get(company)
    c.require((str(stored.modified) if stored else "") == version, "权限已变更，请刷新。")
    doc = frappe.get_doc(ACCESS, stored.name, for_update=True) if stored else frappe.new_doc(ACCESS)
    doc.update(dict(company=company, buyer_mode=buyer, portal_mode=portal_mode))
    doc.save(ignore_permissions=True)
    directory._event("设置供货价权限", company, f"采购员 {buyer} · 供应商门户 {portal_mode}", company)
    return True
