"""Allow a school business administrator to prepare native Education fee templates."""

from contextlib import contextmanager
from contextvars import ContextVar

import frappe
from frappe.utils import cint

from tongjianyun.business_admin import allowed_companies, is_business_admin
from tongjianyun.business_roles import FINANCE


def _fee_operator():
    user = frappe.session.user
    # Frappe reports every role for Administrator, including the scoped finance role.
    if user in ("Administrator", "Guest"):
        return False
    return is_business_admin(user) or FINANCE in frappe.get_roles(user)


FEE_COMPANY = "custom_tjy_fee_company"
FEE_CATEGORY = "custom_tjy_education_fee_category"
_ITEM_SOURCE = ContextVar("tjy_education_fee_item_source", default=None)


def install_fields():
    if not frappe.db.exists("DocType", "Fee Category"):
        return
    from frappe.custom.doctype.custom_field.custom_field import create_custom_fields

    create_custom_fields({
        "Fee Category": [{
            "fieldname": FEE_COMPANY, "label": "归属园所", "fieldtype": "Link",
            "options": "Company", "insert_after": "category_name", "allow_in_quick_entry": 1,
            "module": "Tongjianyun",
        }],
        "Item": [{
            "fieldname": FEE_CATEGORY, "label": "教育费用类别", "fieldtype": "Link",
            "options": "Fee Category", "insert_after": "item_group", "hidden": 1,
            "read_only": 1, "no_copy": 1, "module": "Tongjianyun",
        }],
    })


@contextmanager
def _fee_item_source(category):
    token = _ITEM_SOURCE.set((category.name, category.get(FEE_COMPANY)))
    try:
        yield
    finally:
        _ITEM_SOURCE.reset(token)


def fee_item_write_allowed(doc, ptype):
    source = _ITEM_SOURCE.get()
    if not source or ptype not in ("create", "write"):
        return False
    category, company = source
    if (doc.item_code != category or doc.item_group != "Fee Component" or not cint(doc.is_sales_item)
            or cint(doc.is_stock_item) or any(row.company != company for row in doc.item_defaults)):
        return False
    if doc.is_new():
        return not doc.get(FEE_CATEGORY) or doc.get(FEE_CATEGORY) == category
    return (doc.get(FEE_CATEGORY) == category
            and frappe.db.get_value("Item", doc.name, FEE_CATEGORY) == category)


def mark_fee_item(doc, method=None):
    if fee_item_write_allowed(doc, "create"):
        doc.set(FEE_CATEGORY, _ITEM_SOURCE.get()[0])


def _account(name, company, label, **filters):
    if name and not frappe.db.exists("Account", {
        "name": name, "company": company, "is_group": 0, "disabled": 0, **filters,
    }):
        frappe.throw(f"请选择本园启用的{label}。")


def _cost_center(name, company):
    if name and not frappe.db.exists("Cost Center", {
        "name": name, "company": company, "is_group": 0, "disabled": 0,
    }):
        frappe.throw("请选择本园启用的明细成本中心。")


class SchoolFeeCategory:
    def validate(self):
        if not _fee_operator():
            return super().validate()
        company = self.get(FEE_COMPANY)
        previous = self.get_doc_before_save()
        if company not in allowed_companies() or (previous and previous.get(FEE_COMPANY) != company):
            frappe.throw("费用类别须归属本账号管理的园所。", frappe.PermissionError)
        if self.is_new() and frappe.db.exists("Item", self.name):
            frappe.throw("该名称已被物料使用，请为费用类别填写其他名称。")
        if self.item and self.item != self.name:
            frappe.throw("费用类别的关联物料由系统维护。")
        for row in self.item_defaults:
            if row.company != company:
                frappe.throw("费用类别的会计默认值须属于同一园所。", frappe.PermissionError)
            _account(row.income_account, company, "收入科目", root_type="Income")
            _cost_center(row.selling_cost_center, company)
        result = super().validate()
        # The native controller can inherit defaults from the shared Fee Component group.
        self.set("item_defaults", [row for row in self.item_defaults if row.company == company])
        return result

    def after_insert(self):
        if _fee_operator():
            with _fee_item_source(self):
                return super().after_insert()
        return super().after_insert()

    def on_update(self):
        if _fee_operator():
            with _fee_item_source(self):
                return super().on_update()
        return super().on_update()


def validate_fee_term_accounts(doc):
    _account(doc.receivable_account, doc.company, "应收科目", account_type="Receivable")
    _cost_center(doc.cost_center, doc.company)


def validate_fee_term(doc, method=None):
    if not _fee_operator():
        return
    validate_fee_term_accounts(doc)
    for row in doc.fee_components:
        if not row.fees_category:
            continue
        category = frappe.get_doc("Fee Category", row.fees_category)
        category.check_permission("read")
        if category.get(FEE_COMPANY) and category.get(FEE_COMPANY) != doc.company:
            frappe.throw("费用类别须属于当前园所，或为共享类别。", frappe.PermissionError)
        row.item = category.item


def validate_course_fee_term(doc, method=None):
    if not _fee_operator() or not doc.fee_term:
        return
    previous = doc.get_doc_before_save()
    if previous and (previous.company, previous.fee_term) == (doc.company, doc.fee_term):
        return
    if not frappe.db.exists(
        "Fee Term", {"name": doc.fee_term, "company": doc.company, "docstatus": 1, "active": 1},
    ):
        frappe.throw("请选择本园已提交且启用的收费方案。")


@frappe.whitelist()
@frappe.validate_and_sanitize_search_inputs
def fee_categories(doctype, txt, searchfield, start, page_len, filters):
    company = (frappe.parse_json(filters) or {}).get("company")
    if doctype != "Fee Category" or company not in allowed_companies():
        return []
    return frappe.get_list(
        "Fee Category", filters={"category_name": ["like", f"%{txt}%"]},
        or_filters=[[FEE_COMPANY, "=", company], [FEE_COMPANY, "is", "not set"]],
        fields=["name", "category_name"], order_by="category_name asc",
        limit_start=start, limit_page_length=min(max(page_len, 1), 50), as_list=True,
    )
