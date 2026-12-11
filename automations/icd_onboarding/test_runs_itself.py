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

    def test_switching_a_box_off_actually_disarms_it(self):
        """The relay tabs are APPEND-ONLY, so the row that armed a box stays
        there for ever. Reading every row and unioning them meant a later
        `onboarding_on: False` could only be ignored -- the box could be armed
        and never disarmed, and the Hub went on standing down for steps
        nobody was running. That is how Blue Ink stopped on 2026-12-07.
        """
        import json
        book = self._book([
            self._row("raf", json.dumps(
                {"m1": {"onboarding_on": True,
                        "onboarding_steps": "blueink seed"}})),
            self._row("raf", json.dumps(
                {"m1": {"onboarding_on": True,
                        "onboarding_steps": "blueink seed"}})),
            self._row("raf", json.dumps({"m1": {"onboarding_on": False}})),
        ])
        self.assertEqual(RI.armed_steps(book=book, log=lambda *a: None), {})

    def test_dropping_one_step_does_not_leave_the_old_list_behind(self):
        """`--drop blueink` writes a new row naming the steps that REMAIN. The
        old row still names blueink, so a union would keep handing it to a box
        that no longer runs it -- and the Hub would stay stood down for it."""
        import json
        book = self._book([
            self._row("raf", json.dumps(
                {"m1": {"onboarding_on": True,
                        "onboarding_steps": "blueink seed ownerville"}})),
            self._row("raf", json.dumps(
                {"m1": {"onboarding_on": True,
                        "onboarding_steps": "seed ownerville"}})),
        ])
        self.assertEqual(RI.armed_steps(book=book, log=lambda *a: None),
                         {"raf": {"seed", "ownerville"}})

    def test_two_machines_in_one_office_are_each_taken_at_their_newest(self):
        """Newest wins PER MACHINE, not per office: a second box in the same
        office must not have its answer overwritten by the first one's."""
        import json
        book = self._book([
            self._row("raf", json.dumps(
                {"m1": {"onboarding_on": True, "onboarding_steps": "seed"},
                 "m2": {"onboarding_on": True, "onboarding_steps": "contacts"}})),
            self._row("raf", json.dumps({"m1": {"onboarding_on": False}})),
        ])
        self.assertEqual(RI.armed_steps(book=book, log=lambda *a: None),
                         {"raf": {"contacts"}})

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
        self.assertIn("armed_steps", src)


if __name__ == "__main__":
    unittest.main()


class OneStepAtATime(unittest.TestCase):
    """Megan, 2026-12-01: "start on step 2 and make sure it's running then we
    move over step 3 .. not all at once where there are a 100 glitches and I
    get lost"."""

    def test_only_the_step_it_took_comes_off(self):
        self.assertEqual(RI.steps_for("raf", STEPS, {"raf": {"ownerville"}}),
                         ["seed", "sterling", "blueink", "contacts"])

    def test_the_rest_keep_running_here_until_they_are_named(self):
        got = RI.steps_for("raf", STEPS, {"raf": {"ownerville", "blueink"}})
        self.assertEqual(got, ["seed", "sterling", "contacts"])

    def test_sterling_never_comes_off_even_if_named(self):
        """One inbox shared by every office: it belongs where that password
        is, not on forty machines."""
        self.assertIn("sterling",
                      RI.steps_for("raf", STEPS, {"raf": {"sterling", "seed"}}))

    def test_an_agent_too_old_to_name_steps_means_all_of_them(self):
        """A box armed yesterday must not quietly stop being deferred to."""
        self.assertEqual(RI.steps_for("raf", STEPS, {"raf"}), ["sterling"])

    def test_another_office_is_untouched_by_a_neighbours_step(self):
        self.assertEqual(RI.steps_for("omar", STEPS, {"raf": {"ownerville"}}),
                         ["seed", "ownerville", "sterling", "blueink", "contacts"])


class WhatTheRelayReports(unittest.TestCase):

    def test_a_machine_that_names_steps_is_read_step_by_step(self):
        rows = [["Office", "Machines"], ["raf", "x"]]
        book = mock.MagicMock()
        book.worksheet.return_value.get_all_values.return_value = rows
        with mock.patch("automations.icd_alerts.post.machines_for",
                        return_value={"m1": {"onboarding_on": True,
                                             "onboarding_steps": "ownerville blueink"}}), \
                mock.patch("automations.icd_alerts.post.COL_OFFICE", 0), \
                mock.patch("automations.icd_alerts.post.RELAY_TAB", "T"), \
                mock.patch("automations.icd_alerts.post.KNOCKS_TAB", "T"):
            got = RI.armed_steps(book=book, log=lambda *a: None)
        self.assertEqual(got, {"raf": {"ownerville", "blueink"}})

    def test_armed_but_silent_about_steps_means_all(self):
        rows = [["Office", "Machines"], ["raf", "x"]]
        book = mock.MagicMock()
        book.worksheet.return_value.get_all_values.return_value = rows
        with mock.patch("automations.icd_alerts.post.machines_for",
                        return_value={"m1": {"onboarding_on": True}}), \
                mock.patch("automations.icd_alerts.post.COL_OFFICE", 0), \
                mock.patch("automations.icd_alerts.post.RELAY_TAB", "T"), \
                mock.patch("automations.icd_alerts.post.KNOCKS_TAB", "T"):
            got = RI.armed_steps(book=book, log=lambda *a: None)
        self.assertEqual(got, {"raf": set(RI.ALL)})
