"""Regression tests for the role-scoped workbench timeline."""
from collections import defaultdict
from datetime import date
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
    assert len(nodes) == 8
    assert all(n["state"] == "unknown" for n in nodes.values())
    _, nodes = progress({flow.REQUEST: [row("mr")]}, {"partial": {flow.REQUEST}})
    assert nodes["request"]["state"] != "done"


def test_publication_is_distinct_from_menu_approval():
    menu = {c.WEEK: [row("menu")]}
    _, nodes = progress(menu, {"编排周食谱": True})
    assert nodes["plan"]["state"] == "done"
    assert nodes["publish"]["label"] == "待公示"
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
    assert all(nodes[k]["state"] == "skip" for k in ("request", "order", "delivery"))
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
    assert focus == "delivery" and nodes["delivery"]["issues"]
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
    assert focus == "delivery" and nodes["delivery"]["state"] == "issue"
    assert nodes["order"]["state"] == "done" and not nodes["order"]["mine"]


def test_return_reason_is_shown_at_the_reopened_step():
    _, nodes = progress({flow.SERVICE: [row("service", 0, workflow_state="周食谱编排中", return_reason="补充说明")]})
    assert nodes["plan"]["state"] == "issue"
    assert nodes["close"]["state"] != "issue"
