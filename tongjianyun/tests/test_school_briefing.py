"""Offline checks of the desk response and the exact Flow projection."""
import sys
from datetime import date, timedelta
from importlib.util import module_from_spec, spec_from_file_location
from pathlib import Path
from types import SimpleNamespace as NS
from unittest import TestCase
from unittest.mock import Mock, patch


class Row(dict):
    __getattr__ = dict.get


DAY = date(2026, 12, 12)
FEEDBACK = "Tongjianyun Meal Class Feedback"
CREDENTIAL = "Tongjianyun Canteen Credential"
BATCH = "custom_student_batch"


def load(path):
    spec = spec_from_file_location(path, Path(__file__).parents[1] / (path + ".py"))
    module = module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def pupil(name, batch="batch-local", **kwargs):
    return Row(name=name, custom_student_batch=batch, enabled=1, docstatus=0, **kwargs)


class SchoolBriefingTests(TestCase):
    def setUp(self):
        self.denied = set()
        self.site = Row(company="company-local", name="canteen-local")
        self.rows = {
            "Student Batch Name": [Row(name="batch-local", batch_name="海星班", start_date=DAY),
                                   Row(name="b2", batch_name="彩虹班", end_date=DAY),
                                   Row(name="b3", batch_name="已结束班", end_date=DAY - timedelta(days=1))],
            "Student": [pupil("child1", joining_date=DAY), pupil("child2"), pupil("child3", "b2"),
                        pupil("child4", date_of_leaving=DAY), pupil("child5", alumni=1),
                        pupil("child6", joining_date=DAY + timedelta(days=1), date_of_leaving=DAY)],
            "Student Attendance": [Row(student="child1", student_batch="batch-local", status="Present"),
                                   Row(student="child1", student_batch="batch-local", status="Present"),
                                   Row(student="child2", student_batch="batch-local", status="Absent"),
                                   Row(student="child3", student_batch="batch-local", status="Present")],
            FEEDBACK: [Row(name="feedback-local", student_group="batch-local", meal_type="午餐", docstatus=1, attendance=2),
                       Row(name="supper", student_group="batch-local", meal_type="晚餐", docstatus=1, attendance=1),
                       Row(name="draft", student_group="b2", meal_type="早点", docstatus=0, attendance=120)],
            "Employee": [Row(name="staff1", designation=None), Row(name="staff2", designation="secret-role")],
            "Attendance": [Row(employee="staff1", status="Present"), Row(employee="staff1", status="Half Day")],
            CREDENTIAL: [Row(name="certificate-local")],
        }

        def visible(dt, filters, fields=("name",)):
            self.assertNotIn(dt, self.denied)
            if dt == "Student Attendance" and filters["docstatus"] == 0:
                self.assertEqual(filters["date"], DAY)
                self.assertEqual(set(filters["student"][1]), {"child1", "child2", "child3"})
                return self.drafts
            if dt in ("Student Batch Name", "Employee", "Attendance", FEEDBACK, CREDENTIAL):
                self.assertEqual(filters["company"], self.site.company)
            if dt in (FEEDBACK, CREDENTIAL):
                self.assertEqual(filters["canteen"], self.site.name)
            if dt in ("Student Attendance", "Attendance"):
                self.assertEqual(filters["docstatus"], 1)
            if dt == "Student":
                self.assertNotIn("b3", filters[BATCH][1])
            if dt == "Student Attendance":
                self.assertEqual(filters["student"][1], ["child1", "child2", "child3"])
                self.assertEqual(filters["date"], DAY)
            if dt == FEEDBACK:
                self.assertEqual(filters["service_date"], DAY)
                self.assertEqual(filters["student_group"][1], ["batch-local", "b2"])
            return self.rows[dt]

        self.drafts = []
        self.get_all = Mock()
        self.off_day = Mock(return_value=False)
        f = NS(ValidationError=ValueError, db=Mock(), get_all=self.get_all, has_permission=lambda dt, action, doc=None:
               dt not in self.denied and doc not in self.denied)
        self.visible = Mock(side_effect=visible)
        c = Mock(CREDENTIAL=CREDENTIAL)
        c.require = lambda ok, msg: self.assertTrue(ok)
        ops = NS(common=c, home_tasks=NS(visible=self.visible, form=lambda dt, name, label: dict(doctype=dt, name=name)),
                 service_flow=Mock(), meal_operations=NS(FEEDBACK=FEEDBACK), reports=NS(),
                 term_schedule=NS(off_service_day=self.off_day))
        app = NS(business_roles=NS())
        modules = {"frappe": f, "frappe.utils": NS(getdate=lambda d=None: d or DAY, flt=float, now_datetime=None),
                   "tongjianyun": app, "tongjianyun.canteen_ops": ops,
                   "tongjianyun.meal_kitchen": NS(SLOTS=("早餐", "早点", "午餐", "午点", "晚餐")),
                   "tongjianyun.education_meal_classes": NS(MEAL_ONLY="custom_tjy_meal_only_class")}
        self.enterContext(patch.dict(sys.modules, modules))
        app.meal_population = load("meal_population")
        ops.school_briefing = load("canteen_ops/school_briefing")
        self.brief = load("canteen_ops/briefing")

    def run_board(self, day=DAY):
        board = self.brief.Brief(self.site, "school", day)
        board.school()
        return board

    def test_class_summary_excludes_hr_even_with_employee_read_access(self):
        self.site["class_only"] = True
        ops = sys.modules["tongjianyun.canteen_ops"]
        with patch.object(ops, "class_desk", NS(classes=lambda *args: []), create=True):
            board = self.run_board()
        self.assertEqual(board.facts["适用班级"], 0)
        self.assertNotIn("当前在职教职工", board.facts)
        self.assertNotIn("当前在职中当日有考勤人数", board.facts)

    def test_only_visible_and_matching_records_count_and_no_identities_leave(self):
        board = self.run_board()
        self.assertEqual(board.facts["当日可见在册学生"], 3)
        self.assertEqual(board.facts["入离园日期倒置未计入"], 1)
        self.assertEqual(board.facts["点名出勤"], 1)
        self.assertEqual(board.facts["点名缺勤"], 1)
        self.assertEqual(board.facts["学生考勤缺失或待核对"], 1)
        self.assertEqual(board.facts["反馈就餐人次"], 3)
        self.assertEqual(board.facts["就餐与出勤人数不同的班餐次"], 1)
        self.assertEqual(board.facts["当前在职中当日有考勤人数"], 1)
        self.assertEqual(board.facts["在职未填岗位"], 1)
        self.assertIn("较出勤 +1", str(board.lines))
        self.assertIn("feedback-local", str(board.sources))
        self.assertNotIn("已结束班", str(board.lines))
        for private in ("child", "staff1", "secret-role"):
            self.assertNotIn(private, str((board.sources, board.lines, board.facts)))
        prompt = self.brief.prompt(vars(board))
        for private in ("local", "海星班", "彩虹班", "child", "staff1", "secret-role"):
            self.assertNotIn(private, prompt)
        self.assertTrue(all(type(n) is int for n in board.facts.values()))

    def test_optional_access_is_never_required_or_bypassed(self):
        self.denied.update({"Student Attendance", "Employee", "Attendance", "feedback-local"})
        board = self.run_board()
        self.assertEqual(board.facts["反馈就餐人次"], 3)
        self.assertNotIn("当前在职教职工", board.facts)
        self.assertNotIn("点名出勤", board.facts)
        self.assertNotIn("考勤可比班餐次", board.facts)
        self.assertIn("无学生考勤读取权限", str(board.lines))
        self.assertNotIn("feedback-local", str(board.sources))
        self.assertTrue(all(r["doctype"] not in self.denied for r in board.sources))

    def test_conflicting_roll_call_and_only_draft_are_unknown(self):
        self.rows["Student Attendance"].append(Row(student="child1", student_batch="batch-local", status="Absent"))
        self.rows[FEEDBACK] = self.rows[FEEDBACK][-1:]
        board = self.run_board()
        self.assertEqual(board.facts["学生考勤缺失或待核对"], 2)
        self.assertEqual(board.facts["点名缺勤"], 1)
        self.assertEqual(board.facts["班级反馈草稿"], 1)
        self.assertNotIn("反馈就餐人次", board.facts)
        self.assertNotIn("考勤可比班餐次", board.facts)

    def test_no_active_classes_does_not_query_unscoped_rows(self):
        self.rows["Student Batch Name"] = []
        board = self.run_board()
        self.assertEqual(board.facts["适用班级"], 0)
        self.assertNotIn("当日可见在册学生", board.facts)
        self.assertFalse({"Student", "Student Attendance", FEEDBACK} & {call.args[0] for call in self.visible.call_args_list})

    def test_missing_attendance_cannot_be_interpreted_as_zero_present(self):
        self.rows["Student Attendance"] = []
        self.denied.update({FEEDBACK, CREDENTIAL, "Attendance"})
        board = self.run_board()
        self.assertNotIn("点名出勤", board.facts)
        self.assertNotIn("出勤 0 人", str(board.lines))
        self.assertNotIn("反馈就餐人次", board.facts)
        self.assertIn("考勤待核", str(board.lines))
        self.assertTrue(all(r["doctype"] not in self.denied for r in board.sources))

    def test_future_roster_has_no_recorded_meals_or_attendance(self):
        board = self.run_board(DAY + timedelta(days=1))
        self.assertIn("预计在册", str(board.lines))
        self.assertFalse({"Student Attendance", "Attendance", FEEDBACK} & {call.args[0] for call in self.visible.call_args_list})
        self.off_day.assert_not_called()

    def test_no_service_day_does_not_flag_meal_only_classes_but_keeps_staff_checks(self):
        self.off_day.return_value = True
        self.rows["Student Attendance"] = []
        self.rows[FEEDBACK] = []
        self.get_all.side_effect = [["batch-local", "b2"], []]
        board = self.run_board()
        self.off_day.assert_called_once_with(self.site, DAY)
        filters = self.get_all.call_args_list[0].kwargs["filters"]
        self.assertEqual(filters["company"], self.site.company)
        self.assertEqual(filters["name"], ["in", ["batch-local", "b2"]])
        self.assertEqual(filters["custom_tjy_meal_only_class"], 1)
        self.assertEqual(board.facts["无供餐免点名班级"], 2)
        self.assertEqual(board.facts["本食堂从业人员30天内到期证照"], 1)
        self.assertNotIn("未见已提交反馈的班级", board.facts)
        self.assertNotIn("学生考勤缺失或待核对", board.facts)
        self.assertNotIn("考勤待核", str(board.lines))
        self.assertNotIn("未见可统计", str(board.lines))
        self.assertTrue(all(type(n) is int for n in board.facts.values()))

    def test_existing_attendance_and_feedback_are_never_discarded_on_days_without_meals(self):
        self.off_day.return_value = True
        self.get_all.side_effect = [["batch-local", "b2"], []]
        self.rows["Student Attendance"] = self.rows["Student Attendance"][:1]
        board = self.run_board()
        self.assertEqual(board.facts["点名出勤"], 1)
        self.assertEqual(board.facts["学生考勤缺失或待核对"], 1)
        self.assertEqual(board.facts["反馈就餐人次"], 3)
        self.assertEqual(board.facts["班级反馈草稿"], 1)
        self.assertIn(dict(doctype=FEEDBACK, name="draft"), board.sources)

    def test_course_class_schedule_or_draft_keeps_attendance_check(self):
        self.off_day.return_value = True
        self.rows["Student Attendance"] = []
        self.rows[FEEDBACK] = []
        for meal_only, scheduled, drafts in (
            (["b2"], [], []),
            (["b2", "batch-local"], ["batch-local"], []),
            (["b2", "batch-local"], [], [Row(student_batch="batch-local")]),
        ):
            self.get_all.side_effect = [meal_only, scheduled]
            self.drafts = drafts
            board = self.run_board()
            self.assertEqual(board.facts["学生考勤缺失或待核对"], 2)
            self.assertEqual(board.facts["无供餐免点名班级"], 1)
            self.assertNotIn("点名出勤", board.facts)
