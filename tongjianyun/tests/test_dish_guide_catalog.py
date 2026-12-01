"""Check the redistributable guide snapshot against the bundled food library."""
import unittest

from tongjianyun.dish_guide_catalog import load_catalog
from tongjianyun.meal_planning import SLOTS
from tongjianyun.nlc_food_catalog import load_catalog as load_foods
from tongjianyun.standard_recipes import CATEGORIES


class TestDishGuideCatalog(unittest.TestCase):
    def test_dishes_and_age_specific_recipes(self):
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
        for dish in dishes:
            self.assertEqual(dish["code"], dish["variants"][0]["source"])
            self.assertIn(dish["category"], CATEGORIES)
            self.assertTrue(set(dish["meals"]).issubset(SLOTS))
        for recipe in recipes:
            self.assertTrue(recipe["age"])
            for line in recipe["ingredients"]:
                self.assertIn(line["food_id"], foods)
                self.assertGreater(line["net"], 0)
                self.assertGreaterEqual(line["gross"], line["net"])
