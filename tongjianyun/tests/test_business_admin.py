import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

from tongjianyun import business_admin as admin


class SchoolPermissionTests(unittest.TestCase):
    def setUp(self):
        self.user_check = self.enterContext(patch.object(admin, "is_school_user", return_value=True))
        self.schools = self.enterContext(patch.object(admin, "allowed_companies", return_value={"甲园"}))
        self.api = self.enterContext(patch.object(admin, "frappe"))
        self.api.db.escape.side_effect = lambda value: "'" + value.replace("'", "''") + "'"
        self.records = {}
        self.api.db.get_value.side_effect = lambda dt, name, field: self.records.get((dt, name, field))

    def doc(self, dt, name, is_new=False, **fields):
        return SimpleNamespace(doctype=dt, name=name, is_new=Mock(return_value=is_new), get=fields.get)

    def test_only_restricts_school_roles_and_fails_closed_without_company(self):
        doc = self.doc(admin.STOCK_MOVEMENT, "lot", company="甲园")
        self.user_check.return_value = False
        self.assertTrue(admin.school_permission(doc, user="staff"))
        self.assertEqual(admin.school_query("staff", doc.doctype), "")
        self.schools.assert_not_called()
        self.user_check.return_value = True
        self.schools.return_value = set()
        for dt in admin.SCHOOL_DOCTYPES:
            with self.subTest(dt=dt):
                self.assertEqual(admin.school_query(doctype=dt), "1=0")
                self.assertFalse(admin.school_permission(self.doc(dt, "name", is_new=True)))

    def test_new_and_existing_company_scoped_records(self):
        dt = admin.STOCK_MOVEMENT
        self.assertTrue(admin.school_permission(self.doc(dt, "lot", is_new=True, company="甲园")))
        self.assertFalse(admin.school_permission(self.doc(dt, "lot", is_new=True, company="乙园")))
        self.records[dt, "lot", "company"] = "甲园"
        self.assertTrue(admin.school_permission(self.doc(dt, "lot", company="甲园")))
        self.assertFalse(admin.school_permission(self.doc(dt, "lot", company="乙园")))
        self.records[dt, "lot", "company"] = "乙园"
        self.assertFalse(admin.school_permission(self.doc(dt, "lot", company="甲园")))
        self.assertFalse(admin.school_permission(self.doc(admin.MENU_RULE, "blank", is_new=True)))
        self.assertIn(".company IN ('甲园')", admin.school_query(doctype=dt))

    def test_adjustment_uses_both_stored_and_proposed_week(self):
        self.records.update({
            ("Meal Planning Week", "w1", "company"): "甲园",
            ("Meal Planning Week", "w2", "company"): "乙园",
            (admin.ADJUSTMENT, "a", "meal_week"): "w2",
        })
        self.assertFalse(admin.school_permission(self.doc(admin.ADJUSTMENT, "a", meal_week="w1")))
        self.records[admin.ADJUSTMENT, "a", "meal_week"] = "w1"
        self.assertTrue(admin.school_permission(self.doc(admin.ADJUSTMENT, "a", meal_week="w1")))
        self.assertFalse(admin.school_permission(self.doc(admin.ADJUSTMENT, "a", meal_week="w2")))
        self.assertIn("meal_week IN (SELECT name FROM `tabMeal Planning Week`", admin.school_query(doctype=admin.ADJUSTMENT))

    def test_shared_nutrition_profiles_are_limited_to_standard_ingredients(self):
        self.api.db.exists.side_effect = lambda dt, filters: filters == {"name": "rice", "custom_tjy_standard_ingredient": 1}
        self.records[admin.NUTRITION, "profile", "item_code"] = "factory-item"
        candidate = self.doc(admin.NUTRITION, "profile", item_code="rice")
        self.assertFalse(admin.school_permission(candidate))
        self.records[admin.NUTRITION, "profile", "item_code"] = "rice"
        self.assertTrue(admin.school_permission(candidate))
        self.assertFalse(admin.school_permission(self.doc(admin.NUTRITION, "profile", item_code="factory-item")))
        self.assertIn("custom_tjy_standard_ingredient=1", admin.school_query(doctype=admin.NUTRITION))


class PermissionGrantTests(unittest.TestCase):
    def test_meal_planner_can_read_calendar_periods(self):
        with patch.object(admin, "frappe") as api, patch.object(admin, "_grant") as grant:
            api.db.exists.return_value = True
            admin._install_operating_permissions()
        periods = {call.args for call in grant.call_args_list
                   if call.kwargs["role"] == admin.HEALTH and call.args[0] in ("Academic Year", "Academic Term")}
        self.assertEqual(periods, {("Academic Year", "read"), ("Academic Term", "read")})

    def test_existing_standard_grant_can_be_extended_on_first_install(self):
        row = SimpleNamespace(role=admin.ROLE, permlevel=0, if_owner=0, get={"read": 1}.get)
        with (
            patch.object(admin, "frappe") as api,
            patch("frappe.permissions.setup_custom_perms") as copy,
            patch("frappe.permissions.add_permission") as add,
            patch("frappe.core.doctype.doctype.doctype.validate_permissions_for_doctype"),
        ):
            api.get_meta.return_value = SimpleNamespace(permissions=[row], is_submittable=1)
            api.db.get_value.side_effect = lambda *_: "custom-grant" if copy.called else None
            admin._grant("Tongjianyun Meal Weekly Task", "read write")
        copy.assert_called_once_with("Tongjianyun Meal Weekly Task")
        add.assert_not_called()
        api.get_doc.assert_called_once_with("Custom DocPerm", "custom-grant")
        api.get_doc.return_value.set.assert_any_call("write", 1)
        api.get_doc.return_value.save.assert_called_once()
