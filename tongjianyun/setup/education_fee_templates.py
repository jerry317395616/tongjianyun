"""Seed editable Education fee drafts for the Lintong kindergarten."""

import frappe

from tongjianyun.education_fees import FEE_CATEGORY, FEE_COMPANY


SCHOOL = "临潼区幼儿园"
INSTALLED = "tongjianyun_lintong_fee_templates_installed"
TEMPLATES = (
    ("小中班保教费", "保教费", "小班和中班执行同一标准时共用。收费金额及周期以本园本学期公示为准。公办园大班保教费按政策登记减免。"),
    ("幼儿伙食费", "伙食费", "适用于实际参加供餐的幼儿，含餐点，单独核算。按本园公示收费，按未就餐实际天数退费。"),
)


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
