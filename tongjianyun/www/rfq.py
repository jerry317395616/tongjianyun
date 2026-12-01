"""Use the meal supplier form only for inquiries linked to a canteen purchase."""
import frappe
from frappe.utils import flt
from erpnext.templates.pages.rfq import get_context as native_context
from tongjianyun.canteen_ops import purchasing


no_cache = 1


def get_context(context):
    if frappe.form_dict.doctype != purchasing.RFQ or not frappe.form_dict.name:
        frappe.throw("请选择询价单。", frappe.DoesNotExistError)
    native_context(context)
    doc = context.doc
    if not purchasing.has_meal_inquiry([doc.supplier], doc.name):
        return

    groups = {}
    for row in doc.items:
        key = (row.item_code, row.uom, row.conversion_factor, row.description)
        if key not in groups:
            groups[key] = dict(label=row.item_name or row.item_code, code=row.item_code, uom=row.uom,
                               description=row.description or "", quantity=0, lines=[])
        group = groups[key]
        group["quantity"] += row.qty
        group["lines"].append(row)
    for group in groups.values():
        group["quantity"] = flt(group["quantity"], doc.items[0].precision("qty"))
    context.meal_groups = list(groups.values())
    context.meal_inquiry = True
    context.title = "食材询价"
