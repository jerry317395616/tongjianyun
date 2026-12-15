"""Validate new staff assignments at the native User boundary as well as in Desk."""

import frappe

from tongjianyun import business_roles as r


# Use immutable identifiers. A native manager role also counts when evaluating
# segregation — the grants of multiple Frappe roles are cumulative.
SEPARATION = (
    ((r.DIRECTOR, "Purchase Manager"), (r.BUYER, "Purchase User"), "采购制单与审批"),
    ((r.BUYER, "Purchase User"), (r.RECEIVER,), "采购与现场验收"),
    ((r.DIRECTOR,), (r.HEALTH,), "食谱编排与审核"),
    ((r.RECEIVER,), (r.STOCK, "Stock Manager"), "现场验收与入库复核"),
    ((r.FINANCE,), (r.CASHIER,), "会计与出纳"),
    ((r.FINANCE, r.CASHIER), (r.DIRECTOR, "Accounts Manager"), "财务经办与付款审批"),
    ((r.KITCHEN,), (r.STOCK, "Stock Manager"), "厨房登记与日结复核"),
)


def conflicts(roles):
    roles = set(roles)
    if roles.intersection(r.SUPERVISION_ROLES) and not r.supervision_role(roles):
        return {"区域监管须使用独立账号并仅选择一个监管角色"}
    if not roles.intersection(r.APP_ROLES):
        return set()
    issues = {note for left, right, note in SEPARATION
              if roles.intersection(left) and roles.intersection(right)}
    external = roles.intersection(r.PORTAL_ROLES)
    if len(external) > 1 or (external and roles.intersection((*r.SCHOOL_ROLES, "System Manager"))):
        issues.add("门户身份与其他岗位须使用独立账号")
    if "System Manager" in roles and roles.intersection(r.CORE_ROLES + (r.CASHIER,)):
        issues.add("系统维护与业务操作")
    return issues


def _issues(user):
    if not user or not user.enabled:
        return set()
    assigned = {x.role for x in user.get("roles") or []}
    issues = conflicts(assigned)
    if assigned.intersection(r.SUPERVISION_ROLES) and user.user_type != "System User":
        issues.add("区域监管须使用系统用户")
    if assigned.intersection(r.PORTAL_ROLES) and user.user_type != "Website User":
        issues.add("家长和供应商须使用网站用户")
    if assigned.intersection(r.SCHOOL_ROLES) and user.user_type != "System User":
        issues.add("园内岗位须使用系统用户")
    return issues


def validate_user(doc, method=None):
    if doc.name in ("Administrator", "Guest") or not doc.enabled:
        return
    # Existing conflicts are reported, but never block a password change or
    # deactivation. Re-enabling an account requires a fresh review.
    extra = _issues(doc) - _issues(doc.get_doc_before_save())
    if extra:
        frappe.throw("岗位职责冲突，请调整账号分工。" + "、".join(sorted(extra)), frappe.ValidationError)


def needs_independent_receipt(dual_review, user=None):
    return bool(dual_review or r.is_school_user(user))


def independent_payment(doc, method=None):
    """Do not permit the preparer to sign their own meal supplier payment."""
    if doc.payment_type != "Pay" or doc.party_type != "Supplier":
        return
    actor = frappe.session.user
    if actor == "Administrator" or not r.is_school_user(actor):
        return
    owner = frappe.db.get_value("Payment Entry", doc.name, "owner") if not doc.is_new() else actor
    if not owner or actor == owner:
        frappe.throw("付款制单与审核必须由不同账号办理。", frappe.PermissionError)
