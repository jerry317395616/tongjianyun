from contextvars import ContextVar

import frappe
from frappe.model.document import Document

changing_scope = ContextVar("changing_week_execution_scope", default=False)


class TongjianyunWeekExecutionScope(Document):
    def validate(self):
        if not changing_scope.get():
            frappe.throw("请从本周供餐总单办理线上执行日期和历史核实。", frappe.PermissionError)

    def on_trash(self):
        frappe.throw("周执行范围关联历史核实记录，请保留办理依据。", frappe.PermissionError)
