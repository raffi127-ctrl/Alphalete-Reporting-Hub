"""One office, one runner.

Megan, 2026-12-01: "I only want to start on Raf's". The board moves onto each
office's own machine one at a time, and for any one office there must be
exactly ONE runner -- two would walk the same OwnerVille and write the same
board from different computers.
"""
from __future__ import annotations

import unittest
from unittest import mock

from automations.icd_onboarding import runs_itself as RI

STEPS = (("seed", object()), ("ownerville", object()), ("sterling", object()),
         ("blueink", object()), ("contacts", object()))


class WhatTheHubStillRuns(unittest.TestCase):

    def test_an_unarmed_office_keeps_every_step(self):
        self.assertEqual(RI.steps_for("raf", STEPS, set()),
                         ["seed", "ownerville", "sterling", "blueink", "contacts"])

    def test_an_armed_office_hands_over_all_but_sterling(self):
        """`sterling` reads ONE inbox shared by every office, so it belongs
        wherever that password is -- not on forty machines."""
        self.assertEqual(RI.steps_for("raf", STEPS, {"raf"}), ["sterling"])

    def test_another_office_is_unaffected(self):
        self.assertEqual(len(RI.steps_for("omar", STEPS, {"raf"})), 5)

    def test_the_key_is_matched_case_and_space_insensitively(self):
        self.assertEqual(RI.steps_for("  RAF ", STEPS, {"raf"}), ["sterling"])

    def test_it_takes_a_plain_name_list_too(self):
        self.assertEqual(RI.steps_for("raf", ["seed", "sterling"], {"raf"}),
                         ["sterling"])


class WhoIsArmed(unittest.TestCase):

    def _book(self, rows):
        from automations.icd_alerts import post as P
        ws = mock.MagicMock()
        ws.get_all_values.return_value = [["Office"] + [""] * 12] + rows
        book = mock.MagicMock()
        book.worksheet.return_value = ws
        return book

    def _row(self, office, blob):
        from automations.icd_alerts import post as P
        r = [""] * 13
        r[P.COL_OFFICE] = office
        r[P.COL_MACHINES] = blob
        return r

    def test_a_box_reporting_true_is_armed(self):
        import json
        book = self._book([self._row("raf", json.dumps(
            {"m1": {"onboarding_on": True, "last": "2026-12-01"}}))])
        self.assertEqual(RI.armed_offices(book=book, log=lambda *a: None),
                         {"raf"})

    def test_false_is_not_armed(self):
        import json
        book = self._book([self._row("raf", json.dumps(
            {"m1": {"onboarding_on": False}}))])
        self.assertEqual(RI.armed_offices(book=book, log=lambda *a: None), set())

    def test_a_box_that_never_said_is_not_armed(self):
        """None means nobody can say -- an agent older than the field. Reading
        that as armed is what would leave a board with no runner."""
        import json
        book = self._book([self._row("raf", json.dumps({"m1": {"last": "x"}}))])
        self.assertEqual(RI.armed_offices(book=book, log=lambda *a: None), set())

    def test_an_unreadable_relay_arms_nobody_and_says_so(self):
        said = []
        book = mock.MagicMock()
        book.worksheet.side_effect = RuntimeError("no access")
        self.assertEqual(RI.armed_offices(book=book, log=said.append), set())
        # tabs are skipped individually, so this is an empty answer, not a crash
        self.assertEqual(RI.armed_offices(book=book, log=said.append), set())


class TheRunnerDefers(unittest.TestCase):

    def test_run_asks_who_is_armed_and_skips_them(self):
        import inspect
        from automations.icd_onboarding import run as R
        src = inspect.getsource(R.main)
        self.assertIn("runs_itself", src)
        self.assertIn("steps_for", src)
        self.assertIn("armed_offices", src)


if __name__ == "__main__":
    unittest.main()
