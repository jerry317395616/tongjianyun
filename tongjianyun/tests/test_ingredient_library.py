import importlib.util
import sys
import unittest
from pathlib import Path
from types import ModuleType, SimpleNamespace
from unittest.mock import Mock, patch


class IngredientLibraryTests(unittest.TestCase):
    def setUp(self):
        item_module = ModuleType("erpnext.stock.doctype.item.item")
        item_module.get_uom_conv_factor = lambda *_: None
        standard_recipes = ModuleType("tongjianyun.standard_recipes")
        standard_recipes.DISH = "dish"
        standard_recipes.MARKER = "recipe"
        self.frappe = ModuleType("frappe")
        self.frappe._ = lambda message: message
        self.frappe.whitelist = lambda **kwargs: lambda fn: fn
        self.frappe.validate_and_sanitize_search_inputs = lambda fn: fn
        self.frappe.has_permission = Mock()
        catalog = ModuleType("tongjianyun.food_group_catalog")
        catalog.available_catalog_leaves = Mock(return_value=())
        catalog.available_supplemental_leaf = Mock(return_value=None)
        with patch.dict(sys.modules, {
            "frappe": self.frappe,
            "erpnext.stock.doctype.item.item": item_module,
            "tongjianyun.standard_recipes": standard_recipes,
            "tongjianyun.food_group_catalog": catalog,
        }):
            spec = importlib.util.spec_from_file_location(
                "ingredient_library_test", Path(__file__).parents[1] / "ingredient_library.py",
            )
            self.library = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(self.library)

    def test_form_code_requires_create_permission_and_missing_code_is_generated_on_insert(self):
        library = self.library

        class Item(SimpleNamespace):
            def get(self, name):
                return getattr(self, name, None)

        code = library.new_ingredient_code()
        self.frappe.has_permission.assert_called_once_with("Item", "create", throw=True)
        self.assertRegex(code, r"^TJY-AUTO-[0-9A-F]{20}$")

        standard = Item(item_code="", **{library.MARKER: 1})
        library.set_ingredient_code(standard)
        self.assertRegex(standard.item_code, r"^TJY-AUTO-[0-9A-F]{20}$")
        self.assertNotEqual(standard.item_code, code)
        library.set_ingredient_code(standard)
        standard.item_code = "EXISTING-22"
        library.set_ingredient_code(standard)
        self.assertEqual(standard.item_code, "EXISTING-22")

        ordinary = Item(item_code="")
        library.set_ingredient_code(ordinary)
        self.assertEqual(ordinary.item_code, "")

    def test_new_ingredient_name_must_be_filled_separately_from_its_code(self):
        library = self.library
        self.frappe.throw = Mock(side_effect=ValueError)
        code = "TJY-AUTO-" + "B" * 20

        class Item(SimpleNamespace):
            def get(self, field):
                return getattr(self, field, None)

            def set(self, field, value):
                setattr(self, field, value)

            def is_new(self):
                return True

        doc = Item(item_code=code, item_name=code, is_fixed_asset=False, item_group="蔬菜",
                   **{library.MARKER: 1})
        for name in ("", " ", code):
            with self.subTest(name=name), self.assertRaises(ValueError):
                doc.item_name = name
                library.validate_ingredient(doc)
        doc.item_name = " 胡萝卜 "
        doc.item_group = "根菜类"
        library.available_catalog_leaves.return_value = ("根菜类",)
        library.validate_ingredient(doc)
        self.assertEqual(doc.item_name, "胡萝卜")
        self.assertEqual(doc.item_code, code)

        for group in ("蔬菜类及制品", "蔬菜", "食谱样例食材", "Products", "Fee Component"):
            doc.item_group = group
            with self.subTest(group=group), self.assertRaises(ValueError):
                library.validate_ingredient(doc)

    def test_unchanged_legacy_item_can_be_edited_but_not_newly_marked_in_legacy_group(self):
        library = self.library
        self.frappe.throw = Mock(side_effect=ValueError)
        fields = {library.MARKER: 1}
        doc = SimpleNamespace(get=fields.get, set=fields.__setitem__, item_name="大米",
                              is_fixed_asset=False, is_new=lambda: False, item_group="粮油及主食",
                              has_value_changed=lambda key: False)
        library.validate_ingredient(doc)
        doc.has_value_changed = lambda key: key == library.MARKER
        with self.assertRaises(ValueError):
            library.validate_ingredient(doc)

    def test_only_standard_ingredients_default_to_purchase_and_explicit_policies_survive(self):
        library = self.library
        library.available_catalog_leaves.return_value = ("稻米",)
        for standard, policy, expected in (
            (1, None, "采购"), (1, "", "采购"), (1, "厨房用水", "厨房用水"), (0, None, None),
        ):
            with self.subTest(standard=standard, policy=policy):
                fields = {library.MARKER: standard, library.PROCUREMENT_POLICY: policy}
                doc = SimpleNamespace(get=fields.get, set=fields.__setitem__, item_name="大米",
                                      is_fixed_asset=False, is_new=lambda: True, item_code="RICE", item_group="稻米")
                library.validate_ingredient(doc)
                self.assertEqual(fields[library.PROCUREMENT_POLICY], expected)

    def test_recipe_enrollment_fills_only_missing_policies_for_enrolled_items(self):
        library = self.library
        self.frappe.get_all = Mock(return_value=["RICE"])
        self.frappe.db = Mock()
        self.assertEqual(library.enroll_items(["RICE"]), 1)
        self.assertEqual(self.frappe.get_all.call_args.kwargs["or_filters"], [
            [library.REFERENCE_FIELD, "is", "not set"], [library.REFERENCE_FIELD, "not like", "tjy-guide:%"],
        ])
        self.frappe.db.set_value.assert_called_with(
            "Item", {library.MARKER: 1, library.PROCUREMENT_POLICY: ["is", "not set"],
                     "name": ["in", ["RICE"]]}, library.PROCUREMENT_POLICY, "采购", update_modified=False,
        )

    def test_catalog_only_offers_installed_standard_leaves(self):
        library = self.library
        self.assertNotIn("根菜类", library.ingredient_groups())
        supplemental = "未分亚类（官网其它）"
        self.assertNotIn(supplemental, library.ingredient_groups())
        library.available_supplemental_leaf.return_value = supplemental
        library.available_catalog_leaves.return_value = ("根菜类",)
        self.frappe.get_list = Mock(return_value=[("根菜类", "蔬菜类及制品")])
        self.assertEqual(library.ingredient_group_query("Item Group", "蔬菜", "name", 5, 10),
                         [("根菜类", "蔬菜类及制品")])
        options = self.frappe.get_list.call_args.kwargs
        self.assertEqual(options["filters"]["is_group"], 0)
        groups = set(options["filters"]["name"][1])
        self.assertEqual(groups, {"根菜类", supplemental})
        self.assertEqual((options["limit_start"], options["limit_page_length"]), (5, 10))

    def test_conversion_uses_explicit_package_factor_and_native_mass_factor(self):
        library = self.library
        item = dict(name="X", stock_uom="Kg", variant_of="XT")
        generic = lambda unit, stock: {"g": .001, "箱": 1}.get(unit)
        self.assertEqual(library.configured_conversion(item, "Kg", {}, generic), 1)
        self.assertEqual(library.configured_conversion(item, "g", {}, generic), .001)
        self.assertEqual(library.configured_conversion(item, "箱", {}, generic), 0)
        self.assertEqual(library.configured_conversion(item, "箱", {("XT", "箱"): 8}, generic), 8)
        self.assertEqual(library.configured_conversion(item, "g", {("X", "g"): 0}, generic), 0)

    def test_alias_normalization_deduplicates_variants(self):
        library = self.library
        aliases = library.aliases_for("马铃薯\n Pot ato \nＰＯＴＡＴＯ")
        self.assertEqual(aliases, {"马铃薯": "马铃薯", "potato": "Pot ato"})
