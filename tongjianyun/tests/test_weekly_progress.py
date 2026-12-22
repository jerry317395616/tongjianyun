"""Regression tests for the role-scoped workbench timeline."""
from collections import defaultdict
from datetime import date
from unittest import TestCase
from unittest.mock import patch

import frappe

from tongjianyun.canteen_ops import weekly_progress as wp
from tongjianyun.canteen_ops.weekly_progress import c, flow, ops

MONDAY = date(2026, 12, 14)
DAY = "2026-12-15"


def row(name, submitted=1, **values):
    return frappe._dict(name=name, docstatus=submitted, **values)


def progress(rows=None, facts=None, *, outside=False, todo=None, records=None):
    titles = wp.OUTSIDE if outside else wp.INDOOR
    steps = [dict(title=t, status="", tracking=dict(people=[], planned=None, attention=False),
                  records=(records or {}).get(t, [])) for spec in (*titles, wp.SAFETY) for t in spec[3]]
    result = wp.project(defaultdict(list, rows or {}), facts or {}, steps, todo or [], [], MONDAY, DAY, outside)
    return result["focus"], {n["key"]: n for n in result["nodes"]}


def test_does_not_infer_work_from_unreadable_or_missing_documents():
    _, nodes = progress()
    assert len(nodes) == 9
    assert all(n["state"] == "unknown" for n in nodes.values())
    _, nodes = progress({flow.REQUEST: [row("mr")]}, {"partial": {flow.REQUEST}})
    assert nodes["request"]["state"] != "done"


def test_publication_is_distinct_from_menu_approval():
    menu = {c.WEEK: [row("menu")]}
    _, nodes = progress(menu, {"编排周食谱": True})
    assert nodes["plan"]["state"] == "done"
    assert nodes["publish"]["label"] == "待公示"
    _, restricted = progress(menu, {"publication_hidden": True})
    assert restricted["publish"]["label"] == "无权核对"
    assert restricted["publish"]["state"] == "unknown"
    menu[ops.PUBLIC] = [row("published")]
    assert progress(menu)[1]["publish"]["state"] == "done"


def test_parallel_order_delivery_and_daily_completion():
    docs = {
        flow.ORDER: [row("PO1", per_received=42), row("PO2", submitted=0)],
        c.DELIVERY: [row("B1"), row("B2")],
        c.RECEIVING: [row("R", delivery="B1", purchase_receipt="IN1"),
                      row("draft", submitted=0, delivery="B2", purchase_receipt="IN2")],
    }
    _, nodes = progress(docs, {"供餐日": (2, 5)})
    assert [nodes[k]["state"] for k in ("order", "delivery", "serve")] == ["active"] * 3
    assert nodes["delivery"]["done"] == 1 and nodes["serve"]["total"] == 5
    docs[c.RECEIVING][1].docstatus = 1
    assert progress(docs)[1]["delivery"]["state"] == "active"
    docs[flow.ORDER][0].per_received = 100
    assert progress(docs)[1]["delivery"]["state"] == "done"


def test_stock_skip_needs_positive_evidence_and_no_new_purchases():
    _, nodes = progress(facts={"库存覆盖": True})
    assert all(nodes[k]["state"] == "skip" for k in ("request", "order", "supplier", "delivery"))
    _, nodes = progress({flow.REQUEST: [row("adjustment", 0)]}, {"库存覆盖": True})
    assert nodes["request"]["state"] == "pending"


def test_rejection_and_changed_archive_take_precedence():
    rows = {flow.SERVICE: [row("service", workflow_state="已归档", archive_recheck=1)]}
    _, nodes = progress(rows, {"拒收记录": 1})
    assert nodes["close"]["state"] == nodes["delivery"]["state"] == "issue"
    rows[flow.SERVICE][0].archive_recheck = 0
    assert progress(rows)[1]["close"]["state"] == "done"


def test_task_uses_same_document_and_specific_stage():
    action = dict(kind="form", doctype=c.WEEK, name="W", view="preparation", item="inquiry")
    tasks = [dict(title="发起询价", action=action), dict(title="别周", action=dict(action, name="other"))]
    focus, nodes = progress(todo=tasks, records={"编排周食谱": [dict(doctype=c.WEEK, name="W")]})
    assert focus == "order" and nodes["order"]["mine"] == tasks[:1]
    assert not nodes["plan"]["mine"]


def test_issue_is_attached_to_delivery_instead_of_other_parallel_nodes():
    record = dict(doctype=c.DELIVERY, name="late", reason="已过预计到货日", planned="2026-12-14")
    focus, nodes = progress(records={"分批配送与验收入库": [record]}, facts={"供餐日": (1, 4)})
    assert focus == "supplier" and nodes["supplier"]["issues"]
    assert nodes["serve"]["state"] == "active"


def test_outside_uses_handover_path_and_no_kitchen_procurement():
    _, nodes = progress({ops.PUBLIC: [row("published")]}, {"外送餐次": (2, 3)}, outside=True)
    assert set(nodes) == {"publish", "delivery", "serve", "close", "safety"}
    assert nodes["delivery"]["label"] == "2/3 餐接收"
    assert nodes["publish"]["state"] == "done"


def test_select_only_teacher_never_loads_staff_records():
    with (patch.object(wp.class_desk, "enabled", return_value=True),
          patch.object(wp.class_desk, "site_for_user", return_value=frappe._dict(name="A", company="school")),
          patch.object(wp.class_desk, "classes", return_value=["A1"]),
          patch.object(c, "restricted_supplier", return_value=False),
          patch.object(frappe, "has_permission", return_value=True),
          patch.object(wp.home_tasks, "visible", return_value=[
              row("visible", 0, service_date=DAY, student_group="A1"),
              row("other", 0, service_date=DAY, student_group="B2")]),
          patch.object(flow, "_week_evidence") as staff):
        data = wp.snapshot("A", DAY)
        staff.assert_not_called()
    assert len(data["nodes"]) == 2
    for n in data["nodes"]:
        assert len(n["mine"]) == 1
        assert n["mine"][0]["action"]["name"] == "visible"


def test_overdue_order_is_delivery_risk_and_not_duplicate_approval_work():
    ref = dict(doctype=flow.ORDER, name="PO", overdue=True, reason="已过预计到货日")
    action = dict(kind="form", doctype=flow.ORDER, name="PO", label="安排配送")
    focus, nodes = progress({flow.ORDER: [row("PO", per_received=10)]},
                            records={"下单与供应商报价": [ref]},
                            todo=[dict(title="安排剩余食材配送", action=action)])
    assert focus == "supplier" and nodes["supplier"]["state"] == "issue"
    assert nodes["order"]["state"] == "done" and not nodes["order"]["mine"]


def test_return_reason_is_shown_at_the_reopened_step():
    _, nodes = progress({flow.SERVICE: [row("service", 0, workflow_state="周食谱编排中", return_reason="补充说明")]})
    assert nodes["plan"]["state"] == "issue"
    assert nodes["close"]["state"] != "issue"


def test_arrival_does_not_post_receipt_or_count_rejected_batches():
    docs = {flow.ORDER: [row("PO", supplier="A", per_received=0, contact_display="经办")],
            c.DELIVERY: [row("B1", supplier="A", purchase_order="PO", progress="到货"),
                         row("B2", supplier="A", purchase_order="PO", progress="分拣", submitted=0),
                         row("B3", supplier="B", purchase_order="hidden", progress="拒接", submitted=0)]}
    _, nodes = progress(docs)
    s = nodes["supplier"]
    assert (s["supplier_count"], s["total"], s["done"]) == (2, 2, 1)
    assert nodes["delivery"]["done"] == 0
    assert s["state"] == "issue" and s["suppliers"][0]["supplier"] == "B"
    assert "hidden" not in str(s)
    assert s["suppliers"][1]["orders"][0]["contact"] == "经办"
    assert [n["done"] for n in s["suppliers"][1]["batches"][0]["timeline"]] == [True] * 3 + [False] * 2


def test_partial_shipment_is_not_full_fulfilment_and_receiving_task_is_not_duplicated():
    order = row("PO", supplier="A", per_received=0, lines=[row("L", item_name="大米", qty=8, received_qty=0)])
    batch = row("B", supplier="A", purchase_order="PO", progress="到货",
                lines=[row("i", order_item="L", quantity=3, uom="kg")])
    result = progress({flow.ORDER: [order], c.DELIVERY: [batch]},
                      todo=[dict(title="核对到货配送", action=dict(kind="receive", delivery="B"))],
                      records={"分批配送与验收入库": [dict(doctype=c.DELIVERY, name="B")]})
    focus, nodes = result
    assert focus == "delivery" and nodes["delivery"]["mine"] and not nodes["supplier"]["mine"]
    assert nodes["supplier"]["state"] == "active"
    assert nodes["supplier"]["suppliers"][0]["orders"][0]["remaining"] == 1
    assert not nodes["delivery"]["groups"][0]["records"]


def test_invisible_batches_never_promote_a_complete_week():
    docs = {c.DELIVERY: [row("B", progress="到货")],
            c.RECEIVING: [row("R", delivery="B", purchase_receipt="P")]}
    _, nodes = progress(docs, {"partial": {c.DELIVERY}})
    assert nodes["supplier"]["state"] != "done" and nodes["delivery"]["state"] != "done"


def test_deadlines_are_optional_and_not_retroactive():
    from datetime import datetime
    sp = wp.supplier_progress
    b = row("B", creation="2026-12-14 09:00:00", progress="待接单", expected_on=DAY)
    now = datetime(2026, 12, 15, 8)
    rule = dict(accept_hours=3, dispatch_by="07:00", effective_from=DAY)
    assert not sp.deadlines(b, rule) and not sp.delayed(b, {}, now)
    rule["effective_from"] = "2026-12-14"
    limits = sp.deadlines(b, rule)
    assert sp.delayed(b, limits, now) == "接单超时"
    b.progress = "分拣"
    assert sp.delayed(b, limits, now) == "发货超时"
    b.progress = "配送"
    assert not sp.delayed(b, limits, now)


def test_invitations_and_orders_require_a_document_link_not_just_matching_supplier():
    sp = wp.supplier_progress
    docs = {flow.RFQ: [row("RFQ")], flow.QUOTE: [row("Q", supplier="A")],
            flow.ORDER: [row("PO", supplier="A"), row("other", supplier="B")]}
    with patch.object(sp, "_children", side_effect=[
            {"RFQ": [row("a", supplier="A"), row("b", supplier="B")]},
            {"Q": [row("l", request_for_quotation="RFQ")]},
            {"PO": [row("i", supplier_quotation="Q")], "other": [row("k")]}]):
        result, = sp.inquiries(docs)
    assert result["replies"] == 1
    assert result["suppliers"][0]["orders"] == ["PO"]
    assert not result["suppliers"][1]["orders"]


def test_inquiry_only_has_a_useful_next_step_without_inventing_a_delivery():
    facts = {"inquiries": [dict(submitted=True, replies=1, suppliers=["A", "B"])]}
    _, nodes = progress({flow.RFQ: [row("Q")]}, facts)
    assert nodes["order"]["label"] == "1/2 已报价"
    assert nodes["supplier"]["label"] == "待确认订单"
    assert not nodes["supplier"]["suppliers"] and not nodes["supplier"]["issues"]
    assert nodes["delivery"]["label"] == "待到货"


def test_arrival_can_be_confirmed_by_receiving_even_before_supplier_records_it():
    docs = {c.DELIVERY: [row("B", progress="配送", supplier="A", expected_on="2026-12-14")],
            c.RECEIVING: [row("R", delivery="B", arrived_at=DAY + " 06:00:00")]}
    _, nodes = progress(docs)
    batch = nodes["supplier"]["suppliers"][0]["batches"][0]
    assert batch["arrived"] and batch["late_arrival"]
    assert batch["timeline"][-1]["at"] == DAY + " 06:00"
    assert nodes["supplier"]["done"] == 1 and nodes["delivery"]["done"] == 0


def test_delivery_routes_keep_draft_with_supplier_and_arrival_with_receiver():
    lines = [row("L1", qty=3, received_qty=0, schedule_date=DAY),
             row("L2", qty=5, received_qty=0, schedule_date="2026-12-16")]
    order = row("PO", supplier="A", per_received=0, lines=lines, schedule_date=DAY)
    docs = {flow.ORDER: [order]}
    _, nodes = progress(docs)
    route = nodes["supplier"]
    assert route["role"] == "采购员"
    assert route["handoff"]["label"] == "待安排配送"
    assert route["suppliers"][0]["orders"][0]["next_rows"] == 1
    batch = row("D", 0, supplier="A", purchase_order="PO", progress="待接单", expected_on=DAY,
                lines=[row("i", order_item="L1", quantity=3, uom="kg")])
    docs[c.DELIVERY] = [batch]
    for status, index in (("待接单", 1), ("已接单", 2), ("备货", 2), ("分拣", 2), ("配送", 2), ("到货", 3)):
        batch.progress, batch.docstatus = status, int(status in ("配送", "到货"))
        _, nodes = progress(docs)
        route = nodes["supplier"]
        assert route["handoff"]["index"] == index
        assert route["role"] == ("验收员" if index == 3 else "供应商")
        assert route["steps"][index]["count"] == 1
        assert route["steps"][0]["count"] == batch.docstatus
        if batch.docstatus:
            assert route["work"][1]["date"] == "2026-12-16"
    docs[c.RECEIVING] = [row("R", 0, delivery="D")]
    _, nodes = progress(docs)
    assert nodes["supplier"]["handoff"]["label"] == "验收中"
    docs[c.RECEIVING] = [row("R", delivery="D", purchase_receipt="IN")]
    order.lines[0].received_qty = 3
    _, nodes = progress(docs)
    assert nodes["supplier"]["handoff"]["role"] == "采购员"
    assert nodes["supplier"]["steps"][3]["count"] == 0


def test_rejected_batch_returns_to_buyer_and_completed_orders_have_no_delivery_task():
    order = row("PO", supplier="A", per_received=0, lines=[row("L", qty=1, received_qty=0)])
    docs = {flow.ORDER: [order], c.DELIVERY: [row("D", 0, supplier="A", purchase_order="PO", progress="拒接")]}
    _, nodes = progress(docs)
    assert nodes["supplier"]["handoff"]["label"] == "需重新安排"
    assert nodes["supplier"]["handoff"]["role"] == "采购员"
    order.status = "Closed"
    _, nodes = progress(docs)
    assert not nodes["supplier"]["work"]


def test_supplier_cannot_skip_stages_or_submit_stale_delivery():
    from tongjianyun import meal_supplier_portal as portal
    from tongjianyun.canteen_ops import purchasing
    doc = row("D", 0, modified="new", progress="待接单")
    with (patch.object(portal, "_batch", return_value=(doc, None)),
          patch.object(portal, "_inspections", return_value={}) as started,
          patch.object(purchasing, "advance_delivery") as advance):
        for version, target in [("old", "已接单"), ("new", "配送"), ("new", "批号")]:
            with TestCase().assertRaises(frappe.ValidationError):
                portal.update_delivery("A", "D", version, target)
        started.return_value = {"D": "验收中"}
        with TestCase().assertRaises(frappe.ValidationError):
            portal.update_delivery("A", "D", "new", "已接单")
        advance.assert_not_called()
        started.return_value = {}
        portal.update_delivery("A", "D", "new", "已接单")
        advance.assert_called_once_with("D", "已接单", None, "")


def test_portal_denies_unbound_supplier_or_missing_company_permission():
    from tongjianyun import meal_supplier_portal as portal
    with (patch.object(portal, "_suppliers", return_value=[row("A")]),
          patch.object(c, "restricted_supplier", return_value=True),
          patch.object(c, "allowed_values", return_value={"A"}),
          patch.object(frappe, "get_list", return_value=[]),
          patch.object(c, "linked") as read):
        with TestCase().assertRaises(frappe.PermissionError):
            portal.delivery_detail("B", "D")
        with TestCase().assertRaises(frappe.PermissionError):
            portal.delivery_detail("A", "hidden")
        read.assert_not_called()


def test_assigned_buyer_gets_action_other_order_creators_wait_without_losing_fallback():
    lines = [(row("L", material_request="R"), 1)]
    dispatches = [row("D", material_request="R", assigned_to="buyer")]
    with (patch.object(frappe, "get_cached_value", return_value=1) as enabled,
          patch.object(frappe, "has_permission", return_value=True) as allowed):
        assert not wp.home_tasks._waiting_for_buyer(lines, dispatches, "buyer")
        assert wp.home_tasks._waiting_for_buyer(lines, dispatches, "director")
        assert not wp.home_tasks._waiting_for_buyer(lines, [], "director")
        enabled.return_value = 0
        assert not wp.home_tasks._waiting_for_buyer(lines, dispatches, "director")
        enabled.return_value = 1
        allowed.return_value = False
        assert not wp.home_tasks._waiting_for_buyer(lines, dispatches, "director")
