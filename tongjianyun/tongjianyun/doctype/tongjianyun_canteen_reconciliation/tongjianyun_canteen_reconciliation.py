import frappe

from tongjianyun.canteen_ops.common import CanteenDocument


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
            self.set_onload("finance_reviewer", frappe.db.get_value("Tongjianyun Canteen Policy", self.policy, "finance_reviewer"))
