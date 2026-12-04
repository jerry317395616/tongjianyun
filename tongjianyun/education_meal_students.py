"""Maintain school meal rosters through the native Student form."""

import frappe
from frappe.client import get_single_value as native_get_single_value
from frappe.utils import cint

from tongjianyun.business_admin import can_manage, is_business_admin
from tongjianyun.canteen_ops import common
from tongjianyun.meal_population import STUDENT_BATCH_CUSTOM_FIELD, STUDENT_BATCH_FIELD


ROSTER_ONLY = "custom_tjy_meal_roster_only"


def install_fields():
    if not frappe.db.exists("DocType", "Student"):
        return
    from frappe.custom.doctype.custom_field.custom_field import create_custom_fields

    create_custom_fields({"Student": [{**STUDENT_BATCH_CUSTOM_FIELD, "module": "Tongjianyun"}, {
        "fieldname": ROSTER_ONLY, "label": "供餐名册档案", "fieldtype": "Check",
        "insert_after": STUDENT_BATCH_FIELD, "read_only": 1, "hidden": 1, "no_copy": 1,
        "default": "0", "module": "Tongjianyun",
    }]})


class MealRosterStudent:
    def validate(self):
        if self.meta.has_field(ROSTER_ONLY):
            previous = self.get_doc_before_save()
            roster_only = bool(previous and cint(previous.get(ROSTER_ONLY)))
            if is_business_admin() and (roster_only or (self.is_new() and not self.student_applicant)):
                batch = self.get(STUDENT_BATCH_FIELD)
                common.require(batch, "请先选择本园的在读班级，再保存学生档案。")
                old_batch = previous and previous.get(STUDENT_BATCH_FIELD)
                if old_batch and old_batch != batch:
                    self._check_roster_school(old_batch)
                self._check_roster_school(batch)
                for link in ("user", "customer"):
                    common.permission((self.get(link) or None) == ((previous and previous.get(link)) or None),
                                      "登录账号和收费客户由相应岗位维护。")
                roster_only = True
            self.set(ROSTER_ONLY, int(roster_only))
        return super().validate()

    def _check_roster_school(self, batch):
        school = frappe.db.get_value("Student Batch Name", batch, "company")
        common.permission(bool(school) and can_manage(school), "请选择本账号管理园所的在读班级。")

    def validate_user(self):
        if not cint(self.get(ROSTER_ONLY)):
            return super().validate_user()

    def set_missing_customer_details(self):
        if not cint(self.get(ROSTER_ONLY)) or (self.customer and not is_business_admin()):
            return super().set_missing_customer_details()

    def _get_missing_mandatory_fields(self):
        missing = super()._get_missing_mandatory_fields()
        if cint(self.get(ROSTER_ONLY)):
            return [field for field in missing if field[0] != "email_address"]
        return missing


@frappe.whitelist()
def get_single_value(doctype: str, field: str):
    # The native Student form only needs this switch to display its email field.
    if doctype == "Education Settings" and field == "user_creation_skip" and can_manage():
        return frappe.db.get_single_value(doctype, field)
    return native_get_single_value(doctype, field)
