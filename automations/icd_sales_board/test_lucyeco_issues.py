"""The LucyEco page's 2026-12-01 asks, pinned. Offline: nothing here reads a
Sheet or sends anything.

Megan 2026-12-01:
  * "Let's move the column Last reading to be just to the right of the ICD
    name so it's seen first."
  * "I want anyone in error/red to be at the top of the list."
  * "I also want it to say the issue like 'Sara login needed' or power lost."
  * "remove these ICDs from the list" -- page only, never their boards.
  * Milly / Zaid "enrolled and showing nothing" -- their machines are signed
    up under another spelling of their name.
"""
import datetime as dt
import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from automations.icd_sales_board import enrollment as EN
from automations.icd_sales_board.eco_feeds import Feed

NOW = dt.datetime(2026, 12, 1, 15, 0)       # a Tuesday afternoon
KASH = [Feed("kash", "Kash Rai", "att_fiber")]


def _fault(stage, summary, h, m=0):
    return (stage, summary, dt.datetime(2026, 12, 1, h, m))


class LastReadingComesSecond(unittest.TestCase):
    def test_it_sits_right_after_the_name(self):
        self.assertEqual(EN.SAFE_COLUMNS[:2], ["ICD", "Last reading"])

    def test_nothing_was_lost_moving_it(self):
        self.assertEqual(len(EN.SAFE_COLUMNS), len(set(EN.SAFE_COLUMNS)))
        for c in ("On latest update", "Campaigns", "LucyECO"):
            self.assertIn(c, EN.SAFE_COLUMNS)


class TheIssueInWords(unittest.TestCase):
    def test_a_sara_signin_after_the_last_reading_is_named(self):
        f = {"kash": [_fault("sweep", "AccountProblem: SaraPlus will not "
                              "finish signing in from this computer", 14, 40)]}
        self.assertEqual(EN.issue_for("2026-12-01 13:10", KASH, None, f, NOW),
                         EN.SARA_LOGIN)

    def test_a_signin_stage_is_named_too(self):
        f = {"kash": [_fault("signin-saraplus", "", 14, 50)]}
        self.assertEqual(EN.issue_for("2026-12-01 13:10", KASH, None, f, NOW),
                         EN.SARA_LOGIN)

    def test_a_reading_after_the_fault_means_it_cleared(self):
        f = {"kash": [_fault("sweep", "did not accept that email and "
                              "password", 14, 0)]}
        self.assertEqual(EN.issue_for("2026-12-01 14:45", KASH, None, f, NOW),
                         "")

    def test_an_old_fault_is_not_the_problem_now(self):
        f = {"kash": [_fault("sweep", "did not accept", 9, 0)]}
        self.assertEqual(EN.issue_for("2026-12-01 08:00", KASH, None, f, NOW),
                         EN.POWERED_OFF)

    def test_a_dark_machine_is_power(self):
        self.assertEqual(EN.issue_for("2026-11-28 17:00", KASH, None, {}, NOW),
                         EN.POWERED_OFF)

    def test_a_machine_still_writing_is_on_but_not_reading(self):
        """Tre: probes arriving today, no sales reading since 11/1."""
        f = {"kash": [_fault("probe-push-health", "push health", 14, 30)]}
        self.assertEqual(EN.issue_for("2026-11-01 00:01", KASH, None, f, NOW),
                         EN.ON_NO_READINGS)

    def test_never_checked_in_is_setup(self):
        self.assertEqual(EN.issue_for("never", KASH, None, {}, NOW),
                         EN.NEVER_SET_UP)

    def test_not_on_eco_has_nothing_to_be_broken(self):
        self.assertEqual(EN.issue_for("", [], None, {}, NOW), "")

    def test_a_fresh_reading_is_fine(self):
        self.assertEqual(EN.issue_for("2026-12-01 14:50", KASH, None, {}, NOW),
                         "")

    def test_ownerville_and_appstream_are_never_called_a_login_problem(self):
        """Those logins never need a person (lucy-login-standard.md)."""
        for stage, s in (("knocks", "Could not sign in to OwnerVille"),
                         ("resume_push", "AppStream sign-in failed"),
                         ("signin-indeed", "Indeed is asking to verify")):
            self.assertEqual(EN._signin_issue(stage, s), "", stage)

    def test_diagnostic_probes_are_never_the_problem(self):
        self.assertEqual(EN._signin_issue(
            "probe-signin-saraplus", "window closed or not signed in"), "")

    def test_no_issue_carries_the_cell_separator(self):
        for v in (EN.SARA_LOGIN, EN.SERVICE_CLOUD_LOGIN, EN.OPTIX_LOGIN,
                  EN.POWERED_OFF, EN.ON_NO_READINGS, EN.NEVER_SET_UP):
            self.assertNotIn(EN.FIELD, v)


class RedWithoutThePrivateKey(unittest.TestCase):
    def test_a_named_problem_is_red_from_a_shipped_row(self):
        """The shipped snapshot has no _reading_tone; the words decide."""
        row = {"ICD": "Rashad Reed",
               "Last reading": "2026-10-29 12:53\n" + EN.POWERED_OFF}
        html = EN.html_table([row], ["ICD", "Last reading"])
        self.assertIn(EN._TONE_CSS["down"], html)

    def test_a_plain_time_is_not(self):
        row = {"ICD": "Kash Rai", "Last reading": "2026-12-01 12:48"}
        html = EN.html_table([row], ["ICD", "Last reading"])
        self.assertNotIn(EN._TONE_CSS["down"], html)


class Stamps(unittest.TestCase):
    def test_a_single_digit_hour_parses(self):
        self.assertEqual(EN._parse_stamp("2026-11-01 0:01:23"),
                         dt.datetime(2026, 11, 1, 0, 1, 23))

    def test_freshest_by_time_not_by_text(self):
        from automations.icd_sales_board import relay_read as RR
        got = {"a": {"local_time": "2026-12-01 9:05:00"},
               "b": {"local_time": "2026-12-01 10:00:00"}}
        with mock.patch.object(RR, "last_reading", lambda k: got.get(k, {})):
            self.assertEqual(
                EN._last_reading_of([Feed("a", "", ""), Feed("b", "", "")]),
                "2026-12-01 10:00")


class MachinesFoundThroughTheAliasSheet(unittest.TestCase):
    def _no_readings(self):
        from automations.icd_sales_board import relay_read as RR
        return mock.patch.object(RR, "last_reading", lambda k: {})

    def test_milly_finds_the_emiliano_machine(self):
        groups = [{"millyvillagrana", "emilianovillagrana"}]
        feeds = {"emiliano": Feed("emiliano", "Emiliano Villagrana", "att")}
        with self._no_readings():
            got = EN._feeds_for("Milly Villagrana", groups, feeds, {})
        self.assertEqual([f.key for f in got], ["emiliano"])

    def test_a_hand_entered_office_counts(self):
        """Aiden never filled the sign-up form; his office is in code."""
        office = mock.Mock(owner="Aiden Atoori", active=True, campaign="nds")
        with self._no_readings():
            got = EN._feeds_for("Aiden Atoori", [], {}, {"aiden": office})
        self.assertEqual([(f.key, f.campaign) for f in got], [("aiden", "nds")])

    def test_a_switched_off_office_does_not(self):
        office = mock.Mock(owner="Aiden Atoori", active=False, campaign="nds")
        with self._no_readings():
            self.assertEqual(
                EN._feeds_for("Aiden Atoori", [], {}, {"aiden": office}), [])

    def test_somebody_else_is_never_matched(self):
        feeds = {"zaid": Feed("zaid", "Zaid Arabyat", "nds")}
        with self._no_readings():
            self.assertEqual(EN._feeds_for("Nii Tagoe", [], feeds, {}), [])


class OneRowPerPerson(unittest.TestCase):
    def test_off_the_board_the_alias_sheets_spelling_wins(self):
        from automations.icd_sales_board import profiles as P
        table = {"Nicolas Murrugarra": ["Nico Murrugarra"]}
        groups = [{"nicolasmurrugarra", "nicomurrugarra"}]
        with mock.patch.object(P, "load", return_value={}), \
                mock.patch.object(EN, "_aliases", return_value=table):
            got = EN._collapse(["Nico Murrugarra", "Nicolas Murrugarra"],
                               groups)
        self.assertEqual(got, ["Nicolas Murrugarra"])

    def test_the_board_spelling_still_beats_the_sheet(self):
        from automations.icd_sales_board import profiles as P
        table = {"Ronald Dawson": ["Ron Dawson"]}
        groups = [{"ronalddawson", "rondawson"}]
        with mock.patch.object(P, "load", return_value={"Ron Dawson": None}), \
                mock.patch.object(EN, "_aliases", return_value=table):
            got = EN._collapse(["Ronald Dawson", "Ron Dawson"], groups)
        self.assertEqual(got, ["Ron Dawson"])


class Campaigns(unittest.TestCase):
    def _reads(self, keys):
        from automations.icd_sales_board import relay_read as RR
        return mock.patch.object(
            RR, "last_reading",
            lambda k: {"day": dt.date(2026, 12, 1)} if k in keys else {})

    def test_a_new_campaign_is_listed_beside_the_bulletins(self):
        with self._reads({"nicolas"}):
            self.assertEqual(EN._campaigns_of(
                [Feed("nicolas", "Nico Murrugarra", "verizon")], "JE Retail"),
                "Verizon, JE Retail")

    def test_the_same_programme_is_not_listed_twice(self):
        with self._reads({"omar"}):
            self.assertEqual(EN._campaigns_of(
                [Feed("omar", "Omar Mohamad", "att")], "ATT-RES-Fiber"),
                "AT&T Fiber")

    def test_no_machine_falls_back_to_the_bulletin(self):
        with self._reads(set()):
            self.assertEqual(EN._campaigns_of([], "Frontier"), "Frontier")


class HiddenIsPageOnly(unittest.TestCase):
    def test_the_eight_megan_asked_for_are_hidden(self):
        got = EN.hidden_names()
        for n in ("Abel Draper", "Amjad Malhas", "Akib Chowdhury",
                  "Alex Nicholas", "Jahvid Thompson", "Joshua Ghorbani",
                  "Mercy Ohiokhai", "Muhammad Haque"):
            self.assertIn(n, got)

    def test_hidden_is_not_retired(self):
        """Retiring would take their sales boards away too."""
        from automations.icd_sales_board import profiles as P
        retired = P.retired_names()
        for n in EN.hidden_names():
            self.assertNotIn(n.lower(), retired, n)

    def test_an_unreadable_file_hides_nobody(self):
        with tempfile.TemporaryDirectory() as d:
            bad = Path(d) / "x.json"
            bad.write_text("{not json")
            with mock.patch.object(EN, "HIDDEN_FILE", bad):
                self.assertEqual(EN.hidden_names(), set())

    def test_the_file_parses(self):
        json.loads(EN.HIDDEN_FILE.read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
