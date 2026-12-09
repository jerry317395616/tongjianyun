import frappe
from frappe.model.document import Document
from frappe.utils import get_time

from tongjianyun.canteen_staffing import activate_rule, validate_rule


class TongjianyunCanteenStaffingRule(Document):
    def validate(self):
        validate_rule(self)

    def before_submit(self):
        activate_rule(self)


@frappe.whitelist(methods=["GET"])
def shift_hours(shift_type):
    frappe.has_permission("Tongjianyun Canteen Staffing Rule", "read", throw=True)
    shift = frappe.get_doc("Shift Type", shift_type)
    if not (shift.has_permission("read") or shift.has_permission("select")):
        return None
    return [get_time(value).strftime("%H:%M") for value in (shift.start_time, shift.end_time)]
