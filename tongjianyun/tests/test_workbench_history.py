import json
from datetime import date
from unittest import TestCase
from unittest.mock import patch

import frappe

from tongjianyun.canteen_ops import common as c, home_history as history


def event(*changes, doctype=None, name=None):
    return frappe._dict(ref_doctype=doctype, docname=name, creation="2026-12-07 09:15:00",
                        data=json.dumps({"changed": changes}, ensure_ascii=False))


class WorkbenchHistoryTests(TestCase):
    def test_marks_real_submission_and_skips_draft_edits_and_cancellations(self):
        doc = frappe._dict(doctype=c.RECEIVING, docstatus=1)
        self.assertEqual(history._milestones(doc, event(["docstatus", 0, 1]), "tester"), ["复核到货验收"])
        self.assertEqual(history._milestones(doc, event(["remarks", "", "已核对"]), "tester"), [])
        doc.docstatus = 2
        self.assertEqual(history._milestones(doc, event(["docstatus", 0, 1]), "tester"), [])

    def test_quote_confirmation_requires_current_snapshot_and_actor(self):
        proof = json.dumps({"confirmed": True, "confirmed_by": "buyer", "confirmed_at": "2026-12-07"})
        doc = frappe._dict(doctype="Purchase Order", docstatus=0, custom_meal_quote_snapshot=proof)
        saved = event(["custom_meal_quote_snapshot", None, proof])
        self.assertEqual(history._milestones(doc, saved, "buyer"), ["确认采购报价"])
        self.assertEqual(history._milestones(doc, saved, "other"), [])
        doc.custom_meal_quote_snapshot = None
        self.assertEqual(history._milestones(doc, saved, "buyer"), [])

    def test_personal_history_checks_canteen_company_and_document_permission(self):
        site = frappe._dict(name="A", company="甲园", canteen_name="甲园食堂")
        docs = {
            "mine": frappe._dict(doctype=c.RECEIVING, name="mine", company="甲园", canteen="A", docstatus=1),
            "other": frappe._dict(doctype=c.RECEIVING, name="other", company="乙园", canteen="A", docstatus=1),
            "private": frappe._dict(doctype=c.RECEIVING, name="private", company="甲园", canteen="A", docstatus=1),
        }
        with patch.object(history, "frappe") as api:
            api.session.user = "tester"
            api.db.exists.return_value = True
            api.has_permission.side_effect = lambda *args, **kwargs: kwargs.get("doc") != docs["private"]
            api.get_all.return_value = [event(["docstatus", 0, 1], doctype=c.RECEIVING, name=name)
                                        for name in ("mine", "other", "private", "mine")]
            api.get_doc.side_effect = lambda dt, name: docs[name]
            result = history.recent({"A": site}, {"A": []}, "2026-12-07")
            self.assertEqual([row["action"]["name"] for row in result], ["mine"])
            self.assertEqual(api.get_all.call_args.kwargs["filters"]["owner"], "tester")
            self.assertEqual(api.get_all.call_args.kwargs["filters"]["creation"], (">=", date(2026, 12, 1)))
