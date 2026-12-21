import frappe
from frappe.model.document import Document


class TongjianyunInventoryReport(Document):
    def validate(self):
        if not self.is_new():
            frappe.throw("归档版本只读，请生成新版本。")

    def on_trash(self):
        frappe.throw("不可删除已归档的库存报表。")
