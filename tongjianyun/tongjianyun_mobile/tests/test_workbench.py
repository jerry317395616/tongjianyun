"""Run with an initialized Frappe site. No requests to providers or live writes."""

from datetime import date, datetime
import json
import unittest
from unittest.mock import patch

import frappe

from tongjianyun import business_roles as r
from tongjianyun.tongjianyun_mobile import (
    access as a,
    assistant,
    bridge,
    journal,
    notifications,
    preferences as p,
    reviews,
    scanning,
    stock,
    web,
    workbench,
)


class TestMobileWorkbench(unittest.TestCase):
    def setUp(self):
        self.ctx = frappe._dict(
            actor="worker",
            roles={r.STOCK, r.KITCHEN},
            admin=False,
            regional=False,
            co="School",
            id="C",
            today=date(2026, 12, 22),
            day=date(2026, 12, 22),
            now=datetime(2026, 12, 22, 10),
            filters={"company": "School", "canteen": "C"},
            policy={},
            actions={"issue": "申请", "dispatch": "出库"},
            features={"reviews": "待审核"},
            stores={"W": "W"},
            denied=set(),
        )

    def tearDown(self):
        frappe.clear_last_message()

    def test_role_defaults_are_valid_features(self):
        for shortcuts in p.DEFAULTS.values():
            self.assertFalse(set(shortcuts.split()) - p.all_apps().keys())
        self.assertFalse(a.allowed(frappe._dict(regional=True)))
        self.assertFalse(
            reviews.categories(frappe._dict(regional=True, features={"reviews": "X"}))
        )

    def test_multi_post_hide_wins_and_pinning_does_not_grant(self):
        self.ctx.policy = {
            "roles": {
                r.STOCK: {"hidden": ["inventory"], "focus": "progress"},
                r.KITCHEN: {"hidden": ["visit"], "muted": ["alarm"], "focus": "quick"},
            },
            "muted": ["health"],
        }
        self.assertEqual(p.blocked(self.ctx), {"inventory", "visit"})
        with patch.object(
            p,
            "_read",
            return_value=(
                {"shortcuts": ["inventory", "reviews"], "ding": True},
                "v",
                "",
            ),
        ):
            prefs = p.present(self.ctx)
        self.assertEqual(prefs["pins"], ["reviews"])
        self.assertEqual(prefs["hot"], ["reviews", "dispatch", "issue"])
        self.assertEqual(prefs["focus"], "todo")
        self.assertFalse(prefs["ding"])
        self.assertFalse({"alarm", "health"} & prefs["channels"].keys())
        self.ctx.admin = True
        self.assertFalse(p.blocked(self.ctx))

    def test_invalid_shortcuts_and_foreign_point_ids(self):
        for role in [
            {"focus": "quick", "shortcuts": ["issue", "issue"]},
            {"focus": "todo", "shortcuts": ["dispatch"], "hidden": ["dispatch"]},
            {"focus": "other"},
            {"focus": "quick", "shortcuts": list(p.all_apps())[:9]},
        ]:
            with self.assertRaises(frappe.ValidationError):
                p._checked_role(role)
        with self.assertRaises(frappe.ValidationError):
            p._places([{"id": "foreign", "title": "洗消间"}], {})
        self.assertEqual(
            p._places([{"id": "existing", "title": " 洗消间 "}], {"existing": "仓库"}),
            {"existing": "洗消间"},
        )

    def test_scanner_types_and_old_sample_links(self):
        for kind in ("FOOD", "DEVICE", "SAMPLE", "MEAL", "PLACE"):
            self.assertEqual(
                scanning._parse("TGY-" + kind + ":ABC", "test"), (kind, "ABC")
            )
        self.assertEqual(scanning._parse("0612345", "test"), ("", "0612345"))
        self.assertEqual(
            scanning._parse("https://test/app/tongjianyun-food-sample/ID", "test"),
            ("SAMPLE", "ID"),
        )
        for bad in [
            "TGY-FOOD:",
            "TGY-USER:user",
            "//other/desk/tongjianyun-food-sample/ID",
            "https://another/app/tongjianyun-food-sample/ID",
            "/desk/user/x",
            "ID\nNO",
        ]:
            with self.assertRaises(frappe.ValidationError):
                scanning._parse(bad, "test")

    def test_ocr_preserves_evidence_not_unlabelled_numerals(self):
        rows = ["采购单 123456", "净重 5.2 kg", "日期 2026-9-10"]
        out = assistant.extract(rows)
        self.assertEqual(out["lines"], rows)
        self.assertEqual(out["values"], [dict(value="5.2", unit="kg", source=rows[1])])
        self.assertEqual(out["dates"], ["2026-09-10"])

    def test_events_deduplicate_and_follow_status_not_just_doc(self):
        row = dict(
            kind="sample", day="2026-12-20", deadline=True, title="处理", key="S"
        )
        waiting = dict(row, waiting=True, key="W")
        ordered = workbench._events(self.ctx, [waiting, row, row])
        self.assertEqual(len(ordered), 2)
        self.assertTrue(ordered[0]["late"])
        self.assertEqual(ordered[0]["key"], "S")
        allowed = {"channels": {"sample": "留样"}, "muted": [], "seen": []}
        self.assertEqual(notifications.eligible(ordered, allowed), ordered[:1])
        self.assertFalse(
            notifications.eligible(ordered, {**allowed, "muted": ["sample"]})
        )
        self.assertFalse(
            notifications.eligible(ordered, {**allowed, "seen": [ordered[0]["event"]]})
        )
        newer = workbench._events(self.ctx, [dict(row, version=2)])[0]
        self.assertNotEqual(newer["event"], ordered[0]["event"])

    def test_sync_only_current_actor_and_no_drafts(self):
        with (
            patch.object(frappe.db, "table_exists", return_value=True),
            patch.object(frappe, "get_all") as select,
        ):
            select.return_value = [
                frappe._dict(device="dev", pending=1, uncertain=2, drafts=4)
            ]
            row = workbench.sync_task(self.ctx)[0]
            self.assertEqual(row["count"], 3)
            self.assertTrue(row["alert"])
            self.assertEqual(
                select.call_args.kwargs["filters"]["actor"], self.ctx.actor
            )
            self.assertEqual(select.call_args.kwargs["filters"]["canteen"], "C")
            self.assertNotIn("device", row)
            self.ctx.regional = True
            self.assertFalse(workbench.sync_task(self.ctx))
            select.assert_called_once()

    def test_journal_retries_do_not_call_original_action(self):
        data = {"uid": "0123456789abcdef", "user": "u", "qty": 10}
        existing = frappe._dict(
            digest=a.digest(data), payload=json.dumps({"result": {"id": "saved"}})
        )
        with patch.object(frappe.db, "get_value", return_value=existing):
            self.assertEqual(
                journal.run(self.ctx, "count", data, None),
                {"id": "saved", "duplicate": True},
            )
            with self.assertRaises(frappe.ValidationError):
                journal.run(self.ctx, "count", {**data, "qty": 11}, None)

    def test_approval_stale_and_unavailable_decisions_are_blocked(self):
        card = {"key": "R", "version": "v2", "choices": {"approve": "审核通过"}}
        data = {"key": "R", "category": "issue", "op": "approve", "stamp": "prior"}
        with (
            patch.object(reviews, "inspect", return_value=card),
            patch.object(reviews.registers, "change") as change,
        ):
            with self.assertRaises(frappe.ValidationError):
                reviews._commit(self.ctx, "reviews", data)
            data["stamp"] = a.digest(card)
            with self.assertRaises(frappe.PermissionError):
                reviews._commit(self.ctx, "reviews", {**data, "op": "submit"})
            change.assert_not_called()
            self.assertEqual(
                reviews._commit(self.ctx, "reviews", data)["state"], "审核通过"
            )
            change.assert_called_once_with(
                "School", "C", "issue", "R", "v2", "审核通过", ""
            )

    def test_my_own_and_other_school_docs_are_denied(self):
        with (
            patch.object(frappe.db, "exists", return_value=True),
            patch.object(reviews.c, "linked") as linked,
        ):
            for company, owner in [("School", "worker"), ("Other", "creator")]:
                linked.return_value = frappe._dict(
                    company=company, owner=owner, docstatus=0
                )
                with self.assertRaises(frappe.PermissionError):
                    reviews._doc(self.ctx, "order", "doc", True)

    def test_historical_reconciliation_never_posts_again(self):
        data = dict(key="I", entry="SE", op="核对并关联", version="v")
        doc = frappe._dict(
            state="已审核", modified="v", payload=json.dumps({"values": {"库房": "W"}})
        )
        with (
            patch.object(stock.registers, "get_record", return_value=doc),
            patch.object(bridge, "reconcile_issue", return_value="SE") as confirm,
            patch.object(stock.registers, "stock_draft") as posting,
        ):
            result = stock.dispatch(self.ctx, "dispatch", data)
            self.assertEqual(result["state"], "已关联历史出库")
            confirm.assert_called_once_with("School", "C", "I", "v", "SE")
            del self.ctx.actions["issue"]
            with self.assertRaises(frappe.PermissionError):
                stock.dispatch(self.ctx, "dispatch", data)
            posting.assert_not_called()

    def test_pwa_static_assets_only(self):
        self.assertEqual(web.asset("../access.py").status_code, 404)
        sw = web.asset("worker.js")
        self.assertEqual(sw.headers["Service-Worker-Allowed"], "/mobile_work")
        self.assertNotIn("__MW_ASSETS__", sw.get_data(as_text=True))
        self.assertIn(web.url("workspace.js"), sw.get_data(as_text=True))
        self.assertNotIn("workbench.feed", sw.get_data(as_text=True))
        self.assertEqual(web.manifest()["start_url"], "/mobile_work")
        self.assertTrue(web.asset("icon-192.png").data.startswith(b"\x89PNG"))
