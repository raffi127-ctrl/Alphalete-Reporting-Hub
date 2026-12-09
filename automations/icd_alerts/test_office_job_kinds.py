"""Every office job the office computer knows how to do must be one Lucy's
relay will queue (2026-12-09).

The Sterling portal check (`bg_services`) shipped on both ends -- Lucy 1 asks,
the office computer answers -- but the relay's OJ_KINDS list never got the
word, so every hourly ask came back "missing office or unknown kind" and the
check never once ran live. The relay is pasted into Apps Script by hand, so
nothing else catches this.

    python -m unittest automations.icd_alerts.test_office_job_kinds
"""
import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


class RelayQueuesEveryKind(unittest.TestCase):
    def test_every_kind_the_box_handles_is_allowed_by_the_relay(self):
        jobs = (ROOT / "automations/icd_alerts/office_jobs.py").read_text()
        relay = (ROOT / "resources/icd-alerts-relay.gs").read_text()
        allowed = relay.split("var OJ_KINDS")[1].split("};")[0]
        allowed = set(re.findall(r"(\w+)\s*:\s*true", allowed))
        handled = set(re.findall(r'kind == "(\w+)"', jobs))
        self.assertTrue(handled)
        self.assertEqual(handled - allowed, set(),
                         "the relay would refuse these -- add them to OJ_KINDS")

    def test_the_sterling_check_is_one_of_them(self):
        from automations.bg_check_sync import portal
        relay = (ROOT / "resources/icd-alerts-relay.gs").read_text()
        allowed = relay.split("var OJ_KINDS")[1].split("};")[0]
        self.assertIn(portal.JOB_KIND + ": true", allowed)


if __name__ == "__main__":
    unittest.main()
