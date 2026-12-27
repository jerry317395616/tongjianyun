"""Guard the phone-only changes to a school-wide visual policy. No employee data or writes."""

from datetime import datetime
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import patch

import frappe

from tongjianyun.tongjianyun_visual import terminal as t


class PhoneSetupTests(TestCase):
    def setUp(self):
        self.cfg = t.r.defaults()
        self.cfg["cameras"]["point"] = dict(
            scene=t.r.STAFF,
            enabled=True,
            direction="入岗",
            from_time="06:00",
            to_time="21:00",
            area=[5, 5, 80, 80],
            masks=[[10, 10, 10, 10]],
        )
        self.row = frappe._dict(camera="point", terminal_label="12", disabled=False)
        self.ctx = frappe._dict(tabs={"phone", "privacy", "cameras", "rules"})
        self.doc = SimpleNamespace(revision="v1")
        self.now = datetime(2026, 12, 27, 21, 36)
        self.mock(t, "_private")
        self.mock(t, "now_datetime", self.now)
        self.mock(t.a.directory, "_locked")
        self.mock(t.a, "context", self.ctx)
        self.mock(t, "_device", self.row)
        self.mock(t.a, "policy", (self.doc, self.cfg))
        self.mock(t.a, "points", {"point": frappe._dict(channel_id="PHONE-X")})
        self.mock(
            t.a,
            "employees",
            {"person": frappe._dict(name="person", employee_name="Demo")},
        )
        self.mock(t.capture, "_refs", {"secret": "person"})
        self.mock(t.capture.provider, "ready", True)
        self.grant = self.mock(t.a, "authorize")
        self.save = self.mock(t.a, "save")
        self.mock(frappe, "throw").side_effect = frappe.ValidationError

    def mock(self, obj, key, value=None):
        handle = patch.object(obj, key, return_value=value)
        self.addCleanup(handle.stop)
        return handle.start()

    def test_setup_never_exposes_proof_or_reference(self):
        self.cfg["roster"]["person"] = dict(
            until="2026-12-29", proof="internal", ref="secret"
        )
        result = t.staff_setup("site", "device")
        self.assertEqual(
            result["people"],
            [dict(id="person", label="Demo", valid=True, until="2026-12-29")],
        )
        self.assertNotIn("secret", str(result))
        self.assertNotIn("internal", str(result))
        self.assertEqual(result["end"], "21:00")

    def test_stale_confirmation_and_out_of_school_are_rejected(self):
        for version, data in [
            ("v0", dict(employee="person", confirm=True)),
            ("v1", dict(employee="person", confirm=False)),
            ("v1", dict(employee="other", confirm=True)),
        ]:
            with self.assertRaises(frappe.ValidationError):
                t.configure_staff("site", "device", version, "grant", data)
        self.grant.assert_not_called()
        self.save.assert_not_called()

    def test_phone_edits_time_without_changing_masks_limits_or_meal_policy(self):
        data = dict(
            start="07:00", end="22:00", direction="离岗", daily=700, meal=True, masks=[]
        )
        t.configure_staff("site", "device", "v1", "enable", data)
        self.save.assert_called_once_with("site", "v1", self.cfg, consent=data)
        self.assertEqual(self.cfg["daily"], 5)
        self.assertFalse(self.cfg["meal"])
        point = self.cfg["cameras"]["point"]
        self.assertEqual(point["direction"], "离岗")
        self.assertEqual(point["to_time"], "22:00")
        self.assertEqual(point["masks"], [[10, 10, 10, 10]])
        self.assertEqual(point["area"], [5, 5, 80, 80])

    def test_does_not_replace_meal_points_or_edit_in_use_devices(self):
        self.row.update(session_digest="live", heartbeat=self.now, started_at=self.now)
        with self.assertRaises(frappe.ValidationError):
            t.staff_setup("site", "device")
        self.row.session_digest = ""
        self.cfg["cameras"]["point"]["scene"] = t.r.MEAL
        with self.assertRaises(frappe.ValidationError):
            t.configure_staff("site", "device", "v1", "enable", {})
        self.save.assert_not_called()
