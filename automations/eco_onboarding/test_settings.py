"""The LucyECO Onboarding enrolment: what it asks, and what it writes.

The failure these exist for (2026-11-19): `Blue Ink` and `Rate of Pay` were
read by the onboarding board and ABSENT from the `Office Settings` tab, so
`rate_of_pay()` returned None for every office and every non-Raf person was
held back on a question nobody could answer. A form that creates its own
columns is the fix; these pin the parts that would make it silent again.

    python -m unittest automations.eco_onboarding.test_settings
"""
import unittest

from automations.eco_onboarding import settings as S
from automations.eco_onboarding import store
from automations.icd_onboarding import office_steps as OS


class WhatItAsks(unittest.TestCase):

    def test_it_asks_for_everything_apex_reads(self):
        asked = {q.field for q in S.ALL}
        for field in OS.APEX_COLUMNS:
            self.assertIn(field, asked, "Apex reads %r and nobody asks" % field)

    def test_it_asks_for_the_two_columns_the_board_reads(self):
        columns = {q.column for q in S.ALL}
        self.assertIn(OS.COL_BLUEINK, columns)
        self.assertIn(OS.COL_RATE, columns)

    def test_sterling_is_on_the_form(self):
        columns = {q.column for q in S.ALL}
        self.assertIn("State", columns)
        self.assertIn("City", columns)

    def test_the_must_ask_fields_are_required_on_the_form(self):
        by_field = {q.field: q for q in S.ALL}
        for field in OS.APEX_MUST_ASK:
            self.assertTrue(by_field[field].required,
                            "%s blocks a person, so it cannot be optional" % field)

    def test_a_state_can_only_be_one_sterling_accepts(self):
        by_field = {q.field: q for q in S.ALL}
        for field in ("state", "pay_state", "tax_state"):
            self.assertIn("Texas", by_field[field].choices)
            self.assertIn("Florida", by_field[field].choices)


class WhatCountsAsAnswered(unittest.TestCase):

    # `bundle` joined this on 2026-11-22: an office that says it HAS Blue
    # Ink has to name the bundle Lucy sends, because every ICD's is
    # different and there is no name to fall back to ("no one will be like
    # alphalete's" -- Megan).
    # A FLORIDA OFFICE, so Eastern -- and the zone is here because it is
    # REQUIRED (2026-11-24): a blank one is the Central fallback, which looks
    # like an answer and is not. An office in Tampa getting Central would have
    # every bundle go an hour early.
    # `ov_program` joined on 2026-12-09 and is REQUIRED: the OwnerVille pass
    # reads this office's progress off that campaign's View Progress page, and
    # the wrong campaign returns an EMPTY page rather than an error -- so the
    # whole office would read as untouched instead of as unconfigured.
    GOOD = {"state": "Florida", "city": "Tampa", "blue_ink": "Yes",
            "bundle": "TAMPA ONBOARDING PACKET",
            "calendar_view": "Yes", "time_zone": "Eastern",
            "ov_program": "RES-AT&T",
            "rate": "12.50", "pay_state": "Florida", "tax_state": "Florida"}

    def test_a_complete_answer_has_no_problems(self):
        self.assertEqual(S.problems(dict(self.GOOD)), [])

    def test_a_missing_tax_state_is_named_in_the_owners_words(self):
        a = dict(self.GOOD); a.pop("tax_state")
        said = S.problems(a)
        self.assertEqual(len(said), 1)
        self.assertIn("TAXED", said[0])

    def test_a_rate_that_is_not_a_number_is_caught(self):
        a = dict(self.GOOD); a["rate"] = "ten dollars"
        self.assertTrue(any("numbers only" in p for p in S.problems(a)))

    def test_a_rate_of_zero_is_caught(self):
        a = dict(self.GOOD); a["rate"] = "0"
        self.assertTrue(any("more than 0" in p for p in S.problems(a)))

    def test_a_dollar_sign_is_accepted(self):
        a = dict(self.GOOD); a["rate"] = "$12.50"
        self.assertEqual(S.problems(a), [])


class WhatItWrites(unittest.TestCase):

    def test_an_unanswered_field_is_absent_not_blank(self):
        # Blank would turn somebody's existing answer back into a question.
        row = S.row_for({"state": "Texas"}, "megan", "now")
        self.assertEqual(row.get("State"), "Texas")
        self.assertNotIn("City", row)
        self.assertNotIn(OS.COL_RATE, row)

    def test_it_stamps_who_and_when(self):
        row = S.row_for({}, "megan", "11/19/2026 14:00:00")
        self.assertEqual(row[S.COL_UPDATED_BY], "megan")
        self.assertEqual(row[S.COL_UPDATED_AT], "11/19/2026 14:00:00")

    def test_the_columns_the_live_tab_was_missing_are_reported(self):
        # The real headers on 2026-11-19, verbatim.
        live = ["Office", "State", "City", "Updated By", "Updated At",
                "AppStream", "Approved Accounts", "", "Owner",
                "Onboarding Sheet"]
        missing = S.missing_columns(live)
        self.assertIn(OS.COL_BLUEINK, missing)
        self.assertIn(OS.COL_RATE, missing)
        self.assertIn("State Taxed In", missing)
        # ...and the ones it already had are NOT re-added.
        self.assertNotIn("State", missing)
        self.assertNotIn("City", missing)

    def test_nothing_is_missing_once_the_form_has_run(self):
        live = ["Office"] + S.columns_needed()
        self.assertEqual(S.missing_columns(live), [])


class TheSpreadsheetColumnLetters(unittest.TestCase):

    def test_it_counts_past_z(self):
        self.assertEqual([store._a1(n) for n in (1, 26, 27, 52, 53)],
                         ["A", "Z", "AA", "AZ", "BA"])


if __name__ == "__main__":
    unittest.main()


class TheBundleIsOnlyAskedOfOfficesThatHaveBlueInk(unittest.TestCase):
    """An office that answered No to Blue Ink skips it entirely, so asking
    them to name a bundle they do not have is how a form stops being
    answered honestly."""

    def test_no_blue_ink_no_bundle_question(self):
        a = dict(WhatCountsAsAnswered.GOOD)
        a["blue_ink"], a["bundle"] = "No", ""
        self.assertEqual([p for p in S.problems(a) if "bundle" in p], [])

    def test_blue_ink_without_a_bundle_is_named(self):
        a = dict(WhatCountsAsAnswered.GOOD)
        a["bundle"] = ""
        said = [p for p in S.problems(a) if "bundle" in p]
        self.assertEqual(len(said), 1)
        self.assertIn("Templates", said[0], "say where to go and look")


# --- the OwnerVille programme dropdown (Megan, 2026-12-09) ------------------

def test_the_programme_is_a_dropdown_not_a_box():
    """Megan, 2026-12-09: "program should be a dropdown just like the eco
    enrollment form". The value has to be OwnerVille's own option text
    character for character -- a near miss reads an EMPTY roster, which looks
    exactly like an office where nobody has done anything, so a free-text box
    would turn a typo into a whole team silently reading as behind.
    """
    from automations.eco_onboarding import settings as S
    q = next(q for q in S.BOARD if q.field == "ov_program")
    assert q.choices, "it must offer choices rather than free text"
    assert q.required, "the pass skips without it, so it cannot be optional"
    assert q.default == "", \
        "no default: one office must never inherit another's campaign"


def test_the_choices_come_from_the_campaign_constants():
    """Not a list retyped in the form. `digi_docs.config` is what actually
    adds a person under a campaign, so if a campaign is ever renamed there
    the dropdown must move with it rather than offering an option OwnerVille
    has not got."""
    from automations.digi_docs import config as DDC
    from automations.eco_onboarding import settings as S
    assert S.OV_PROGRAM_CHOICES == (DDC.ADD_CAMPAIGN, DDC.SPECTRUM_CAMPAIGN)
    q = next(q for q in S.BOARD if q.field == "ov_program")
    assert tuple(q.choices) == S.OV_PROGRAM_CHOICES


def test_the_answer_lands_where_the_reader_looks():
    """The form's column and `office_steps.ov_program`'s column are the same
    cell -- the two were written apart and a mismatch would read as "nobody
    has answered" for ever."""
    from automations.eco_onboarding import settings as S
    from automations.icd_onboarding import office_steps as OS
    q = next(q for q in S.BOARD if q.field == "ov_program")
    assert q.column == OS.COL_OV_PROGRAM == "OwnerVille Programme"


class TheProgrammeIsRequired(unittest.TestCase):
    """It is not enough for the dropdown to exist: `problems` has to hold the
    office back when it is unanswered, the same way a missing rate does.
    Otherwise an office enrols "successfully" and its OwnerVille pass skips
    every hour with nobody told why."""

    def test_an_unanswered_programme_is_a_problem(self):
        a = dict(WhatCountsAsAnswered.GOOD)
        a.pop("ov_program")
        said = S.problems(a)
        self.assertTrue(said, "an office with no campaign must not pass")

    def test_a_blank_programme_is_a_problem_too(self):
        a = dict(WhatCountsAsAnswered.GOOD)
        a["ov_program"] = "   "
        self.assertTrue(S.problems(a))
