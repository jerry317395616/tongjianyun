"""Exercise the actual permission predicates against linked and unrelated business records."""

from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import patch

from tongjianyun import business_admin_scope as scope

# Older system SQLite builds exhaust their parser stack on the RFQ permission
# query. CI supplies a recent SQLite wheel for these in-memory fixtures only.
try:
    import pysqlite3 as sqlite3
except ModuleNotFoundError:
    import sqlite3


class Doc(dict):
    __getattr__ = dict.get

    def is_new(self):
        return bool(self.get("new"))

    def set(self, field, rows):
        self[field] = [Doc(row) for row in rows]


class NativeBusinessScopeTests(TestCase):
    def setUp(self):
        self.db = sqlite3.connect(":memory:")
        self.addCleanup(self.db.close)
        fake_db = SimpleNamespace(
            sql=lambda query: self.db.execute(query).fetchall(),
            escape=lambda value, percent=False: "'" + value.replace("'", "''") + "'",
        )
        for key, value in {
            "frappe": SimpleNamespace(db=fake_db),
            "is_school_user": lambda user: user == "business",
            "allowed_companies": lambda user: {"A"},
        }.items():
            guard = patch.object(scope, key, value)
            guard.start()
            self.addCleanup(guard.stop)

        self.make("Meal Planning Week", "name company", ("A-W", "A"), ("B-W", "B"))
        self.make(
            "Item",
            "name custom_tjy_standard_dish custom_tjy_standard_ingredient",
            ("dish", 1, 0),
            ("food", 0, 1),
            ("office", 0, 0),
        )
        self.make(
            "Production Plan",
            "name company custom_is_meal_plan custom_meal_week custom_meal_batch",
            ("P", "A", 1, "A-W", "A-W"),
            ("PB", "B", 1, "B-W", "B-W"),
            ("ERP", "A", 0, None, None),
            ("MIX", "A", 1, "A-W", "A-W"),
        )
        self.lines(
            "Production Plan", "po_items", "item_code", ("P", "dish"), ("MIX", "office")
        )
        self.make(
            "Material Request Plan Item",
            "name parent item_code parenttype parentfield",
            ("P-1", "P", "food", "Production Plan", "mr_items"),
            ("B-1", "PB", "food", "Production Plan", "mr_items"),
        )
        self.make(
            "Material Request",
            "name company material_request_type",
            *(
                (name, "A", "Purchase")
                for name in ("R", "MIX", "FOREIGN", "EMPTY", "UNRELATED")
            ),
        )
        self.lines(
            "Material Request",
            "items",
            "name item_code production_plan material_request_plan_item",
            ("R", "R-1", "food", "P", "P-1"),
            ("MIX", "M-1", "food", "P", "P-1"),
            ("MIX", "M-2", "foreign", None, None),
            ("FOREIGN", "F-1", "food", "PB", "B-1"),
            ("UNRELATED", "U-1", "not-planned", "P", "P-1"),
        )
        self.make(
            "Purchase Order",
            "name company supplier custom_meal_week",
            ("O", "A", "supplier", "A-W"),
            ("BAD", "A", "supplier", "A-W"),
            ("EMPTY", "A", "supplier", "A-W"),
        )
        self.lines(
            "Purchase Order",
            "items",
            "name item_code material_request material_request_item",
            ("O", "O-1", "food", "R", "R-1"),
            ("BAD", "BAD-1", "food", "R", "R-1"),
            ("BAD", "BAD-2", "other", "R", "R-1"),
        )
        self.make(
            "Request for Quotation",
            "name company custom_tjy_source_order",
            ("RFQ", "A", None),
            ("ORDER-RFQ", "A", "O"),
            ("MIX-RFQ", "A", None),
        )
        self.lines(
            "Request for Quotation",
            "items",
            "item_code material_request",
            ("RFQ", "food", "R"),
            ("ORDER-RFQ", "food", None),
            ("MIX-RFQ", "food", "R"),
            ("MIX-RFQ", "other", "R"),
        )
        self.lines(
            "Request for Quotation",
            "suppliers",
            "supplier",
            ("RFQ", "supplier"),
            kind="Supplier",
        )
        self.make(
            "Supplier Quotation",
            "name company supplier",
            ("Q", "A", "supplier"),
            ("OTHER", "A", "wrong"),
            ("DIFFERENT", "A", "supplier"),
        )
        self.lines(
            "Supplier Quotation",
            "items",
            "item_code request_for_quotation",
            ("Q", "food", "RFQ"),
            ("OTHER", "food", "RFQ"),
            ("DIFFERENT", "office-chair", "RFQ"),
        )

    def make(self, table, columns, *rows):
        names = columns.split()
        declarations = ", ".join(
            f"`{key}` "
            + (
                "integer"
                if key in {"docstatus", "custom_is_meal_plan", "is_internal_supplier"}
                else "text"
            )
            for key in names
        )
        self.db.execute(f"create table `tab{table}` ({declarations})")
        self.db.executemany(
            f"insert into `tab{table}` values ({','.join('?' for _ in names)})", rows
        )

    def lines(self, parent, field, columns, *rows, kind="Item"):
        self.make(
            f"{parent} {kind}",
            f"parenttype parentfield parent {columns}",
            *((parent, field, *row) for row in rows),
        )

    def visible(self, doctype):
        # Frappe calls every list hook with a positional user AND the doctype keyword.
        hook = getattr(scope, scope.PERMISSION_QUERIES[doctype].rsplit(".", 1)[-1])
        condition = hook("business", doctype=doctype)
        return {
            row[0]
            for row in self.db.execute(
                f"select name from `tab{doctype}` where {condition}"
            )
        }

    def test_native_grants_have_both_hooks_and_other_roles_retain_native_permissions(
        self,
    ):
        self.assertEqual(set(scope.NATIVE_GRANTS).union(scope.ADDITIONAL_SCOPES), set(scope.HAS_PERMISSION))
        self.assertEqual(set(scope.NATIVE_GRANTS).union(scope.ADDITIONAL_SCOPES), set(scope.PERMISSION_QUERIES))
        self.assertEqual(
            scope.query_purchase_order("someone", doctype="Purchase Order"), ""
        )
        self.assertTrue(
            scope.has_permission(Doc(doctype="Purchase Order"), "someone", ptype="read")
        )
        with patch.object(scope, "allowed_companies", return_value=set()):
            self.assertFalse(self.visible("Purchase Order"))
            self.assertFalse(
                scope.has_permission(
                    Doc(doctype="Purchase Order"), "business", ptype="read"
                )
            )

    def test_purchase_workflow_rejects_mixed_other_company_and_unrelated_items(self):
        self.assertEqual(self.visible("Production Plan"), {"P"})
        self.assertEqual(self.visible("Material Request"), {"R"})
        self.assertEqual(self.visible("Purchase Order"), {"O"})
        self.assertEqual(self.visible("Request for Quotation"), {"RFQ", "ORDER-RFQ"})
        self.assertEqual(self.visible("Supplier Quotation"), {"Q"})

    def test_existing_record_and_proposed_values_must_both_be_in_scope(self):
        doc = Doc(
            doctype="Purchase Order",
            name="O",
            company="A",
            supplier="supplier",
            custom_meal_week="A-W",
            items=[
                Doc(item_code="food", material_request="R", material_request_item="R-1")
            ],
        )
        self.assertTrue(scope.has_permission(doc, "business", ptype="write"))
        doc["name"] = "BAD"
        self.assertFalse(scope.has_permission(doc, "business", ptype="write"))
        doc.update(name="O", company="B")
        self.assertFalse(scope.has_permission(doc, "business", ptype="write"))
        doc.update(new=True, name=None, company="A")
        self.assertTrue(scope.has_permission(doc, "business", ptype="create"))
        doc["items"].append(
            Doc(item_code="office", material_request="R", material_request_item="R-1")
        )
        self.assertFalse(scope.has_permission(doc, "business", ptype="create"))

    def test_payments_must_reference_only_invoices_for_verified_receiving_or_handover(
        self,
    ):
        self.make(
            "Tongjianyun Canteen Receiving",
            "purchase_receipt company supplier docstatus",
            ("PR", "A", "supplier", 1),
        )
        self.make(
            "Purchase Receipt Item", "name parent item_code", ("PR-1", "PR", "food")
        )
        self.make(
            "Tongjianyun Meal Delivery Handover", "name company supplier docstatus"
        )
        self.make(
            "Purchase Invoice",
            "name company supplier",
            ("INV", "A", "supplier"),
            ("OFFICE", "A", "supplier"),
        )
        self.lines(
            "Purchase Invoice",
            "items",
            "item_code purchase_receipt pr_detail custom_tjy_meal_handover",
            ("INV", "food", "PR", "PR-1", None),
            ("OFFICE", "goods", "PR", "PR-1", None),
        )
        self.make(
            "Payment Entry",
            "name company party_type party payment_type",
            *(
                (name, "A", "Supplier", "supplier", "Pay")
                for name in ("PAY", "MIX", "EMPTY")
            ),
        )
        self.make(
            "Payment Entry Reference",
            "parenttype parentfield parent reference_doctype reference_name",
            ("Payment Entry", "references", "PAY", "Purchase Invoice", "INV"),
            ("Payment Entry", "references", "MIX", "Purchase Invoice", "INV"),
            ("Payment Entry", "references", "MIX", "Purchase Invoice", "OFFICE"),
        )
        self.assertEqual(self.visible("Purchase Invoice"), {"INV"})
        self.assertEqual(self.visible("Payment Entry"), {"PAY"})

    def test_project_generation_requires_a_business_source_in_the_same_company(self):
        self.make(
            "Tongjianyun Meal Term Project", "management_project company", ("REAL", "A")
        )
        self.make("Project", "name company", ("REAL", "A"), ("OTHER", "A"))
        self.assertEqual(self.visible("Project"), {"REAL"})
        doc = Doc(doctype="Project", name="new", company="A", new=True)
        self.assertFalse(scope.has_permission(doc, "business", ptype="create"))
        with scope.from_source(
            Doc(doctype="Tongjianyun Meal Term Project", company="A"), "Project"
        ):
            self.assertTrue(scope.has_permission(doc, "business", ptype="create"))
            doc["company"] = "B"
            self.assertFalse(scope.has_permission(doc, "business", ptype="create"))
        doc["company"] = "A"
        self.assertFalse(scope.has_permission(doc, "business", ptype="create"))

    def test_stock_lines_must_use_kitchen_day_warehouses_and_food(self):
        self.make(
            "Meal Kitchen Day",
            "name meal_week company source_warehouse kitchen_warehouse",
            ("DAY", "A-W", "A", "raw", "kitchen"),
        )
        self.make(
            "Stock Entry",
            "name company custom_meal_action custom_meal_week custom_meal_kitchen_day",
            *((name, "A", "领用", "A-W", "DAY") for name in ("OK", "OFFICE", "WRONG")),
        )
        self.lines(
            "Stock Entry",
            "items",
            "item_code s_warehouse t_warehouse",
            ("OK", "food", "raw", "kitchen"),
            ("OFFICE", "food", "raw", "kitchen"),
            ("OFFICE", "office", "raw", "kitchen"),
            ("WRONG", "food", "raw", "office-storage"),
            kind="Detail",
        )
        self.assertEqual(self.visible("Stock Entry"), {"OK"})

    def test_supplier_creation_and_edits_require_exclusive_school_and_preserve_portal_access(
        self,
    ):
        self.make(
            "Supplier",
            "name is_internal_supplier represents_company restrict_to_companies",
            ("OWN", 0, None, 1),
            ("SHARED", 0, None, 1),
        )
        self.make(
            "Party Account",
            "parenttype parentfield parent company",
            ("Supplier", "accounts", "SHARED", "B"),
        )
        self.make("Allowed To Transact With", "parenttype parentfield parent company")
        self.make(
            "Company Restriction",
            "parenttype parentfield parent company",
            ("Supplier", "allowed_companies", "OWN", "A"),
            ("Supplier", "allowed_companies", "SHARED", "A"),
        )
        self.make("Tongjianyun Canteen", "service_supplier company")
        self.make("Tongjianyun Canteen Credential", "supplier company")
        self.make("Portal User", "parenttype parentfield parent user")
        new = Doc(doctype="Supplier", new=True, accounts=[Doc(company="A")])
        self.assertTrue(scope.has_permission(new, "business", ptype="create"))
        new["accounts"] = [Doc(company="B")]
        self.assertFalse(scope.has_permission(new, "business", ptype="create"))
        existing = Doc(
            doctype="Supplier", name="OWN", allowed_companies=[Doc(company="A")]
        )
        self.assertTrue(scope.has_permission(existing, "business", ptype="write"))
        existing["portal_users"] = [Doc(user="outside")]
        self.assertFalse(scope.has_permission(existing, "business", ptype="write"))
        existing.update(name="SHARED", portal_users=[])
        self.assertFalse(scope.has_permission(existing, "business", ptype="write"))

        # Frappe normalizes higher-permlevel fields before before_validate;
        # ERPNext then erases the restriction rows unless the switch is on.
        with (
            patch.object(scope, "is_school_user", return_value=True),
            patch.object(scope, "allowed_companies", return_value={"A"}),
        ):
            form = Doc(doctype="Supplier", new=True, accounts=[], allowed_companies=[])
            self.assertTrue(scope.has_permission(form, "business", ptype="create"))
            scope.restrict_new_supplier(form)
            self.assertEqual(form.restrict_to_companies, 1)
            self.assertEqual([row.company for row in form.allowed_companies], ["A"])

            saved = Doc(
                restrict_to_companies=1,
                allowed_companies=[Doc(name="row", company="A")],
            )
            form = Doc(
                doctype="Supplier",
                name="OWN",
                restrict_to_companies=0,
                allowed_companies=[],
                get_doc_before_save=lambda: saved,
            )
            self.assertTrue(scope.has_permission(form, "business", ptype="write"))
            scope.restrict_new_supplier(form)
            self.assertEqual(form.restrict_to_companies, 1)
            self.assertEqual(form.allowed_companies, saved.allowed_companies)

            with patch.object(scope, "allowed_companies", return_value={"A", "B"}):
                self.assertFalse(
                    scope.has_permission(
                        Doc(doctype="Supplier", new=True), "business", ptype="create"
                    )
                )
