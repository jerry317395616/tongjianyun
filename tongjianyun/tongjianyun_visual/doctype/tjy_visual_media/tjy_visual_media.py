from frappe.model.document import Document


class TjyVisualMedia(Document):
    def validate(self):
        if not self.sealed:
            raise ValueError("影像密文缺失。")
