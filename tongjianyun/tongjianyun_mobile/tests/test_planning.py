"""Offline decision tests. Mocks replace the final business mutations."""

from datetime import date, datetime
from unittest import TestCase
from unittest.mock import Mock, patch
import frappe

from tongjianyun.tongjianyun_mobile import (
    access as a,
    office,
    rfqs,
    sourcing,
    weekly,
    workbench,
)


class TestPlanning(TestCase):
    def setUp(self):
        self.ctx = frappe._dict(
            co="S",
            id="C",
            actor="worker",
            site=frappe._dict(raw_warehouse="W"),
            stores={"W": "W"},
            filters={"company": "S", "canteen": "C"},
            day=date(2026, 12, 23),
            today=date(2026, 12, 23),
            now=datetime(2026, 12, 23, 9, 0),
            roles={a.r.BUYER},
            regional=False,
            manager=False,
            denied=set(),
            actions={"request": "申购", "orders": "订单"},
            features={"supply": "采购与配送"},
        )

    def tearDown(self):
        frappe.clear_last_message()

    def test_week_date_and_disclosure(self):
        doc = dict(
            name="P",
            version="2",
            digest="D",
            editable=True,
            can_publish=True,
            meal_week="W",
            start="2026-12-21",
            state=0,
            meals=[],
            operator="school",
            origins="",
            additives="",
            extras={},
            change_notice="",
            feedback=["private"],
            suppliers=["supplier"],
            key="private",
        )
        self.assertEqual(str(weekly.monday(self.ctx)), doc["start"])
        with (
            patch.object(weekly, "_publication", return_value=doc),
            patch.object(weekly.public, "save", return_value="P") as save,
        ):
            view = weekly.publication(self.ctx)
            self.assertFalse(set(view) & {"feedback", "key", "suppliers", "digest"})
            args = dict(
                op="publish",
                stamp=view["stamp"],
                confirmed="true",
                info=dict(operator_name="school", origins="", additives=""),
            )
            with self.assertRaises(frappe.ValidationError):
                weekly.change_publication(self.ctx, args)
            args["confirmed"] = True
            doc["digest"] = "new"
            with self.assertRaises(frappe.ValidationError):
                weekly.change_publication(self.ctx, args)
            doc["digest"] = "D"
            with self.assertRaises(frappe.ValidationError):
                weekly.change_publication(self.ctx, dict(args, info={"secret": "x"}))
            save.assert_not_called()
            weekly.change_publication(self.ctx, dict(args, op="save"))
            self.assertEqual(save.call_args.kwargs["publish"], 0)
            weekly.change_publication(self.ctx, args)
            self.assertEqual(save.call_args.kwargs["publish"], 1)
            self.assertEqual(save.call_args.kwargs["version"], "2")

    def test_missing_warehouse_and_stale_stock(self):
        args = dict(op="request", week="W", stamp="stale")
        with (
            patch.object(
                sourcing.so, "create_draft", return_value={"name": "D"}
            ) as create,
            patch.object(sourcing.reviews, "accessible", return_value=True),
            patch.object(
                sourcing,
                "forecast",
                return_value=dict(
                    drafts=[dict(week="W", can_create=True, fingerprint="now")]
                ),
            ),
        ):
            with self.assertRaises(frappe.ValidationError):
                sourcing.create_request(self.ctx, args)
            create.assert_not_called()
            self.assertEqual(
                sourcing.create_request(self.ctx, dict(args, stamp="now"))["id"], "D"
            )
            self.ctx.stores = {}
            with self.assertRaises(frappe.PermissionError):
                sourcing.create_request(self.ctx, dict(args, stamp="now"))
            create.assert_called_once()
            self.assertEqual(sourcing.alerts(self.ctx), [])

    def test_outdated_delivery_days_require_confirmation(self):
        preview = dict(rows=5, past_due=2, source_order=False, orders=[])
        card = dict(
            stamp="x",
            name="R",
            preview=preview,
            award="Q",
            quotes=[dict(id="Q", can_award=False)],
        )
        d = dict(key="R", op="convert", quotation="Q", stamp="x")
        with (
            patch.object(sourcing, "comparison", return_value=card),
            patch.object(sourcing.ib, "convert", return_value=["P"]) as convert,
            patch.object(sourcing.ib, "decide") as award,
        ):
            for arrival in ("", "2026-12-20"):
                with self.assertRaises(frappe.ValidationError):
                    sourcing.change(self.ctx, dict(d, arrival=arrival))
            with self.assertRaises(frappe.PermissionError):
                sourcing.change(self.ctx, dict(d, quotation="other"))
            with self.assertRaises(frappe.PermissionError):
                sourcing.change(self.ctx, dict(d, op="award"))
            with self.assertRaises(frappe.ValidationError):
                sourcing.change(self.ctx, dict(d, stamp="old"))
            convert.assert_not_called()
            award.assert_not_called()
            r = sourcing.change(self.ctx, dict(d, arrival="2026-12-24"))
            convert.assert_called_once_with("R", "2026-12-24", "Q")
            self.assertEqual(r["id"], "P")
            preview.update(orders=["P"])
            with self.assertRaises(frappe.PermissionError):
                sourcing.change(self.ctx, dict(d, arrival="2026-12-24"))
            convert.assert_called_once()

    def test_inquiry_uses_only_suppliers_and_lines_from_server(self):
        draft = Mock(name="original")
        draft.name = "R"
        draft.suppliers = [frappe._dict(send_email=0)]
        view = dict(stamp="v", vendors={"A": "A园供应商"})
        data = dict(
            stamp="v",
            subject="采购",
            vendors=["A"],
            key="D",
            deadline="2026-12-23T10:30",
            items=["unsafe"],
            send_email=1,
        )
        with (
            patch.object(rfqs.c, "lock_company"),
            patch.object(rfqs, "prepare", return_value=(view, draft)),
        ):
            for vendors in (["B"], ["A", "A"], [], ["A", 1]):
                with self.assertRaises(frappe.ValidationError):
                    rfqs.create(self.ctx, dict(data, vendors=vendors))
            with self.assertRaises(frappe.ValidationError):
                rfqs.create(self.ctx, dict(data, deadline="2026-12-23T08:00"))
            with self.assertRaises(frappe.ValidationError):
                rfqs.create(self.ctx, dict(data, stamp="old"))
            draft.insert.assert_not_called()
            self.assertEqual(rfqs.create(self.ctx, data)["id"], "R")
            draft.insert.assert_called_once()
            draft.append.assert_called_once_with(
                "suppliers", dict(supplier="A", supplier_name="A园供应商", send_email=0)
            )
            draft.submit.assert_not_called()

    def test_staffing_forwards_no_permissions_or_existing_account(self):
        view = dict(
            editor="transfer",
            stamp="v",
            depts={"A": "教学部"},
            jobs={},
            person={"version": "v1"},
        )
        d = dict(
            stamp="v",
            key="E",
            dept="A",
            op="transfer",
            action="leave",
            roles=["System Manager"],
            user="Admin",
            name="B",
        )
        with (
            patch.object(office, "personnel", return_value=view),
            patch.object(office.organization, "staffing", return_value="E") as save,
        ):
            with self.assertRaises(frappe.PermissionError):
                office.change_personnel(self.ctx, dict(d, op="leave"))
            with self.assertRaises(frappe.ValidationError):
                office.change_personnel(self.ctx, dict(d, dept="B"))
            with self.assertRaises(frappe.ValidationError):
                office.change_personnel(self.ctx, dict(d, stamp="old"))
            save.assert_not_called()
            office.change_personnel(self.ctx, d)
            save.assert_called_once_with(
                "S", dict(id="E", action="transfer", dept="A", job="", version="v1")
            )

    def test_finance_basis_ownership_and_receipt_constraints(self):
        view = dict(
            editor="bill",
            name="S",
            version="v",
            pending=["P"],
            stamp="t",
            can_resolve=True,
            lines=[dict(id="i", disputed=True)],
        )
        data = dict(
            op="invoice",
            key="bill/S",
            stamp="t",
            receipt="P",
            bill_no="I",
            date="2026-12-23",
            bill_total=1,
        )
        with (
            patch.object(office.c, "lock_company"),
            patch.object(office, "statement", return_value=view),
            patch.object(
                office.finance, "make_invoice", return_value="invoice"
            ) as invoice,
            patch.object(
                office.finance, "resolve_statement_row", return_value="S"
            ) as resolve,
        ):
            with self.assertRaises(frappe.ValidationError):
                office.change_funds(self.ctx, dict(data, stamp="old"))
            with self.assertRaises(frappe.PermissionError):
                office.change_funds(self.ctx, dict(data, receipt="other"))
            with self.assertRaises(frappe.ValidationError):
                office.change_funds(self.ctx, dict(data, date="2026-12-24"))
            with self.assertRaises(frappe.PermissionError):
                office.change_funds(self.ctx, dict(data, op="resolve", row="wrong"))
            invoice.assert_not_called()
            resolve.assert_not_called()
            result = office.change_funds(
                self.ctx, dict(data, op="resolve", row="i", note="核对凭据")
            )
            self.assertEqual(result["id"], "S")
            resolve.assert_called_once_with("S", "i", "核对凭据", "v")
            self.assertEqual(office.change_funds(self.ctx, data)["id"], "invoice")
            invoice.assert_called_once_with("S", "P", "I", "2026-12-23")

    def test_foreign_bill_and_regional_writes_are_denied(self):
        doc = frappe._dict(company="S", canteen="other", docstatus=1)
        with (
            patch.object(office.reviews, "accessible", return_value=True),
            patch.object(office.c, "linked", return_value=doc),
        ):
            with self.assertRaises(frappe.PermissionError):
                office.statement(self.ctx, "bill/X")
        self.ctx.regional = True
        self.ctx.features = {
            k: k for k in ("staff", "funds", "supply", "publication", "forecast")
        }
        with (
            patch.object(workbench.directory, "_locked"),
            patch.object(workbench.a, "context", return_value=self.ctx),
            patch.object(workbench.journal, "run") as write,
        ):
            for k in self.ctx.features:
                with self.assertRaises(frappe.PermissionError):
                    workbench.act(
                        dict(kind=k, user=a.scoped_user(), company="S", canteen="C")
                    )
            write.assert_not_called()
