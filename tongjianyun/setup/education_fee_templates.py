"""Set up the Lintong kindergarten's Education fee templates."""

import frappe
from frappe.utils import strip_html

from tongjianyun.education_fees import FEE_CATEGORY, FEE_COMPANY, validate_fee_term_accounts


SCHOOL = "临潼区幼儿园"
INSTALLED = "tongjianyun_lintong_fee_templates_installed"
TEMPLATES = (
    ("小中班保教费", "保教费", "小班和中班执行同一标准时共用。收费金额及周期以本园本学期公示为准。公办园大班保教费按政策登记减免。"),
    ("幼儿伙食费", "伙食费", "适用于实际参加供餐的幼儿，含餐点，单独核算。按本园公示收费，按未就餐实际天数退费。"),
)
TEMPLATE_NAMES = tuple(f"{SCHOOL} · {title}" for title, _, _ in TEMPLATES)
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
    if not company or frappe.db.exists("DefaultValue", {"parent": "__default", "defkey": INSTALLED}):
        return

    complete = True
    for title, label, description in TEMPLATES:
        name = f"{company.name} · {title}"
        if frappe.db.exists("Fee Term", name):
            continue
        category = _get_category(label, company.name)
        if not category:
            complete = False
            continue
        term = frappe.get_doc({
            "doctype": "Fee Term",
            "fee_term_name": name,
            "company": company.name,
            "active": 0,
            "receivable_account": company.default_receivable_account,
            "description": (
                f"{description}\n启用前请确认适用学期、收费方式、付款条件和应收科目。"
            ),
            "fee_components": [{"fees_category": category.name, "item": category.item, "value": 100}],
        })
        term.flags.tjy_fee_install_template = True
        term.insert(ignore_permissions=True, ignore_mandatory=True)

    if complete:
        frappe.db.set_default(INSTALLED, "1")


def on_company_created(doc, method=None):
    if doc.flags.in_insert and doc.name == SCHOOL and not frappe.flags.in_setup_wizard:
        install()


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

        # A validation failure in one template must not leave a partial submission or stop the other.
        savepoint = "tjy_fee_template_submit"
        frappe.db.savepoint(savepoint)
        term.flags.ignore_permissions = True
        error = _validation_error(term.submit)
        if error:
            frappe.db.rollback(save_point=savepoint)
            result["pending"][name] = [error]
        else:
            result["submitted"].append(name)
        frappe.db.release_savepoint(savepoint)
    return result


def show_configuration_issues(doc, method=None):
    if doc.docstatus == 0 and doc.company == SCHOOL and doc.name in TEMPLATE_NAMES:
        doc.set_onload("tjy_fee_configuration_issues", _configuration_issues(doc))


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


def clear_template_billing_type(doc, method=None):
    if doc.flags.tjy_fee_install_template:
        # Frappe defaults a Select to its first option before before_insert.
        doc.term_type = None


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
