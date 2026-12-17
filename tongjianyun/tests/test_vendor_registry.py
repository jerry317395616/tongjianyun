from datetime import date, timedelta
from unittest import TestCase
from unittest.mock import patch

import frappe
from tongjianyun.tongjianyun_supervision import (
    vendor_scope as v,
    vendor_registry as api,
    vendor_certificates as certs,
)

D = frappe._dict
DAY = date(2026, 12, 17)


def environment():
    return D(
        admin=False,
        schools={
            "A": dict(
                id="A", title="甲", area="市", edit=True, add=True, cert=True, proof=False, register=False
            )
        },
        sites={"X": dict(company="A", disabled=False), "Y": dict(company="B", disabled=False)},
    )


class TestVendorScope(TestCase):
    def test_dependencies(self):
        role = "集团管理员"
        grant = D(
            assigned_role=role,
            jurisdiction="",
            actions="read,vendor_add,vendor_edit,vendor_cert_edit,vendor_proof,vendor_cert",
        )
        self.assertEqual(v.directory._rights(role, grant, {}), ["read"])
        grant.actions += ",vendors"
        self.assertIn("vendor_cert_edit", v.directory._rights(role, grant, {}))
        grant.assigned_role = "监管检查员"
        rights = v.directory._rights("监管检查员", grant, {})
        self.assertEqual(set(rights), {"read", "vendors", "vendor_proof", "vendor_cert"})

    def test_jurisdiction_change_blocks_old_grant(self):
        role = "区县监管员"
        grant = D(assigned_role=role, jurisdiction="1/2/3", actions="read,vendors,vendor_edit")
        self.assertFalse(v.directory._rights(role, grant, dict(codes=["1", "2", "4"])))

    def test_shared_supplier_hidden_school_is_not_exposed(self):
        reg = environment()

        def rows(dt, *args):
            if dt == "Supplier":
                return [D(name="same", restrict_to_companies=1), D(name="other", restrict_to_companies=1)]
            return []

        with (
            patch.object(v, "affiliations", return_value={"same": {"A", "B"}, "other": {"B"}}),
            patch.object(v.board, "_rows", side_effect=rows),
        ):
            items = v.partners(reg)
            self.assertEqual(list(items), ["same"])
            self.assertFalse(items["same"].editable)
            self.assertEqual(items["same"].visible, ["A"])
            with self.assertRaises(frappe.PermissionError):
                v.partner(reg, "other")
            self.assertFalse(v.manageable(reg, {"A"}, False))
            self.assertTrue(v.manageable(reg, {"A"}, True))

    def test_history_also_protects_shared_master(self):
        obj = D(editable=True, doc=D(name="S"))
        with patch.object(frappe.db, "exists", return_value=True):
            self.assertFalse(api._safe_updates(environment(), obj))

    def test_missing_or_disabled_school_is_not_accessible(self):
        rows = [
            dict(company="A", disabled=True, rights=["vendors"]),
            dict(company="B", disabled=False, rights=["read"]),
        ]
        with (
            patch.object(v.board, "_scope", return_value=("集团管理员", {"A", "B"})),
            patch.object(v.directory, "_records", return_value=(rows, {})),
        ):
            with self.assertRaises(frappe.PermissionError):
                v.scope()

    def test_registration_checks_item_and_scope(self):
        info = dict(title="蔬菜有限公司", kind="Company")
        with patch.object(v.board, "_rows", return_value=[D(name="s", supplier_name="蔬菜有限公司")]):
            for data in [
                dict(info, title=" 蔬菜 有限公司 "),
                dict(info, disabled=1),
                dict(info, portal_users=[]),
                dict(info, credit_code="bad"),
            ]:
                with self.assertRaises(frappe.ValidationError):
                    api._identity(data)
        with patch.object(v.board, "_rows", return_value=[D(name="Z", tax_id="9ABCD0000000000001")]):
            with self.assertRaises(frappe.ValidationError):
                api._identity(dict(info, credit_code="9abcd0000000000001"))

    def test_separate_school_contracts(self):
        data = dict(company="A", stage="合作中", sites=["X"], start="2026-12-17", end="2027-12-16")
        reg = environment()
        for invalid in (
            dict(data, sites=["Y"]),
            dict(data, end="2026-12-16"),
            dict(data, stage="已审批"),
            dict(data, role="admin"),
        ):
            with self.assertRaises(frappe.ValidationError):
                api._cooperation(reg, invalid)
        a = D(api._cooperation(reg, data))
        self.assertEqual(v.stage(a, DAY), "合作中")
        self.assertEqual(v.stage(a, DAY - timedelta(days=1)), "未开始")
        self.assertEqual(v.stage(a, DAY + timedelta(days=365)), "已到期")
        a.stage = "已暂停"
        self.assertEqual(v.stage(a, DAY), "已暂停")

    def test_write_metadata_is_not_in_audit_log(self):
        reg = environment()
        reg.admin = True
        obj = D(
            doc=D(name="S", supplier_name="旧名称", supplier_type="Company"),
            profile=D(),
            companies={"A"},
            visible=["A"],
            editable=True,
        )

        def set_value(dt, name, fields):
            fields.update(modified="today", modified_by="test")

        with (
            patch.object(v.directory, "_locked"),
            patch.object(v, "scope", return_value=reg),
            patch.object(api, "_locked_partner", return_value=obj),
            patch.object(v.board, "_rows", return_value=[]),
            patch.object(frappe.db, "set_value", side_effect=set_value),
            patch.object(frappe, "clear_document_cache"),
            patch.object(v.directory, "_event") as log,
        ):
            api.edit("S", v.revision(obj), dict(title="新名称"))
            log.assert_called_once_with("供应商·更新档案", "S", "名称", "A")

    def test_revision_changes_when_another_school_is_added(self):
        obj = D(doc=D(name="s", modified="v1"), profile=D(), companies={"A"})
        previous = v.revision(obj)
        obj.companies.add("B")
        with self.assertRaises(frappe.ValidationError):
            api._version(obj, previous)

    def test_mixed_credentials_filtered_and_masked(self):
        row = dict(
            company="A",
            supplier="S",
            canteen="X",
            credential_number="1234567890123",
            docstatus=1,
            subject_kind="供应商",
            name="C",
        )
        values = [
            D(row),
            D(dict(row, subject_kind="从业人员")),
            D(dict(row, company="B")),
            D(dict(row, canteen="Y")),
            D(dict(row, docstatus=2)),
        ]
        reg = environment()
        with patch.object(v.board, "_rows", return_value=values):
            result = certs.cards(reg, {"S": D(visible=["A"])}, DAY)
            self.assertEqual(len(result), 1)
            self.assertNotEqual(result[0]["number"], row["credential_number"])
            self.assertFalse(result[0]["original"])
            reg.schools["A"]["cert"] = False
            self.assertFalse(certs.cards(reg, {"S": D(visible=["A"])}, DAY))

    def test_private_original_requires_separate_right(self):
        reg = environment()
        doc = D(name="C", company="A", supplier="S", canteen="X", subject_kind="供应商", docstatus=1)
        with patch.object(v.board, "_rows", return_value=[doc]), patch.object(frappe, "get_doc") as fetch:
            with self.assertRaises(frappe.PermissionError):
                certs._existing(reg, D(doc=D(name="S"), visible=["A"]), "C")
            fetch.assert_not_called()

    def test_expiry_boundary_and_proof(self):
        doc = D(docstatus=1, from_date=DAY, to_date=DAY + timedelta(days=30))
        self.assertEqual(certs.state(doc, DAY, True), "即将到期")
        self.assertEqual(certs.state(doc, DAY, False), "待核对")
        doc.to_date = DAY + timedelta(days=31)
        self.assertEqual(certs.state(doc, DAY, True), "有效")
        doc.to_date = DAY - timedelta(days=1)
        self.assertEqual(certs.state(doc, DAY, True), "已过期")
        doc.docstatus = 0
        self.assertEqual(certs.state(doc, DAY, True), "草稿")

    def test_certificate_context_cannot_be_replayed(self):
        doc = D(
            doctype=v.c.CREDENTIAL, subject_kind="供应商", supplier="X", company="A", canteen="X", docstatus=0
        )
        self.assertFalse(certs.validate_registration(doc))
        token = certs._TICKET.set((doc, "A", "X", "S"))
        try:
            self.assertFalse(certs.validate_registration(D(doc)))
            with self.assertRaises(frappe.PermissionError):
                certs.validate_registration(doc)
        finally:
            certs._TICKET.reset(token)
