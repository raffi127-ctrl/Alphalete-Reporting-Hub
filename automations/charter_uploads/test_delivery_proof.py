"""Charter Uploads proves its own delivery (2026-12-08).

The 12/7 failure alert sat open a full day after every ID and Sterling report
was on Charter: the job wrote no manifest and had no `verify`, so nothing could
say it delivered. Now a clean tick with nothing still owed writes the manifest,
and a tick that finds it all on Charter while an alert is open publishes the
green row that closes it. Nothing here reads a Sheet, publishes or sends.

    python -m unittest automations.charter_uploads.test_delivery_proof
"""
from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from automations.charter_uploads import run
from automations.shared import run_manifest

HDR = ["#", "Start Time", "Name", "Last Name", "Campaign", "Email",
       "Final Status", "BG Status", "ID Uploaded", "BG Report Uploaded"]


def _tab(*rows):
    return [["12/7/2026"], HDR, *rows]


def _row(first, last, campaign="Spectrum", status="Showed Up To CR",
         bg="Passed", id_done="TRUE", bg_done="TRUE"):
    return ["1", "1:00", first, last, campaign, f"{first.lower()}@example.com",
            status, bg, id_done, bg_done]


class WhatIsStillOwed(unittest.TestCase):
    def test_all_on_charter(self):
        self.assertEqual(run.still_owed(_tab(_row("Ann", "Alpha"))), [])

    def test_a_showed_rep_without_an_id(self):
        got = run.still_owed(_tab(_row("Ann", "Alpha", id_done="FALSE")))
        self.assertEqual(got, ["Ann Alpha: ID"])

    def test_a_passed_check_without_its_report(self):
        got = run.still_owed(_tab(_row("Ben", "Beta", bg_done="FALSE")))
        self.assertEqual(got, ["Ben Beta: BG report"])

    def test_not_owed_a_report_until_the_check_passes(self):
        rows = _tab(_row("Cy", "Gamma", bg="Sent", bg_done="FALSE"),
                    _row("Di", "Delta", bg="In Review", bg_done="FALSE"))
        self.assertEqual(run.still_owed(rows), [])

    def test_no_shows_and_other_campaigns_are_not_owed(self):
        rows = _tab(_row("Ed", "Eps", status="", id_done="FALSE", bg_done="FALSE"),
                    _row("Flo", "Zeta", campaign="AT&T", id_done="FALSE",
                         bg_done="FALSE"))
        self.assertEqual(run.still_owed(rows), [])


class TheProof(unittest.TestCase):
    def setUp(self):
        self.dir = Path(tempfile.mkdtemp())
        p = mock.patch.object(run_manifest, "MANIFEST_DIR", self.dir)
        p.start()
        self.addCleanup(p.stop)
        self.said = []

    def _record(self, did, values):
        return run.record_delivery(did, values=values, log=self.said.append)

    def _manifest(self):
        f = self.dir / "charter_uploads.json"
        return json.loads(f.read_text()) if f.exists() else None

    def test_all_on_charter_is_recorded(self):
        self.assertTrue(self._record({"in_hours": True}, _tab(_row("Ann", "Alpha"))))
        m = self._manifest()
        self.assertTrue(m["ok"])
        self.assertEqual(m["failed"], [])

    def test_the_delivery_check_reads_it_as_delivered(self):
        from automations.shared import delivery_check
        self._record({"in_hours": True}, _tab(_row("Ann", "Alpha")))
        got = delivery_check._from_manifest("charter_uploads",
                                            __import__("datetime").date.today())
        self.assertEqual(got[0], delivery_check.DELIVERED)

    def test_still_owed_records_nothing_and_takes_back_the_morning(self):
        self._record({"in_hours": True}, _tab(_row("Ann", "Alpha")))
        self.assertIsNotNone(self._manifest())
        got = self._record({"in_hours": True},
                           _tab(_row("Ann", "Alpha"),
                                _row("Ben", "Beta", bg_done="FALSE")))
        self.assertFalse(got)
        self.assertIsNone(self._manifest())
        self.assertTrue(any("Ben Beta: BG report" in s for s in self.said))

    def test_a_problem_this_tick_records_nothing(self):
        for did in ({"id_problems": ["Ann Alpha"]}, {"bg_problems": ["Ann Alpha"]},
                    {"bg_error": "TimeoutError: x"}):
            self.assertFalse(self._record(did, _tab(_row("Ann", "Alpha"))))
            self.assertIsNone(self._manifest())

    def test_a_sheet_that_will_not_read_records_nothing(self):
        with mock.patch("automations.charter_uploads.obcl.open_week",
                        side_effect=TimeoutError("slow")):
            self.assertFalse(run.record_delivery({}, log=self.said.append))
        self.assertIsNone(self._manifest())


class TheGreenRowThatCloses(unittest.TestCase):
    def setUp(self):
        self.out = Path(tempfile.mkdtemp())
        for p in (mock.patch.object(run.C, "OUT_DIR", self.out),
                  mock.patch("automations.shared.hub_autopublish.nothing_to_report",
                             lambda: None),
                  mock.patch("subprocess.Popen")):
            self.popen = p.start()
            self.addCleanup(p.stop)

    def _hub(self, did, alert_open):
        with mock.patch.object(run, "_alert_open", lambda: alert_open):
            run._hub(did, live=True)
        return self.popen.called

    def test_all_on_charter_with_an_alert_open_publishes_green(self):
        self.assertTrue(self._hub({"in_hours": True, "delivered": True}, True))
        args = self.popen.call_args[0][0]
        self.assertEqual(args[-2:], ["--hub-publish", "success"])

    def test_no_alert_open_adds_no_row(self):
        self.assertFalse(self._hub({"in_hours": True, "delivered": True}, False))

    def test_not_delivered_adds_no_row(self):
        self.assertFalse(self._hub({"in_hours": True, "delivered": False}, True))

    def test_never_from_a_dry_tick(self):
        with mock.patch.object(run, "_alert_open", lambda: True):
            run._hub({"in_hours": True, "delivered": True}, live=False)
        self.assertFalse(self.popen.called)


if __name__ == "__main__":
    unittest.main()
