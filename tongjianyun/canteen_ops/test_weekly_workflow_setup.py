from unittest import TestCase
from unittest.mock import patch

import frappe

from tongjianyun.canteen_ops import weekly_workflow_setup as setup


class WeeklyWorkflowSetupTests(TestCase):
    def setUp(self):
        self.target = setup._definition()["target_doctype"]["name"]
        self.enterContext(patch.object(frappe, "only_for"))
        self.existing_type = self.enterContext(patch.object(frappe.db, "get_value", return_value=None))
        self.exists = self.enterContext(patch.object(frappe.db, "exists", return_value=None))
        self.install = self.enterContext(patch.object(setup, "_install"))

    def test_first_install_enables_the_bundled_workflow(self):
        setup.install_weekly_workflow()
        graph = self.install.call_args.args[0]["workflow"]
        self.assertEqual(graph["is_active"], 1)
        self.assertIn("周食谱编排中", {row["state"] for row in graph["states"]})

    def test_upgrade_can_seed_a_missing_workflow_without_enabling_it(self):
        setup.ensure_weekly_workflow()
        self.assertEqual(self.install.call_args.args[0]["workflow"]["is_active"], 0)

    def test_new_install_preserves_another_active_workflow(self):
        self.exists.side_effect = lambda doctype, filters: doctype == "Workflow"
        setup.install_weekly_workflow()
        self.assertEqual(self.install.call_args.args[0]["workflow"]["is_active"], 0)

    def test_new_install_does_not_switch_existing_meal_documents(self):
        for doctype in (self.target, "Meal Planning Week"):
            with self.subTest(doctype=doctype):
                self.exists.side_effect = lambda dt, filters: (dt, filters) in (
                    ("DocType", doctype), (doctype, {"docstatus": ("<", 2)}),
                )
                setup.install_weekly_workflow()
                self.assertEqual(self.install.call_args.args[0]["workflow"]["is_active"], 0)

    def test_existing_workflow_keeps_its_activation_in_both_hooks(self):
        self.existing_type.return_value = self.target
        sync = self.enterContext(patch.object(setup, "sync_weekly_access"))
        upgrade = self.enterContext(patch.object(setup, "_upgrade_packaged_graph"))
        stage_roles = self.enterContext(patch.object(setup, "_sync_stage_roles"))
        self.assertEqual(setup.install_weekly_workflow(), "本周供餐")
        self.assertEqual(setup.ensure_weekly_workflow(), "本周供餐")
        self.install.assert_not_called()
        self.assertEqual(sync.call_count, 2)
        self.assertEqual(upgrade.call_count, 2)
        self.assertEqual(stage_roles.call_count, 2)

    def test_upgrade_keeps_site_transition_conditions_and_custom_roles(self):
        from unittest.mock import Mock

        class Row(dict):
            def set(self, key, value):
                self[key] = value

        bundle = setup._definition()
        original = next(row for row in bundle["workflow"]["transitions"] if row["action"] == "送交园内周核验")
        edge = Row(original, allowed="采购经办员", condition="doc.local_approval")
        customized = Row(original, allowed="园务负责人")
        state = Row(state="供餐执行中", allow_edit="采购经办员")
        tables = {"states": [state], "transitions": [edge, customized]}
        workflow = Mock(document_type=self.target)
        workflow.get.side_effect = tables.__getitem__
        with patch.object(frappe, "get_doc", return_value=workflow), patch.object(frappe, "clear_cache"):
            setup._sync_stage_roles(bundle)
            setup._sync_stage_roles(bundle)
        self.assertEqual((state["allow_edit"], edge["allowed"]), ("厨房经办员", "厨房经办员"))
        self.assertEqual(edge["condition"], "doc.local_approval")
        self.assertEqual(customized["allowed"], "园务负责人")
        workflow.save.assert_called_once()
