"""Local checks and an authorized view of the latest integration snapshot."""

from collections import Counter

import frappe
from frappe.utils import now

from tongjianyun.canteen_ops.common import permission
from tongjianyun.tongjianyun_supervision import menu_access

from . import access


def _available(doctype, company):
    blocked = menu_access.restrictions()[0].get("DocType:" + doctype, ())
    return company not in blocked and frappe.db.exists("DocType", doctype)


def _employee_stats(company, admin):
    if not _available("Employee", company):
        return None
    filters = {"company": company, "status": "Active"}
    # Same school-level headcount as the school directory. This grants no Employee access.
    result = dict(active=frappe.db.count("Employee", filters), mapping=None)
    field = "dingtalk_userid"
    meta = frappe.get_meta("Employee")
    if not meta.get_field(field):
        result["notice"] = "当前员工档案未安装钉钉 ID 字段"
        return result
    if not admin and not (
        frappe.has_permission("Employee", "read") and field in meta.get_permitted_fieldnames()
    ):
        result["notice"] = "当前岗位仅可查看人数汇总"
        return result
    # An app admin has school-wide aggregate access. For a local HR reader, keep
    # row permissions and never treat a partial set as a complete duplicate check.
    query = frappe.get_all if admin else frappe.get_list
    values = query("Employee", filters=filters, pluck=field, limit_page_length=0)
    if len(values) != result["active"]:
        result["notice"] = "人员可见范围不完整，无法核对全园映射"
    else:
        result["mapping"] = _summarize(values)
    return result


def _summarize(values):
    counts = Counter(str(value or "").strip() for value in values)
    missing = counts.pop("", 0)
    return {
        "mapped": sum(n == 1 for n in counts.values()),
        "missing": missing,
        "conflicts": sum(n for n in counts.values() if n > 1),
    }


@frappe.whitelist(methods=["GET"])
def overview(company="", panel=""):
    admin, schools = access.scope()
    permission(isinstance(company, str) and (admin or schools), "当前账号无权访问集成中心。")
    if company:
        permission(company in schools, "请选择已授权的学校。")
    elif schools:
        company = schools[0]
    result = dict(schools=schools, company=company, checked_at=now()[:19], departments=None, employees=None)
    if not company:
        return result
    if _available("Department", company):
        result["departments"] = frappe.db.count("Department", {"company": company, "disabled": 0})
    result["employees"] = _employee_stats(company, admin)
    if frappe.db.table_exists("Tjy DingTalk Link"):
        from .directory import view

        result["directory"] = view(company, admin, panel)
    return result
