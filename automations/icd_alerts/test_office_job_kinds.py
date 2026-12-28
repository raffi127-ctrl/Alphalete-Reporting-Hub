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
        # ALSO THE GROUPED FORM. `kind in ("apex_week", "apex_status")` is a
        # kind the box handles just as much as `kind == "apex_week"` is, and
        # the regex above walked straight past it: apex_status shipped on both
        # ends on 2026-12-27 and the relay refused every ask for it with this
        # test passing (2026-12-28).
        for group in re.findall(r'kind in \(([^)]*)\)', jobs):
            handled |= set(re.findall(r'"(\w+)"', group))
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


def test_a_queued_apex_job_outlasts_a_running_one():
    """A JOB MUST NOT GIVE UP WHILE A LEGITIMATE RUN IS STILL TYPING. If the
    wait is shorter than the run, a week that is going fine reports itself as
    a failure, and whoever reads that presses again -- onto a run that is
    still working."""
    from automations.icd_alerts import office_jobs as OJ
    assert OJ.APEX_WAIT_MAX_S > OJ.APEX_RUN_MAX_S, (
        "the wait (%ds) must outlast the run (%ds)"
        % (OJ.APEX_WAIT_MAX_S, OJ.APEX_RUN_MAX_S))


def test_a_full_week_fits_inside_the_apex_ceiling():
    """26 people at a minute or two each does not fit in 40 minutes. The
    first run that actually walked people was stopped by that ceiling rather
    than by a fault, which is the worst ending: some records exist, some do
    not, and nobody knows which without looking (2026-12-14)."""
    from automations.icd_alerts import office_jobs as OJ
    assert OJ.APEX_RUN_MAX_S >= 26 * 2 * 60, (
        "a full week at two minutes a person needs %ds; the ceiling is %ds"
        % (26 * 2 * 60, OJ.APEX_RUN_MAX_S))
