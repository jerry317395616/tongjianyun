import json
from pathlib import Path
import unittest
from unittest.mock import MagicMock, patch

from tongjianyun import recipe_publication as publication
from tongjianyun.business_roles import ADMIN_ROLES
from tongjianyun.standard_recipes import APPROVERS, DISH, MARKER, CATEGORY, PENDING, STATE, _authorized_publication


class TestRecipePublication(unittest.TestCase):
    def setUp(self):
        self.item = MagicMock(name="dish", disabled=0, is_purchase_item=0, modified="item-v1")
        self.item.name = "dish"
        self.item.get.side_effect = {DISH: 1}.get
        self.bom = MagicMock(company="甲园", item="dish", docstatus=0, modified="recipe-v1", is_active=1)
        self.bom.get.side_effect = {MARKER: 1, STATE: PENDING, CATEGORY: "素菜"}.get
        self.choice = dict(name="recipe", dish="dish", modified="recipe-v1",
                           dish_signature=publication._dish_signature(self.item))

    def publish(self, scoped=True, **changes):
        with patch.object(publication, "frappe") as api:
            api.get_doc.side_effect = [self.item, self.bom]
            return publication._publish_one("甲园", self.choice | changes, scoped)

    def test_review_page_exports_current_reviewer_roles(self):
        folder = Path(__file__).resolve().parents[1] / "tongjianyun" / "page" / "dish_recipe_review"
        page = json.loads((folder / "dish_recipe_review.json").read_text(encoding="utf-8"))
        self.assertEqual({entry["role"] for entry in page["roles"]}, APPROVERS.union(ADMIN_ROLES))
        self.assertTrue((folder / "dish_recipe_review.js").is_file())

    def test_business_admin_with_native_roles_still_requires_explicit_schools(self):
        with (patch.object(publication, "frappe") as api,
              patch.object(publication, "is_business_admin", return_value=True),
              patch.object(publication, "allowed_companies") as allowed):
            api.get_roles.return_value = ["园务负责人"]
            api.has_permission.return_value = True
            allowed.return_value = set()
            self.assertEqual(publication._access(), ([], set()))
            api.get_list.assert_not_called()
            allowed.return_value = {"甲园"}
            api.get_list.return_value = ["甲园"]
            self.assertEqual(publication._access(), (["甲园"], {"甲园"}))
            self.assertEqual(api.get_list.call_args.kwargs["filters"]["name"], ["in", ["甲园"]])

    def test_scoped_permission_is_limited_to_stored_recipe_during_submit(self):
        self.bom.submit.side_effect = lambda: self.assertIs(_authorized_publication.get(), self.bom)
        self.assertEqual(self.publish()[0], "published")
        self.assertIsNone(_authorized_publication.get())
        self.bom.submit.assert_called_once()

    def test_sibling_publication_can_change_the_default_without_invalidating_review(self):
        self.item.modified = "item-v2"
        self.item.default_bom = "published-sibling"
        self.assertEqual(self.publish()[0], "published")

    def test_native_reviewer_retains_native_permissions(self):
        self.assertEqual(self.publish(scoped=False)[0], "published")
        self.bom.check_permission.assert_any_call("submit")
        self.bom.submit.assert_called_once()

    def test_stale_recipe_and_changed_dish_and_wrong_company_do_not_publish(self):
        self.assertEqual(self.publish(modified="stale")[0], "failed")
        self.assertEqual(self.publish(dish_signature="stale")[0], "failed")
        self.bom.company = "乙园"
        self.assertEqual(self.publish()[0], "failed")
        self.bom.submit.assert_not_called()

    def test_repeat_and_withdrawn_recipe(self):
        self.bom.docstatus = 1
        self.assertEqual(self.publish()[0], "skipped")
        self.bom.docstatus = 0
        self.bom.get.side_effect = {MARKER: 1, STATE: "草稿"}.get
        self.assertEqual(self.publish()[0], "failed")
        self.bom.submit.assert_not_called()
