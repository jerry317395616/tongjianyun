"""Integration checks against a throwaway demo only. Never sends mail."""
from unittest.mock import patch

import frappe

from tongjianyun import account_login as login

from tongjianyun import account_policy as p, business_roles as r, demo, school_accounts as api


def reject(fn, *args):
    try:
        fn(*args)
    except (frappe.PermissionError, frappe.ValidationError):
        frappe.clear_messages()
        return
    raise AssertionError("Unexpected account access")


def _verify_supplier(company, admin, extra):
    from frappe.core.doctype.user.user import User

    from tongjianyun import meal_supplier_portal
    from tongjianyun.canteen_ops.quote_channels import portal_suppliers

    frappe.set_user("Administrator")
    group = frappe.db.get_value("Supplier Group", {"is_group": 0}, "name")
    supplier = frappe.get_doc(dict(doctype="Supplier", supplier_name="测试门户供应商", supplier_type="Company",
                              supplier_group=group, restrict_to_companies=1,
                              allowed_companies=[dict(company=company)])).insert(ignore_permissions=True)
    if not frappe.db.exists("Role", "Suite User"):
        frappe.get_doc(dict(doctype="Role", role_name="Suite User", desk_access=0)).insert(ignore_permissions=True)
    frappe.set_user(admin)
    fields = dict(name="供应商", username="qa_portal_vendor", roles=[r.SUPPLIER])
    reject(api.create_account, company, fields)
    reject(api.create_account, company, dict(fields, association="other"))
    assert not frappe.db.exists("User", {"username": fields["username"]})
    original = User.before_insert

    def add_suite_role(doc):
        original(doc)
        doc.append("roles", {"role": "Suite User"})

    with patch.object(User, "before_insert", add_suite_role):
        result = api.create_account(company, dict(fields, association=supplier.name))
    assert result["path"].startswith("/update-password?key=")
    user = frappe.db.get_value("User", {"username": fields["username"]}, "name")
    extra.append(user)
    assert login.internal(user)
    doc = frappe.get_doc("User", user)
    assert doc.user_type == "Website User" and [d.role for d in doc.roles] == [r.SUPPLIER]
    assert set(frappe.get_all("User Permission", filters={"user": user}, fields=["allow", "for_value"],
                              as_list=True)) == {("Company", company), ("Supplier", supplier.name)}
    assert portal_suppliers([supplier.name]) == {supplier.name}
    assert [s.name for s in meal_supplier_portal._suppliers(user)] == [supplier.name]
    assert not meal_supplier_portal._suppliers(admin)
    frappe.set_user(user)
    assert [s.name for s in meal_supplier_portal._suppliers()] == [supplier.name]
    reject(api.workspace, company)
    frappe.set_user(admin)


def verify():
    demo._require_demo()
    company = demo.COMPANY
    admin, staff = "qa-delegated@example.com", "qa-employee@example.com"
    initial = frappe.session.user
    extra = ["qa-role-first@example.com", "qa-role-second@example.com"]
    try:
        frappe.flags.mute_emails = True
        demo._user(company, admin, r.ADMIN)
        frappe.set_user(admin)
        assert not frappe.has_permission("User", "write", doc="buyer@example.com")
        assert "System Manager" not in frappe.get_roles()
        board = api.workspace(company)
        assert api.workspace(demo.OTHER_COMPANY)["company"] == demo.OTHER_COMPANY
        reject(api.workspace, "不存在的学校")
        site = next(iter(board["options"]["sites"]))
        teacher = {"name": "测试教师", "email": staff, "roles": [r.TEACHER]}
        reject(api.save_account, company, teacher)
        for role in [r.ADMIN, r.DIRECTOR, "System Manager"]:
            reject(api.save_account, company, dict(teacher, roles=[role]))
        reject(api.save_account, company, dict(teacher, roles=[r.BUYER, r.RECEIVER], sites=[site]))
        reject(api.save_account, company, dict(teacher, roles=[r.BUYER], sites=["unrelated"]))
        reject(api.save_account, company, dict(teacher, roles=[r.BUYER], sites=[site], new_password="invalid"))
        profile = p.save_template(company, "测试询价", [r.BUYER], ["Request for Quotation.submit"])
        assert api.save_account(company, dict(teacher, roles=[r.BUYER], sites=[site], template=profile,
                                            disabled=["Request for Quotation.submit"])) == staff
        def current():
            return next(x for x in api.workspace(company)["users"] if x["name"] == staff)
        row = current()
        assert not row["locked"] and row["roles"] == [r.BUYER] and row["sites"] == [site]
        assert not frappe.db.get_value("User", staff, "send_welcome_email")
        assert "Request for Quotation.submit" in p.blocked(staff)
        assert not p.document_access(frappe._dict(doctype="Request for Quotation"), staff, "submit")
        assert p.document_access(frappe._dict(doctype="Request for Quotation"), staff, "read")
        reject(api.set_active, company, admin, "", 0)
        reject(api.set_active, company, "director-qht@example.com", "", 0)
        reject(api.set_active, company, staff, "stale", 0)
        reject(api.save_account, company, dict(teacher, roles=["System Manager"]), staff, row["version"])
        updates = {"name": "测试教师", "roles": [r.TEACHER], "classes": [next(iter(board["options"]["classes"]))]}
        api.save_account(company, updates, staff, row["version"])
        row = current()
        assert row["roles"] == [r.TEACHER] and not row["sites"] and row["classes"] == updates["classes"]
        assert not p.blocked(staff)
        api.set_active(company, staff, row["version"], 0)
        assert not current()["enabled"]
        api.set_active(company, staff, current()["version"], 1)
        assert current()["enabled"]
        assert len(api.history(company)) >= 5
        updates = [{"data": {"name": "替岗", "email": mail, "roles": [r.BUYER], "sites": [site]}} for mail in extra]
        updates[1]["data"]["username"] = "qa_staff_2"
        assert api.batch(company, updates) == 2
        assert frappe.db.get_value("User", extra[1], "username") == "qa_staff_2"
        assert not login.preview(company, username="QA_STAFF_2")["available"]
        reject(api.setup_link, company, staff, current()["version"])
        assert login.preview(demo.OTHER_COMPANY, "张三")["valid"]
        reject(login.preview, "不存在的学校", "张三")
        reject(api.create_account, company, {"name": "无名", "roles": [r.OFFICE]})
        with patch.object(login, "methods", return_value=dict(password=True, username=True, mobile=True)):
            _verify_supplier(company, admin, extra)
            username = login.preview(company, "测试教务")["username"]
            fields = dict(name="测试教务", username=username, roles=[r.OFFICE])
            issued = api.create_account(company, fields)
            assert issued["seconds"] > 0 and issued["path"].startswith("/update-password?key=")
            created = next(u for u in api.workspace(company)["users"] if u["username"] == username)
            internal = created["name"]
            extra.append(internal)
            assert login.internal(internal) and not created["email"]
            assert frappe.db.exists("Email Unsubscribe", dict(email=internal, global_unsubscribe=1))
            assert login.preview(company, "测试教务")["username"] != username
            reject(api.create_account, company, dict(fields, email="qa-other@example.com"))
            reject(api.send_reset, company, internal, created["version"])
            replaced = api.setup_link(company, internal, created["version"])
            assert issued["path"] != replaced["path"]
            assert not any("key=" in d.summary for d in api.history(company))
            plain = api.create_account(company, dict(fields, username="qa_optional_pw",
                                                      email="qa-optional@example.com"), "password")
            extra.append("qa-optional@example.com")
            assert len(plain["password"]) == 24 and "path" not in plain
            created = next(u for u in api.workspace(company)["users"] if u["username"] == username)
            api.set_active(company, internal, created["version"], 0)
            assert not frappe.db.get_value("User", internal, "reset_password_key")
        handoff = next(d for d in api.workspace(company)["checks"] if d["user"] == "buyer@example.com")
        reject(api.transfer, company, handoff["user"], handoff["project"], handoff["kind"], staff, handoff["modified"])
        result = api.transfer(company, handoff["user"], handoff["project"], handoff["kind"], extra[0], handoff["modified"])
        assert result["changed"][handoff["kind"]] > 0
        assert not frappe.db.exists("Email Queue Recipient", {"recipient": ["in", [staff, *extra]]})
        frappe.set_user(staff)
        reject(login.preview, demo.OTHER_COMPANY, "张三")
        reject(api.workspace, company)
        reject(api.history, company)
        reject(login.preview, company, '张三')
        reject(login.employee_contact, company, 'staff')
        reject(p.save_template, company, "越权", [r.OFFICE], [])
    finally:
        frappe.set_user(initial)
        frappe.db.rollback()
        for user in (admin, staff, *extra):
            frappe.clear_cache(user=user)
    return "Delegated accounts verified"
