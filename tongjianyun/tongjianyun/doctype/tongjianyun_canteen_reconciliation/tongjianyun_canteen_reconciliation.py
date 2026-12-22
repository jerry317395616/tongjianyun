import frappe

from tongjianyun.canteen_ops import finance
from tongjianyun.canteen_ops.common import CanteenDocument, restricted_supplier


class TongjianyunCanteenReconciliation(CanteenDocument):
    def onload(self):
        if not self.items:
            return
        # Display only the lines already on this statement to the supplier.
        source = {r.receipt_item: r for r in self.items}
        names = frappe.get_all("Purchase Receipt Item",
            filters={"name": ("in", list(source)), "parenttype": "Purchase Receipt"},
            fields=["name", "parent", "item_code", "item_name", "uom"])
        self.set_onload("receipt_lines", {
            r.name: {"title": r.item_name or r.item_code, "uom": r.uom}
            for r in names if source[r.name].purchase_receipt == r.parent and source[r.name].item_code == r.item_code
        })
        if self.policy:
            policy = frappe.db.get_value("Tongjianyun Canteen Policy", self.policy,
                                        ["finance_reviewer", "cost_center"], as_dict=True)
            if not restricted_supplier():
                from tongjianyun.canteen_ops.reviewers import issue
                self.set_onload("finance_reviewer", policy.finance_reviewer)
                if not self.docstatus:
                    policy.update({"company": self.company, "canteen": self.canteen})
                    self.set_onload("review_issue", issue(policy, self.owner))
            if self.docstatus == 1 and not restricted_supplier() and frappe.has_permission(finance.INVOICE, "create") and self.has_permission("write"):
                pending, invoices = finance.invoice_sources(self.items)
                self.set_onload("invoice_work", dict(receipts=pending, invoices=invoices,
                    setup=finance.invoice_setup_message(self.policy) if pending and not policy.cost_center else None,
                    can_view_rule=frappe.has_permission("Tongjianyun Canteen Policy", "read", doc=self.policy)))
