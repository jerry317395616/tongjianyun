import unittest
from unittest.mock import patch

import frappe

from tongjianyun import dish_review
from tongjianyun.standard_recipes import DISH, DRAFT, MARKER, PENDING, STATE


class TestBulkRecipeReview(unittest.TestCase):
    def setUp(self):
        self.item = frappe._dict(name="菜品一", disabled=0, is_purchase_item=0)
        self.item[DISH] = 1
        self.bom = frappe._dict(name="配方二", item=self.item.name, company="甲园", modified="v2", docstatus=0)
        self.bom.update({MARKER: 1, STATE: DRAFT, "check_permission": lambda action: None})
        self.choice = dict(name=self.bom.name, dish=self.item.name, modified=self.bom.modified)

    def run_choice(self, **changes):
        with patch.object(dish_review, "_visible", side_effect=[self.item, self.bom]):
            return dish_review._submit_one("甲园", self.choice | changes)

    def test_only_chosen_version_enters_the_existing_review_transition(self):
        with patch.object(dish_review, "set_review_pending") as transition:
            self.assertEqual(self.run_choice(), ("submitted", ""))
            transition.assert_called_once_with(self.bom.name, 1)

    def test_new_edit_pending_and_other_company_are_not_submitted(self):
        with patch.object(dish_review, "set_review_pending") as transition:
            self.assertEqual(self.run_choice(modified="v1")[0], "failed")
            self.bom[STATE] = PENDING
            self.assertEqual(self.run_choice()[0], "skipped")
            self.bom.company = "乙园"
            self.assertEqual(self.run_choice()[0], "failed")
            transition.assert_not_called()
