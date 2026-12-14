"""Family entry point. Resolve the signed-in guardian, never accept a child ID."""
import frappe
from frappe.utils import today

from tongjianyun.business_roles import PARENT
from tongjianyun.canteen_ops.family_menu import _find_publication
from tongjianyun.canteen_ops.meal_operations import PUBLIC

no_cache = 1


def guardian_links(*, company=None, account=None):
    if not (company or account) or not frappe.db.exists("DocType", "Guardian"):
        return []
    return frappe.db.sql("""
        SELECT DISTINCT g.user AS account, b.company
        FROM `tabGuardian` g
        JOIN `tabStudent Guardian` sg ON sg.guardian=g.name
          AND sg.parenttype='Student' AND sg.parentfield='guardians'
        JOIN `tabStudent` s ON s.name=sg.parent AND s.enabled=1
        JOIN `tabStudent Batch Name` b ON b.name=s.custom_student_batch AND b.disabled=0
        JOIN `tabUser` u ON u.name=g.user AND u.user_type='Website User' AND u.enabled=1
        JOIN `tabHas Role` h ON h.parent=u.name AND h.parenttype='User' AND h.role=%(role)s
        WHERE (%(account)s IS NULL OR g.user=%(account)s)
          AND (%(company)s IS NULL OR b.company=%(company)s)
          AND (b.start_date IS NULL OR b.start_date <= %(today)s)
          AND (b.end_date IS NULL OR b.end_date >= %(today)s)
    """, {"role": PARENT, "account": account, "company": company, "today": today()}, as_dict=True)


def get_context(context):
    user = frappe.session.user
    if user in ("Administrator", "Guest") or PARENT not in frappe.get_roles(user):
        frappe.throw("请使用已关联的家长账号登录。", frappe.PermissionError)
    context.no_cache = 1
    context.show_sidebar = False
    context.menus = []
    companies = {row.company for row in guardian_links(account=user)}
    if not companies:
        return
    for row in frappe.get_all(PUBLIC, filters={"company": ["in", list(companies)], "docstatus": 1},
                              fields=["company", "week_start", "public_key"],
                              order_by="week_start desc, creation desc", limit_page_length=12):
        if _find_publication(row.public_key):
            context.menus.append(row)
