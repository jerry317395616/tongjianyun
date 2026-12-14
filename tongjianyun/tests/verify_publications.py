"""Transactional publication checks for the disposable demo site only."""
import frappe

from tongjianyun import demo
from tongjianyun.canteen_ops import common as c, family_menu, meal_operations as ops
from tongjianyun.canteen_ops import publication_board as board, publication_data as data
from tongjianyun.canteen_ops.service_flow import monday_of


def verify():
    demo._require_demo()
    initial = frappe.session.user
    frappe.flags.mute_emails = True
    try:
        day = monday_of(frappe.utils.today())
        week = frappe.get_doc(c.WEEK, {"company": demo.COMPANY, "week_start": day, "docstatus": 1})
        site = week.custom_tjy_canteen
        scope = dict(canteen=site, meal_week=week.name, docstatus=0)
        data.prepare(week)
        data.prepare(week)
        assert frappe.db.count(ops.PUBLIC, scope) == 1
        draft = frappe.get_doc(ops.PUBLIC, scope)
        assert not draft.public_key and not draft.public_menu
        info = dict(operator_name="演示园食堂", origins="演示来源", additives="演示说明")
        settings = board.settings(site)
        current = board.configure(site, settings["version"], "仅本周", info)
        key = current["key"]
        assert not family_menu.public_view(key)
        frappe.set_user("planner@example.com")
        entry = board.detail(draft.name)
        assert entry["can_publish"]
        board.save(info, entry["digest"], name=draft.name, version=entry["version"], publish=1)
        single = board.detail(draft.name)["key"]
        assert single and single != key
        frappe.set_user("Guest")
        first = family_menu.public_view(key)
        assert first and first["meals"] == family_menu.public_view(single)["meals"]
        family_menu.viewed(key, first["edition"])
        assert data.get_edition(draft.name).views == 1
        frappe.set_user(initial)
        updated = board.configure(site, current["version"], "仅本周", info, rotate=1)
        assert family_menu.public_view(updated["key"]) and not family_menu.public_view(key)
        assert family_menu.public_view(single)
        frappe.set_user("buyer@example.com")
        try:
            board.detail(draft.name)
        except frappe.PermissionError:
            frappe.clear_messages()
        else:
            raise AssertionError("Unauthorized publication access")
        frappe.set_user("director-qht@example.com")
        board.withdraw(draft.name, board.detail(draft.name)["version"], "演示撤回")
        assert not family_menu.public_view(single) and not family_menu.public_view(updated["key"])
    finally:
        frappe.set_user(initial)
        frappe.db.rollback()
    return "Publications verified"
