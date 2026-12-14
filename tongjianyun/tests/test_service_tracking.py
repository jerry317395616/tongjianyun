"""Offline tests for evidence and permission boundaries in the weekly tracker."""
from datetime import date
from importlib.util import module_from_spec, spec_from_file_location
from pathlib import Path
import sys
from types import SimpleNamespace as NS
from unittest import TestCase
from unittest.mock import Mock, patch


class Row(dict):
    __getattr__ = dict.get


def names(fields):
    return NS(**{name:name for name in fields.split()})


class ServiceTrackingTests(TestCase):
    def setUp(self):
        c = names("TERM TASK WEEK DAY SAMPLE COMPANION FINDING DELIVERY RECEIVING STATEMENT VOUCHER")
        ops = names("PUBLIC DELIVERY HANDOVER FEEDBACK SAFETY OPINION")
        ops.DELIVERY = "EXTERNAL"
        ops.permission_query = lambda dt: None
        assigned = names("DIRECTOR HEALTH SAFETY BUYER RECEIVER STOCK KITCHEN TEACHER FINANCE SUPPLIER")
        assigned.CORE_ROLES = tuple(vars(assigned))
        assigned.DUTIES = {key: key for key in assigned.CORE_ROLES}
        self.tasks = NS(visible=Mock(return_value=[]))
        self.denied = {"private", "private-user"}
        self.permitted = Mock(return_value=["task_kind","assigned_to","confirmed_at","due_date"])
        frappe = NS(whitelist=lambda **kw: lambda f:f, session=NS(user="me"), _dict=Row,
                    get_meta=lambda dt:NS(is_submittable=True),
                    has_permission=lambda dt, perm, doc=None:doc not in self.denied)
        self.names = Mock(return_value={"User":{"staff":"林老师","private-user":"不可读人名"}})
        modules = {
            "frappe":frappe, "frappe.model":NS(get_permitted_fields=self.permitted),
            "frappe.utils":NS(getdate=lambda d=None:d, flt=float, escape_html=str),
            "tongjianyun":NS(business_roles=assigned),
            "tongjianyun.business_admin": NS(can_manage=None, is_business_admin=None),
            "tongjianyun.canteen_ops":NS(common=c,home_tasks=self.tasks,meal_operations=ops),
            "tongjianyun.canteen_ops.finance":NS(STATEMENT_ITEM="SI"),
            "tongjianyun.canteen_ops.service_calendar":NS(effective_dates=None,confirmed_suspension_dates=None,online_dates=None),
            "tongjianyun.canteen_ops.task_menus":NS(WeekMenus=None),
            "tongjianyun.canteen_ops.term_projects":NS(_covered_by_stock=lambda snapshot:False),
            "tongjianyun.canteen_ops.desk_labels":NS(lookup_labels=self.names),
        }
        self.enterContext(patch.dict(sys.modules,modules))
        path = Path(__file__).parents[1]/"canteen_ops"/"service_flow.py"
        spec = spec_from_file_location("service_tracker_test",path)
        self.flow = module_from_spec(spec)
        spec.loader.exec_module(self.flow)

    def track(self, title, rows, types=(), milestones=None, external=False):
        step = self.flow.stage(title,"经办岗位","核对原单",rows,*types)
        self.flow._track_steps([step], rows,"2026-12-14",milestones or {},external=external)
        return step

    def test_readable_opt_in_keeps_common_queries_small_and_denies_hidden_tasks(self):
        task = Row(name="visible",docstatus=0,task_kind="编排周食谱",assigned_to="private-user",due_date="2026-12-10")
        hidden = Row(name="private",docstatus=1,task_kind="食谱审核",assigned_to="other")
        self.tasks.visible.return_value=[task,hidden]
        links = {"TASK":["visible","private"]}
        self.assertEqual(self.flow.readable(links)["TASK"], [task])
        self.permitted.assert_not_called()
        self.assertNotIn("confirmed_at", self.tasks.visible.call_args.args[2])
        visible = self.flow.readable(links,tracking=True)
        self.assertIn("confirmed_at",self.tasks.visible.call_args.args[2])
        step = self.track("编排周食谱",visible)
        self.assertNotIn("private", str(step))
        self.assertNotIn("不可读人名",str(step))
        self.assertEqual(step["tracking"]["people"],[])
        self.assertTrue(step["tracking"]["overdue"])
        self.assertEqual(step["tracking"]["focus"],"visible")
        self.names.assert_called_once_with({"User":{"private-user"}})

    def test_never_treat_modified_or_draft_confirmation_as_actual(self):
        row = Row(name="plan",task_kind="食谱审核",assigned_to="staff",docstatus=0,
                  due_date=date(2026,12,10),modified="2026-12-12 08:00",confirmed_at="2026-12-11 10:02:00")
        step = self.track("审核食谱与公示",{"TASK":[row]})
        t = step["tracking"]
        self.assertEqual(t["planned"],"2026-12-10")
        self.assertEqual(t["people"],["林老师"])
        self.assertTrue(t["overdue"])
        self.assertIsNone(t["actual"])
        self.assertNotIn("2026-12-12",str(step))
        t = self.track("审核食谱与公示",{"TASK":[row]},milestones={"审核食谱与公示": True})["tracking"]
        self.assertFalse(t["overdue"])
        self.assertIsNone(t["actual"])
        row.update(docstatus=1)
        t = self.track("审核食谱与公示",{"TASK":[row]})["tracking"]
        self.assertEqual(t["actual"],"2026-12-11 10:02")
        self.assertFalse(t["overdue"])
        row.update(confirmed_at=None)
        self.assertIsNone(self.track("审核食谱与公示",{"TASK":[row]})["tracking"]["actual"])

    def test_tracking_excludes_hidden_dates_and_assignee_from_both_detail_and_status(self):
        self.permitted.return_value = ["task_kind"]
        task = Row(name="plan", docstatus=1, task_kind="编排周食谱", assigned_to="staff",
                   due_date="2026-12-12", confirmed_at="2026-12-13 08:00")
        day = Row(name="closed", docstatus=1, meal_date="2026-12-14", approved_by="staff",
                  approved_at="2026-12-14 15:00")
        # Simulate a list reader that returns additional unrequested fields.
        self.tasks.visible.side_effect = [[task], [day]]
        rows = self.flow.readable({"TASK":["plan"], "DAY":["closed"]}, tracking=True)
        self.assertEqual(self.tasks.visible.call_args_list[0].args[2], ["name","docstatus","task_kind"])
        self.assertEqual(self.tasks.visible.call_args_list[1].args[2], ["name","docstatus"])
        result = self.track("编排周食谱", rows, ("DAY",))
        self.assertFalse(result["tracking"]["people"])
        self.assertIsNone(result["tracking"]["planned"])
        self.assertIsNone(result["tracking"]["actual"])
        self.assertNotIn("2026-12", str(result))
        self.assertNotIn("林老师", str(result))
        self.assertNotIn("staff", str(result))
        self.names.assert_called_once_with({"User":set()})

    def test_arrival_requires_a_visible_submitted_inspection(self):
        delivery=Row(name="batch",docstatus=1,expected_on="2026-12-13",progress="配送",progress_at="2026-12-11")
        receipt=Row(name="check",docstatus=0,delivery="batch",arrived_at="2026-12-14 11:20",received_at="2026-12-14 14:40")
        def run():
            return self.track("分批配送与验收入库",{"DELIVERY":[delivery],"RECEIVING":[receipt]},("DELIVERY","RECEIVING"))
        result=run()
        self.assertIn("未见已提交验收",result["tracking"]["reason"])
        self.assertNotIn("actual",result["records"][0])
        receipt.update(docstatus=1)
        result=run()
        self.assertEqual([r["actual"] for r in result["records"]],["2026-12-14 11:20","2026-12-14 14:40"])
        self.assertFalse(result["tracking"]["attention"])
        self.assertIsNone(result["tracking"]["actual"])

    def test_outside_assignment_finding_and_record_events_are_separate(self):
        tasks = [Row(name="task",docstatus=1,task_kind="逐餐供餐与日结",assigned_to="me",confirmed_at="2026-12-14 16:20")]
        result = self.track("到园成品交接",{"TASK":tasks},external=True)
        self.assertEqual(result["tracking"]["people"],["本人"])
        self.assertEqual(result["tracking"]["actual"],"2026-12-14 16:20")
        finding = Row(name="issue",docstatus=0,assigned_to="staff",due_date="2026-12-14",progress="待复核")
        review = self.track("安全检查与整改",{"FINDING":[finding]},("FINDING",))
        self.assertFalse(review["tracking"]["overdue"])
        self.assertIn("独立复核人",review["tracking"]["next_step"])
        self.assertEqual(review["tracking"]["focus"],"issue")
        menu=Row(name="week",docstatus=1,kitchen_reconciled=1,kitchen_reconciled_at="2026-12-14 17:24")
        result=self.track("本周核验",{"WEEK":[menu]},("WEEK",))
        self.assertEqual(result["records"][0]["event"],"厨房周核销")
        self.assertIsNone(result["tracking"]["actual"])
        result=self.track("编排周食谱",{"WEEK":[menu]},("WEEK",))
        self.assertNotIn("actual",result["records"][0])
