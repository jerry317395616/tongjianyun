"""Smoke test on the isolated demo site, never on an operational school."""
import frappe

from tongjianyun import business_roles as roles, demo, role_center
from tongjianyun.canteen_ops import common


def verify():
    demo._require_demo()
    frappe.only_for("System Manager")
    company = demo.COMPANY
    canteen = frappe.db.get_value(common.CANTEEN, {"company": company}, "name")
    assert canteen and frappe.session.user == "Administrator"
    buyer = "buyer@example.com"
    planner = "planner@example.com"
    before = frappe.session.user
    touched = {buyer, planner}
    frappe.clear_cache(user=planner)
    try:
        frappe.flags.mute_emails = True
        assert len(role_center.overview(company, canteen)["rows"]) == 15
        assert frappe.has_permission("Request for Quotation", "submit", user=buyer)
        assert not frappe.has_permission("Material Request", "submit", user=buyer)
        assert not frappe.has_permission("Purchase Order", "submit", user=buyer)
        assert not frappe.has_permission("Tongjianyun Meal Safety Check", "submit", user=planner)
        for role in (roles.RECEIVER, roles.DIRECTOR):
            try:
                role_center.assign(company, buyer, role, canteen)
            except frappe.ValidationError:
                pass
            else:
                raise AssertionError("Incompatible assignment accepted")
        account = frappe.get_doc("User", buyer)
        account.append("roles", {"role": roles.RECEIVER})
        try:
            account.save()
        except frappe.ValidationError:
            pass
        else:
            raise AssertionError("Native account form accepted incompatible roles")
        role_center.assign(company, planner, roles.SAFETY, canteen)
        role_center.assign(company, planner, roles.SAFETY, canteen)
        assert frappe.db.count("Has Role", {"parent": planner, "parenttype": "User", "role": roles.SAFETY}) == 1
        for role in roles.SCHOOL_ROLES:
            email = f"qa-school-role-{roles.APP_ROLES.index(role)}@example.com"
            touched.add(email)
            demo._user(company, email, role)
            for dt, _, op in role_center.CHECKS[role]:
                assert frappe.has_permission(dt, op, user=email), (role, dt, op)
            if role == roles.ADMIN:
                for dt in ("Material Request", "Meal Planning Week", "Purchase Order", common.RECEIVING,
                           common.SAMPLE, common.DAY, "Payment Entry", "Tongjianyun Weekly Meal Service"):
                    assert all(frappe.has_permission(dt, action, user=email)
                               for action in ("read", "create", "write", "submit")), dt
                assert "System Manager" not in frappe.get_roles(email)
                assert not frappe.has_permission("Role", "write", user=email)
            if role == roles.CASHIER:
                assert not frappe.has_permission("Payment Entry", "submit", user=email)
            if role == roles.TEACHER:
                rows = role_center.overview(company, canteen)["rows"]
                teacher = next(row for row in rows if row["role"] == roles.TEACHER)
                assert "未授权有效班级" in teacher["issues"]
            if role in roles.ADMIN_ROLES:
                frappe.set_user(email)
                result = role_center.overview(company, canteen)
                assert not result["manage"] and not result["candidates"]
                assert not any(row["accounts"] for row in result["rows"])
                if role == roles.ADMIN:
                    from tongjianyun.tongjianyun_supervision.regional_board import board
                    assert frappe.get_doc("Page", "regional-supervision").is_permitted()
                    assert {s["name"] for s in board()["schools"]} == {company, demo.OTHER_COMPANY}
                    assert demo.OTHER_COMPANY in frappe.get_list("Company", pluck="name")
                    assert len({r.company for r in frappe.get_list(common.CANTEEN, fields=["company"])}) == 2
                    assert not frappe.has_permission("User", "write", doc=buyer)
                    role_center.overview(demo.OTHER_COMPANY)
                else:
                    assert not frappe.get_doc("Page", "regional-supervision").is_permitted()
                    try:
                        role_center.overview(demo.OTHER_COMPANY)
                    except frappe.PermissionError:
                        pass
                    else:
                        raise AssertionError("Director received cross-school access")
                frappe.set_user(before)
        frappe.set_user(buyer)
        try:
            role_center.overview(company, canteen)
        except frappe.PermissionError:
            pass
        else:
            raise AssertionError("Buyer received school administration access")
    finally:
        frappe.set_user(before)
        frappe.db.rollback()
        for user in touched:
            frappe.clear_cache(user=user)
    return "School role review passed"
