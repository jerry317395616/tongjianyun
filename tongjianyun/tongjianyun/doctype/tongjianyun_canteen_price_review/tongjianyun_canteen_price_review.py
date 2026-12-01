import frappe

from tongjianyun.canteen_ops.common import CanteenDocument


class TongjianyunCanteenPriceReview(CanteenDocument):
    def onload(self):
        if not self.purchase_order:
            return
        order = frappe.get_doc("Purchase Order", self.purchase_order)
        if order.has_permission("read"):
            self.set_onload("order_rows", {row.name: {
                "label": row.item_name or row.item_code, "unit": row.stock_uom,
                "date": row.schedule_date,
            } for row in order.items})
