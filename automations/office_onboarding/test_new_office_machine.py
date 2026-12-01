"""A newly onboarded office always names its Lucy (lucy-cleanup 6.2).

Before 2026-12-01 a D2D office's schedule entry left `machine` out, which meant
Lucy 1, the box being lightened, so every new office needed a hand move to
Lucy 4. Now the entry always carries a machine: Carlos's family keeps Lucy 2,
and D2D goes to the metrics box for the office's time zone
(office_metrics/offices.py METRICS_BOX_BY_ZONE).

  python -m automations.office_onboarding.test_new_office_machine

3.9-safe (no walrus, no match, no PEP-604 unions evaluated at runtime).
"""
from __future__ import annotations

import unittest
from unittest import mock

from automations.office_metrics import offices as OFF
from automations.office_onboarding import apply as A
from automations.shared import fleet


class _Rec:
    def __init__(self, key, family="d2d", machine="Lucy 1", campaign="fiber_d2d"):
        self.key, self.family, self._m, self.campaign = key, family, machine, campaign
        self.submitted_at, self.channel_name, self.email_to = "", "#x", []

    def machine(self):
        return self._m

    def display_label(self):
        return "Test's Local Office"

    def emails_only(self):
        return False

    def runner_module(self):
        return "automations.office_metrics.runner"

    def report_id(self):
        return self.key + "_metrics"


class ZoneGroups(unittest.TestCase):
    def test_groups(self):
        self.assertEqual(OFF.zone_group("America/New_York"), "eastern")
        self.assertEqual(OFF.zone_group("America/Detroit"), "eastern")
        self.assertEqual(OFF.zone_group("America/Indiana/Indianapolis"), "eastern")
        self.assertEqual(OFF.zone_group("America/Chicago"), "central")
        self.assertEqual(OFF.zone_group("America/Denver"), "west")
        self.assertEqual(OFF.zone_group("America/Los_Angeles"), "west")
        self.assertEqual(OFF.zone_group(""), "central")

    def test_metrics_boxes_are_raf_login_and_not_lucy1(self):
        for box in list(OFF.METRICS_BOX_BY_ZONE.values()) + [OFF.METRICS_BOX_NDS]:
            m = fleet.get(box)
            self.assertIsNotNone(m, box)
            self.assertEqual(m.ownerville_account, "rhidalgo", box)
            self.assertNotEqual(box, "Lucy 1")


class NewOfficeEntry(unittest.TestCase):
    def test_d2d_office_gets_its_zone_box(self):
        with mock.patch.dict(OFF.OFFICE_TIMEZONES, {"newoffice": "America/Denver"}):
            e = A._schedule_entry(_Rec("newoffice"), 37.0)
        self.assertEqual(e["machine"], OFF.METRICS_BOX_BY_ZONE["west"])
        self.assertIn("metrics box for America/Denver", e["_note"])

    def test_unknown_zone_is_central(self):
        e = A._schedule_entry(_Rec("nobodyknows"), 37.0)
        self.assertEqual(e["machine"], OFF.METRICS_BOX_BY_ZONE["central"])

    def test_nds_office_stays_on_the_nds_box_whatever_its_zone(self):
        # Lucy 3 read 0 of Jose's 154 NDS orders on 12/01 (card 2.6.5).
        with mock.patch.dict(OFF.OFFICE_TIMEZONES, {"ndsoffice": "America/Los_Angeles"}), \
             mock.patch.dict(OFF.METRICS_BOX_BY_ZONE, {"west": "Lucy 3"}):
            e = A._schedule_entry(_Rec("ndsoffice", campaign="nds_d2d"), 37.0)
            d2d = A._schedule_entry(_Rec("fiberoffice", campaign="fiber_d2d"), 37.0)
        self.assertEqual(e["machine"], OFF.METRICS_BOX_NDS)
        self.assertEqual(d2d["machine"], OFF.METRICS_BOX_BY_ZONE["central"])

    def test_carlos_family_keeps_lucy2(self):
        e = A._schedule_entry(_Rec("b2bthing", family="b2b", machine="Lucy 2"), 7.9)
        self.assertEqual(e["machine"], "Lucy 2")

    def test_never_left_blank(self):
        for m in ("Lucy 1", "Lucy 2"):
            e = A._schedule_entry(_Rec("k", machine=m), 1.0)
            self.assertTrue(e.get("machine"))


if __name__ == "__main__":
    unittest.main(verbosity=2)
