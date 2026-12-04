"""Set up the Lintong kindergarten's academic periods, classes, and fee templates."""

import frappe
from frappe.utils import cstr, getdate, strip_html

from tongjianyun import education_meal_classes
from tongjianyun.education_fees import FEE_CATEGORY, FEE_COMPANY, validate_fee_term_accounts
from tongjianyun.setup import education_courses
from tongjianyun.setup import education_school_calendar as calendar


SCHOOL = calendar.SCHOOL
INITIAL_PLAN_DEFAULT = "tongjianyun_lintong_fee_templates_installed"
TUITION = f"{SCHOOL} · 小中班保教费"
MEALS = f"{SCHOOL} · 幼儿伙食费"
TEMPLATES = {
    TUITION: (
        "保教费", "Duration Based Fees",
        "小班、中班保教费按已确认的学期收费月份等额收取。"
        "金额以本园公示为准。公办园大班保教费按政策登记减免。",
    ),
    MEALS: (
        "伙食费", "Fixed Fees of Dates",
        "伙食费按月单独核算。每个月使用一条付款条件，占当月金额的 100%。"
        "按本园公示的每日标准乘以当月供餐天数核定，并按实际未就餐天数退费。",
    ),
}
REQUIRED_BY_TYPE = {
    "Fixed Fees of Days": ("payment_terms",),
    "Fixed Fees of Dates": ("payment_terms",),
    "Duration Based Fees": ("fees_start_date", "bill_every", "invoice_cycles"),
}


def install(_args=None):
    return _configure(submit=False)


def submit_configured(_args=None):
    return _configure(submit=True)


def on_company_created(doc, method=None):
    if doc.flags.in_insert and doc.name == SCHOOL and not frappe.flags.in_setup_wizard:
        submit_configured()


def _configure(*, submit):
    if not all(frappe.db.exists("DocType", dt) for dt in ("Academic Year", "Academic Term")):
        return

    company = frappe.db.get_value(
        "Company", {"name": SCHOOL, "is_group": 0}, ["name", "default_receivable_account"],
        as_dict=True, for_update=True,
    )
    if not company:
        return

    result = {
        "academic_year": None, "academic_terms": [], "classes": [], "class_pending": {},
        "created": [], "submitted": [], "retired": [], "pending": {},
    }
    settings = frappe.conf.get(calendar.CONFIG_KEY)
    if settings is None and submit:
        settings = calendar.default_settings(SCHOOL)
    if not settings:
        if _fee_templates_available():
            for label, _term_type, _description in TEMPLATES.values():
                _get_category(label, SCHOOL)
        result["pending"]["园所资料"] = ["请提供本园确认的学年学期校历和收费日期。"]
        return result

    periods = {}

    def prepare_calendar():
        year, terms = calendar.read_calendar(settings)
        result["academic_year"], result["academic_terms"] = calendar.ensure_periods(SCHOOL, year, terms)
        periods.update(year=year, terms=terms)

    error = _try_change(prepare_calendar)
    if error:
        result["pending"]["园所校历"] = [error]
        return result
    _install_default_classes(periods["year"], result)
    if not periods["terms"]:
        result["pending"]["园所校历"] = ["请补充本学年的学期起止日期。"]
        return result

    if not _fee_templates_available():
        return result

    source = settings.get("fee_source")
    if not isinstance(source, str) or not source.strip():
        result["pending"]["收费公示"] = ["请补充本园收费公示来源及收费日期。"]
        return result

    for period in periods["terms"]:
        for name, family, schedule, detail in _fee_schedules(periods["year"].name, period, result["pending"]):
            plan = {}

            def prepare_plan():
                term, created = _ensure_plan(company, name, family, schedule, detail, source)
                plan["doc"] = term
                if created:
                    result["created"].append(name)

            error = _try_change(prepare_plan)
            if error:
                result["pending"][name] = [error]
                continue
            doc = plan["doc"]
            if doc.docstatus == 0:
                _finish_plan(doc, submit, result)
    if submit and not result["pending"]:
        result["retired"] = _retire_initial_plans()
    if submit:
        error = _try_change(lambda: result.update(education_courses.install(
            company, result["academic_year"], result["academic_terms"], _get_category("保教费", SCHOOL),
        )))
        if error:
            result["course_pending"] = {"课程资料": error}
    return result


def _install_default_classes(year, result):
    doctype = education_meal_classes.DOCTYPE
    if not frappe.db.exists("DocType", doctype) or not frappe.get_meta(doctype).has_field(education_meal_classes.MEAL_ONLY):
        result["class_pending"]["班级资料"] = ["请先同步童健云的供餐班级字段。"]
        return
    for batch_name in education_meal_classes.DEFAULT_LINTONG_CLASSES:
        def ensure_class():
            name = education_meal_classes.ensure_install_class(SCHOOL, batch_name, year.start, year.end)
            result["classes"].append(name)

        error = _try_change(ensure_class)
        if error:
            result["class_pending"][batch_name] = [error]


def _fee_templates_available():
    return (
        all(frappe.db.exists("DocType", dt) for dt in ("Fee Term", "Fee Category"))
        and frappe.db.has_column("Fee Category", FEE_COMPANY)
        and frappe.db.exists("Item Group", "Fee Component")
    )


def _retire_initial_plans():
    if not frappe.db.exists("DefaultValue", {"parent": "__default", "defkey": INITIAL_PLAN_DEFAULT}):
        return []
    retired = []
    for name in (TUITION, MEALS):
        filters = {"name": name, "company": SCHOOL, "docstatus": 1, "active": 1}
        if not frappe.db.get_value("Fee Term", filters, "name", for_update=True):
            continue
        term = frappe.get_doc("Fee Term", name)
        # Keep plans already associated with enrollment or billing.
        if any(frappe.db.exists(dt, {"fee_term": name})
               for dt in ("Course", "Student Applicant", "Course Enrollment", "Fee Plan")):
            continue
        term.db_set("active", 0)
        retired.append(name)
    return retired


def _fee_schedules(year_name, period, pending):
    tuition_name = f"{SCHOOL} · {year_name} · {period.name} · 小中班保教费"
    tuition = []
    error = _validation_error(lambda: tuition.extend(calendar.tuition_schedule(period)))
    if error:
        pending[tuition_name] = [error]
    else:
        first_date, months = tuition
        yield tuition_name, TUITION, {
            "bill_every": "Month", "fees_start_date": first_date, "invoice_cycles": months,
        }, f"{period.name}保教费首期 {first_date}，共 {months} 个月。"

    meals = []
    error = _validation_error(lambda: meals.extend(calendar.meal_schedules(period)))
    if error:
        pending[f"{period.name}伙食费"] = [error]
    for month, due_date, days in meals:
        yield f"{SCHOOL} · {month} · 幼儿伙食费", MEALS, {
            "payment_terms": [{
                "due_date": due_date, "percent_of_total": 100, "reminder_days": 0, "reminder_direction": "Before",
            }],
        }, f"{month}计划供餐 {days} 天，按园方公示的日标准核定，实际未就餐天数据实退费。"


def _ensure_plan(company, name, family, schedule, detail, source):
    label, term_type, guidance = TEMPLATES[family]
    category = _get_category(label, company.name)
    if not category:
        frappe.throw(f"请先核对本园{label}的收费类别。")
    if frappe.db.exists("Fee Term", name):
        term = frappe.get_doc("Fee Term", name, for_update=True)
        components = [(row.fees_category, row.item, row.value) for row in term.fee_components]
        if (
            term.company != company.name or term.docstatus == 2 or term.term_type != term_type
            or components != [(category.name, category.item, 100)] or not _matches_schedule(term, schedule)
        ):
            frappe.throw("同名收费方案与本园公示的配置有差异，请核对现有方案。")
        return term, False

    due_date = schedule["payment_terms"][0]["due_date"] if family == MEALS else schedule["fees_start_date"]
    term = frappe.get_doc({
        "doctype": "Fee Term",
        "fee_term_name": name,
        "term_type": term_type,
        "company": company.name,
        "active": 1,
        "posting_date": min(getdate(), due_date),
        "receivable_account": company.default_receivable_account,
        "description": f"{detail}\n{guidance}\n收费依据  {source.strip()}",
        "fee_components": [{"fees_category": category.name, "item": category.item, "value": 100}],
        **schedule,
    }).insert(ignore_permissions=True, ignore_mandatory=True)
    term.flags.ignore_mandatory = False
    return term, True


def _matches_schedule(term, schedule):
    if "payment_terms" in schedule:
        return len(term.payment_terms) == 1 and (
            cstr(term.payment_terms[0].due_date) == cstr(schedule["payment_terms"][0]["due_date"])
            and term.payment_terms[0].percent_of_total == 100
        )
    return all(cstr(term.get(field)) == cstr(value) for field, value in schedule.items())


def _finish_plan(doc, submit, result):
    issues = _configuration_issues(doc)
    if not issues and submit:
        doc.flags.ignore_permissions = True
        error = _try_change(doc.submit)
        if error:
            issues = [error]
        else:
            result["submitted"].append(doc.name)
    if issues:
        result["pending"][doc.name] = issues


def _template_family(doc):
    if doc.company == SCHOOL and doc.name and doc.name.startswith(f"{SCHOOL} · "):
        return f"{SCHOOL} · {doc.name.rsplit(' · ', 1)[-1]}"


def show_configuration_issues(doc, method=None):
    family = _template_family(doc)
    if family in TEMPLATES:
        guidance = TEMPLATES[family][2]
        if doc.name == family:
            guidance = (
                "此方案按原安装日期初始化。实际收费请核对本园学期和收费公示。"
                if doc.active else "原安装方案已停用。请选择对应学期或月份的现行收费方案。"
            )
        doc.set_onload("tjy_fee_template_guidance", guidance)
        if doc.docstatus == 0:
            doc.set_onload("tjy_fee_configuration_issues", _configuration_issues(doc))


def validate_template_policy(doc, method=None):
    family = _template_family(doc)
    if family == TUITION and (doc.term_type != "Duration Based Fees" or doc.bill_every != "Month"):
        frappe.throw("本园小中班保教费须选择按周期收费，计费间隔为月。")
    if family == MEALS and (doc.term_type != "Fixed Fees of Dates" or len(doc.payment_terms) != 1):
        frappe.throw("本园伙食费须选择固定收费（按到期日期），并为当月设置一条付款条件。")


def _configuration_issues(doc):
    missing = [
        frappe._(row.meta.get_label(field), context=row.doctype)
        for row in (doc, *doc.get_all_children())
        for field, _message in row._get_missing_mandatory_fields()
    ]
    missing.extend(
        frappe._(doc.meta.get_label(field), context=doc.doctype)
        for field in REQUIRED_BY_TYPE.get(doc.term_type, ())
        if not doc.get(field)
    )
    if missing:
        return list(dict.fromkeys(missing))

    error = _validation_error(lambda: _validate_configuration(doc))
    return [error] if error else []


def _validate_configuration(doc):
    doc.validate()
    validate_template_policy(doc)
    validate_fee_term_accounts(doc)
    for row in doc.fee_components:
        category = frappe.db.get_value("Fee Category", row.fees_category, ["item", FEE_COMPANY], as_dict=True)
        if not category or category.get(FEE_COMPANY) not in (None, "", doc.company):
            frappe.throw("请选择本园或共享的收费类别。")
        if not category.item or not frappe.db.exists("Item", category.item):
            frappe.throw("请为收费类别补齐关联的服务项目。")


def _validation_error(validate):
    message_count = len(frappe.message_log)
    try:
        validate()
    except frappe.ValidationError as error:
        del frappe.message_log[message_count:]
        return strip_html(str(error)).strip() or "请核对收费方案配置。"


def _try_change(change):
    savepoint = "tjy_fee_template_change"
    frappe.db.savepoint(savepoint)
    error = _validation_error(change)
    if error:
        frappe.db.rollback(save_point=savepoint)
    frappe.db.release_savepoint(savepoint)
    return error


def _get_category(label, company):
    for name in (label, f"{company} · {label}"):
        category = frappe.db.get_value("Fee Category", name, ["name", "item", FEE_COMPANY], as_dict=True)
        if category:
            if (
                category.get(FEE_COMPANY) in (None, "", company)
                and category.item
                and frappe.db.exists("Item", category.item)
            ):
                return category
            continue
        # The Education controller uses the category name as its service item's code.
        if frappe.db.exists("Item", name):
            continue
        category = frappe.get_doc({
            "doctype": "Fee Category",
            "category_name": name,
            FEE_COMPANY: company,
        }).insert(ignore_permissions=True)
        frappe.db.set_value("Item", category.item, FEE_CATEGORY, category.name, update_modified=False)
        return category

    frappe.logger("tongjianyun", allow_site=True).warning("%s 的收费类别名称存在冲突：%s", company, label)
