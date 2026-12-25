"""Cross-surface regression checks, isolated from site records."""
import json
from datetime import date, datetime, timedelta
from unittest import TestCase
from unittest.mock import patch, Mock

import frappe
from tongjianyun.canteen_ops import service_flow as flow
from tongjianyun.tongjianyun_mobile import api as mobile, stock
from tongjianyun.tongjianyun_school import api as school, registers as reg


class DailyContinuityTests(TestCase):
    def setUp(self):
        self.ctx = frappe._dict(co="S", id="C", now=datetime(2026, 12, 25, 12), day=date(2026, 12, 25),
                                filters={"company": "S", "canteen": "C"}, stores={"W": "W"})
        self.values = {"食材": "F", "申请量": "1", "单位": "Kg", "库房": "W"}
        self.req = frappe._dict(name="req1", state="已审核", modified="v", day=self.ctx.day,
                                payload=json.dumps({"values": self.values}))
        self.item = dict(item_code="F", qty=1, uom="Kg")
        self.source = dict(issue="req1", version="v")

    def test_late_fields_preserved_without_exposing_unrelated_data(self):
        row = dict(deadline=True, waiting=False, date="2026-12-24", hidden="private")
        result = school.queue({"todos": [row]}, "todos")[0]
        self.assertTrue(result["deadline"])
        self.assertFalse(result["waiting"])
        self.assertNotIn("hidden", result)

    def test_sample_at_expiry_and_read_only(self):
        doc = frappe._dict(external_dish="演练菜", has_permission=Mock(return_value=False))
        with (patch.object(frappe, "get_list", return_value=["sample"]),
              patch.object(frappe, "has_permission", return_value=True),
              patch.object(frappe, "get_doc", return_value=doc)):
            self.ctx.actions = {"sample": "留样"}
            for offset, expected in [(1, "留样中"), (0, "待处置"), (-1, "待处置")]:
                doc.dispose_after = self.ctx.now + timedelta(seconds=offset)
                row, = mobile.records(self.ctx, "sample")
                self.assertEqual((row["state"], row["actions"]), (expected, []))
            doc.has_permission.return_value = True
            self.assertEqual(mobile.records(self.ctx, "sample")[0]["actions"], ["到期处置"])
            doc.disposed_at = self.ctx.now
            row, = mobile.records(self.ctx, "sample")
            self.assertEqual((row["state"], row["actions"]), ("已处置", []))

    def test_legacy_only_holds_exact_scoped_candidate(self):
        row = frappe._dict(name="SE", remarks="补录出库 · 按审核单 req1 领用",
                           posting_date=self.ctx.day, s_warehouse="W", conversion_factor=1, **self.item)
        with patch.object(frappe.db, "sql", return_value=[row]) as query:
            def inspect():
                return reg.legacy_issues(self.ctx, {"req1": (self.ctx.day, self.values)})
            self.assertEqual(inspect(), {"req1": {"SE"}})
            self.assertEqual(query.call_args.args[1][:2], ("S", "C"))
            for field, value in (("qty", 2), ("uom", "g"), ("s_warehouse", "Other"),
                                 ("posting_date", self.ctx.day - timedelta(days=1)), ("remarks", "req123")):
                with patch.dict(row, {field: value}):
                    self.assertFalse(inspect())

    def test_new_correction_requires_matching_locked_approval_and_blocks_replay(self):
        def check(source, warehouse="W", **changes):
            return stock.correction_requests(self.ctx, warehouse, [dict(self.item, **changes)], [source])
        with (patch.object(reg, "get_record", return_value=self.req) as get,
              patch.object(reg, "legacy_issues", return_value={}) as legacy,
              patch.object(frappe, "throw", side_effect=frappe.ValidationError)):
            self.assertEqual(check(self.source), [self.req])
            get.assert_called_once_with(self.ctx, "req1", "issue", True)
            for source in ({}, dict(self.source, version="old")):
                with self.assertRaises(frappe.ValidationError):
                    check(source)
            for changes in ({"qty": 2}, {"uom": "g"}, {"item_code": "other"}, {"warehouse": "other"}):
                with self.assertRaises(frappe.ValidationError):
                    check(self.source, **changes)
            with self.assertRaises(frappe.ValidationError):
                stock.correction_requests(self.ctx, "W", [self.item]*2, [self.source]*2)
            legacy.return_value = {"req1": {"SE"}}
            with self.assertRaises(frappe.ValidationError):
                check(self.source)
            legacy.return_value = {}
            self.req.payload = json.dumps({"entry": "posted", "values": self.values})
            with self.assertRaises(frappe.ValidationError):
                check(self.source)

    def test_mobile_held_request_has_no_dispatch_action(self):
        row = dict(day="2026-12-22", key="req1", version="v", state="已审核", stock=False,
                   stock_status="待核对补录", values=self.values)
        self.ctx.today = self.ctx.day
        with patch.object(reg, "records", return_value=[row]):
            self.assertFalse(mobile.entries(self.ctx, "dispatch")[0]["actions"])
            row["stock_status"] = ""
            self.assertEqual(mobile.entries(self.ctx, "dispatch")[0]["actions"], ["确认出库"])
            row["stock"] = True
            self.assertEqual(mobile.entries(self.ctx, "dispatch"), [])

    def test_enqueue_only_affected_warehouses_after_commit(self):
        with patch.object(frappe, "enqueue") as enqueue:
            flow.queue_stock_refresh(frappe._dict(doctype="Purchase Receipt", company="S",
                items=[{"warehouse":"W"}, {"warehouse":"W"}]), "on_cancel")
            self.assertEqual(enqueue.call_args.kwargs["stores"], ["W"])
            self.assertTrue(enqueue.call_args.kwargs["enqueue_after_commit"])

    def test_recalculation_never_advances_or_reopens_workflow(self):
        service = frappe._dict(company="S", canteen="C", docstatus=0, workflow_state="待库存核对",
                               week_start=date(2026,12,21), service_mode="自主经营", stock_route="待补料")
        site = frappe._dict(company="S", name="C", service_mode="自主经营")
        week = frappe._dict(company="S", name="M", docstatus=1)
        def get(dt, *args, **kwargs):
            return {flow.SERVICE: service, flow.c.CANTEEN: site, flow.c.WEEK: week}[dt]
        with (patch.object(frappe.db, "exists", return_value=True),
              patch.object(frappe, "get_all", side_effect=lambda dt, **kw: ["C"] if dt == flow.c.CANTEEN else ["wk"]),
              patch.object(frappe, "get_doc", side_effect=get), patch.object(flow, "WeekMenus") as index,
              patch.object(flow, "_stock_snapshot", return_value=("全周已备齐", "库存覆盖")),
              patch.object(frappe.db, "set_value") as update, patch.object(frappe, "clear_document_cache")):
            index.return_value.match.return_value = (week, "")
            flow.refresh_stock_evidence("S", ["W"])
            update.assert_called_once_with(flow.SERVICE, "wk", {"stock_route": "全周已备齐", "evidence_note": "库存覆盖"})
            for change in (dict(docstatus=1), dict(workflow_state="供餐执行中"), dict(company="other"),
                           dict(stock_route="全周已备齐", evidence_note="库存覆盖")):
                with patch.dict(service, change):
                    flow.refresh_stock_evidence("S", ["W"])
            self.assertEqual(update.call_count, 1)
