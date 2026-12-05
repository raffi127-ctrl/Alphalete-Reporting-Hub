"""A Spectrum rep is not an AT&T rep who is behind.

Megan, 2026-12-05: "we also added onboarding for spectrum so that needs
added in here now". These pin the three things that changed on this board.
"""
import unittest
from unittest import mock

from automations.icd_onboarding import board as B
from automations.icd_onboarding import presses as P
from automations.shared import campaign as CAMP


ATT = "RES-AT&T"


class TheCampaignColumn(unittest.TestCase):

    def test_it_is_on_the_board_and_nobody_automatic_writes_it(self):
        self.assertIn(B.CAMPAIGN, B.COLUMNS)
        self.assertIn(B.CAMPAIGN, B.BY_HAND)
        self.assertNotIn(B.CAMPAIGN, B.TICKS)

    def test_blank_is_not_att(self):
        self.assertIsNone(B.is_spectrum({}))
        self.assertIsNone(B.is_spectrum({B.CAMPAIGN: "   "}))

    def test_it_reads_both_words(self):
        self.assertTrue(B.is_spectrum({B.CAMPAIGN: "Spectrum - Internet"}))
        self.assertTrue(B.is_spectrum({B.CAMPAIGN: "charter"}))
        self.assertFalse(B.is_spectrum({B.CAMPAIGN: ATT}))


class AttOnlyStepsDoNotApply(unittest.TestCase):

    def test_a_spectrum_rep_has_eight_steps_not_ten(self):
        row = {B.CAMPAIGN: "Spectrum"}
        got = B.steps_for(row)
        self.assertEqual(len(got), len(B.STEPS) - len(CAMP.NA_STEPS))
        for c in CAMP.NA_STEPS:
            self.assertNotIn(c, got)

    def test_an_att_rep_and_a_blank_row_keep_all_ten(self):
        for row in ({B.CAMPAIGN: ATT}, {}):
            self.assertEqual(list(B.steps_for(row)), list(B.STEPS))

    def test_they_are_not_outstanding_work(self):
        row = {B.CAMPAIGN: "Spectrum"}
        for c in CAMP.NA_STEPS:
            self.assertNotIn(c, B.remaining(row))
        self.assertIn("Blue Ink", B.remaining(row))

    def test_the_printed_sheet_counts_out_of_eight(self):
        rows = [{"Name": "A", "Last Name": "B", B.WEEK: "",
                 B.CAMPAIGN: "Spectrum"}]
        got = B.sheets(rows)
        person = got[0]["people"][0]
        self.assertEqual(person["total"], len(B.STEPS) - len(CAMP.NA_STEPS))

    def test_a_hand_tick_on_an_na_step_is_left_alone(self):
        # Nothing here writes or clears them; `steps_for` only stops counting
        # them. The cell keeps whatever somebody typed.
        row = {B.CAMPAIGN: "Spectrum", "UID Request": "RQ"}
        self.assertEqual(row["UID Request"], "RQ")
        self.assertNotIn("UID Request", B.remaining(row))


class NeitherAttPressReachesASpectrumRow(unittest.TestCase):

    ROWS = [
        {"Name": "Att", "Last Name": "Rep", B.CAMPAIGN: ATT},
        {"Name": "Spectrum", "Last Name": "Rep", B.CAMPAIGN: "Spectrum"},
        {"Name": "Nobody", "Last Name": "Picked"},          # blank campaign
    ]

    def _names(self, column):
        with mock.patch.object(P.F, "rows_anywhere", return_value=self.ROWS):
            return P.candidates("raf", None, column)

    def test_owner_submit_skips_only_the_spectrum_row(self):
        got = self._names("Owner Submit")
        self.assertIn("Att Rep", got)
        self.assertIn("Nobody Picked", got)
        self.assertNotIn("Spectrum Rep", got)

    def test_uid_request_skips_it_too(self):
        self.assertNotIn("Spectrum Rep", self._names("UID Request"))

    def test_a_step_that_is_not_att_s_still_reaches_them(self):
        self.assertIn("Spectrum Rep", self._names("Blue Ink"))


class OneDefinitionForBothBoards(unittest.TestCase):

    def test_the_sweep_reads_the_same_lists(self):
        from automations.obcl_ov_sweep import config as OVC
        self.assertIs(OVC.CHARTER_NA, CAMP.NA_STEPS)
        self.assertIs(OVC.CHARTER_NO_SUBMIT, CAMP.NO_SUBMIT)
        self.assertIs(OVC.CHARTER_OWN_READ, CAMP.OWN_READ)
        self.assertTrue(OVC.campaign_says_spectrum("Spectrum"))
        self.assertIsNone(OVC.campaign_says_spectrum(""))


if __name__ == "__main__":
    unittest.main()
