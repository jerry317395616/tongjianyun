"""Set up the Lintong kindergarten's Education fee templates."""

import frappe
from frappe.utils import add_months, get_first_day, strip_html, today

from tongjianyun.education_fees import FEE_CATEGORY, FEE_COMPANY, validate_fee_term_accounts


SCHOOL = "临潼区幼儿园"
INSTALLED = "tongjianyun_lintong_fee_templates_installed"
TUITION = f"{SCHOOL} · 小中班保教费"
MEALS = f"{SCHOOL} · 幼儿伙食费"
TEMPLATES = {
    TUITION: (
        "保教费", "Duration Based Fees",
        "小班、中班保教费按月等额收取。首期默认从安装后的第一个完整自然月开始，先设置一个月。"
        "金额以本园公示为准。公办园大班保教费按政策登记减免。",
    ),
    MEALS: (
        "伙食费", "Fixed Fees of Dates",
        "伙食费按月单独核算。每个月使用一条付款条件，占当月金额的 100%。"
        "按本园公示的每日标准乘以当月供餐天数核定，并按实际未就餐天数退费。",
    ),
}
TEMPLATE_NAMES = tuple(TEMPLATES)
REQUIRED_BY_TYPE = {
    "Fixed Fees of Days": ("payment_terms",),
    "Fixed Fees of Dates": ("payment_terms",),
    "Duration Based Fees": ("fees_start_date", "bill_every", "invoice_cycles"),
}


def install(_args=None):
    if not (
        frappe.db.exists("DocType", "Fee Term")
        and frappe.db.exists("DocType", "Fee Category")
        and frappe.db.has_column("Fee Category", FEE_COMPANY)
        and frappe.db.exists("Item Group", "Fee Component")
    ):
        return

    company = frappe.db.get_value(
        "Company", {"name": SCHOOL, "is_group": 0}, ["name", "default_receivable_account"],
        as_dict=True, for_update=True,
    )
    if not company:
        return

    seeded = frappe.db.exists("DefaultValue", {"parent": "__default", "defkey": INSTALLED})
    first_period = get_first_day(add_months(today(), 1))
    complete = True
    for name, (label, term_type, description) in TEMPLATES.items():
        if frappe.db.exists("Fee Term", name):
            term = frappe.get_doc("Fee Term", name, for_update=True)
            if term.company == company.name and term.docstatus == 0 and not term.term_type:
                _apply_schedule(term, term_type, first_period)
                term.flags.ignore_mandatory = True
                error = _try_change(lambda: term.save(ignore_permissions=True))
                if error:
                    frappe.logger("tongjianyun", allow_site=True).warning("%s：%s", name, error)
            continue
        if seeded:
            continue
        category = _get_category(label, company.name)
        if not category:
            complete = False
            continue
        term = frappe.get_doc({
            "doctype": "Fee Term",
            "fee_term_name": name,
            "company": company.name,
            "receivable_account": company.default_receivable_account,
            "description": description,
            "fee_components": [{"fees_category": category.name, "item": category.item, "value": 100}],
        })
        _apply_schedule(term, term_type, first_period)
        term.insert(ignore_permissions=True, ignore_mandatory=True)

    if complete and not seeded:
        frappe.db.set_default(INSTALLED, "1")


def on_company_created(doc, method=None):
    if doc.flags.in_insert and doc.name == SCHOOL and not frappe.flags.in_setup_wizard:
        install()
        submit_configured()


def _apply_schedule(term, term_type, first_period):
    term.term_type = term_type
    term.active = 1
    if term_type == "Duration Based Fees":
        term.bill_every = term.bill_every or "Month"
        term.fees_start_date = term.fees_start_date or first_period
        term.invoice_cycles = term.invoice_cycles or 1
    elif not term.payment_terms:
        term.append("payment_terms", {
            "due_date": first_period,
            "percent_of_total": 100,
            "reminder_days": 0,
            "reminder_direction": "Before",
        })


def submit_configured(_args=None):
    """Submit configured school templates as part of installation."""
    if not frappe.db.exists("DocType", "Fee Term"):
        return

    result = {"submitted": [], "pending": {}}
    for name in TEMPLATE_NAMES:
        if not frappe.db.get_value(
            "Fee Term", {"name": name, "company": SCHOOL, "docstatus": 0}, "name", for_update=True,
        ):
            continue
        term = frappe.get_doc("Fee Term", name, for_update=True)
        issues = _configuration_issues(term)
        if issues:
            result["pending"][name] = issues
            continue

        term.flags.ignore_permissions = True
        error = _try_change(term.submit)
        if error:
            result["pending"][name] = [error]
        else:
            result["submitted"].append(name)
    return result


def show_configuration_issues(doc, method=None):
    if doc.company == SCHOOL and doc.name in TEMPLATES:
        doc.set_onload("tjy_fee_template_guidance", TEMPLATES[doc.name][2])
        if doc.docstatus == 0:
            doc.set_onload("tjy_fee_configuration_issues", _configuration_issues(doc))


def validate_template_policy(doc, method=None):
    if doc.company != SCHOOL or doc.name not in TEMPLATES:
        return
    if doc.name == TUITION and (doc.term_type != "Duration Based Fees" or doc.bill_every != "Month"):
        frappe.throw("本园小中班保教费须选择按周期收费，计费间隔为月。")
    if doc.name == MEALS and (doc.term_type != "Fixed Fees of Dates" or len(doc.payment_terms) != 1):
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
