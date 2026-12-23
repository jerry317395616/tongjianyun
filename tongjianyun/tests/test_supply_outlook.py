from collections import defaultdict
from datetime import date, timedelta
from decimal import Decimal
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import Mock, patch

import frappe

from tongjianyun.canteen_ops import supply_outlook as outlook, supply_scores as scores

DAY = date(2026, 12, 11)
LATER = DAY + timedelta(days=3)
KEY = ("rice", "raw")


def demand(qty):
    return [dict(item_code="rice", planned_qty=qty, stock_uom="kg")]


def context(available, pack=1):
    item = frappe._dict(name="rice", item_name="大米", stock_uom="kg", purchase_uom="bag" if pack > 1 else "kg",
                        uoms=[frappe._dict(uom="bag", conversion_factor=pack)])
    return dict(items={"rice": item}, bins={KEY: frappe._dict(actual_qty=available)}, whole_uoms={"bag": True},
                purchase_orders=[], requests=[], owned_plan_names={"PLAN"}, excluded_supply=[])


def stock(qty, expiry=LATER):
    lot = frappe._dict(item_code="rice", lot_key="lot", receiving="RCV", manufactured_on=DAY, expires_on=expiry,
                       quantity=qty, to_warehouse="raw")
    balances, lots = outlook.inventory.lot_balances([lot])
    return dict(balances=balances, lots=lots, eligible=set(lots), free_used=defaultdict(Decimal))


class SupplyAllocationTests(TestCase):
    def setUp(self):
        self.week = frappe._dict(name="week", raw_material_warehouse="raw", material_request="MR")
        self.enterContext(patch.object(outlook.procurement, "_quantity_precision", return_value=3))
        self.prepared = defaultdict(Decimal)
        self.source = dict(item_code="rice", warehouse="raw", schedule_date=DAY, source_plan_parent="PLAN",
                           source_item_code="rice", source_warehouse="raw", docstatus=1)

    def allocate(self, needs, ctx, lots):
        return outlook._allocate(self.week, needs, self.prepared, lots, ctx, DAY, [])

    def test_received_ordered_and_requested_are_disjoint_and_not_reused_next_day(self):
        ctx = context(5)
        ctx["bins"][KEY].reserved_qty = 1
        ctx["purchase_orders"] = [frappe._dict(self.source, name="PO-line", qty=5, received_qty=3, conversion_factor=1)]
        ctx["requests"] = [frappe._dict(self.source, name="MR-line", material_request="MR", stock_qty=9,
                                        ordered_qty=5, received_qty=3)]
        self.prepared[DAY, "rice"] = Decimal("1")
        first, second = self.allocate({LATER: demand(5), DAY: demand(8)}, ctx, stock(6))
        self.assertEqual((first["available"], first["issued"], first["expected"], first["requested"]), (5, 1, 2, 1))
        self.assertEqual((second["available"], second["expected"], second["requested"], second["shortage"]),
                         (0, 0, 3, 2))

    def test_overdue_late_and_unverified_supply_cannot_cover_an_earlier_meal(self):
        ctx = context(10)
        ctx["purchase_orders"] = [
            frappe._dict(self.source, name="late", qty=4, received_qty=0, schedule_date=LATER),
            frappe._dict(self.source, name="stale", qty=6, received_qty=0, schedule_date=DAY - timedelta(days=1)),
            frappe._dict(self.source, name="other", qty=5, received_qty=0, source_plan_parent="OTHER"),
        ]
        first, second = self.allocate({DAY: demand(3), LATER: demand(5)}, ctx, stock(10, DAY-timedelta(days=1)))
        self.assertEqual((first["shortage"], second["expected"], second["shortage"]), (3, 4, 1))
        self.assertEqual(len(ctx["excluded_supply"]), 1)

    def test_two_weeks_cannot_allocate_the_same_unclaimed_quantity(self):
        lots = stock(12)
        one = self.allocate({DAY: demand(3)}, context(5), lots)
        two = self.allocate({LATER: demand(4)}, context(5), lots)
        self.assertEqual(one[0]["available"], 3)
        self.assertEqual((two[0]["available"], two[0]["shortage"]), (2, 2))

    def test_pack_surplus_reduces_advice_without_claiming_stock_is_on_hand(self):
        rows = self.allocate({DAY: demand(2), LATER: demand(3)}, context(0, pack=5), stock(0))
        self.assertEqual([r["purchase_qty"] for r in rows], [1, 0])
        self.assertEqual([r["shortage"] for r in rows], [2, 3])
        self.assertEqual(rows[1]["surplus"], 3)

    def test_issued_stock_is_net_of_returns_and_waste_and_valid_on_service_day(self):
        entries = [frappe._dict(name=key, custom_meal_action=key, custom_meal_kitchen_day="day")
                   for key in ("领用", "退料", "损耗")]
        moves = [frappe._dict(source_type="Stock Entry", item_code="rice", manufactured_on=DAY, expires_on=expires,
                              source=key, quantity=n, from_warehouse="kitchen" if key != "领用" else "raw",
                              to_warehouse="kitchen" if key == "领用" else None)
                 for key, n, expires in (("领用", 7, LATER), ("退料", 2, LATER), ("损耗", 1, LATER), ("领用", 9, DAY))]
        with patch.object(frappe, "get_all", return_value=entries):
            result = outlook._issued(frappe._dict(company="A", kitchen_warehouse="kitchen"),
                                     self.week, {"day": LATER}, moves)
        self.assertEqual(result[LATER, "rice"], 4)


class OutlookScopeTests(TestCase):
    def test_supplier_with_buyer_role_and_non_procurement_users_are_excluded(self):
        with patch.object(outlook, "frappe") as api:
            api.session.user = "person"
            api.db.exists.return_value = api.has_permission.return_value = True
            for roles, allowed in (({"采购经办员", "供应商门户"}, False), ({"班级教师"}, False),
                                   ({"库存主管"}, True), ({"采购经办员"}, True)):
                with patch.object(outlook.c, "roles", return_value=roles):
                    self.assertEqual(outlook.is_allowed(), allowed)
            api.db.exists.return_value = False
            with patch.object(outlook.c, "roles", return_value={"库存主管"}):
                self.assertFalse(outlook.is_allowed())

    def test_company_or_canteen_permissions_override_a_shared_document(self):
        site = frappe._dict(name="site", company="A", service_mode="自主经营")
        with (patch.object(outlook, "frappe") as api, patch.object(outlook, "is_allowed", return_value=True),
              patch.object(outlook.service_flow, "site_for_user", return_value=site)):
            api.session.user = "person"
            for companies, sites in (({"B"}, set()), ({"A"}, {"other"})):
                with (patch.object(outlook, "allowed_companies", return_value=companies),
                      patch.object(outlook.c, "allowed_values", return_value=sites),
                      self.assertRaises(frappe.PermissionError)):
                    outlook._scope("site", DAY)


class ScoreTests(TestCase):
    def test_missing_indicators_excluded_but_real_zero_preserved(self):
        row = scores._score("S", 1, {"on_time": [0], "quality": [100]}, scores.DEFAULT_WEIGHTS)
        self.assertIsNone(row["price"])
        self.assertEqual((row["score"], row["coverage"], row["on_time"]), (60, 50, 0))
        self.assertIsNone(scores._score("S", 1, {}, scores.DEFAULT_WEIGHTS)["score"])
        factors = scores.weights(dict(scores.DEFAULT_WEIGHTS, quality=20, on_time=30))
        self.assertEqual(scores._score("S", 1, {"on_time": [0], "quality": [100]}, factors)["score"], 40)

    def test_weights_are_closed_and_normalized(self):
        for invalid in ({}, dict(scores.DEFAULT_WEIGHTS, quantity=True), dict(scores.DEFAULT_WEIGHTS, price=-1),
                        dict(scores.DEFAULT_WEIGHTS, extra=10), dict(scores.DEFAULT_WEIGHTS, quality=90), "not JSON"):
            with self.subTest(invalid=invalid), self.assertRaises(frappe.ValidationError):
                scores.weights(invalid)

    def test_quality_and_quantity_have_different_denominators(self):
        samples = defaultdict(list)
        batch = frappe._dict(docstatus=1, progress="配送", expected_on=DAY)
        receipt = frappe._dict(docstatus=1, arrived_at=LATER, name="R1")
        line = frappe._dict(delivery_item="D1", expected_qty=10, accepted_qty=6, rejected_qty=2, reason="拒收")
        scores._shipment(samples, batch, receipt, [line], LATER)
        self.assertEqual((samples["quality"], samples["quantity"], samples["on_time"]), ([75], [80], [0]))
        self.assertEqual(samples["resolution"], [0])
        scores._shipment(samples, batch, None, [], LATER)
        self.assertEqual(samples["on_time"], [0])

    def test_only_distinct_complete_baskets_can_supply_price_evidence(self):
        site = frappe._dict(company="A", name="site")
        quotes = [frappe._dict(supplier=s, name=n, creation=i, docstatus=1)
                  for i, (s, n) in enumerate((("a", "1"), ("a", "2"), ("b", "3"), ("c", "4")))]
        observations = defaultdict(lambda: defaultdict(list))
        with (patch.object(frappe, "has_permission", return_value=True),
              patch.object(scores.home_tasks, "visible", return_value=[frappe._dict(name="RFQ")]),
              patch.object(frappe, "get_doc", return_value=SimpleNamespace(items=[])),
              patch.object(scores.inquiry_board, "source_info", return_value=frappe._dict(canteen="site")),
              patch.object(scores.inquiry_board, "offers", return_value=(quotes, defaultdict(list))),
              patch.object(scores.inquiry_board, "basket", side_effect=[({}, n) for n in (10, 100, 200, None)])):
            scores._prices(site, ("between", [DAY, LATER]), observations)
        self.assertEqual(observations["a"]["price"], [100])
        self.assertEqual(observations["b"]["price"], [75])
        self.assertNotIn("c", observations)


class OutlookActionTests(TestCase):
    def setUp(self):
        self.site = frappe._dict(name="site", company="A")
        self.week = frappe._dict(name="week", week_start=DAY, week_end=LATER, stock_reviewed=1)
        self.enterContext(patch.object(outlook, "_scope", return_value=(self.site, DAY, LATER)))
        self.enterContext(patch.object(outlook, "_weeks", return_value=[self.week]))
        self.enterContext(patch.object(outlook.c, "lock_company"))
        self.enterContext(patch.object(outlook, "_buyer", return_value=True))
        self.enterContext(patch.object(frappe, "has_permission", return_value=True))

    def test_preview_does_not_write_and_flow_receives_only_numbers(self):
        with (patch.object(outlook, "_scope", return_value=(self.site, DAY, DAY+timedelta(days=6))),
              patch.object(outlook, "_weeks", return_value=[]),
              patch.object(outlook.supply_scores, "evaluate", return_value=[]),
              patch.object(outlook.procurement, "create_material_request") as request,
              patch.object(outlook.purchasing, "create_delivery") as delivery):
            report = outlook.preview("site", weights=scores.DEFAULT_WEIGHTS)
        self.assertEqual(len(report["days"]), 7)
        self.assertEqual(report["facts"]["无已审核依据天数"], 7)
        self.assertTrue(all(type(n) in (int, float) for n in report["facts"].values()))
        request.assert_not_called()
        delivery.assert_not_called()

    def test_purchase_requires_fresh_preview_and_reuses_the_native_generator(self):
        token = "a" * 64
        with (patch.object(outlook, "_draft", return_value={"can_create": True, "fingerprint": token}),
              patch.object(outlook.procurement, "create_material_request",
                           return_value={"name": "MR", "created": True}) as submit):
            with self.assertRaises(frappe.ValidationError):
                outlook.create_draft("site", DAY, "b" * 64)
            submit.assert_not_called()
            self.assertEqual(outlook.create_draft("site", DAY, token)["name"], "MR")
            submit.assert_called_once_with("week")

    def test_existing_request_is_linked_without_another_creation_offer(self):
        self.week.material_request = "MR"
        with (patch.object(outlook, "frappe") as api, patch.object(outlook.procurement, "get_procurement_preview") as preview):
            api.db.exists.return_value = api.has_permission.return_value = True
            draft = outlook._draft(self.site, self.week, DAY)
        self.assertEqual(draft["existing"], "MR")
        self.assertFalse(draft["can_create"])
        preview.assert_not_called()

    def test_week_draft_shows_all_non_expired_lines_and_never_creates_from_display_quantities(self):
        lines = [dict(meal_date=day, status="purchase", item_code="rice", item_name="Rice",
                      purchase_qty=qty, purchase_uom="kg") for day, qty in
                 ((DAY - timedelta(days=1), 4), (DAY, 1), (LATER, 2), (LATER, 0))]
        data = dict(rows=lines, blockers=[], basis_hash="hash")
        with (patch.object(frappe, "db", Mock()) as db,
              patch.object(outlook.procurement, "get_procurement_preview", return_value=data),
              patch.object(outlook.procurement, "create_material_request") as create):
            db.exists.return_value = False
            draft = outlook._draft(self.site, self.week, DAY)
            self.assertEqual([x["qty"] for x in draft["items"]], [1, 2])
            self.assertTrue(draft["can_create"])
            lines[1]["purchase_qty"] = 3
            self.assertNotEqual(draft["fingerprint"], outlook._draft(self.site, self.week, DAY)["fingerprint"])
            data["blockers"].append("review")
            self.assertFalse(outlook._draft(self.site, self.week, DAY)["can_create"])
            create.assert_not_called()

    def test_delivery_only_first_day_and_repeat_opens_pending_draft(self):
        order = frappe._dict(company="A", custom_meal_week="week", name="PO", supplier="S", docstatus=1,
                             schedule_date=DAY, status="To Receive")
        lines = [(frappe._dict(name=str(day), item_code="rice", uom="kg", schedule_date=day), Decimal(1))
                 for day in (LATER, DAY)]
        with (patch.object(outlook.purchasing, "remaining_delivery_items", return_value=lines),
              patch.object(outlook.purchasing, "order_site", return_value="site"),
              patch.object(outlook.c, "linked", return_value=order),
              patch.object(outlook.purchasing, "create_delivery", return_value="D1") as create,
              patch.object(outlook.purchasing, "delivery_drafts", return_value=[]) as drafts,
              patch.object(frappe, "get_all", return_value=[frappe._dict(
                  parent="D1", order_item=str(DAY), quantity=1)])):
            first, later = outlook._delivery_plan(self.site, order, DAY, LATER)
            self.assertTrue(first["can_create"])
            self.assertIsNone(later["fingerprint"])
            self.assertFalse(later["can_create"])
            self.assertEqual(first["date"], str(DAY))
            self.assertEqual(len(first["lines"]), 1)
            self.assertTrue(outlook.create_delivery("site", DAY, "PO", first["fingerprint"])["created"])
            drafts.return_value = ["D1"]
            self.assertFalse(outlook.create_delivery("site", DAY, "PO", first["fingerprint"])["created"])
            create.assert_called_once_with("PO", None)


def test_committed_quantity_is_order_line_scoped_and_never_reused_or_treated_as_inventory():
    orders = [dict(date=DAY, qty=Decimal(6), source="L")]
    promises = {"L": [dict(date=DAY, qty=Decimal(2), status="配送"),
                      dict(date=LATER, qty=Decimal(1), status="到货")],
                "unrelated": [dict(date=DAY, qty=Decimal(8), status="配送")]}
    expected, first = outlook._incoming(orders, promises, Decimal(4), DAY)
    assert expected == 4 and first == dict(confirmed=2, unconfirmed=2, transit=2, arrived=0)
    expected, last = outlook._incoming(orders, promises, Decimal(3), LATER)
    assert expected == 2 and last == dict(confirmed=1, unconfirmed=1, transit=0, arrived=1)


def test_response_samples_count_each_invitee_once_and_never_change_the_weighted_score():
    samples = defaultdict(lambda: defaultdict(list))
    scores._responses(["A", "A", "B"], {"A", "C"}, samples)
    assert samples["A"]["response"] == [100] and samples["B"]["response"] == [0]
    assert "C" not in samples
    assert scores._score("B", 0, samples["B"], scores.DEFAULT_WEIGHTS)["score"] is None
    samples["B"]["on_time"] = [100]
    assert scores._score("B", 1, samples["B"], scores.DEFAULT_WEIGHTS)["score"] == 100
