"""Read-only contract tests. No real schools, employees or external requests."""

import unittest
from datetime import date
from unittest.mock import patch, Mock
import frappe

from tongjianyun.tongjianyun_school import organization as org


def department(name, parent="root", group=1, disabled=0):
    return frappe._dict(
        department_name=name,
        parent_department=parent,
        is_group=group,
        disabled=disabled,
    )


class Organization(unittest.TestCase):
    def setUp(self):
        self.rows = {
            "A": department("Purchase"),
            "B": department("厨房", "A"),
            "C": department("办公室", group=0),
            "D": department("废弃", disabled=1),
        }

    def test_view_and_parent_checks(self):
        self.assertEqual(org._tree(self.rows)[0]["title"], "采购部")
        self.assertEqual(org._tree(self.rows)[0]["parent"], "")
        self.assertEqual(org._tree(self.rows)[1]["parent"], "A")
        org._check_parent(self.rows, "B", "A")
        for parent in ("A", "B", "C", "D", "跨校"):
            with self.assertRaises(frappe.ValidationError):
                org._check_parent(self.rows, "A", parent)
        with self.assertRaises(frappe.ValidationError):
            org._save("甲", self.rows, "", "采购部", "", False, None)

    def test_comparison_suggests_only_and_preserves_old_mappings(self):
        row = frappe._dict(root_id="1", revision="rev")
        units = {
            "1": dict(name="甲", parent=""),
            "2": dict(name="采购部", parent="1"),
            "3": dict(name="新名称", parent="2"),
        }
        links = {"3": "B", "4": "D"}
        with patch.object(org, "_source", return_value=(row, units, links)):
            result = org._comparison("甲", self.rows)
        self.assertEqual(
            [r["state"] for r in result["rows"]], ["待确认", "差异待核对", "需复核"]
        )
        self.assertEqual(result["rows"][0]["suggestion"], "A")
        self.assertEqual(links, {"3": "B", "4": "D"})

    def test_cannot_write_stale_or_external_associations(self):
        row = frappe._dict(root_id="1", revision="rev")
        with (
            patch.object(org, "_context", return_value=frappe._dict(integration=True)),
            patch.object(
                org,
                "_source",
                return_value=(row, {"2": dict(name="管理部", parent="1")}, {}),
            ),
            patch.object(org, "_departments", return_value=self.rows),
            patch.object(org.dd, "_write") as write,
        ):
            for rev, key, target in (
                ("old", "2", "A"),
                ("rev", "1", "A"),
                ("rev", "2", "D"),
                ("rev", "2", "外校"),
            ):
                with self.assertRaises(frappe.ValidationError):
                    org.associate(
                        "甲", dict(revision=rev, id=key, target=target, action="link")
                    )
            write.assert_not_called()

    def test_limited_reader_and_school_filter(self):
        with patch.object(org.access, "schools", return_value={"甲": {}}):
            with self.assertRaises(frappe.PermissionError):
                org.overview("乙")
        with (
            patch.object(org.c, "allowed_values", return_value=set()),
            patch.object(
                frappe,
                "has_permission",
                side_effect=lambda dt, action: dt == "Department" and action == "read",
            ),
        ):
            caps = org.capabilities("甲", {org.roles.OFFICE}, False, set())
            self.assertEqual([k for k, v in caps.items() if v], ["view"])
        with (
            patch.object(org, "_context", return_value=frappe._dict(caps)),
            patch.object(org, "_departments", return_value=self.rows),
            patch.object(org, "_source") as directory,
        ):
            data = org.overview("甲")
            self.assertFalse(data["employees"])
            self.assertNotIn("ding", data)
            directory.assert_not_called()
            with self.assertRaises(frappe.PermissionError):
                org.save_department("甲", dict(title="新部门"))
            with self.assertRaises(frappe.PermissionError):
                org.toggle_department("甲", "A", "1")
            with self.assertRaises(frappe.PermissionError):
                org.mark("甲", {})
            with self.assertRaises(frappe.PermissionError):
                org.history("甲")

    def test_menu_policy(self):
        caps = org.capabilities(
            "甲", set(), True, {"Page:integration-center", "DocType:Employee"}
        )
        self.assertTrue(caps["manage"])
        for key in (
            "staff",
            "jobs",
            "hire",
            "transfer",
            "attendance",
            "mark",
            "integration",
        ):
            self.assertFalse(caps[key])

    def test_same_day_transfer(self):
        emp = frappe._dict(
            internal_work_history=[],
            department="A",
            designation="J",
            date_of_joining=date(2026, 12, 1),
        )
        emp.append = Mock(
            side_effect=lambda key, row: emp[key].append(frappe._dict(row))
        )
        for dept in ("B", "C"):
            org._work_history(emp, dict(department=dept), date(2026, 12, 2))
        self.assertEqual(len(emp.internal_work_history), 2)
        self.assertEqual(emp.internal_work_history[0].to_date, date(2026, 12, 1))
        self.assertEqual(emp.internal_work_history[1].department, "C")
        self.assertEqual(emp.internal_work_history[1].designation, "J")
