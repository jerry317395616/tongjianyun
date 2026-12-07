from datetime import date
from unittest import TestCase
from unittest.mock import patch

import frappe

from tongjianyun.canteen_ops import credential_opening as opening


DAY = date(2026, 12, 7)


def evidence(name, start, end, *, kind="食堂", proof=True, status=1, employee=None):
    return frappe._dict(name=name, credential_type="许可证" if kind == "食堂" else "健康证",
                       subject_kind=kind, employee=employee, from_date=start, to_date=end,
                       docstatus=status, has_proof=proof)


class CredentialOpeningTests(TestCase):
    def setUp(self):
        self.site = frappe._dict(name="C1", company="甲园", canteen_name="本园食堂", disabled=0)
        self.enterContext(patch.object(opening.common, "allowed_values", return_value=set()))
        self.enterContext(patch.object(frappe, "has_permission", return_value=True))

    def test_canteen_requires_effective_submitted_originals_for_configured_types(self):
        current = evidence("current", DAY, DAY)
        missing_file = evidence("no-file", DAY, DAY, proof=False)
        missing_file.credential_type = "其他证照"
        future = evidence("future", date(2026, 12, 8), date(2027, 12, 7))
        future.credential_type = "其他证照"
        state = frappe._dict(today=DAY, requirements=("许可证", "其他证照"), records={},
                            rows=[current, missing_file, future], roster=(False, {}))
        step = opening.steps(self.site, state)["canteen_credentials"]
        self.assertFalse(step["done"])
        self.assertEqual(step["action"]["defaults"]["credential_type"], "其他证照")
        self.assertEqual(step["action"]["defaults"]["canteen"], "C1")
        self.assertEqual(opening.steps(self.site, state)["worker_health"]["status"], "待确认从业人员名单")

    def test_health_progress_names_missing_person_and_prefills_draft(self):
        current = evidence("first", DAY, DAY, kind="从业人员", employee="E1")
        state = frappe._dict(today=DAY, requirements=(), records={}, rows=[current],
                            roster=(True, {"E1": "甲", "E2": "乙"}))
        step = opening.steps(self.site, state)["worker_health"]
        self.assertIn("1 / 2", step["detail"])
        self.assertEqual(step["context"]["rows"], [["待补人员", "乙"]])
        self.assertEqual(step["action"]["defaults"]["employee"], "E2")

    def test_expiry_does_not_reopen_completed_steps_and_renewal_ignores_replaced_proof(self):
        expired = evidence("old", date(2026, 1, 1), date(2026, 12, 6))
        archive = frappe._dict(completed_at="2026-11-30 09:00:00", detail="首次核对已完成")
        state = frappe._dict(today=DAY, requirements=(), records={opening.CANTEEN_ITEM: archive},
                            rows=[expired], roster=(False, {}))
        step = opening.steps(self.site, state)["canteen_credentials"]
        self.assertTrue(step["done"])
        self.assertEqual(step["at"], archive.completed_at)

        class Queue:
            def __init__(self):
                self.rows = []

            def add(self, key, title, action, **kwargs):
                self.rows.append((title, action, kwargs))

        with patch.object(opening.common, "active_policy", return_value=None):
            q = Queue()
            opening.renewal_tasks(q, self.site, state)
            self.assertEqual(len(q.rows), 1)
            self.assertEqual(q.rows[0][0], "更换已到期食堂证照")
            self.assertEqual(q.rows[0][1]["defaults"]["credential_type"], "许可证")
            state.rows.append(evidence("new", DAY, date(2027, 1, 31)))
            q = Queue()
            opening.renewal_tasks(q, self.site, state)
            self.assertEqual(q.rows, [])
