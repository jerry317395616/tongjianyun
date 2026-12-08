from copy import deepcopy
import unittest
from tongjianyun import menu_recommendation_engine as engine


class MenuRecommendationTests(unittest.TestCase):
    def test_known_prohibited_ingredient_and_method(self):
        for product, method in [("四季豆", "煮熟"), ("黄花菜（鲜）", ""), ("鱼肉", "刺身")]:
            self.assertIsNone(engine.describe_recipe("测试菜", method, "荤菜", [(product, {"鱼虾蟹贝类"})]))
        self.assertIsNotNone(engine.describe_recipe("香菇菜心", "炒熟", "素菜", [("香菇", {"菌藻类"})]))

    def test_rotation_swap_and_untouched_slots(self):
        recipe = lambda n: dict(item=n, bom="bom-"+n, label=n, protein="", category="主食", parts={"主食"}, slots=["午餐"])
        a, b = recipe("杂粮饭"), recipe("白米饭")
        cfg = engine.default_rule()
        cfg.update(slots=["午餐"], shape={**cfg["shape"], "午餐": {"主食": 1, "荤菜": 0, "素菜": 0, "汤羹": 0}})
        days = ["周一", "周二", "周三"]
        existing = {"周一|午餐": {"menu": a["label"]}, "周三|午餐": {"stopped": True}}
        def lunch(choices=None):
            return [c for c in engine.arrange(cfg, days, set(days), existing, [a, b], choices) if c["slot"]=="午餐"]
        rows = lunch()
        self.assertEqual([r["status"] for r in rows], ["已编排", "可填入", "停餐"])
        part = rows[1]["dishes"][0]
        self.assertEqual(part["selected"]["label"], b["label"])
        self.assertEqual(lunch({part["part"]:a["bom"]})[1]["dishes"][0]["selected"]["label"], a["label"])
        with self.assertRaises(ValueError):
            lunch({part["part"]:"other"})
        cfg["shape"]["午餐"]["主食"]=3
        self.assertEqual(lunch()[1]["status"], "待补充")

    def test_mixed_age_group_matches_the_whole_recipe_range(self):
        self.assertIn("3～6岁", engine.AGES)
        group = engine.canonical_age("3～6岁")
        for label in ("3-6岁", "3岁至6岁", "3 ～ 6 岁"):
            self.assertEqual(engine.canonical_age(label), group)
        for label in ("2～3岁", "4～5岁", "6岁"):
            self.assertNotEqual(engine.canonical_age(label), group)

    def test_shape_validation_and_age_normalisation(self):
        cfg = engine.default_rule()
        self.assertEqual(engine.validate_rule(cfg), cfg)
        invalid = deepcopy(cfg)
        invalid["shape"]["午餐"]["素菜"]=5
        with self.assertRaises(ValueError):
            engine.validate_rule(invalid)
        self.assertEqual(engine.canonical_age("4 ～ 5岁"), engine.canonical_age("4-5岁"))


    def test_supplement_uses_selected_items_without_repeating_them(self):
        rule = engine.default_rule()
        rule["slots"] = ["午餐"]
        rule["shape"]["午餐"].update(荤菜=0, 汤羹=0)
        meal = "2026-12-08|午餐"
        pool = [
            dict(item="RICE", bom="BOM-RICE", label="杂粮饭", category="主食", parts={"主食"},
                 slots=["午餐"], protein=""),
            dict(item="GREENS", bom="BOM-GREENS", label="三色蔬菜", category="素菜", parts={"素菜"},
                 slots=["午餐"], protein="", image="/files/greens.webp"),
        ]
        current = {meal: {"menu": "杂粮饭、另一个名称的菜", "items": ["RICE", "UNKNOWN"]}}
        cells = engine.arrange(rule, ["2026-12-08"], {"2026-12-08"}, current, pool, supplement=meal)
        lunch = next(row for row in cells if row["key"] == meal)
        self.assertEqual(lunch["missing_parts"], {"素菜": 1})
        self.assertEqual(lunch["unclassified"], 1)
        self.assertEqual(lunch["dishes"][0]["selected"]["item"], "GREENS")
        self.assertEqual(lunch["dishes"][0]["selected"]["image"], "/files/greens.webp")
