"""Check the redistributable guide snapshot against the bundled food library."""
import unittest
from unittest.mock import patch

from tongjianyun.dish_guide_catalog import REFERENCE_UNITS, _reference_ingredient, load_catalog
from tongjianyun.food_group_catalog import LEAF_PARENTS
from tongjianyun.meal_planning import SLOTS
from tongjianyun.nlc_food_catalog import load_catalog as load_foods
from tongjianyun.standard_recipes import CATEGORIES


class TestDishGuideCatalog(unittest.TestCase):
    def test_all_guide_materials_create_in_standard_leaf_groups(self):
        pack = load_catalog()
        materials = {(line["reference_name"], line["unit"]) for dish in pack["dishes"]
                     for variant in dish["variants"] for line in variant.get("reference_ingredients", [])
                     if line.get("reference_name")}
        groups = pack["reference_groups"]
        self.assertEqual(set(groups), {label for label, _ in materials})
        self.assertFalse(set(groups.values()) - set(LEAF_PARENTS))
        with patch("tongjianyun.dish_guide_catalog.frappe") as db:
            db.db.get_value.return_value = None
            db.db.exists.return_value = True
            for label, unit in sorted(materials):
                with self.subTest(label=label, unit=unit):
                    _reference_ingredient({"reference_name": label, "unit": unit}, groups[label])
                    values = db.get_doc.call_args.kwargs
                    self.assertEqual(values["doctype"], "Item")
                    self.assertEqual(values["item_group"], groups[label])
                    self.assertEqual(values["stock_uom"], REFERENCE_UNITS[unit])
                    self.assertFalse(values["is_purchase_item"])
            self.assertEqual(db.get_doc.call_count, len(materials))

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
