"""Create synthetic canteen data on an explicitly enabled demo site."""
from datetime import date, timedelta

import frappe
from frappe.utils import getdate, today

from tongjianyun.business_roles import BUYER, DIRECTOR, HEALTH, KITCHEN, STOCK
from tongjianyun.canteen_ops.common import CANTEEN, TERM, WEEK
from tongjianyun.canteen_ops.meal_operations import CHECKS, SAFETY
from tongjianyun.canteen_ops.menu_handoff import handoff
from tongjianyun.canteen_ops.service_flow import prepare_week
from tongjianyun.canteen_ops.warehouse_setup import provision_company
from tongjianyun.dish_library import DEFAULT_DISH_GROUP
from tongjianyun.education_meal_classes import create_meal_class
from tongjianyun.ingredient_library import REFERENCE_FIELD
from tongjianyun.ingredient_library_setup import ensure_food_masters
from tongjianyun.item_group_cleanup import remove_unused_presets
from tongjianyun.meal_planning import SLOTS, SLOT_FIELDS, confirm_stock_review
from tongjianyun.meal_procurement import create_material_request
from tongjianyun.meal_weights import confirm_requirement_weight_basis
from tongjianyun.preschool_nutrition import standard
from tongjianyun.standard_recipes import CATEGORY, DISH, DISH_CATEGORY, MARKER, NET_QTY, set_review_pending
from tongjianyun.weekly_menu_checks import STANDARD
from tongjianyun.weekly_menu_editor import initialize, save_meal

COMPANY = "青禾溪畔示范幼儿园"
OTHER_COMPANY = "青禾林间示范幼儿园"
READER = "canteen-reader@example.com"
# Packaged food reference, expected group, gross kg and edible percentage.
MENUS = (
    ("主食", "小米南瓜粥", ("nlc:301", "小米、黄米", 0.022, 100), ("nlc:426", "茄果、瓜菜类", 0.035, 85)),
    ("饮品", "温牛奶", ("nlc:916", "液态乳", 0.150, 100)),
    ("荤菜", "胡萝卜鸡丁饭", ("nlc:880", "鸡", 0.047, 100), ("nlc:381", "根菜类", 0.032, 97),
     ("nlc:281", "稻米", 0.052, 100)),
    ("水果", "苹果块", ("nlc:613", "仁果类", 0.085, 76)),
    ("汤羹", "番茄蛋花汤", ("nlc:405", "茄果、瓜菜类", 0.050, 97), ("nlc:981", "鸡蛋", 0.024, 88)),
)


def _require_demo():
    frappe.only_for("System Manager")
    if not frappe.conf.get("tongjianyun_demo"):
        frappe.throw("请在独立测试站点显式开启 tongjianyun_demo。")
    if set(frappe.get_all("Company", pluck="name")) - {COMPANY, OTHER_COMPANY}:
        frappe.throw("演示脚本需要一个没有其他园所或公司的独立站点。")


def _insert(doctype, **fields):
    return frappe.get_doc({"doctype": doctype, **fields}).insert()


def _site(company, abbreviation):
    if not frappe.db.exists("Company", company):
        _insert("Company", company_name=company, abbr=abbreviation, default_currency="CNY", country="China")
    _user(company, f"director-{abbreviation.lower()}@example.com", DIRECTOR)
    stores = provision_company(company)["warehouses"]
    return _insert(CANTEEN, company=company, canteen_name="园本食堂", region="青禾市", district="清溪区",
                   raw_warehouse=stores["原料仓"], kitchen_warehouse=stores["厨房仓"], service_mode="自主经营",
                   **{STANDARD: frappe.as_json(standard("全日制"))})


def _setup_erp(current):
    from erpnext.setup.setup_wizard.setup_wizard import setup_complete
    from frappe.desk.page.setup_wizard.setup_wizard import enable_setup_wizard_complete

    language = frappe.local.lang
    try:
        frappe.local.lang = "en"
        setup_complete(frappe._dict(
            country="China", currency="CNY", company_name=COMPANY, company_abbr="QHT",
            fy_start_date=date(current.year, 1, 1).isoformat(), fy_end_date=date(current.year, 12, 31).isoformat(),
        ))
    finally:
        frappe.local.lang = language
    for app in frappe.get_installed_apps():
        enable_setup_wizard_complete(app)
    frappe.db.set_single_value("System Settings", "setup_complete", 1)
    frappe.clear_document_cache("System Settings", "System Settings")


def _user(company, email, role):
    user = _insert("User", email=email, first_name=f"演示{role}", send_welcome_email=0,
                   user_type="System User", roles=[{"role": role}])
    _insert("User Permission", user=user.name, allow="Company", for_value=company, apply_to_all_doctypes=1)
    return user.name


def _project(site, start):
    return _insert(TERM, project_title="青禾演示供餐", company=site.company, canteen=site.name,
                   from_date=start, to_date=start + timedelta(days=11), responsible_user=site.manager,
                   menu_planner=_user(site.company, "planner@example.com", HEALTH), menu_reviewer=site.manager,
                   procurement_owner=_user(site.company, "buyer@example.com", BUYER),
                   kitchen_owner=_user(site.company, "kitchen@example.com", KITCHEN),
                   week_close_owner=_user(site.company, "stock@example.com", STOCK)).submit()


def _school(site, start):
    company = site.company
    end = start + timedelta(days=90)
    # Reuse the school's installed calendar when it already covers both service weeks.
    last = start + timedelta(days=11)
    year = frappe.db.get_value("Academic Year", {"company": company, "year_start_date": ["<=", start],
        "year_end_date": [">=", last], "docstatus": ["<", 2]}, "name")
    if not year:
        year = _insert("Academic Year", academic_year_name="青禾演示学年", company=company,
                       year_start_date=start, year_end_date=last).name
    term = frappe.db.get_value("Academic Term", {"company": company, "academic_year": year,
        "term_start_date": ["<=", start], "term_end_date": [">=", last], "docstatus": ["<", 2]}, "name")
    if not term:
        term = _insert("Academic Term", term_name="青禾演示学期", academic_year=year, company=company,
                       term_start_date=start, term_end_date=last).name
    for gender in ("Male", "Female"):
        if not frappe.db.exists("Gender", gender):
            _insert("Gender", gender=gender)
    owner = frappe.session.user
    try:
        frappe.set_user(site.manager)
        batch = create_meal_class(company, "青禾青苗班", start, end)
        for number in range(1, 13):
            _insert("Student", first_name=f"演示幼儿 {number:02}", joining_date=start,
                    date_of_birth=start - timedelta(days=4 * 365 + 30), gender="Male" if number % 2 else "Female",
                    custom_student_batch=batch["name"])
    finally:
        frappe.set_user(owner)
    return year, term


def _recipes(company):
    plans = {}
    for index, (slot, (category, name, *rows)) in enumerate(zip(SLOTS, MENUS), 1):
        items = []
        for reference, group, quantity, edible in rows:
            code = frappe.db.get_value("Item", {REFERENCE_FIELD: reference, "item_group": group,
                                                "stock_uom": "Kg", "disabled": 0}, "name")
            if not code:
                frappe.throw(f"请检查内置食材 {reference} 的分类与单位。")
            items.append({"item_code": code, "qty": quantity, NET_QTY: round(quantity * edible / 100, 6),
                          "rate": 10, "uom": "Kg"})
        dish = _insert("Item", item_code=f"QH-DISH-{index:02}", item_name=name, item_group=DEFAULT_DISH_GROUP,
                       stock_uom="份", is_stock_item=1, is_purchase_item=0, is_sales_item=0,
                       **{DISH: 1, DISH_CATEGORY: category, SLOT_FIELDS[slot]: 1})
        recipe = _insert("BOM", item=dish.name, company=company, quantity=1, items=items,
                         **{MARKER: 1, CATEGORY: category})
        set_review_pending(recipe.name, 1)
        recipe.reload().submit()
        plans[slot] = recipe.name
    return plans


def _week(site, project, start, year, term, recipes):
    prepare_week(site.name, start, project.name)
    admin = frappe.session.user
    try:
        frappe.set_user(project.menu_planner)
        doc = _insert(WEEK, company=site.company, custom_tjy_canteen=site.name, week_start=start,
                      academic_year=year, academic_term=term,
                      raw_material_warehouse=site.raw_warehouse, kitchen_warehouse=site.kitchen_warehouse)
        initialize(doc.name)
        doc.reload()
        modified = str(doc.modified)
        for row in doc.meals:
            result = save_meal(doc.name, str(row.meal_date), row.meal_type, modified,
                               frappe.as_json([recipes[row.meal_type]]))
            modified = result["modified"]
        handoff(doc.name, doc.reload().modified, "send")
        frappe.set_user(project.procurement_owner)
        confirm_requirement_weight_basis(doc.name)
        confirm_stock_review(doc.name)
        frappe.set_user(project.menu_reviewer)
        handoff(doc.name, doc.reload().modified, "review")
        return doc.reload().submit()
    finally:
        frappe.set_user(admin)


def _existing_data():
    filters = {"company": COMPANY, "material_request": ["is", "set"]}
    week = frappe.db.get_value(WEEK, filters, ["name", "material_request"], as_dict=True) or {}
    return {
        "company": COMPANY,
        "canteen": frappe.db.get_value(CANTEEN, {"company": COMPANY}, "name"),
        "meal_week": week.get("name"),
        "safety_check": frappe.db.get_value(SAFETY, {"company": COMPANY}, "name"),
        "purchase_request": week.get("material_request"),
    }


def seed():
    """Run with bench execute on an existing, separate demo site."""
    _require_demo()
    if frappe.db.exists("Company", COMPANY):
        result = _existing_data()
        if not all(result.values()):
            frappe.throw("发现未完成的演示数据。请在新的演示站点初始化。")
        return result

    current = getdate(today())
    frappe.flags.mute_emails = True
    _setup_erp(current)
    ensure_food_masters()
    remove_unused_presets()
    site = _site(COMPANY, "QHT")
    _site(OTHER_COMPANY, "QHL")
    _user(site.company, READER, HEALTH)
    _insert("User Permission", user=READER, allow=CANTEEN, for_value=site.name, apply_to_all_doctypes=1)

    # Today's safety check and next week's unexpired purchasing demand need separate service weeks.
    start = current - timedelta(days=current.weekday())
    project = _project(site, start)
    year, term = _school(site, start)
    recipes = _recipes(site.company)
    _week(site, project, start, year, term, recipes)
    following = _week(site, project, start + timedelta(days=7), year, term, recipes)
    create_material_request(following.name)

    _insert(SAFETY, company=site.company, canteen=site.name, service_date=current, period="日管控",
            checks=[{"control": control, "result": "正常"} for control in CHECKS["日管控"]]).submit()
    return _existing_data()


def verify():
    """Validate the demo links and effective cross-company permissions using live documents."""
    _require_demo()
    data = _existing_data()
    if not all(data.values()):
        raise RuntimeError("The demo seed did not finish.")
    from tongjianyun.ingredient_library import ingredient_groups

    expected_groups = {group for _, _, *rows in MENUS for _, group, _, _ in rows}
    if not expected_groups.issubset(ingredient_groups()):
        raise RuntimeError("The standard ingredient categories need a parent group.")
    week = frappe.get_doc(WEEK, data["meal_week"])
    if week.docstatus != 1 or len(week.meals) != 25 or any(row.planned_headcount != 12 for row in week.meals):
        raise RuntimeError("The submitted demo menu does not contain the expected roster and meals.")
    request = frappe.get_doc("Material Request", data["purchase_request"])
    if request.company != COMPANY or request.material_request_type != "Purchase" or not request.items:
        raise RuntimeError("The approved menu did not generate the expected material request.")
    if frappe.get_doc(SAFETY, data["safety_check"]).docstatus != 1:
        raise RuntimeError("The daily safety check is missing or unsubmitted.")

    other = frappe.db.get_value(CANTEEN, {"company": OTHER_COMPANY}, "name")
    owner = frappe.session.user
    try:
        frappe.set_user(READER)
        visible = set(frappe.get_list(CANTEEN, pluck="name"))
        if visible != {data["canteen"]}:
            raise RuntimeError("The scoped user could not list exactly their own canteen.")
        if frappe.has_permission(CANTEEN, "read", doc=other):
            raise RuntimeError("The scoped user could open the other company's canteen.")
    finally:
        frappe.set_user(owner)
    return data
