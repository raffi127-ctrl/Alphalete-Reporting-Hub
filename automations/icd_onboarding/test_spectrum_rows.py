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
            self.assertEqual(list(B.steps_for(row)), list(B.steps_for({})))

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


class EachRowBelongsToExactlyOneOwnerSubmitWalk(unittest.TestCase):
    """A Spectrum rep IS owner submitted (Megan, 2026-12-05: "we still are
    supposed to be owner submitting these") -- on Charter's campaign, as a
    second walk. Not skipped, moved."""

    ROWS = [
        {"Name": "Att", "Last Name": "Rep", B.CAMPAIGN: ATT},
        {"Name": "Spectrum", "Last Name": "Rep", B.CAMPAIGN: "Spectrum"},
        {"Name": "Nobody", "Last Name": "Picked"},          # blank campaign
    ]

    def _names(self, column, **kw):
        with mock.patch.object(P.F, "rows_anywhere", return_value=self.ROWS):
            return P.candidates("raf", None, column, **kw)

    def test_no_filter_is_exactly_what_it_was_before(self):
        got = self._names("Owner Submit")
        self.assertEqual(got, ["Att Rep", "Spectrum Rep", "Nobody Picked"])

    def test_the_att_walk_leaves_the_spectrum_rep_out(self):
        got = self._names("Owner Submit", spectrum=False)
        self.assertIn("Att Rep", got)
        self.assertIn("Nobody Picked", got)      # blank goes with AT&T
        self.assertNotIn("Spectrum Rep", got)

    def test_the_charter_walk_takes_only_them(self):
        self.assertEqual(self._names("Owner Submit", spectrum=True),
                         ["Spectrum Rep"])

    def test_nobody_is_in_both_walks_and_nobody_is_in_neither(self):
        att = set(self._names("Owner Submit", spectrum=False))
        chart = set(self._names("Owner Submit", spectrum=True))
        everyone = {"Att Rep", "Spectrum Rep", "Nobody Picked"}
        self.assertEqual(att & chart, set())
        self.assertEqual(att | chart, everyone)

    def test_uid_request_has_no_charter_walk_so_they_are_dropped(self):
        self.assertNotIn("Spectrum Rep", self._names("UID Request"))
        self.assertIn("Att Rep", self._names("UID Request"))

    def test_both_walks_run_and_the_charter_one_carries_its_own_list(self):
        from automations.obcl_ov_sweep import owner_submit, config as OVC
        seen = []

        def fake(office_key, week_start, **kw):
            seen.append(kw)
            return 1

        with mock.patch.object(P, "_press", side_effect=fake):
            got = P.press_owner_submit("raf", None, dry_run=True, log=lambda m: None)

        self.assertEqual(got, 2)                   # both walks counted
        self.assertEqual([k["spectrum"] for k in seen], [False, True])
        self.assertEqual(seen[0].get("programme", ""), "")   # office's own
        self.assertEqual(seen[1]["programme"], OVC.CHARTER_CAMPAIGN)
        self.assertEqual(seen[1]["press_kw"],
                         {"required": owner_submit.CHARTER_REQUIRED})
        self.assertNotEqual(owner_submit.CHARTER_REQUIRED,
                            owner_submit.REQUIRED)

    def test_the_charter_walk_is_off_when_either_gate_is_off(self):
        from automations.obcl_ov_sweep import config as OVC
        seen = []

        def fake(office_key, week_start, **kw):
            seen.append(kw)
            return 0

        with mock.patch.object(OVC, "CHARTER_OWNER_SUBMIT_LIVE", False), \
                mock.patch.object(OVC, "owner_submit_live", return_value=True), \
                mock.patch.object(P, "_press", side_effect=fake):
            P.press_owner_submit("raf", None, dry_run=True, log=lambda m: None)
        self.assertTrue(seen[0]["live_gate"])
        self.assertFalse(seen[1]["live_gate"])     # walked, pressed nothing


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
