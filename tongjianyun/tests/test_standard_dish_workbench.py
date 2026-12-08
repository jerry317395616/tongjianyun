from unittest import TestCase
from unittest.mock import Mock, patch

import frappe

from tongjianyun import standard_dish_workbench as workbench


class TestStandardDishWorkbench(TestCase):
    def test_quick_preview_prefers_the_default_published_version(self):
        def version(name, state, default=False):
            return {"name": name, "state": state, "default": default}

        draft = version("draft", workbench.DRAFT)
        pending = version("pending", workbench.PENDING)
        published = version("published", workbench.PUBLISHED)
        default = version("default", workbench.PUBLISHED, default=True)
        self.assertEqual(workbench._quick_version([draft, pending, published, default]), default)
        self.assertEqual(workbench._quick_version([draft, pending, published]), published)
        self.assertEqual(workbench._quick_version([draft, pending]), pending)
        self.assertIsNone(workbench._quick_version([version("inactive", "无在用配方", default=True)]))

    def test_filters_reject_invalid_sort_and_preserve_dish_search(self):
        args = workbench._request({"search": "  菜名%_  ", "state": "pending", "age": "none"})
        self.assertEqual((args.search, args.state, args.age), ("菜名%_", "pending", "none"))
        with self.assertRaisesRegex(frappe.ValidationError, "筛选与排序"):
            workbench._request({"sort": "name desc"})
        with self.assertRaisesRegex(frappe.ValidationError, "筛选条件"):
            workbench._request({"enabled": ["enabled"]})

    def test_server_selection_snapshot_is_scoped_and_exclusions_apply_to_all_pages(self):
        token = "a" * 32
        names = [f"DISH-{i:02}" for i in range(24)]
        entry = {"company":"甲园", "canteen":"甲园食堂", "names":names}
        with (patch.object(workbench, "_scope", return_value=("甲园", [], [])),
              patch.object(frappe.cache, "get_value", return_value=entry) as get):
            self.assertEqual(workbench._selected("甲园", "甲园食堂", None, token, 20, [names[0], names[-1]]),
                             ("甲园", names[21:23], 22, 20))
            get.assert_called_once_with(workbench._key(token))
            with self.assertRaisesRegex(frappe.ValidationError, "批量选择已失效"):
                workbench._selected("甲园", "另一食堂", None, token, 0)
        self.assertIn(frappe.session.user, workbench._key(token))

    def test_item_disable_is_idempotent_and_reads_locked_record(self):
        item = frappe._dict(name="测试菜", disabled=0, check_permission=Mock(), save=Mock(),
                            **{workbench.DISH: 1})
        with patch.object(workbench, "_visible", return_value=item) as read:
            self.assertEqual(workbench._item_action(item.name, "disable"), ("done", ""))
            read.assert_called_once_with("Item", item.name, lock=True)
            item.check_permission.assert_called_once_with("write")
            self.assertEqual(item.disabled, 1)
            self.assertEqual(workbench._item_action(item.name, "disable")[0], "skipped")
            item.save.assert_called_once()

    def test_delete_preserves_menu_references_and_all_existing_recipe_versions(self):
        item = frappe._dict(name="测试菜", check_permission=Mock(), **{workbench.DISH: 1})
        for exists, expected in [([True], "已被周食谱"), ([False, True], "已发布配方"),
                                 ([False, False, True], "关联配方")]:
            with (self.subTest(expected=expected), patch.object(workbench, "_visible", return_value=item),
                  patch.object(frappe.db, "exists", side_effect=exists), patch.object(frappe, "delete_doc") as delete):
                with self.assertRaisesRegex(frappe.ValidationError, expected):
                    workbench._item_action(item.name, "delete")
                delete.assert_not_called()
        with (patch.object(workbench, "_visible", return_value=item),
              patch.object(frappe.db, "exists", return_value=False), patch.object(frappe, "delete_doc") as delete):
            self.assertEqual(workbench._item_action(item.name, "delete"), ("done", ""))
            delete.assert_called_once_with("Item", item.name)
