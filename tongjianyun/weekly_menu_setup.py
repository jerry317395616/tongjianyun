"""Install the weekly meal calendar and its recommendation pages."""

import frappe
from frappe.custom.doctype.custom_field.custom_field import create_custom_fields

from tongjianyun.meal_portions import PENDING, SCOPE, SOURCE

WEEK = "Meal Planning Week"
BASIC_TAB = "custom_tjy_week_basic_tab"
CALENDAR_TAB = "custom_tjy_week_calendar_tab"
CALENDAR_FIELD = "custom_tjy_week_calendar"


def install_week_canteen():
    create_custom_fields({WEEK: [{"fieldname": "custom_tjy_canteen", "fieldtype": "Link", "label": "食堂",
                                  "options": "Tongjianyun Canteen", "insert_after": "company",
                                  "module": "Tongjianyun"}]})


def install_recommendation_source():
    meal_row = frappe.get_meta(WEEK).get_field("meals").options
    create_custom_fields({meal_row: [{"fieldname": "custom_tjy_recommendation", "label": "配餐推荐规则版本",
        "fieldtype": "Data", "read_only": 1, "no_copy": 1, "hidden": 1, "module": "Tongjianyun"}]})


def install_recommendation_pages():
    # These Desk routes need Page records in addition to the packaged scripts.
    from tongjianyun.menu_recommendations import MANAGE

    name = "meal-menu-rules"
    page = frappe.db.get_value("Page", name, ["module", "standard"], as_dict=True)
    if page and (page.module != "Tongjianyun" or page.standard != "Yes"):
        frappe.throw("配餐推荐规则与现有自定义页面同名，请先核对页面配置。")
    roles = set(frappe.get_all("Has Role", filters={
        "parent": name, "parenttype": "Page", "parentfield": "roles",
    }, pluck="role"))
    if not page or roles != MANAGE:
        frappe.reload_doc("tongjianyun", "page", "meal_menu_rules", force=True)
        frappe.clear_cache()
    install_recipe_review_page()


def install_recipe_review_page():
    from tongjianyun.business_roles import ADMIN_ROLES
    from tongjianyun.standard_recipes import APPROVERS

    name = "dish-recipe-review"
    page = frappe.db.get_value("Page", name, ["module", "standard"], as_dict=True)
    if page:
        if page.module != "Tongjianyun" or page.standard != "Yes":
            frappe.throw("配方审核页面与现有自定义页面同名，请先核对页面配置。")
        roles = set(frappe.get_all("Has Role", filters={
            "parent": name, "parenttype": "Page", "parentfield": "roles",
        }, pluck="role", limit_page_length=0))
        if roles == APPROVERS.union(ADMIN_ROLES):
            return
    frappe.reload_doc("tongjianyun", "page", "dish_recipe_review", force=True)
    frappe.clear_cache()


def install_nutrition_standard_fields():
    from tongjianyun.weekly_menu_checks import CANTEEN, CRITICAL, DIET, STANDARD

    create_custom_fields({
        CANTEEN: [{"fieldname": STANDARD, "fieldtype": "Code", "label": "供餐营养标准",
                   "options": "JSON", "insert_after": "opening_credential_types", "module": "Tongjianyun",
                   "hidden": 1, "no_copy": 1}],
        DIET: [{"fieldname": CRITICAL, "fieldtype": "Small Text", "label": "禁止共餐的过敏原",
                "insert_after": "avoid", "module": "Tongjianyun",
                "description": "仅填经确认必须从公共食谱中排除的食材或过敏原，用顿号分隔。可单独供应替代餐的其他限制填在忌口中。"}],
    })


def install():
    install_week_canteen()
    install_nutrition_standard_fields()
    install_recommendation_source()
    install_recommendation_pages()
    saved_only = "eval:!doc.__islocal"
    create_custom_fields({WEEK: [
        {"fieldname": BASIC_TAB, "fieldtype": "Tab Break", "label": "基本信息",
         "module": "Tongjianyun"},
        {"fieldname": CALENDAR_TAB, "fieldtype": "Tab Break", "label": "供餐周历",
         "insert_after": "amended_from", "depends_on": saved_only, "module": "Tongjianyun"},
        {"fieldname": CALENDAR_FIELD, "fieldtype": "HTML", "label": "周历",
         "insert_after": CALENDAR_TAB, "depends_on": saved_only, "module": "Tongjianyun"},
    ], "BOM": [
        {"fieldname": SOURCE, "fieldtype": "Link", "options": "BOM", "label": "本餐来源配方",
         "insert_after": "item", "hidden": 1, "read_only": 1, "no_copy": 1, "module": "Tongjianyun"},
        {"fieldname": SCOPE, "fieldtype": "Data", "label": "本餐用量归属", "insert_after": SOURCE,
         "hidden": 1, "read_only": 1, "no_copy": 1, "module": "Tongjianyun"},
    ], "Meal Plan Adjustment": [
        {"fieldname": PENDING, "fieldtype": "Long Text", "label": "本餐带量调整", "insert_after": "dishes",
         "hidden": 1, "read_only": 1, "no_copy": 1, "module": "Tongjianyun"},
    ]})
