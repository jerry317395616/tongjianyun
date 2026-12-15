"""Quote review invariants. No calls to a model, supplier or live purchase data."""
from unittest.mock import patch

import frappe
import pytest

from tongjianyun.canteen_ops import quotation_review as review


def test_no_history_is_not_abnormal_and_real_zero_is_flagged():
    for price, flags in [(4, []), (0, ["零价"])]:
        metrics = review._metrics(price, [], None, 20, 0)
        assert metrics["alerts"] == flags
        assert metrics["previous"] is metrics["reference"] is metrics["delta"] is None


def test_compare_to_median_not_previous_and_only_over_threshold():
    prices = [("2026-10-21", 8), ("2026-10-25", 60), ("2026-10-18", 10)]
    data = review._metrics(12, prices, 10, 20, 20)
    assert (data["reference"], data["previous"], data["samples"]) == (10, 60, 3)
    assert not data["alerts"]
    assert review._metrics(12.01, prices, 10, 20, 20)["alerts"] == ["偏离历史价", "超协议限价"]
    assert review._metrics(7, prices, None, 20, 0)["alerts"] == ["偏离历史价"]
    assert not review._metrics(7, prices, None, 0, 0)["alerts"]


def test_duplicate_ingredient_matches_inquiry_row_id_and_unit():
    item = dict(item_code="rice", item_name="大米", uom="袋", stock_uom="Kg", stock_qty=10,
                material_request_item="line", conversion_factor=5, base_net_rate=25)
    def line(key):
        return frappe._dict(**item, name=key, request_for_quotation_item=key)
    class Doc:
        schedule_date = "2026-12-14"
        items = [line("a"), line("b")]
    rfq = Doc()
    quote = Doc()
    quote.items = [line("b"), line("a")]
    quote.items[0].base_net_rate = 35
    rows, total = review._lines(rfq, quote, {}, {("rice","袋"):[30]}, None)
    assert [r["rate"] for r in rows] == [5, 7] and total == 120
    assert not rows[0]["alerts"] and rows[1]["alerts"] == ["超协议限价"]
    quote.items[0].stock_uom = "个"
    rows, total = review._lines(rfq, quote, {}, {}, None)
    assert rows[1]["errors"] and total is None
    quote.items = [line("a"), line("a")]
    rows, total = review._lines(rfq, quote, {}, {}, None)
    assert rows[0]["errors"] == ["重复报价"] and rows[1]["errors"] == ["缺少报价"]
    assert total is None


def test_stale_unauthorised_and_incomplete_decisions_never_post():
    basis = dict(version="current", can_review=True, accepts=True, rows=[{"id":"row1","alerts":[]}],
                 problems=[], alerts=1)
    with (patch.object(review, "_pair", return_value=(frappe._dict(name="Q"), frappe._dict(name="I"), None)),
          patch.object(review, "_details", return_value=basis), patch.object(review, "_save") as save,
          patch.object(review, "_write") as log):
        for version, action, note, items in [
            ("stale", "approve", "reason", []), ("current", "return", "", []),
            ("current", "return", "reason", ["elsewhere"]), ("current", "approve", "", [])]:
            with pytest.raises(frappe.ValidationError):
                review.decide("Q", version, action, note, items)
        basis["problems"] = ["过期"]
        with pytest.raises(frappe.ValidationError):
            review.decide("Q", "current", "approve", "reason")
        basis["can_review"] = False
        with pytest.raises(frappe.PermissionError):
            review.decide("Q", "current", "approve", "reason")
        save.assert_not_called()
        log.assert_not_called()


def test_submission_capability_is_document_scoped_and_released_on_failure():
    class Doc:
        def submit(self):
            review.check_submission(self)
            with pytest.raises(frappe.ValidationError):
                review.check_submission(Doc())
            raise ValueError("stop")
    doc = Doc()
    with pytest.raises(ValueError):
        review._save(doc, submit=True)
    with pytest.raises(frappe.ValidationError):
        review.check_submission(doc)


def test_analysis_only_includes_numeric_review_facts():
    from tongjianyun.canteen_ops import briefing
    data = dict(canteen="A", supplier="vendor", terms="private", version="hash", date="2026-12-14",
                rows=[dict(alerts=["零价"], errors=[], samples=0, reference=None, title="secret")],
                alerts=1, comparable=0, problems=[])
    with patch.object(briefing,"check_access"), patch.object(review,"detail",return_value=data):
        report = review.report(frappe._dict(name="A"), "Q")
        assert set(type(x) for x in report["facts"].values()) == {int}
        assert not any(word in str(report) for word in ("private", "secret", "vendor"))
        with pytest.raises(frappe.PermissionError):
            review.report(frappe._dict(name="B"), "Q")


def test_order_preview_and_conversion_only_use_remaining_rows_of_the_award():
    ib = review.ib
    doc = frappe._dict(docstatus=1, **{ib.AWARD: "Q"})
    info = frappe._dict(requests=["A", "B", "C"])
    offer = frappe._dict(name="Q", approved=True, current=True, amount=120)
    projection = frappe._dict(orders=[], quotes=[offer])
    entries = {"A": {"quotes": [dict(name="other", rows=99, past_due=90), dict(name="Q", rows=100, past_due=21)]},
               "B": {"quotes": [dict(name="Q", rows=32, past_due=8)]}, "C": {"quotes": []}}
    with (patch.object(frappe, "has_permission", return_value=True) as allowed,
          patch.object(ib, "inquiry", return_value=(doc, info)) as inquiry,
          patch.object(ib, "project", return_value=projection),
          patch.object(ib.request_progress, "detail", side_effect=entries.get),
          patch.object(ib.request_progress, "make_order", side_effect=lambda req, *_: {"purchase_order": req}) as make):
        preview = ib.order_preview("RFQ", "Q")
        inquiry.assert_called_with("RFQ", lock=False)
        assert (preview["rows"], preview["past_due"]) == (132, 29)
        make.assert_not_called()
        assert ib.convert("RFQ", "2026-12-16", quotation="Q") == ["A", "B"]
        inquiry.assert_called_with("RFQ", lock=True)
        assert [c.args for c in make.call_args_list] == [("A", "Q", "2026-12-16"), ("B", "Q", "2026-12-16")]
        doc[ib.AWARD] = "new"
        with pytest.raises(frappe.ValidationError):
            ib.convert("RFQ", "2026-12-16", quotation="Q")
        assert make.call_count == 2
        allowed.return_value = False
        with pytest.raises(frappe.PermissionError):
            ib.order_preview("RFQ", "new")


def test_existing_orders_and_source_draft_skip_arrival_prompt():
    ib = review.ib
    doc = frappe._dict(docstatus=1, custom_tjy_source_order="original", **{ib.AWARD: "Q"})
    offer = frappe._dict(name="Q", approved=True, current=True, amount=120)
    projection = frappe._dict(orders=["existing"], quotes=[offer])
    with (patch.object(frappe, "has_permission", return_value=True),
          patch.object(ib, "inquiry", return_value=(doc, None)),
          patch.object(ib, "project", return_value=projection),
          patch.object(ib.request_progress, "detail") as lookup,
          patch.object(ib.meal_purchasing, "apply_supplier_quotation") as apply):
        assert ib.order_preview("RFQ", "Q")["orders"] == ["existing"]
        assert ib.convert("RFQ") == ["existing"]
        apply.assert_not_called()
        projection.orders.clear()
        preview = ib.order_preview("RFQ", "Q")
        assert preview["source_order"] and preview["past_due"] == 0
        apply.assert_not_called()
        assert ib.convert("RFQ") == ["original"]
        apply.assert_called_once_with("original", "Q")
        lookup.assert_not_called()
