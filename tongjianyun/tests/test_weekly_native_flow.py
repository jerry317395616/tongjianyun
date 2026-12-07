import json
from pathlib import Path
import unittest


class WeeklyNativeFlowTests(unittest.TestCase):
    def test_saved_graph_matches_executable_definition(self):
        spec = Path(__file__).resolve().parents[1] / "canteen_ops/weekly_meal_workflow.json"
        workflow = json.loads(spec.read_text(encoding="utf-8"))["workflow"]
        states = {r["workflow_builder_id"]: r["state"] for r in workflow["states"]}
        edges = {r["workflow_builder_id"]: (r["state"], r["next_state"]) for r in workflow["transitions"]}
        graph = json.loads(workflow["workflow_data"])
        nodes = [row for row in graph if row["type"] in ("state", "action")]
        connections = [row for row in graph if row["type"] == "transition"]
        self.assertEqual(len({row["id"] for row in graph}), len(graph))
        self.assertEqual(len(connections), 2 * len(edges))
        expected_connections = set()
        self.assertEqual({n["id"] for n in nodes}, set(states) | set(edges))
        for node in nodes:
            if node["type"] == "action":
                data = node["data"]
                self.assertEqual(edges[node["id"]], (states[data["from_id"]], states[data["to_id"]]))
                expected_connections.update([(data["from_id"], node["id"]), (node["id"], data["to_id"])])
        self.assertEqual({(c["source"], c["target"]) for c in connections}, expected_connections)
        self.assertFalse(workflow["is_active"])
        self.assertEqual({r["state"] for r in workflow["states"] if r["doc_status"] == "1"}, {"已归档"})
        for row in workflow["transitions"]:
            if row["state"] in ("待周核验", "待归档复核"):
                self.assertFalse(row["allow_self_approval"])
                self.assertEqual(row["allowed"], "园务负责人")

        self.assertEqual({r["next_state"] for r in workflow["transitions"] if r["state"] == "已归档"}, {"已撤销归档"})
        for step in ("供餐已核验", "待全部办结", "待归档复核"):
            self.assertIn(step, states.values())
        for row in workflow["transitions"]:
            if row["next_state"] in ("待归档复核", "已归档"):
                self.assertIn("doc.archive_ready == 1", row["condition"])

    def test_internal_handoffs_and_external_route(self):
        spec = Path(__file__).resolve().parents[1] / "canteen_ops/weekly_meal_workflow.json"
        workflow = json.loads(spec.read_text(encoding="utf-8"))["workflow"]
        edges = {r["action"]: r for r in workflow["transitions"]}
        for action, before, after, role in [
            ("开始园内供餐","准备中","周食谱编排中","采购经办员"),
            ("送交食谱审核","周食谱编排中","待食谱审核","保健与食品安全员"),
            ("退回食谱编排","待食谱审核","周食谱编排中","园务负责人"),
            ("撤回送审修改","待食谱审核","周食谱编排中","保健与食品安全员"),
            ("食谱审核通过","待食谱审核","待库存核对","园务负责人"),
            ("开始园外供餐","准备中","待供餐方食谱公示","采购经办员"),
        ]:
            edge = edges[action]
            self.assertEqual((edge["state"], edge["next_state"], edge["allowed"]), (before, after, role))
            self.assertTrue(edge["condition"])

    def test_amended_week_can_reuse_approved_internal_menu(self):
        spec = Path(__file__).resolve().parents[1] / "canteen_ops/weekly_meal_workflow.json"
        transitions = json.loads(spec.read_text(encoding="utf-8"))["workflow"]["transitions"]
        edges = [r for r in transitions if r["action"] == "复核修订周的供餐记录"]
        self.assertEqual({r["state"] for r in edges}, {"准备中", "周食谱编排中"})
        for edge in edges:
            self.assertEqual(edge["allowed"], "采购经办员")
            self.assertEqual(edge["next_state"], "供餐执行中")
            self.assertIn("doc.amended_from", edge["condition"])
            self.assertIn("doc.menu_ready == 1", edge["condition"])
            self.assertIn('doc.service_mode in ("自主经营", "委托承包")', edge["condition"])

    def test_workflow_roles_separate_creation_and_final_submission(self):
        spec = Path(__file__).resolve().parents[1] / "canteen_ops/weekly_meal_workflow.json"
        grants = {p["role"]: p for p in json.loads(spec.read_text(encoding="utf-8"))["target_doctype"]["permissions"]}
        self.assertTrue(grants["采购经办员"]["create"])
        self.assertFalse(grants["采购经办员"].get("submit"))
        self.assertTrue(grants["园务负责人"]["submit"])
        self.assertFalse(grants["园务负责人"].get("create"))

    def test_operating_roles_can_advance_their_own_stage(self):
        from tongjianyun import business_roles as roles

        spec = Path(__file__).resolve().parents[1] / "canteen_ops/weekly_meal_workflow.json"
        bundle = json.loads(spec.read_text(encoding="utf-8"))
        edges = {row["action"]: row for row in bundle["workflow"]["transitions"]}
        editor = {row["state"]: row["allow_edit"] for row in bundle["workflow"]["states"]}
        permissions = {row["role"]: row for row in bundle["target_doctype"]["permissions"]}
        for action, role in {
            "库存充足，开始供餐": roles.STOCK, "按缺口采购备料": roles.STOCK,
            "确认备料，开始供餐": roles.STOCK, "送交园内周核验": roles.KITCHEN,
            "按已公示菜单交接": roles.RECEIVER, "送交园外周核验": roles.RECEIVER,
            "办理剩余业务": roles.FINANCE, "送交归档复核": roles.FINANCE,
        }.items():
            self.assertEqual(edges[action]["allowed"], role)
            self.assertEqual(editor[edges[action]["state"]], role)
            self.assertTrue(permissions[role]["write"])
            self.assertFalse(permissions[role].get("submit"))
        for role in (roles.TEACHER, roles.SUPPLIER):
            self.assertNotIn(role, permissions)
            self.assertNotIn(role, {row["allowed"] for row in edges.values()})

    def test_external_meal_is_counted_once_across_dishes_and_delivery_batches(self):
        from datetime import date
        from tongjianyun.canteen_ops.meal_portion_check import portion_totals

        day = date(2026, 11, 23)
        def row(**values):
            return dict(service_date=day, meal_type="午餐", **values)
        menu = [row(planned_portions=30), row(planned_portions=30)]
        def gap(receipts):
            return portion_totals(menu, receipts)[day, "午餐"]
        self.assertTrue(gap([row(portions=10)]))
        self.assertFalse(gap([row(portions=10), row(portions=20)]))
        self.assertTrue(gap([row(portions=31)]))
        menu[0]["reduced_portions"] = 5
        self.assertFalse(gap([row(portions=25)]))
        menu[0]["planned_portions"] = 40
        self.assertTrue(gap([row(portions=25)]))
        self.assertTrue(portion_totals([row()], [row(portions=30)])[day, "午餐"])
