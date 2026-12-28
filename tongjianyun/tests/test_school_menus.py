"""Explicit consent and scope for school menu changes, no role or account writes."""

from unittest import TestCase
from unittest.mock import Mock, patch

import frappe

from tongjianyun import business_roles as roles
from tongjianyun.tongjianyun_supervision import menu_access as gate, school_menus as api

ORDER = "DocType:Purchase Order"
PAGE = "Page:meal-quote-review"


class MenuPolicyTests(TestCase):
    def test_menu_caps_are_an_intersection_of_school_and_eligible_roles(self):
        buyer, stock = roles.BUYER, roles.STOCK
        grants = {ORDER: {buyer, stock}, PAGE: {buyer}}
        rules = [("甲", buyer, [ORDER, PAGE]), ("乙", stock, [ORDER])]
        self.assertEqual(gate.aggregate(rules, {buyer, stock}, grants), {PAGE: {"甲"}})
        self.assertEqual(gate.aggregate(rules, {buyer, roles.TEACHER}, grants), {ORDER: {"甲"}, PAGE: {"甲"}})
        rules.append(("甲", stock, [ORDER]))
        self.assertEqual(gate.aggregate(rules, {buyer, stock}, grants), {ORDER: {"甲"}, PAGE: {"甲"}})
        self.assertEqual(gate.aggregate([], {buyer}, grants), {})

    def test_sidebar_filter_does_not_mutate_shared_entries_or_unrelated_links(self):
        items = [
            {"link_type": "DocType", "link_to": "Purchase Order"},
            {"link_type": "DocType", "link_to": "Student"},
            {"link_type": "Page", "link_to": api.PAGE},
            {"link_type": "URL", "label": "标准食材库"},
        ]
        info = {"module_sidebars": {"desk": {"items": items}}}
        with (
            patch.object(gate, "restrictions", return_value=({ORDER: {"甲"}, gate.INGREDIENT: {"甲"}}, {"甲"})),
            patch.object(api, "can_manage", return_value=False),
        ):
            gate.boot(info)
        self.assertEqual(info["module_sidebars"]["desk"]["items"], [items[1]])
        self.assertEqual(len(items), 4)

    def test_read_cannot_escape_by_moving_a_document(self):
        # Resolve metadata before the document lookup is mocked on a clean site.
        frappe.get_meta("Purchase Order")
        doc = frappe._dict(doctype="Purchase Order", company="甲", name="PO", is_new=lambda: False)
        with (
            patch.object(gate, "restrictions", return_value=({ORDER: {"甲"}}, {"甲", "乙"})),
            patch.object(frappe.db, "get_value", return_value="甲") as original,
        ):
            self.assertFalse(gate.document(doc))
            doc.company = "乙"
            self.assertFalse(gate.document(doc))
            original.return_value = "乙"
            self.assertTrue(gate.document(doc))
            self.assertFalse(gate.unavailable(ORDER))
            self.assertIn(" IN ", gate.query(doctype=doc.doctype))
            doc.company = "丙"
            self.assertFalse(gate.document(doc))
            doc.company = "甲"
            with self.assertRaises(frappe.PermissionError):
                gate.enforce(doc)
        with patch.object(gate, "restrictions", return_value=({}, set())):
            self.assertEqual(gate.query(doctype=doc.doctype), "")
            self.assertTrue(gate.document(doc))

    def test_catalogues_keep_separate_markers(self):
        sample = frappe._dict(doctype="Item", custom_tjy_standard_ingredient=1, is_new=lambda: True)
        with patch.object(gate, "restrictions", return_value=({gate.INGREDIENT: {"甲"}}, {"甲"})):
            self.assertFalse(gate.document(sample))
            self.assertIn(gate.INGREDIENT_MARK, gate.query(doctype="Item"))
            sample.custom_tjy_standard_ingredient = 0
            sample.custom_tjy_standard_recipe = 1
            self.assertTrue(gate.document(sample))

    def test_managers_must_have_a_separate_delegation(self):
        rows = [
            dict(company=co, disabled=False, school_name=co, school_code="", area_label="", rights=rights)
            for co, rights in [("甲", ["read", "edit"]), ("乙", ["read", "menus"]), ("", ["read", "menus"])]
        ]
        with (
            patch.object(api.directory, "_actor", return_value=("集团管理员", {"甲", "乙"})) as actor,
            patch.object(api.directory, "_records", return_value=(rows, {})),
        ):
            self.assertEqual([s["id"] for s in api.managers()], ["乙"])
            for role in ("监管检查员", roles.DIRECTOR, roles.BUYER):
                actor.return_value = role, {"甲", "乙"}
                with self.assertRaises(frappe.PermissionError):
                    api.managers()
            actor.return_value = "区县监管员", {"甲", "乙"}
            rows[1]["disabled"] = True
            with self.assertRaises(frappe.PermissionError):
                api.managers()

    def test_batch_checks_all_schools_before_writing(self):
        payload = dict(role=roles.BUYER, versions={"甲": "", "乙": ""}, denied={"甲": [ORDER], "乙": [ORDER]})
        with (
            patch.object(api.directory, "_locked"),
            patch.object(api, "managers", return_value=[dict(id="甲")]) as scope,
            patch.object(api, "catalog", return_value=[dict(key=ORDER, roles=[roles.BUYER])]),
            patch.object(frappe.db, "exists", return_value=True),
            patch.object(frappe.db, "get_value", return_value=None) as get,
            patch.object(frappe, "new_doc") as make,
            patch.object(frappe, "delete_doc") as remove,
        ):
            with self.assertRaises(frappe.PermissionError):
                api.apply(payload)
            scope.return_value.append(dict(id="乙"))
            with self.assertRaises(frappe.PermissionError):
                api.apply(dict(payload, role=roles.ADMIN))
            payload["denied"]["乙"] = ["DocType:User"]
            with self.assertRaises(frappe.ValidationError):
                api.apply(payload)
            payload["denied"]["乙"] = [ORDER]
            get.side_effect = [None, frappe._dict(modified="changed", restrictions="[]")]
            with self.assertRaises(frappe.ValidationError):
                api.apply(payload)
            make.assert_not_called()
            remove.assert_not_called()

    def test_page_report_and_board_endpoints_cannot_reopen_closed_menus(self):
        class Native:
            def is_permitted(self, user=None):
                return True

        class Page(gate.SchoolPage, Native):
            name = "meal-quote-review"

        class Report(gate.SchoolReport, Native):
            name = "Test report"

        req = Mock(path="/api/method/tongjianyun.canteen_ops.quotation_review.detail")
        with (
            patch.object(
                gate, "restrictions", return_value=({PAGE: {"甲"}, "Report:Test report": {"甲"}}, {"甲"})
            ),
            patch.object(frappe, "local", frappe._dict(request=req)),
        ):
            self.assertFalse(Page().is_permitted())
            self.assertFalse(Report().is_permitted())
            with self.assertRaises(frappe.PermissionError):
                gate.guard_rpc()

    def test_rpc_targets_in_actual_catalog(self):
        self.assertTrue(set(gate.RPC.values()) <= gate.ENTRIES.keys())
        self.assertNotIn(roles.ADMIN, api.MANAGED)
        self.assertTrue(set(roles.PORTAL_ROLES).isdisjoint(api.MANAGED))


class AdminDockSetupTests(TestCase):
    def test_setup_is_limited_to_admins_without_an_active_site(self):
        from tongjianyun.tongjianyun_school import access as school

        with patch.object(school, "identity", return_value=({roles.ADMIN}, True)):
            self.assertEqual(set(gate._setup_pages({"甲": {}})), {
                "ai-visual", "ai-center", "ai-patrol", "canteen-cockpit",
            })
            self.assertIn("mobile-work", gate._setup_pages({}))
            self.assertFalse(gate._setup_pages({"甲": {}, "乙": {"食堂": {}}}))
        with patch.object(school, "identity", return_value=({roles.DIRECTOR}, False)):
            self.assertFalse(gate._setup_pages({"甲": {}}))
            self.assertFalse(gate._setup_pages({}))

    def test_guide_keeps_home_links_and_does_not_mutate_shared_sidebars(self):
        from tongjianyun.setup.module_dock import ICONS
        from tongjianyun.tongjianyun_school import access as school

        shells = {
            "AI 智能巡检中心": "ai-patrol", "AI 视觉核验中心": "ai-visual",
            "AI 智能管理中心": "ai-center", "智慧食堂驾驶舱": "canteen-cockpit",
            "学校管理中心": "school-center", "移动工作台": "mobile-work",
            "第三方集成中心": "integration-center",
        }
        rows = [dict(link_type="Sidebar", link_to=s) for s in ICONS]
        originals = {
            s: {"items": [dict(type="Link", link_type="Page", link_to=p, route=route)
                          for route in (None, "details")]}
            for s, p in shells.items()
        }
        info = {"dock": {"tongjianyun": rows}, "module_sidebars": originals}
        with (
            patch.object(school, "schools", return_value={}),
            patch.object(school, "identity", return_value=({roles.ADMIN}, True)),
            patch.object(gate.roles, "is_app_admin", return_value=True),
            patch.object(gate, "restrictions", return_value=({}, set())),
            patch.object(api, "can_manage", return_value=True),
        ):
            gate.boot(info)
        self.assertEqual(info["dock"]["tongjianyun"], rows)
        self.assertEqual(set(info["tjy_module_setup"]["pages"]), set(shells.values()))
        self.assertNotIn("Page:canteen-cockpit", info["tjy_hidden_menus"])
        for shell in shells:
            self.assertEqual(len(originals[shell]["items"]), 2)
            self.assertEqual(info["module_sidebars"][shell]["items"], originals[shell]["items"][:1])

    def test_native_page_denial_still_wins(self):
        class Native:
            def is_permitted(self):
                return False

        class Page(gate.SchoolPage, Native):
            name = "ai-visual"

        with patch.object(gate, "_setup_allowed", return_value=True) as fallback:
            self.assertFalse(Page().is_permitted())
            fallback.assert_not_called()

    def test_staff_dock_omits_only_empty_sidebars_for_this_session(self):
        rows = [
            dict(link_type="Sidebar", link_to="智慧食堂驾驶舱"),
            dict(link_type="Sidebar", link_to="学校管理中心"),
            dict(link_type="Workspace", link_to="智慧食堂驾驶舱"),
        ]
        original = {"tongjianyun": rows, "other": rows}
        info = {"dock": original, "module_sidebars": {
            "智慧食堂驾驶舱": {"items": [{"type": "Section Break"}, {"type": "Link", "hidden": 1}]},
            "学校管理中心": {"items": [{"type": "Link", "link_to": "school-center"}]},
        }}
        gate._hide_empty_school_modules(info)
        self.assertEqual(info["dock"]["tongjianyun"], rows[1:])
        self.assertIs(info["dock"]["other"], rows)
        self.assertEqual(len(original["tongjianyun"]), 3)
