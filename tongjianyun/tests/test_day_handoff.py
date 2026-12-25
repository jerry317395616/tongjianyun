from types import SimpleNamespace as Obj
from unittest import TestCase
from unittest.mock import patch

from tongjianyun.canteen_ops import day_checks, payment_review as pay


class HandoffTests(TestCase):
    def test_sample_evidence_counts_only_submitted_distinct_dishes_per_served_slot(self):
        meals = [Obj(meal_type=slot, actual_confirmed=confirmed, actual_headcount=people)
                 for slot, confirmed, people in [("早", 1, 10), ("中", 0, 0), ("晚", 1, 0)]]
        menus = {m.meal_type: dict(dishes=[{"recipe": "a"}, {"recipe": "b"}]) for m in meals}
        rows = [Obj(meal_type=slot, dish=dish, docstatus=status)
                for slot, dish, status in [("早", "a", 1), ("早", "a", 1), ("早", "b", 0), ("中", "b", 1)]]
        result = day_checks.summarize(meals, menus, rows, ["open"], True)
        self.assertEqual((result["expected"], result["covered"], result["pending"]), (2, 1, ["中"]))
        self.assertEqual(len(result["blockers"]), 2)
        self.assertFalse(day_checks.summarize(meals, menus, rows, [], False)["blockers"])
        rows[2].docstatus = 1
        self.assertFalse(day_checks.summarize(meals, menus, rows, [], True)["blockers"])

    def test_missing_menu_does_not_pass_required_sampling(self):
        meal = Obj(meal_type="早", actual_confirmed=True, actual_headcount=1)
        self.assertTrue(day_checks.summarize([meal], {}, [], [], True)["blockers"])

    def test_payment_reference_repeated_and_mixed(self):
        r = Obj(reference_doctype="Purchase Invoice", reference_name="A", allocated_amount=2)
        self.assertEqual(pay._allocations(Obj(references=[r, r])), {"A": 4})
        self.assertFalse(pay._allocations(Obj(references=[r, Obj(reference_doctype="Purchase Order")])))

    def test_draft_checks_are_not_reapplied_to_posted_amounts(self):
        invoice = Obj(currency="CNY", party_account_currency=None, outstanding_amount=4, on_hold=True)
        self.assertEqual(len(pay._issues(invoice, 5, "CNY", True)), 2)
        self.assertFalse(pay._issues(invoice, 5, "CNY", False))

    def test_chain_excludes_hidden_and_unbilled_receipt_lines(self):
        inv = Obj(company="A", supplier="S", items=[Obj(purchase_receipt=k, pr_detail=k+"-1") for k in "AB"])
        with patch.object(pay, "_visible", side_effect=[[Obj(name="A")], [], []]) as visible, \
                patch.object(pay.frappe, "get_all", return_value=[]) as orders:
            result = pay._chain(inv, "C")
        self.assertTrue(result["partial"])
        self.assertEqual(orders.call_args.kwargs["filters"]["name"], ("in", ["A-1"]))
        self.assertEqual(visible.call_args.args[1]["return_against"], ("in", ["A"]))
