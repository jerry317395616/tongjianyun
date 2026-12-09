"""Use the meal supplier form only for inquiries linked to a canteen purchase."""
import frappe
from frappe.utils import flt, getdate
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
    from tongjianyun.canteen_ops.inquiry_board import accepting
    context.meal_accepting = accepting(frappe.get_doc(purchasing.RFQ, doc.name))
    context.meal_deadline = doc.get("custom_tjy_quote_deadline")
    context.meal_inquiry = True
    context.parents = [{"route": "/rfq", "title": "我的询价"}]
    context.meal_today = str(getdate())
    context.title = "食材询价"


@frappe.whitelist(methods=["POST"])
def submit_meal_quote(doc, valid_till):
    from erpnext.buying.doctype.request_for_quotation.mapper import create_supplier_quotation

    doc = frappe._dict(frappe.parse_json(doc))
    if (not doc.supplier or not doc.name or not frappe.db.exists("Portal User", {
        "parenttype": "Supplier", "parent": doc.supplier, "user": frappe.session.user,
    }) or not purchasing.has_meal_inquiry([doc.supplier], doc.name)):
        frappe.throw("请选择已收到的食材询价单。", frappe.PermissionError)
    expiry = purchasing.valid_quote_date(valid_till)
    # The native mapper checks the signed-in supplier and locks the invitation against duplicate quotes.
    name = create_supplier_quotation(doc)
    quote = frappe.get_doc("Supplier Quotation", name)
    quote.valid_till = expiry
    quote.save(ignore_permissions=True)
    return name
