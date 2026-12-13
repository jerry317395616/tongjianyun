"""Availability of quote channels for already scoped suppliers and invitations."""


def portal_suppliers(names):
    """Return supplier IDs only, never disclose linked accounts or contact details."""
    import frappe
    from tongjianyun.business_roles import SUPPLIER

    names = tuple(sorted(set(filter(None, names))))
    if not names:
        return set()
    return set(frappe.db.sql("""
        SELECT DISTINCT link.parent
        FROM `tabPortal User` link
        JOIN `tabSupplier` s ON s.name=link.parent AND s.disabled=0
        JOIN `tabUser` u ON u.name=link.user AND u.enabled=1 AND u.user_type='Website User'
        JOIN `tabHas Role` r ON r.parent=u.name AND r.parenttype='User'
        WHERE link.parenttype='Supplier' AND link.parent IN %(names)s
          AND r.role IN %(roles)s
    """, {"names": names, "roles": ("Supplier", SUPPLIER)}, pluck=True))


def channel(*, portal, email, enabled, sent, answered):
    if answered:
        return "已报价"
    if portal:
        return "门户可用"
    if sent:
        return "已发邮件，待确认"
    if enabled and email:
        return "可发邮件邀请"
    return "未启用邮件邀请" if email else "缺少门户和邮箱"


def gaps(inquiries):
    """Count only unanswered suppliers. A sendable or sent email has its own follow-up."""
    import frappe
    from collections import Counter
    if not inquiries:
        return {}
    rows = frappe.db.sql("""
        SELECT DISTINCT vendor.parent, vendor.supplier
        FROM `tabRequest for Quotation Supplier` vendor
        WHERE vendor.parenttype='Request for Quotation' AND vendor.parent IN %(names)s
          AND vendor.docstatus=1 AND COALESCE(vendor.email_sent, 0)=0
          AND (COALESCE(vendor.send_email, 0)=0 OR COALESCE(TRIM(vendor.email_id), '')='')
          AND NOT EXISTS (
            SELECT 1 FROM `tabSupplier Quotation Item` i
            JOIN `tabSupplier Quotation` q ON q.name=i.parent AND q.docstatus<2
            WHERE i.request_for_quotation=vendor.parent AND q.supplier=vendor.supplier)
    """, {"names": tuple(inquiries)}, as_dict=True)
    ready = portal_suppliers(r.supplier for r in rows)
    return Counter(r.parent for r in rows if r.supplier not in ready)
