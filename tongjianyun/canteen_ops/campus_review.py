"""On-demand school checks. List actions use the same scope as each counter."""
from collections import Counter
from datetime import timedelta

import frappe
from frappe.utils import getdate

from tongjianyun import business_roles
from tongjianyun.canteen_ops import common, school_briefing


def _allowed(dt):
    return frappe.db.exists("DocType", dt, cache=True) and frappe.has_permission(dt, "read")


def _count(dt, filters):
    # Only matching and permitted rows. Avoid opening every document to count it.
    rows = frappe.get_list(dt, filters=filters, fields=[{"COUNT": "name", "as": "total"}],
                           order_by="", limit_page_length=1)
    return int(rows[0].total or 0) if rows else 0


def _check(board, dt, label, filters, action):
    if not _allowed(dt):
        return
    amount = _count(dt, filters)
    board.facts[label] = amount
    if amount:
        board.listing(dt, action, filters)
        board.lines.append(f"{label} · {amount}，请{action}。")


def populate(board):
    """Read only the current user's visible records. Never transmit identities or amounts."""
    day, company = board.day, board.site.company
    admin = frappe.session.user == "Administrator" or common.roles().intersection(business_roles.ADMIN_ROLES)
    if admin:
        if _allowed("Student Batch Name") and _allowed("Student"):
            groups, roster = school_briefing._roster(board)
            if roster and day <= getdate():
                attendance = school_briefing._attendance(board, groups, roster)
                if attendance:
                    school_briefing._meals(board, groups, Counter(roster.values()), attendance)
        school_briefing._staff(board)
        _check(board, "Employee", "在职未关联账号", dict(company=company, status="Active",
               user_id=["is", "not set"]), "核对需要登录的员工")
        if _allowed("Shift Assignment"):
            scope = dict(company=company, docstatus=1, start_date=["<=", day], status="Active")
            dates = [["end_date", ">=", day], ["end_date", "is", "not set"]]
            rows = frappe.get_list("Shift Assignment", filters=scope, or_filters=dates,
                                   fields=["employee"], distinct=True, limit_page_length=0, order_by="employee")
            board.facts["当日已排班人数"] = len(rows)
            board.listing("Shift Assignment", "查阅教职工排班", scope)

    cutoff = str(day)
    _check(board, "Fees", "截至所选日已入账且仍欠费的收费单", dict(company=company, docstatus=1,
           posting_date=["<=", cutoff], outstanding_amount=[">", 0]), "核对未收费用")
    _check(board, "Purchase Invoice", "到期仍未结清的采购发票", dict(company=company, docstatus=1,
           posting_date=["<=", cutoff], due_date=["<=", cutoff], outstanding_amount=[">", 0]), "核对到期应付")
    _check(board, "Payment Entry", "待确认付款草稿", dict(company=company, docstatus=0,
           posting_date=["<=", cutoff], payment_type="Pay"), "查看付款草稿")
    _check(board, "Asset", "待提交资产档案", dict(company=company, docstatus=0,
           purchase_date=["<=", cutoff]), "查看待提交资产")
    _check(board, "Asset Movement", "待确认资产调拨", dict(company=company, docstatus=0,
           transaction_date=["<", str(day + timedelta(days=1))]), "查看资产调拨")
    board.note = ("按本园当前可见资料统计，日期用于筛选单据，余额与在职状态取当前值。"
                  "未见记录不代表缺勤或已完成。请回原单核对，系统不会自动改动人数、审批或付款。")
