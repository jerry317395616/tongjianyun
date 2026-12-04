"""Install the fixed Education reference types used by grading templates."""

import frappe


def ensure_assignment_types():
    doctype = "Assignment Type"
    if not frappe.db.exists("DocType", doctype):
        return
    options = frappe.get_meta(doctype).get_field("assignment_type").options
    for assignment_type in filter(None, (options or "").splitlines()):
        if not frappe.db.exists(doctype, {"assignment_type": assignment_type}):
            doc = frappe.get_doc({"doctype": doctype, "assignment_type": assignment_type})
            doc.insert(set_name=assignment_type, ignore_if_duplicate=True)
