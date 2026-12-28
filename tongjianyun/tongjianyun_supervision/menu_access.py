"""Enforce a user's school menu restrictions independently of browser navigation."""

from collections import defaultdict
import json

import frappe

from tongjianyun import business_admin, business_roles as roles
from tongjianyun.tongjianyun_supervision import school_menus as menus
from tongjianyun.tongjianyun_supervision.menu_catalog import DISH, ENTRIES, INGREDIENT

RECIPE_MARK = "custom_tjy_standard_recipe"
INGREDIENT_MARK = "custom_tjy_standard_ingredient"


def aggregate(rules, assigned, grants):
    """One eligible, unrestricted job is sufficient within the same school."""
    denied = defaultdict(set)
    for school, role, keys in rules:
        for key in keys:
            if key in grants:
                denied[school, key].add(role)
    result = defaultdict(set)
    for (school, key), blocked in denied.items():
        eligible = grants[key] & assigned
        if eligible and eligible <= blocked:
            result[key].add(school)
    return dict(result)


def restrictions(user=None):
    user = user or frappe.session.user
    if user in ("Administrator", "Guest") or not user or frappe.flags.in_install or frappe.flags.in_migrate:
        return {}, set()
    cache = frappe.flags.setdefault("tjy_menu_policy", {})
    if user in cache:
        return cache[user]
    cache[user] = ({}, set())
    assigned = set(frappe.get_roles(user))
    if (
        roles.ADMIN in assigned
        or not assigned.intersection(menus.MANAGED)
        or not frappe.db.table_exists(menus.POLICY)
    ):
        return cache[user]
    schools = business_admin.allowed_companies(user)
    if not schools:
        return cache[user]
    rows = frappe.get_all(
        menus.POLICY,
        filters={
            "company": ["in", sorted(schools)],
            "role_name": ["in", sorted(assigned.intersection(menus.MANAGED))],
        },
        fields=["company", "role_name", "restrictions"],
    )
    if rows:
        rules = [(r.company, r.role_name, json.loads(r.restrictions)) for r in rows]
        keys = {key for _, _, denied in rules for key in denied}
        grants = {r["key"]: set(r["roles"]) for r in menus.catalog(keys)}
        cache[user] = aggregate(rules, assigned, grants), schools
    return cache[user]


def _item_keys(values):
    return [key for key, marker in ((DISH, RECIPE_MARK), (INGREDIENT, INGREDIENT_MARK)) if values.get(marker)]


def document(doc, user=None, ptype=None, **kwargs):
    blocked, companies = restrictions(user)
    dt = doc.doctype
    key = "DocType:" + dt
    if dt == "Item":
        if not (DISH in blocked or INGREDIENT in blocked):
            return True
        if any(k in blocked for k in _item_keys(doc)):
            return False
        if not doc.is_new():
            old = frappe.db.get_value(dt, doc.name, [RECIPE_MARK, INGREDIENT_MARK], as_dict=True)
            if old and any(k in blocked for k in _item_keys(old)):
                return False
        return True
    if key not in blocked:
        return True
    if not frappe.get_meta(dt).has_field("company"):
        return False
    permitted = companies - blocked[key]
    if doc.get("company") not in permitted:
        return False
    if not doc.is_new():
        stored = frappe.db.get_value(dt, doc.name, "company")
        if stored not in permitted:
            return False
    return True


def enforce(doc, method=None):
    if not document(doc):
        frappe.throw("当前学校的岗位菜单未开放此功能。", frappe.PermissionError)


def query(user=None, doctype=None, **kwargs):
    blocked, companies = restrictions(user)
    if not blocked:
        return ""
    if doctype == "Item":
        return " AND ".join(
            f"coalesce(`tabItem`.`{marker}`,0)=0"
            for key, marker in ((DISH, RECIPE_MARK), (INGREDIENT, INGREDIENT_MARK))
            if key in blocked
        )
    key = "DocType:" + doctype
    if key not in blocked:
        return ""
    if key not in ENTRIES or not frappe.get_meta(doctype).has_field("company"):
        return "1=0"
    permitted = companies - blocked[key]
    if not permitted:
        return "1=0"
    values = ", ".join(frappe.db.escape(company) for company in sorted(permitted))
    return f"`tab{doctype}`.`company` IN ({values})"


def unavailable(key, user=None):
    blocked, companies = restrictions(user)
    if key not in blocked:
        return False
    # Keep company-scoped lists available in other schools. Untagged resources
    # (including reports) cannot be safely separated by a client-side filter.
    if key.startswith("DocType:") and companies - blocked[key]:
        return not frappe.get_meta(key.split(":", 1)[1]).has_field("company")
    return True


STUDENT_ROUTES = {"":"students", "leaves":"leaves", "attendance":"attendance", "analysis":"attendance"}


def _student_pages():
    return {key for key in set(STUDENT_ROUTES.values()) if menus.can_manage(frappe.session.user, key)}


_CANTEEN_PAGES = ("canteen-cockpit", "ai-patrol", "ai-visual", "ai-center")
_SCHOOL_PAGES = ("school-center", "mobile-work", "integration-center")


def _setup_pages(schools):
    """Only a landing page is usable during setup. Never fabricate an operational scope."""
    if any(schools.values()) or frappe.flags.in_install or frappe.flags.in_migrate:
        return ()
    from tongjianyun.tongjianyun_school.access import identity

    if not identity()[1]:
        return ()
    return _CANTEEN_PAGES if schools else _CANTEEN_PAGES + _SCHOOL_PAGES


def _setup_allowed(page):
    from frappe.utils.modules import is_module_visible
    from tongjianyun.tongjianyun_school.access import schools

    user = frappe.session.user
    return (
        (user == "Administrator" or roles.is_app_admin(user))
        and is_module_visible(page.module)
        and page.name in _setup_pages(schools())
    )


def _hide_empty_school_modules(bootinfo):
    """Do not send staff to an empty module when its last page is out of scope."""
    sidebars = bootinfo.get("module_sidebars") or {}
    empty = {
        shell for shell in ("学校管理中心", "智慧食堂驾驶舱")
        if shell in sidebars and not any(
            r.get("type") == "Link" and not r.get("hidden") for r in sidebars[shell].get("items", [])
        )
    }
    dock = bootinfo.get("dock") or {}
    if empty and "tongjianyun" in dock:
        bootinfo["dock"] = {
            **dock,
            "tongjianyun": [
                row for row in dock["tongjianyun"]
                if row.get("link_type") != "Sidebar" or row.get("link_to") not in empty
            ],
        }


class SchoolPage:
    def is_permitted(self):
        if not super().is_permitted():
            return False
        if self.name == "regional-inventory":
            return menus.can_manage(frappe.session.user, "inv_reports")
        if self.name == "regional-bureau":
            return menus.can_manage(frappe.session.user, "bureau")
        if self.name == "regional-nutrition-reports":
            return any(menus.can_manage(frappe.session.user, key) for key in ("nr_week", "nr_month"))
        if self.name == "school-nutrition-reports":
            from tongjianyun.tongjianyun_supervision.regional_nutrition_reports import local
            return bool(local())
        if self.name == "supplier-desk":
            from tongjianyun.tongjianyun_supplier.access import reviewers
            return bool(reviewers())
        if self.name == "mobile-work":
            from tongjianyun.tongjianyun_mobile.access import visible_routes
            return bool(visible_routes()) or _setup_allowed(self)
        if self.name == "family-publishing":
            from tongjianyun.tongjianyun_family.access import managed
            return bool(managed())
        if self.name == "integration-center":
            from tongjianyun.tongjianyun_integrations.access import can_open
            return can_open()
        if self.name == "school-center":
            from tongjianyun.tongjianyun_school.access import schools
            return bool(schools()) or _setup_allowed(self)
        if self.name == "ai-patrol":
            from tongjianyun.tongjianyun_patrol.access import visible_routes
            return bool(visible_routes()) or _setup_allowed(self)
        if self.name == "ai-center":
            from tongjianyun.tongjianyun_intelligence.access import visible_routes
            return bool(visible_routes()) or _setup_allowed(self)
        if self.name == "ai-visual":
            from tongjianyun.tongjianyun_visual.access import visible_routes
            return bool(visible_routes()) or _setup_allowed(self)
        if self.name == "canteen-cockpit":
            return _cockpit_allowed() or _setup_allowed(self)
        if self.name == "regional-complaints":
            return menus.can_manage(frappe.session.user, "complaints")
        if self.name == "school-complaints":
            from tongjianyun.tongjianyun_supervision.regional_complaints import local_sites
            return bool(local_sites())
        if self.name == "regional-warnings":
            return menus.can_manage(frappe.session.user, "warnings")
        if self.name == "school-warnings":
            from tongjianyun.tongjianyun_supervision.warning_rules import local
            return bool(local())
        if self.name == "regional-ledgers":
            return menus.can_manage(frappe.session.user, "ledgers")
        if self.name == "school-ledgers":
            from tongjianyun.tongjianyun_supervision.school_ledgers import local_sites
            return bool(local_sites())
        if self.name == "school-foods":
            from tongjianyun.tongjianyun_supervision.food_scope import local_schools
            return bool(local_schools())
        if self.name == "regional-foods":
            return menus.can_manage(frappe.session.user, "foods")
        if self.name == "school-admissions":
            from tongjianyun.tongjianyun_supervision.admissions import local_schools
            return bool(local_schools())
        if self.name == "school-supply-rates":
            from tongjianyun.tongjianyun_supervision.supply_access import buyers
            return bool(buyers())
        if self.name == "school-meal-reference":
            from tongjianyun.tongjianyun_supervision.diet_scope import school_views
            return any(school_views())
        if self.name == "regional-vendors":
            return menus.can_manage(frappe.session.user, "vendors")
        if self.name == "regional-tickets":
            return menus.can_manage(frappe.session.user, "tickets")
        if self.name == "regional-alarms":
            return menus.can_manage(frappe.session.user, "alarms")
        if self.name == "regional-video":
            return menus.can_manage(frappe.session.user, "video")
        if self.name == "regional-settlements":
            return menus.can_manage(frappe.session.user, "settlements")
        if self.name == "regional-meal-balance":
            return menus.can_manage(frappe.session.user, "meal_balance")
        if self.name == "regional-stock-funds":
            return menus.can_manage(frappe.session.user, "stock_funds")
        if self.name == "regional-expenses":
            return menus.can_manage(frappe.session.user, "expenses")
        if self.name == "regional-funds":
            return menus.can_manage(frappe.session.user, "funds")
        if self.name == "regional-receipts":
            return menus.can_manage(frappe.session.user, "receipts")
        if self.name == "regional-pricing":
            return menus.can_manage(frappe.session.user, "pricing")
        if self.name == "regional-orders":
            return menus.can_manage(frappe.session.user, "orders")
        if self.name == "regional-meal-cost":
            return menus.can_manage(frappe.session.user, "meal_cost")
        if self.name == "regional-dishes":
            return menus.can_manage(frappe.session.user, "dishes")
        if self.name == "regional-companions":
            return menus.can_manage(frappe.session.user, "companion")
        if self.name == "regional-students":
            return bool(_student_pages())
        if self.name == "regional-workforce":
            return menus.can_manage(frappe.session.user, "workers")
        if self.name == "regional-staff":
            return menus.can_manage(frappe.session.user, "staff")
        if self.name == menus.PAGE:
            return menus.can_manage(frappe.session.user)
        return not unavailable("Page:" + self.name)


class SchoolReport:
    def is_permitted(self, user=None):
        return super().is_permitted(user) and not unavailable("Report:" + self.name, user)


def _link_key(row):
    if row.get("link_type") == "URL" and (
        row.get("label") == "标准食材库" or INGREDIENT_MARK in (row.get("url") or "")
    ):
        return INGREDIENT
    return (row.get("link_type") or "") + ":" + (row.get("link_to") or "")


def _cockpit_allowed():
    user = frappe.session.user
    if user != "Administrator" and (not user or user == "Guest" or not set(frappe.get_roles(user)).intersection(
        (roles.ADMIN, roles.DIRECTOR, roles.SAFETY, *roles.SUPERVISION_ROLES)
    )):
        return False
    if not frappe.db.table_exists("Tongjianyun Smart Device"):
        return False
    from tongjianyun.tongjianyun_cockpit.access import scope
    try:
        return bool(scope())
    except frappe.PermissionError:
        return False


def boot(bootinfo):
    denied, _ = restrictions()
    hidden = {k for k in denied if unavailable(k)}
    if not menus.can_manage(frappe.session.user, "vendors"):
        hidden.add("Page:regional-vendors")
    if not menus.can_manage(frappe.session.user, "tickets"):
        hidden.add("Page:regional-tickets")
    if not menus.can_manage(frappe.session.user, "inv_reports"):
        hidden.add("Page:regional-inventory")
    if not menus.can_manage(frappe.session.user, "bureau"):
        hidden.add("Page:regional-bureau")
    week = menus.can_manage(frappe.session.user, "nr_week")
    month = menus.can_manage(frappe.session.user, "nr_month")
    if not week and not month:
        hidden.add("Page:regional-nutrition-reports")
    if not menus.can_manage(frappe.session.user, "complaints"):
        hidden.add("Page:regional-complaints")
    if not menus.can_manage(frappe.session.user, "warnings"):
        hidden.add("Page:regional-warnings")
    if not menus.can_manage(frappe.session.user, "ledgers"):
        hidden.add("Page:regional-ledgers")
    if not menus.can_manage(frappe.session.user, "alarms"):
        hidden.add("Page:regional-alarms")
    if not menus.can_manage(frappe.session.user, "video"):
        hidden.add("Page:regional-video")
    if not menus.can_manage(frappe.session.user, "settlements"):
        hidden.add("Page:regional-settlements")
    if not menus.can_manage(frappe.session.user, "meal_balance"):
        hidden.add("Page:regional-meal-balance")
    if not menus.can_manage(frappe.session.user, "stock_funds"):
        hidden.add("Page:regional-stock-funds")
    if not menus.can_manage(frappe.session.user, "expenses"):
        hidden.add("Page:regional-expenses")
    if not menus.can_manage(frappe.session.user, "funds"):
        hidden.add("Page:regional-funds")
    if not menus.can_manage(frappe.session.user, "receipts"):
        hidden.add("Page:regional-receipts")
    if not menus.can_manage(frappe.session.user, "foods"):
        hidden.add("Page:regional-foods")
    if not menus.can_manage(frappe.session.user, "pricing"):
        hidden.add("Page:regional-pricing")
    if not menus.can_manage(frappe.session.user, "orders"):
        hidden.add("Page:regional-orders")
    if not menus.can_manage(frappe.session.user, "meal_cost"):
        hidden.add("Page:regional-meal-cost")
    if not menus.can_manage(frappe.session.user, "dishes"):
        hidden.add("Page:regional-dishes")
    if not menus.can_manage(frappe.session.user, "companion"):
        hidden.add("Page:regional-companions")
    student_pages = _student_pages()
    if not student_pages:
        hidden.add("Page:regional-students")
    if not menus.can_manage(frappe.session.user, "workers"):
        hidden.add("Page:regional-workforce")
    if not menus.can_manage(frappe.session.user, "staff"):
        hidden.add("Page:regional-staff")
    if not menus.can_manage(frappe.session.user):
        hidden.add("Page:" + menus.PAGE)
    user = frappe.session.user
    admin = user == "Administrator" or roles.is_app_admin(user)

    certificates = menus.can_manage(user,"vendor_cert")
    rates = menus.can_manage(user,"rates")
    admissions = menus.can_manage(user, "admissions")
    food_requests = menus.can_manage(user,"food_nutrition")

    from tongjianyun.tongjianyun_school import access as school_access
    from tongjianyun.tongjianyun_integrations import access as integrations
    if (bootinfo.get("module_sidebars") or {}).get("第三方集成中心") and not integrations.can_open():
        hidden.add("Page:integration-center")
    school_areas = set()
    setup_pages = ()
    if not (frappe.flags.in_install or frappe.flags.in_migrate) and (
        admin or (bootinfo.get("module_sidebars") or {}).get("学校管理中心")
    ):
        schools = school_access.schools()
        if schools:
            school_areas = set(school_access.areas(*school_access.identity()))
        if admin:
            setup_pages = _setup_pages(schools)
            if setup_pages:
                bootinfo["tjy_module_setup"] = {
                    "pages": setup_pages,
                    "schools": sorted(schools),
                    "can_create": bool(schools and frappe.has_permission("Tongjianyun Canteen", "create")),
                    "can_read": bool(schools and frappe.has_permission("Tongjianyun Canteen", "read")),
                }
    if "canteen-cockpit" not in setup_pages and not _cockpit_allowed():
        hidden.add("Page:canteen-cockpit")

    def visible(row):
        if row.get("link_type") == "Page" and row.get("link_to") in setup_pages:
            return not row.get("route") and _link_key(row) not in hidden
        if row.get("link_to") == "integration-center":
            return "Page:integration-center" not in hidden and (admin or row.get("route") in (None, "", "dingtalk"))
        if row.get("link_to")=="school-center":
            return (row.get("route") or "home") in school_areas and "Page:school-center" not in hidden
        if row.get("link_to") == "regional-video":
            panel = row.get("route") or ""
            rights = {"": ("video_live",), "devices": ("video_manage",),
                      "patrol": ("video_patrol", "video_audit"), "status": ("video",)}
            return "Page:regional-video" not in hidden and any(menus.can_manage(user, key) for key in rights.get(panel, ()))
        if row.get("link_to") == "regional-vendors" and row.get("route") in ("admission","blacklist") and not admissions:
            return False
        if row.get("link_to")=="regional-vendors" and row.get("route")=="prices" and not rates:
            return False
        if row.get("link_to") == "regional-vendors" and row.get("route") == "certificates" and not certificates:
            return False
        if row.get("link_to")=="regional-foods" and row.get("route")=="requests" and not food_requests:
            return False
        if row.get("link_to") == "regional-bureau":
            return "Page:regional-bureau" not in hidden and (row.get("route") not in ("checks", "training")
                    or menus.can_manage(frappe.session.user, "workers"))
        if row.get("link_to") == "regional-nutrition-reports":
            return {"weekly": week, "monthly": month}.get(row.get("route"), week or month)
        if row.get("link_to") == "regional-students":
            return STUDENT_ROUTES.get(row.get("route") or "") in student_pages
        if row.get("link_to") == "school-directory" and row.get("route") in ("access", "logs") and not admin:
            return False
        return _link_key(row) not in hidden

    if setup_pages or hidden or not admin or (bootinfo.get("module_sidebars") or {}).get("学校管理中心"):
        # Do not mutate Frappe's cached or shared sidebar entries.
        bootinfo["module_sidebars"] = {
            key: frappe._dict({**sidebar, "items": [r for r in sidebar.get("items", []) if visible(r)]})
            for key, sidebar in (bootinfo.get("module_sidebars") or {}).items()
        }
    integrations.filter_dock(bootinfo)
    if not admin:
        _hide_empty_school_modules(bootinfo)
    if not setup_pages:
        from tongjianyun.tongjianyun_patrol.access import filter_boot
        from tongjianyun.tongjianyun_visual.access import filter_boot as filter_visual
        from tongjianyun.tongjianyun_intelligence.access import filter_boot as filter_intelligence
        filter_boot(bootinfo)
        filter_visual(bootinfo)
        filter_intelligence(bootinfo)
    if "mobile-work" not in setup_pages:
        from tongjianyun.tongjianyun_mobile.access import filter_boot as mobile_boot
        mobile_boot(bootinfo)
    side = (bootinfo.get("module_sidebars") or {}).get("膳食与食堂")
    if side and "Page:school-nutrition-reports" not in hidden and not frappe.flags.in_migrate and not frappe.flags.in_install:
        from tongjianyun.tongjianyun_supervision.regional_nutrition_reports import local
        if local() and not any(i.get("link_to")=="school-nutrition-reports" for i in side.get("items", [])):
            link = frappe._dict(type="Link", link_type="Page", link_to="school-nutrition-reports",
                                label="本校营养餐报表", icon="clipboard-list", is_default_module=1)
            side = frappe._dict({**side, "items": [*side.get("items", []), link]})
            bootinfo["module_sidebars"]["膳食与食堂"] = side
    if side and "Page:school-complaints" not in hidden and not frappe.flags.in_migrate and not frappe.flags.in_install:
        from tongjianyun.tongjianyun_supervision.regional_complaints import local_sites
        if local_sites() and not any(i.get("link_to")=="school-complaints" for i in side.get("items", [])):
            link = frappe._dict(type="Link", link_type="Page", link_to="school-complaints",
                                label="本校投诉办理", icon="clipboard-list", is_default_module=1)
            side = frappe._dict({**side, "items": [*side.get("items", []), link]})
            bootinfo["module_sidebars"]["膳食与食堂"] = side
    if side and "Page:school-warnings" not in hidden and not frappe.flags.in_migrate and not frappe.flags.in_install:
        from tongjianyun.tongjianyun_supervision.warning_rules import local
        if local() and not any(i.get("link_to")=="school-warnings" for i in side.get("items", [])):
            link = frappe._dict(type="Link", link_type="Page", link_to="school-warnings",
                                label="本校预警设置", icon="bell", is_default_module=1)
            side = frappe._dict({**side, "items": [*side.get("items", []), link]})
            bootinfo["module_sidebars"]["膳食与食堂"] = side
    if side and "Page:school-ledgers" not in hidden and not frappe.flags.in_migrate and not frappe.flags.in_install:
        from tongjianyun.tongjianyun_supervision.school_ledgers import local_sites
        if local_sites() and not any(i.get("link_to")=="school-ledgers" for i in side.get("items", [])):
            link = frappe._dict(type="Link", link_type="Page", link_to="school-ledgers",
                                label="专项台账填报", icon="clipboard-list", is_default_module=1)
            side = frappe._dict({**side, "items": [*side.get("items", []), link]})
            bootinfo["module_sidebars"]["膳食与食堂"] = side
    if side and not admin and not frappe.flags.in_migrate and not frappe.flags.in_install:
        from tongjianyun.tongjianyun_supervision.food_scope import local_schools as school_foods
        if school_foods() and not any(i.get("link_to")=="school-foods" for i in side.get("items", [])):
            link=frappe._dict(type="Link",link_type="Page",link_to="school-foods",
                label="本校食材库",icon="package",is_default_module=1)
            side["items"]=[*side.get("items", []),link]
        from tongjianyun.tongjianyun_supervision.diet_scope import school_views
        if any(school_views()):
            row = frappe._dict(
                type="Link", link_type="Page", link_to="school-meal-reference",
                label="本校膳食参考", icon="book-open", is_default_module=1,
            )
            if not any(i.get("link_to") == row.link_to for i in side.get("items", [])):
                side["items"] = [*side.get("items", []), row]
        from tongjianyun.tongjianyun_supervision.supply_access import buyers
        from tongjianyun.tongjianyun_supervision.admissions import local_schools
        if local_schools() and not any(i.get("link_to")=="school-admissions" for i in side.get("items", [])):
            link=frappe._dict(type="Link",link_type="Page",link_to="school-admissions",
                label="本校供应商准入",icon="shield-check",is_default_module=1)
            side["items"]=[*side.get("items", []), link]
        if buyers() and not any(i.get("link_to")=="school-supply-rates" for i in side.get("items", [])):
            link=frappe._dict(type="Link",link_type="Page",link_to="school-supply-rates",
                label="本校供货价",icon="tag",is_default_module=1)
            side["items"]=[*side.get("items", []), link]
    bootinfo["tjy_hidden_menus"] = sorted(hidden)


# Some application boards load through custom whitelisted methods, before any
# Frappe form or report controller runs. Check the requested function server-side.
RPC = {
    "canteen_ops.quotation_review": "Page:meal-quote-review",
    "recipe_publication": "Page:dish-recipe-review",
    "menu_recommendations": "Page:meal-menu-rules",
    "canteen_ops.request_board": "DocType:Material Request",
    "canteen_ops.request_progress": "DocType:Material Request",
    "canteen_ops.inquiry_board": "DocType:Request for Quotation",
    "canteen_ops.purchase_order_board": "DocType:Purchase Order",
    "meal_order_quotation": "DocType:Purchase Order",
    "canteen_ops.delivery_board": "DocType:Tongjianyun Canteen Delivery",
    "canteen_ops.delivery_lots": "DocType:Tongjianyun Canteen Delivery",
    "canteen_ops.receiving_board": "DocType:Tongjianyun Canteen Receiving",
    "canteen_ops.kitchen_day_board": "DocType:Meal Kitchen Day",
    "canteen_ops.food_sample_board": "DocType:Tongjianyun Food Sample",
    "canteen_ops.publication_board": "DocType:Tongjianyun Meal Publication",
    "canteen_ops.term_projects": "DocType:Tongjianyun Meal Term Project",
    "canteen_ops.term_assignments": "DocType:Tongjianyun Meal Term Project",
    "canteen_ops.term_schedule": "DocType:Tongjianyun Meal Term Project",
    "canteen_ops.weekly_task_form": "DocType:Tongjianyun Meal Weekly Task",
    "canteen_ops.meal_settlement": "DocType:Purchase Invoice",
    "canteen_ops.reconciliation_tasks": "DocType:Tongjianyun Canteen Reconciliation",
    "weekly_menu_editor": "DocType:Meal Planning Week",
    "weekly_menu_checks": "DocType:Meal Planning Week",
    "canteen_ops.menu_workflow": "DocType:Meal Planning Week",
    "canteen_staffing": "DocType:Tongjianyun Canteen Staffing Rule",
    "ingredient_library": INGREDIENT,
    "standard_dish_workbench": DISH,
    "dish_recipe_editor": DISH,
}


def guard_rpc():
    req = frappe.local.request
    if not req or "/method/" not in req.path:
        return
    method = req.path.split("/method/", 1)[1].strip("/")
    if not method.startswith("tongjianyun."):
        return
    key = RPC.get(method.removeprefix("tongjianyun.").rsplit(".", 1)[0])
    if key and key in restrictions()[0]:
        frappe.throw("当前学校的岗位菜单未开放此功能。", frappe.PermissionError)
