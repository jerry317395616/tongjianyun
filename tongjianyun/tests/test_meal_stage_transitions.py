"""Cross-stage permission, stock evidence, delivery and buyer queue regressions."""
from copy import copy
from datetime import date, datetime, timedelta
from decimal import Decimal
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import Mock, patch

import frappe

from tongjianyun import business_admin_scope as scope
from tongjianyun.canteen_ops import common, home_tasks, inventory, purchasing
from tongjianyun.canteen_ops import inquiry_board as ib, request_progress as rp


DAY = date(2026, 12, 12)
TOMORROW = DAY + timedelta(days=1)


class SafetyAndCostScope(TestCase):
    def test_expired_sample_is_actionable_only_with_write_access(self):
        now = datetime(2026, 12, 12, 10)
        site = frappe._dict(company="School", name="C1")
        records = [frappe._dict(name=name, meal_date=DAY, meal_type="午餐", dispose_after=due)
                   for name, due in [("due", now), ("future", now + timedelta(seconds=1)),
                                     ("missing", None), ("restricted", now)]]
        q = Mock()
        with (patch.object(frappe.utils, "now_datetime", return_value=now),
              patch.object(frappe, "has_permission", side_effect=lambda dt, op, doc=None: doc != "restricted"),
              patch.object(home_tasks, "visible", return_value=records) as visible):
            home_tasks.sample_disposals(q, site)
        self.assertEqual(visible.call_args.args[1], {
            "company": "School", "canteen": "C1", "docstatus": 1,
            "disposed_at": ("is", "not set"), "dispose_after": ("<=", now)})
        q.add.assert_called_once()
        self.assertEqual(q.add.call_args.args[2]["name"], "due")
        self.assertEqual(q.add.call_args.kwargs["date"], DAY)

    def test_no_sample_write_access_skips_the_query(self):
        with (patch.object(frappe, "has_permission", return_value=False),
              patch.object(home_tasks, "visible") as visible):
            home_tasks.sample_disposals(Mock(), Mock())
        visible.assert_not_called()

    def test_kitchen_costs_exclude_other_canteens_using_the_same_warehouse(self):
        from tongjianyun.canteen_ops import reports

        site = frappe._dict(company="School", name="C1", raw_warehouse="W", kitchen_warehouse="K")
        own = frappe._dict(name="my-week", company="School", docstatus=1)
        days = [frappe._dict(name=name, meal_week=name, docstatus=0) for name in ("my-week", "other-week")]
        with (patch.object(home_tasks, "scoped_weeks", return_value=[own]),
              patch.object(reports, "date_filter", return_value=DAY),
              patch.object(reports, "accessible", return_value=days),
              patch.object(reports, "readable", return_value=True),
              patch.object(reports, "linked", side_effect=[days[0], own, days[1]]) as linked):
            result = list(reports.kitchen_days(Mock(), site))
        self.assertEqual(result, [(days[0], own, None)])
        self.assertEqual(linked.call_count, 3)


class Document(SimpleNamespace):
    """Keep document.items distinct from dict.items()."""

    def get(self, key, default=None):
        return getattr(self, key, default)


class MapperPermissionTests(TestCase):
    def setUp(self):
        api = self.enterContext(patch.object(scope, "frappe"))
        api.db.escape.side_effect = lambda value, **kw: repr(value)

    def mappings(self):
        for target_type, source_type, source_name, mapping, bound in (
            (rp.PO, rp.MR, "MR-1", scope.mapping_order, "custom_meal_week"),
            (purchasing.RECEIPT, rp.PO, "PO-1", scope.mapping_receipt, "supplier"),
        ):
            target = Document(doctype=target_type, is_new=Mock(return_value=True), company="甲园",
                              custom_meal_week="W-1", supplier="供应商甲", items=[])
            source = Document(doctype=source_type, name=source_name, docstatus=1, check_permission=Mock(),
                              company="甲园", custom_meal_week="W-1", supplier="供应商甲",
                              material_request_type="Purchase", items=[frappe._dict(name="line")])
            yield mapping, target, source, bound

    def proof(self, target):
        row = scope.Record(target.doctype, "proposed", target)
        return scope._business_proof(target.doctype, row, row.field("company"))

    def test_only_exact_empty_target_gets_source_proof_and_exception_revokes_it(self):
        for mapping, target, source, bound in self.mappings():
            with self.subTest(mapping=mapping.__name__):
                self.assertIn("0=1", self.proof(target))
                with self.assertRaisesRegex(RuntimeError, "mapper failed"), mapping(target, source):
                    source.check_permission.assert_called_once_with("read")
                    self.assertIn(repr(source.name), self.proof(target))
                    self.assertIn("0=1", self.proof(copy(target)))
                    for attr in (bound, "company"):
                        with patch.object(target, attr, "changed"):
                            self.assertIn("0=1", self.proof(target))
                    with patch.object(target, "items", [frappe._dict(item_code="rice")]):
                        self.assertNotIn(repr(source.name), self.proof(target))
                        self.assertIn("NOT EXISTS", self.proof(target))
                    raise RuntimeError("mapper failed")
                self.assertIn("0=1", self.proof(target))

    def test_nested_mappings_restore_only_the_previous_target(self):
        for mapping, target, source, _ in self.mappings():
            inner, other = copy(target), copy(source)
            other.name = "SOURCE-2"
            with self.subTest(mapping=mapping.__name__), mapping(target, source):
                with mapping(inner, other):
                    self.assertIn("0=1", self.proof(target))
                    self.assertIn(repr(other.name), self.proof(inner))
                self.assertIn("0=1", self.proof(inner))
                self.assertIn(repr(source.name), self.proof(target))
            self.assertIn("0=1", self.proof(target))

    def test_wrong_source_existing_target_and_unreadable_documents_are_rejected(self):
        for mapping, target, source, _ in self.mappings():
            invalid = [(source, "name", ""), (source, "items", []), (source, "company", "乙园"), (source, "docstatus", 0), (source, "docstatus", 2),
                       (source, "doctype", "Sales Order"), (target, "doctype", "Journal Entry"),
                       (target, "is_new", lambda: False), (target, "items", [frappe._dict(name="existing")])]
            if mapping is scope.mapping_order:
                invalid.append((source, "material_request_type", "Material Transfer"))
            else:
                invalid.extend([(source, "supplier", "其他供应商"), (source, "custom_meal_week", "")])
            for doc, key, value in invalid:
                with self.subTest(mapping=mapping.__name__, key=key, value=value), patch.object(doc, key, value):
                    with self.assertRaises(ValueError), mapping(target, source):
                        self.fail("Invalid document entered mapping scope")
            source.check_permission.side_effect = frappe.PermissionError
            with self.assertRaises(frappe.PermissionError), mapping(target, source):
                self.fail("Unreadable source entered mapping scope")
            self.assertIn("0=1", self.proof(target))


class StockEvidenceTests(TestCase):
    def setUp(self):
        self.lot = frappe._dict(item_code="rice", supplier="甲商", lot_key="K1", lot_number="L1",
                                lot_source="上游原批号", receipt_trace_no=None, manufactured_on=DAY,
                                expires_on=TOMORROW, receiving="RCV-1")
        self.origin = Document(name="SOURCE-1", doctype=inventory.RECEIPT, docstatus=1, company="甲园",
                               posting_date=DAY, items=[frappe._dict(name="line-1", item_code="rice")])
        self.entry = Document(flags=frappe._dict(), insert=Mock())
        self.get_doc = self.enterContext(patch.object(frappe, "get_doc", return_value=self.entry))

    def append(self):
        inventory._append("甲园", "食堂", self.lot, self.origin, "line-1", Decimal("0.25"), to_wh="原料仓")

    def test_only_verified_native_lines_get_internal_insert_privilege(self):
        for dt in (inventory.RECEIPT, inventory.STOCK):
            with self.subTest(dt=dt), patch.object(self.origin, "doctype", dt):
                self.entry.insert.reset_mock()
                self.entry.flags.clear()
                self.append()
                self.assertIs(self.entry.flags.stock_evidence, True)
                self.entry.insert.assert_called_once_with(ignore_permissions=True)
                evidence = self.get_doc.call_args.args[0]
                self.assertEqual((evidence["source_type"], evidence["source"], evidence["native_line"]),
                                 (dt, self.origin.name, "line-1"))
                self.assertEqual((evidence["receiving"], evidence["quantity"]), ("RCV-1", 0.25))

    def test_source_must_match_company_status_and_item_on_the_same_line(self):
        mismatched = [frappe._dict(name="line-1", item_code="oil"), frappe._dict(name="line-2", item_code="rice")]
        for key, value in (("items", []), ("items", mismatched), ("company", "乙园"),
                           ("docstatus", 0), ("docstatus", 2), ("doctype", rp.PO)):
            with self.subTest(key=key, value=value), patch.object(self.origin, key, value):
                with self.assertRaises(frappe.PermissionError):
                    self.append()
                self.assertFalse(self.entry.flags.get("stock_evidence"))
                self.entry.insert.assert_not_called()

    def test_repeated_lot_keeps_receipts_separate_and_rejects_changed_expiry(self):
        incoming = [frappe._dict(self.lot, receiving=f"RCV-{n}", quantity=n, to_warehouse="原料仓")
                    for n in (1, 2)]
        outgoing = frappe._dict(self.lot, quantity=1, from_warehouse="原料仓")
        balances, lots = inventory.lot_balances([*incoming, outgoing])
        self.assertEqual(len(lots), 2)
        self.assertEqual(balances["原料仓", "K1", "RCV-1"], 0)
        self.assertEqual(balances["原料仓", "K1", "RCV-2"], 2)
        receiving = frappe._dict(name="RCV-3", company="甲园", canteen="食堂", supplier=self.lot.supplier)
        existing = frappe._dict(self.lot, lot_key=inventory.key_for(receiving.supplier, self.lot), expires_on=DAY)
        with patch.object(inventory, "live_movements", return_value=[existing]), self.assertRaises(frappe.ValidationError):
            inventory.record_accepted(receiving, self.origin, [(frappe._dict(), self.lot, self.origin.items[0])])
        self.entry.insert.assert_not_called()


class DeliveryStageTests(TestCase):
    def test_late_delivery_requires_a_new_date_and_preserves_future_groups(self):
        today = frappe.utils.getdate()
        yesterday = today - timedelta(days=1)
        tomorrow = today + timedelta(days=1)
        for invalid in (None, str(yesterday), "no-date"):
            with self.assertRaises(frappe.ValidationError):
                purchasing.delivery_date(yesterday, invalid)
        self.assertEqual(purchasing.delivery_date(yesterday, str(today)), today)
        self.assertEqual(purchasing.delivery_date(tomorrow, str(today)), tomorrow)

    def test_same_printed_lot_can_span_order_lines_but_cannot_repeat_one_line(self):
        order = Document(name="PO-1", items=[frappe._dict(name=n, item_code="rice", uom="kg", qty=10, received_qty=0)
                                             for n in ("row-1", "row-2")])
        rows = [frappe._dict(name="delivery-" + line.name, order_item=line.name, item_code="rice",
                             lot_number="L1", lot_source=purchasing.UPSTREAM, manufactured_on=DAY,
                             expires_on=TOMORROW, quantity=1, uom="kg") for line in order.items]
        doc = Document(name="D1", company="甲园", items=rows, flags=frappe._dict(), evidence=[],
                       get_doc_before_save=lambda: None)
        with (patch.object(purchasing, "lock_company"), patch.object(purchasing, "delivery_order", return_value=order),
              patch.object(purchasing, "locked_rows", return_value=[])):
            purchasing.Delivery(doc).validate()
            rows[1].order_item = rows[0].order_item
            with self.assertRaisesRegex(frappe.ValidationError, "同一订单明细的同一批号"):
                purchasing.Delivery(doc).validate()
            rows[1].order_item = "row-2"
            rows[1].expires_on = TOMORROW + timedelta(days=1)
            with self.assertRaisesRegex(frappe.ValidationError, "生产日期与有效期须一致"):
                purchasing.Delivery(doc).validate()

    def test_same_ingredient_on_multiple_days_is_matched_by_line_and_date(self):
        later, earlier, other = [
            frappe._dict(name=name, item_code="rice", schedule_date=day, qty=3, received_qty=0)
            for name, day in (("late", TOMORROW), ("early", DAY), ("other", DAY))
        ]
        order = Document(name="PO-1", items=[later, earlier, other])
        shipped = [frappe._dict(order_item="early", quantity=qty) for qty in ("0.35", "1.15")]
        with patch.object(frappe, "get_all", side_effect=[["D1", "D2"], [], shipped]):
            remaining = list(purchasing.remaining_delivery_items(order))
        expected, lines = purchasing.next_delivery(remaining, TOMORROW)
        self.assertEqual(expected, DAY)
        self.assertEqual(lines, [(earlier, Decimal("1.5")), (other, Decimal("3"))])
        later.schedule_date = str(TOMORROW)
        self.assertEqual(purchasing.next_delivery(iter(remaining), DAY), (expected, lines))
        self.assertEqual(purchasing.next_delivery(remaining[:1], DAY), (TOMORROW, [(later, Decimal("3"))]))
        legacy = [(frappe._dict(schedule_date=None), Decimal("1"))]
        self.assertEqual(purchasing.next_delivery(legacy, DAY), (DAY, legacy))

    def test_repeat_request_reuses_pending_batch_and_empty_order_cannot_create_one(self):
        order = Document(name="PO-1", company="甲园", docstatus=1, status="To Receive", items=[])
        with (patch.object(purchasing, "linked", return_value=order),
              patch.object(purchasing, "lock_company"), patch.object(purchasing, "order_site", return_value="食堂"),
              patch.object(purchasing, "records", side_effect=[[frappe._dict(name="D1")], []]) as records,
              patch.object(purchasing, "remaining_delivery_items", return_value=[]) as remaining,
              patch.object(frappe, "get_doc") as create):
            self.assertEqual(purchasing.create_delivery(order.name), "D1")
            self.assertEqual(records.call_args.args[1], {"purchase_order": "PO-1", "docstatus": 0,
                                                        "progress": ("!=", "拒接")})
            remaining.assert_not_called()
            with self.assertRaises(frappe.ValidationError):
                purchasing.create_delivery(order.name)
            create.assert_not_called()


class DispatchFollowupTests(TestCase):
    def setUp(self):
        self.now = datetime(2026, 12, 12, 9, 30)
        self.enterContext(patch("frappe.utils.now_datetime", return_value=self.now))
        self.enterContext(patch.object(common, "roles", return_value={"采购经办员"}))
        self.site = frappe._dict(company="甲园", name="食堂")
        self.assigned = [frappe._dict(reference_type=common.DISPATCH, reference_name="DISP-1")]
        self.rfq = frappe._dict(name="RFQ-1")
        self.stage = dict(name="MR-1", group="active", action="inquiry", stage="等待供应商报价",
                          role="采购员", next_step="跟进供应商报价", schedule_date=TOMORROW, pending_rows=3,
                          links=dict(inquiry="RFQ-1", quote="SQ-1", order="PO-1"))
        self.records = {common.DISPATCH: [frappe._dict(name="DISP-1", material_request="MR-1")],
                        rp.MR: [frappe._dict(name="MR-1")], rp.RFQ: [self.rfq]}
        self.visible = self.enterContext(patch.object(home_tasks, "visible",
                                                     side_effect=lambda dt, filters, fields: self.records[dt]))
        self.progress = self.enterContext(patch.object(rp, "_progress", return_value=[self.stage]))
        self.gaps = self.enterContext(patch.object(home_tasks, "portal_gaps", return_value={}))

    def queue(self, existing=None):
        queue = home_tasks.WorkQueue(str(DAY))
        queue.user = "buyer"
        queue.rows.update(existing or {})
        home_tasks.dispatch_followups(queue, self.site, self.assigned)
        return queue.rows

    def test_assignment_and_open_request_are_scoped_before_followup(self):
        self.assigned.extend([frappe._dict(reference_type=common.TASK, reference_name="other"),
                              frappe._dict(reference_type=common.DISPATCH, reference_name=None)])
        self.queue()
        dispatch, request, inquiry = [call.args[1] for call in self.visible.call_args_list]
        self.assertEqual(dispatch, dict(name=("in", ["DISP-1"]), company="甲园", canteen="食堂",
                                        docstatus=1, assigned_to="buyer"))
        self.assertEqual(request, dict(name=("in", ["MR-1"]), company="甲园", docstatus=1,
                                       material_request_type="Purchase", per_ordered=("<", 100),
                                       status=("!=", "Stopped"), custom_meal_superseded_by=("is", "not set")))
        self.assertEqual(inquiry, {"company": "甲园", "name": ("in", ["RFQ-1"])})
        self.records[common.DISPATCH] = []
        self.progress.reset_mock()
        self.assertEqual(self.queue(), {})
        self.progress.assert_not_called()
        self.assigned.clear()
        self.visible.reset_mock()
        self.assertEqual(self.queue(), {})
        self.visible.assert_not_called()

    def test_dispatch_supersedes_only_its_weekly_followup(self):
        rows = self.queue({("purchase-followup", "MR-1"): {}, ("purchase-followup", "MR-2"): {}})
        self.assertNotIn(("purchase-followup", "MR-1"), rows)
        self.assertIn(("purchase-followup", "MR-2"), rows)
        self.assertIn((rp.RFQ, "RFQ-1"), rows)

    def test_unlinked_portal_requires_buyer_followup_without_auto_assignment(self):
        self.gaps.return_value = {"RFQ-1": 1}
        row = self.queue()[rp.RFQ, "RFQ-1"]
        self.assertFalse(row["waiting"])
        self.assertIn("报价渠道", row["title"])
        self.assertIn("1 家", row["detail"])

    def test_quote_waits_through_exact_cutoff_then_moves_to_action(self):
        for seconds, waiting in ((30, True), (0, True), (-1, False)):
            with self.subTest(seconds=seconds):
                self.rfq[ib.CUTOFF] = self.now + timedelta(seconds=seconds)
                row = self.queue()[rp.RFQ, "RFQ-1"]
                self.assertEqual(row["waiting"], waiting)
                self.assertEqual(row["waiting_for"], "等供应商报价" if waiting else "")
                self.assertEqual(row["title"], "等待供应商报价" if waiting else "报价已截止，跟进询价")
                self.assertTrue(row["deadline"])
                self.assertEqual(row["date"], str(DAY))
                self.assertIn(str(self.rfq[ib.CUTOFF])[:16], row["detail"])

    def test_needed_today_closed_and_awarded_inquiries_do_not_wait(self):
        self.rfq[ib.CUTOFF] = self.now + timedelta(days=3)
        self.stage["schedule_date"] = DAY
        row = self.queue()[rp.RFQ, "RFQ-1"]
        self.assertFalse(row["waiting"])
        self.assertEqual(row["date"], str(DAY))
        self.assertIn("需用日期已到", row["title"])
        self.stage["schedule_date"] = TOMORROW
        for field, value in ((ib.CLOSED, 1), (ib.AWARD, "SQ-1")):
            with self.subTest(field=field), patch.dict(self.rfq, {field: value}):
                row = self.queue()[rp.RFQ, "RFQ-1"]
                self.assertFalse(row["waiting"])
                self.assertEqual(row["title"], "核对询价结果")
                self.assertEqual(row["date"], str(TOMORROW))

    def test_follow_current_stage_without_reopening_dispatch_or_duplicate_order(self):
        self.stage.update(stage="报价已报送 · 待审核", next_step="审核供应商报价")
        for action, key in (("review_quote", (rp.QUOTE, "SQ-1")), ("draft_order", (rp.PO, "PO-1")),
                            ("review_inquiry", (rp.RFQ, "RFQ-1")), ("make_order", (rp.MR, "MR-1"))):
            with self.subTest(action=action):
                self.stage["action"] = action
                rows = self.queue()
                self.assertEqual(list(rows), [key])
                self.assertFalse(rows[key]["waiting"])
        self.stage["action"] = None
        existing = {(rp.PO, "PO-1"): {"title": "已跟进订单"}}
        self.assertEqual(self.queue(existing), existing)
        self.stage["group"] = "done"
        self.assertEqual(self.queue(), {})
