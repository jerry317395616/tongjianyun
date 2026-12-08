"""Check the redistributable guide snapshot against the bundled food library."""
import unittest

from tongjianyun.dish_guide_catalog import load_catalog
from tongjianyun.meal_planning import SLOTS
from tongjianyun.nlc_food_catalog import load_catalog as load_foods
from tongjianyun.standard_recipes import CATEGORIES


class TestDishGuideCatalog(unittest.TestCase):
    def test_standard_dish_defaults_and_source_age_groups(self):
        pack = load_catalog()
        foods = {str(food["id"]) for food in load_foods()["foods"]}
        dishes = pack["dishes"]
        self.assertEqual(pack["ingredient_uom"], "Gram")
        self.assertEqual((len(dishes), len({d["name"] for d in dishes})), (201, 201))
        variants = [v for d in dishes for v in d["variants"]]
        self.assertEqual(len({v["source"] for v in variants}), len(variants))
        recipes = [v for v in variants if "ingredients" in v]
        self.assertEqual(len(recipes), 161)
        self.assertEqual(sum(len(v["ingredients"]) for v in recipes), 448)
        uncovered = [d for d in dishes if not any("ingredients" in v for v in d["variants"])]
        self.assertEqual(len(uncovered), 67)
        drafts = [v for d in uncovered for v in d["variants"]]
        self.assertEqual(len(drafts), 79)
        for variant in drafts:
            lines = variant["reference_ingredients"]
            self.assertTrue(any(line.get("reference_name") for line in lines))
            for line in lines:
                self.assertGreater(line["net"], 0)
                if "reference_name" in line:
                    self.assertIn(line["unit"], ("g", "mL"))
                    self.assertNotIn("gross", line)
                else:
                    self.assertIn(line["food_id"], foods)
                    self.assertGreaterEqual(line["gross"], line["net"])
        self.assertEqual({v["guide_age"] for v in variants}, {"2～3岁", "4～5岁", "6岁"})
        for dish in dishes:
            self.assertEqual(dish["default_age"], "3～6岁")
            self.assertEqual(dish["code"], dish["variants"][0]["source"])
            self.assertIn(dish["category"], CATEGORIES)
            self.assertTrue(set(dish["meals"]).issubset(SLOTS))
        for recipe in recipes:
            self.assertEqual(recipe["age"], "3～6岁")
            for line in recipe["ingredients"]:
                self.assertIn(line["food_id"], foods)
                self.assertGreater(line["net"], 0)
                self.assertGreaterEqual(line["gross"], line["net"])
