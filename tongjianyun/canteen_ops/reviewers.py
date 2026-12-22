"""Finance reviewer eligibility shared by policy, statement and correction UI."""
import frappe
from frappe.utils import cint, escape_html

from tongjianyun.canteen_ops import common as c


def eligible(user, company, canteen):
    if not user or user in ("Guest", "Administrator") or not frappe.db.exists(
        "User", {"name": user, "enabled": 1, "user_type": "System User"}
    ):
        return False
    sites = c.allowed_values(c.CANTEEN, user)
    return (not c.restricted_supplier(user) and company in c.allowed_values("Company", user)
            and (not sites or canteen in sites)
            and all(frappe.has_permission(dt, mode, user=user)
                    for dt in (c.STATEMENT, c.VOUCHER) for mode in ("write", "submit")))


def issue(policy, owner=None):
    reviewer = policy.finance_reviewer
    if reviewer and not eligible(reviewer, policy.company, policy.canteen):
        return "指定财务审核人未启用或缺少本食堂的对账、财务申请提交权限，请管理员在地方采购与财务流程中更正。"
    if reviewer and reviewer == owner:
        return "指定财务审核人不能复核本人制单，请由另一位经办人制单或由管理员核对审核人。"
    return ""


def conflicts(policy, user):
    return any(frappe.db.exists(dt, {"policy": policy.name, "docstatus": 0, "owner": user})
               for dt in (c.STATEMENT, c.VOUCHER))


@frappe.whitelist()
@frappe.validate_and_sanitize_search_inputs
def candidates(doctype, txt, searchfield, start, page_len, filters):
    if (doctype != "User" or not isinstance(filters, dict)
            or not isinstance(filters.get("canteen"), str) or not filters["canteen"]):
        return []
    c.permission(frappe.has_permission(c.POLICY, "write") and not c.restricted_supplier())
    site = c.linked(c.CANTEEN, filters["canteen"])
    users = frappe.get_all("User", filters={"enabled": 1, "user_type": "System User"},
                           or_filters={f: ["like", f"%{txt}%"] for f in ("name", "full_name", "username")},
                           fields=["name", "full_name"], order_by="full_name, name")
    result = []
    for u in users:
        if eligible(u.name, site.company, site.name):
            result.append([u.name, u.full_name])
            if len(result) >= cint(start) + cint(page_len):
                break
    return result[cint(start):]


@frappe.whitelist(methods=["POST"])
def correct(name, modified, reviewer, reason):
    from tongjianyun.business_admin import can_manage

    policy = c.submitted(c.linked(c.POLICY, name, "write", lock=True))
    policy.check_permission("submit")
    c.permission(can_manage(policy.company) or frappe.session.user == "Administrator")
    c.lock_company(policy.company)
    c.require(str(policy.modified) == str(modified), "规则已更新，请刷新后重试。")
    old = policy.finance_reviewer
    c.require(old and (issue(policy) or conflicts(policy, old)), "当前审核人有效，无需更正。正常变更请修订规则。")
    c.require(isinstance(reason, str) and 0 < len(reason.strip()) <= 300, "请填写更正原因（限300字）。")
    c.require(isinstance(reviewer, str) and eligible(reviewer, policy.company, policy.canteen)
              and reviewer not in (old, frappe.session.user) and not conflicts(policy, reviewer),
              "请选择具有本食堂提交权限、未制当前待审单的其他审核人。")
    policy.db_set("finance_reviewer", reviewer)
    policy.add_comment("Info", escape_html(f"财务审核人更正：{old} → {reviewer}。原因：{reason.strip()}"))
