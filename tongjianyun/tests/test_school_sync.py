"""Synthetic education directory cases. No external calls or saved documents."""

from unittest import TestCase
from unittest.mock import patch

import frappe

from tongjianyun.tongjianyun_integrations import class_matching as match
from tongjianyun.tongjianyun_integrations import education as edu
from tongjianyun.tongjianyun_integrations import school_sync as ss


def classroom(name="小一班"):
    return dict(name=name, grade="小班", path="甲园 / 小班", staff={"u": dict(name="甲老师", adviser=True)})


class EducationTest(TestCase):
    @patch.object(edu, "sleep")
    @patch.object(edu.dt, "_post")
    def test_separate_tree_with_pagination(self, post, sleep):
        post.side_effect = [
            "token",
            dict(details=[dict(dept_id=5, dept_type="grade", name="中班")], has_more=False),
            dict(details=[dict(dept_id=6, dept_type="class", name="一班")], super_id=5, has_more=True),
            dict(details=[dict(dept_id=7, dept_type="class", name="二班")], super_id=5, has_more=False),
            dict(
                details=[
                    dict(
                        userid="u",
                        name="甲老师",
                        class_id=6,
                        role="teacher",
                        mobile="removed",
                        feature='{"is_adviser":1}',
                    )
                ],
                has_more=False,
            ),
        ]
        api = edu.SchoolClient("app", "secret", "1")
        self.assertEqual(api.classes()["7"]["grade"], "中班")
        self.assertEqual(api.members("6", "teacher"), {"u": dict(name="甲老师", adviser=True)})
        self.assertEqual(post.call_args_list[3].args[1]["page_no"], 2)

    @patch.object(edu, "sleep")
    @patch.object(edu.dt, "_post")
    def test_reject_invalid_scope_wrong_class_and_loop(self, post, sleep):
        post.side_effect = [
            "token",
            dict(details=[dict(class_id=8)], has_more=False),
            dict(details=[dict(dept_id=5, dept_type="grade", name="中班")] * 2, has_more=False),
            dict(details=[], has_more=True),
        ]
        api = edu.SchoolClient("app", "secret", "3")
        with self.assertRaises(edu.dt.DirectoryError):
            api.check_school("园")
        with self.assertRaises(edu.dt.DirectoryError):
            api.members("3", "student")
        with self.assertRaises(edu.dt.DirectoryError):
            api.classes()
        with self.assertRaises(edu.dt.DirectoryError):
            api.classes()

    def test_stable_id_and_name_conflicts(self):
        local = {"小一班 · 甲园": "1"}
        source = {"1": classroom("小班1班")}
        rows = match.class_rows("甲园", source, {}, local, {})
        self.assertEqual(rows[0]["target"], "小一班 · 甲园")
        self.assertFalse(rows[0]["teachers"][0]["matched"])
        source["2"] = classroom("小一班")
        self.assertTrue(all(r["status"] == "待核对" for r in match.class_rows("甲园", source, {}, local, {})))
        old = dict(name="其他班", path="小班", grade="小班", target="小一班 · 甲园", teachers={})
        results = match.class_rows("甲园", source, {"1": old, "3": old}, local, {})
        self.assertEqual(results[0]["status"], "名称或年级变更")
        self.assertTrue(results[-1]["missing"])

    def test_teacher_suggestion_needs_same_identifier_name_and_active_class(self):
        links = {k: dict(teachers=classroom()["staff"], target=k) for k in ("甲", "乙", "丙")}
        self.assertEqual(match.suggestions(links, {"u": dict(name="另一个人")}, ["甲"]), {})
        self.assertEqual(match.suggestions(links, {"x": dict(name="甲老师")}, ["甲"]), {})
        self.assertEqual(
            match.suggestions(links, {"u": dict(name="甲老师")}, ["甲", "乙"]), {"u": ["乙", "甲"]}
        )

    def test_existing_class_and_cross_scope_rejections(self):
        ctx = frappe._dict(links={}, local={"小一班": "v"}, people={})
        source = dict(classes={"1": classroom(), "2": classroom()})
        with patch.object(ss.batches, "ensure_install_class") as insert:
            ss._save_classes(ctx, source, {"1": "link:小一班"})
            with self.assertRaises(frappe.ValidationError):
                ss._save_classes(ctx, source, {"2": "link:小一班"})
            with self.assertRaises(frappe.ValidationError):
                ss._save_classes(ctx, source, {"2": "link:乙园"})
            ss._save_classes(ctx, source, {"1": "detach"})
            self.assertEqual(ctx.links, {})
            insert.assert_not_called()

    @patch.object(ss, "_roster")
    def test_student_identity_and_manual_graduation(self, roster):
        roster.return_value = {
            "S": frappe._dict(name="S", student_name="小甲", batch="中一班", enabled=1, meal_only=1)
        }
        ctx = frappe._dict(config={}, chosen={"target": "小一班"})
        source = dict(students={"u": {"name": "小甲"}})
        rows, _ = ss._students(ctx, source)
        self.assertFalse(rows[0]["choices"])
        ctx.config["students"] = {"u": "S"}
        self.assertIn("move", ss._students(ctx, source)[0][0]["choices"])
        ctx.chosen["target"] = "中一班"
        rows, _ = ss._students(ctx, source)
        self.assertEqual(rows[0]["status"], "已关联")
        with self.assertRaises(frappe.ValidationError):
            ss._picks(rows, "students", {rows[0]["key"]: "graduate"})
        rows, _ = ss._students(ctx, dict(students={}))
        self.assertIn("graduate", rows[0]["choices"])

    @patch.object(ss, "_roster", return_value={})
    def test_unlinked_child_never_creates_guardian(self, roster):
        ctx = frappe._dict(config={}, chosen={"target": "小一班"})
        rows, _ = ss._families(
            ctx, dict(students={}, relations=[dict(name="家长", parent="p", child="s", relation="爸爸")])
        )
        self.assertFalse(rows[0]["choices"])
        self.assertEqual(rows[0]["status"], "先关联学生")

    @patch.object(ss, "_progress", return_value={})
    @patch.object(ss, "_propose_names")
    @patch.object(ss, "_context")
    @patch.object(ss, "_fetch")
    @patch.object(ss, "_save_classes")
    def test_revalidation_before_writes(self, save, fetch, context, propose, progress):
        context.return_value = frappe._dict(
            company="园",
            row=frappe._dict(revision="v"),
            period={},
            group="",
            mode="classes",
            local={},
            people={},
            links={},
            year="2026",
            years={},
        )
        fetch.return_value = dict(classes={"1": classroom()})
        with self.assertRaises(frappe.ValidationError):
            ss.apply("园", "v", "2026", "classes", "outdated", {"1": "new"}, "园")
        save.assert_not_called()
        with patch.object(ss.dd, "_guard", side_effect=frappe.PermissionError):
            with self.assertRaises(frappe.PermissionError):
                ss._guard("乙园", "families")

    def test_standard_names_preserve_custom_names(self):
        for raw, grade, standard in [
            ("中班2班", "", "中二班"),
            ("１１班", "大班", "大十一班"),
            ("小班20班", "", "小二十班"),
            ("学前班4班", "", "学前四班"),
            ("向日葵班", "小班", "向日葵班"),
        ]:
            self.assertEqual(match.standard_name(raw, grade), standard)
            self.assertEqual(match.standard_name(standard), standard)

    @patch.object(frappe, "get_all")
    def test_preview_uses_available_school_name_and_only_renames_local_meal_classes(self, existing):
        existing.return_value = [frappe._dict(name="中二班", batch_name="中二班")]
        ctx = frappe._dict(company="甲园", meal_classes={"中班3班"})
        rows = [
            dict(key="2", name="中班2班", grade="中班", status="待新增"),
            dict(key="3", name="中班3班", grade="中班", status="已关联", old="中班3班"),
            dict(key="4", name="中班4班", grade="中班", status="已关联", old="中班4班"),
        ]
        ss._propose_names(ctx, rows)
        self.assertEqual(rows[0]["standard"], "中二班 · 甲园")
        self.assertEqual(rows[0]["original"], "中班2班")
        self.assertEqual(rows[1]["rename"], "中三班")
        self.assertNotIn("rename", rows[2])

    @patch.object(ss, "_roster")
    def test_multiclass_move_not_graduation_and_duplicates_need_review(self, roster):
        roster.return_value = {
            "S": frappe._dict(name="S", student_name="小甲", enabled=1, meal_only=1, batch="小一班")
        }
        ctx = frappe._dict(
            mode="students",
            config={"students": {"u": "S"}},
            links={"1": {"target": "小一班"}, "2": {"target": "小二班"}},
        )
        sources = {
            "1": {"students": {"a": {"name": "同名"}}},
            "2": {"students": {"u": {"name": "小甲"}, "b": {"name": "同名"}}},
        }
        rows, _ = ss._multi_rows(ctx, sources)
        self.assertEqual([r["status"] for r in rows], ["跨班重复待核对", "待转班", "跨班重复待核对"])
        self.assertEqual(rows[1]["key"], "2:" + ss.digest("u"))
        self.assertIn("move", rows[1]["choices"])
        self.assertFalse(rows[0]["choices"] or rows[2]["choices"])
        sources["1"]["students"]["u"] = {"name": "小甲"}
        repeated, _ = ss._multi_rows(ctx, sources)
        self.assertFalse(any(r["choices"] for r in repeated))
