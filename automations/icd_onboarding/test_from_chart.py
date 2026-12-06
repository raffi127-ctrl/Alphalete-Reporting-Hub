"""The carry from the D2D OBCL chart onto the board's hand-owned columns.

Each of these is a way the carry could put ONE PERSON'S answer on ANOTHER
person's row, which is the only real danger here: every value it writes was
typed by a human about somebody, so the question is never "is this value
right" but "is it on the right line".
"""
import unittest

from automations.icd_onboarding import board as B
from automations.icd_onboarding import by_hand as BH
from automations.icd_onboarding import from_chart as FC


def chart(rows, *, date="11/30/2026",
          heads=("#", "Name", "Last Name", "Classroom", "Campaign",
                 "Location", "Email")):
    """A tab holding one chart: date row, header row, then `rows`."""
    out = [[date] + [""] * (len(heads) - 1), list(heads)]
    out.extend(rows)
    return out


class CarriesWhatAPersonTyped(unittest.TestCase):
    def test_the_three_hand_columns_and_nothing_else(self):
        # Every other column on the board is filled from its own source; a
        # value typed over one of those is a lie with a tick next to it.
        self.assertEqual(sorted(FC.CARRY.values()),
                         sorted([B.CAMPAIGN, B.CLASSROOM, B.LOCATION]))
        for column in FC.CARRY.values():
            self.assertIn(column, B.BY_HAND)

    def test_by_hand_still_refuses_a_column_the_board_fills_itself(self):
        # The carry writes THROUGH by_hand so this guard keeps applying.
        with self.assertRaises(RuntimeError):
            BH.write("raf", "Blue Ink", {"Ana Ruiz": "11/30"})

    def test_a_person_with_no_hand_values_is_not_a_match_at_all(self):
        got = FC.from_chart(chart([
            ["1", "Ana", "Ruiz", "", "", "", "ana@x.com"],
        ]))
        self.assertEqual(got, {})


class MatchesOnEmailFirst(unittest.TestCase):
    def setUp(self):
        # Two Addisons, which is the real case on Raf's week of 11/30.
        self.carried = FC.from_chart(chart([
            ["1", "Addison", "Ragosino", "Willie", "AT&T", "The Colony",
             "ragosino@x.com"],
            ["2", "Addison", "Pike", "Bas", "Spectrum", "El Paso",
             "pike@x.com"],
        ]))

    def test_email_beats_a_name_that_names_two_people(self):
        want = FC.plan([
            {"Name": "Addison", "Last Name": "Pike", "Email": "pike@x.com"},
        ], self.carried)
        self.assertEqual(want[B.CLASSROOM], {"Addison Pike": "Bas"})
        self.assertEqual(want[B.CAMPAIGN], {"Addison Pike": "Spectrum"})

    def test_the_email_match_ignores_case_and_spacing(self):
        want = FC.plan([
            {"Name": "Addison", "Last Name": "Pike",
             "Email": "  PIKE@X.COM "},
        ], self.carried)
        self.assertEqual(want[B.LOCATION], {"Addison Pike": "El Paso"})

    def test_the_name_falls_back_only_when_the_row_has_no_email(self):
        want = FC.plan([
            {"Name": "Addison", "Last Name": "Ragosino", "Email": ""},
        ], self.carried)
        self.assertEqual(want[B.CLASSROOM], {"Addison Ragosino": "Willie"})

    def test_an_email_the_chart_spells_differently_still_matches_by_name(self):
        # The two sides disagree about email far more often than two people
        # share a first AND last name, so this fall back keeps a real match.
        want = FC.plan([
            {"Name": "Addison", "Last Name": "Pike",
             "Email": "a.pike@alphalete.com"},
        ], self.carried)
        self.assertEqual(want[B.CLASSROOM], {"Addison Pike": "Bas"})

    def test_a_name_two_people_answer_to_carries_nothing(self):
        # ...and the guard on that fall back: merged, the two of them would
        # produce one blended answer that looks real for both.
        carried = FC.from_chart(chart([
            ["1", "Chris", "Lee", "Willie", "AT&T", "The Colony", "c1@x.com"],
            ["2", "Chris", "Lee", "Bas", "Spectrum", "El Paso", "c2@x.com"],
        ]), log=lambda *a: None)
        self.assertNotIn("n:chrislee", carried)
        # Each of them still matches on their own email.
        self.assertEqual(carried["e:c1@x.com"][B.CLASSROOM], "Willie")
        self.assertEqual(
            FC.plan([{"Name": "Chris", "Last Name": "Lee", "Email": ""}],
                    carried), {})

    def test_the_same_person_on_two_charts_is_not_two_people(self):
        # TWO charts, as the name says. This fixture used to build ONE chart
        # with the person on it twice and assert the lower row won, which is
        # the thing `a_chart_that_contradicts_itself` now refuses -- and the
        # across-charts rule it meant to cover is `a_later_chart_wins`.
        carried = FC.from_chart(chart([
            ["1", "Chris", "Lee", "Willie", "AT&T", "The Colony", "c@x.com"],
        ]) + [[""] * 7] + chart([
            ["1", "Chris", "Lee", "Bas", "AT&T", "El Paso", "c@x.com"],
        ], date="12/07/2026"))
        self.assertEqual(carried["n:chrislee"][B.CLASSROOM], "Bas")
        self.assertEqual(len([k for k in carried if k.startswith("e:")]), 1)

    def test_a_chart_that_contradicts_itself_carries_neither(self):
        # Justin Garcia, chart of 11.30: on one chart twice, row 57 Spectrum
        # with his classroom and row 70 AT&T with nothing else. Lower-row-wins
        # handed Charter's pass an AT&T verdict for a Spectrum rep.
        said = []
        carried = FC.from_chart(chart([
            ["1", "Justin", "Garcia", "JD", "Spectrum", "", "j@x.com"],
            ["2", "Justin", "Garcia", "", "AT&T", "", "j@x.com"],
        ]), log=said.append)
        self.assertNotIn(B.CAMPAIGN, carried["e:j@x.com"])
        self.assertNotIn(B.CAMPAIGN, carried["n:justingarcia"])
        # The column they AGREE on still carries -- only the torn one is held.
        self.assertEqual(carried["e:j@x.com"][B.CLASSROOM], "JD")
        # And it is said out loud, so a person can settle it on the chart.
        self.assertTrue(any("AT&T vs Spectrum" in s for s in said), said)

    def test_a_contradiction_leaves_the_board_cell_as_it_was(self):
        carried = FC.from_chart(chart([
            ["1", "Justin", "Garcia", "JD", "Spectrum", "", "j@x.com"],
            ["2", "Justin", "Garcia", "", "AT&T", "", "j@x.com"],
        ]), log=lambda *a: None)
        want = FC.plan([{"Name": "Justin", "Last Name": "Garcia",
                         "Email": "j@x.com", B.CAMPAIGN: ""}], carried)
        self.assertNotIn(B.CAMPAIGN, want)
        self.assertEqual(want[B.CLASSROOM], {"Justin Garcia": "JD"})

    def test_the_name_match_survives_spelling_noise(self):
        carried = FC.from_chart(chart([
            ["1", "José", "O'Neill-Vega", "JD", "AT&T", "Frisco", ""],
        ]))
        want = FC.plan([
            {"Name": " jose ", "Last Name": "oneill vega", "Email": ""},
        ], carried)
        # Accents off on both sides, and the name logged as a name.
        self.assertEqual(want[B.CLASSROOM], {"jose oneill vega": "JD"})


class WritesIntoBlanksOnly(unittest.TestCase):
    def setUp(self):
        self.carried = FC.from_chart(chart([
            ["1", "Ana", "Ruiz", "Willie", "AT&T", "The Colony", "a@x.com"],
        ]))

    def test_a_value_already_there_is_left_alone(self):
        want = FC.plan([
            {"Name": "Ana", "Last Name": "Ruiz", "Email": "a@x.com",
             B.CLASSROOM: "Bas"},
        ], self.carried)
        self.assertNotIn("Ana Ruiz", want.get(B.CLASSROOM, {}))
        # ...and the columns that ARE blank still fill.
        self.assertEqual(want[B.LOCATION], {"Ana Ruiz": "The Colony"})

    def test_whitespace_is_not_an_answer(self):
        want = FC.plan([
            {"Name": "Ana", "Last Name": "Ruiz", "Email": "a@x.com",
             B.CLASSROOM: "   "},
        ], self.carried)
        self.assertEqual(want[B.CLASSROOM], {"Ana Ruiz": "Willie"})

    def test_a_column_with_nothing_to_fill_is_dropped_not_sent_empty(self):
        want = FC.plan([
            {"Name": "Ana", "Last Name": "Ruiz", "Email": "a@x.com",
             B.CLASSROOM: "Bas", B.LOCATION: "The Colony",
             B.CAMPAIGN: "AT&T"},
        ], self.carried)
        self.assertEqual(want, {})


class ReadsTheWholeTab(unittest.TestCase):
    def test_a_later_chart_wins(self):
        # A tab carries last week's chart above this week's; the newer answer
        # is the one further down.
        values = chart([
            ["1", "Ana", "Ruiz", "Willie", "AT&T", "The Colony", "a@x.com"],
        ]) + [[""] * 7] + chart([
            ["1", "Ana", "Ruiz", "Bas", "Spectrum", "El Paso", "a@x.com"],
        ], date="12/07/2026")
        got = FC.from_chart(values)
        self.assertEqual(got["e:a@x.com"][B.CLASSROOM], "Bas")
        self.assertEqual(got["e:a@x.com"][B.CAMPAIGN], "Spectrum")

    def test_a_later_chart_does_not_blank_what_it_leaves_empty(self):
        values = chart([
            ["1", "Ana", "Ruiz", "Willie", "AT&T", "The Colony", "a@x.com"],
        ]) + [[""] * 7] + chart([
            ["1", "Ana", "Ruiz", "", "Spectrum", "", "a@x.com"],
        ], date="12/07/2026")
        got = FC.from_chart(values)
        self.assertEqual(got["e:a@x.com"][B.CLASSROOM], "Willie")
        self.assertEqual(got["e:a@x.com"][B.CAMPAIGN], "Spectrum")

    def test_a_short_row_does_not_raise(self):
        got = FC.from_chart(chart([["1", "Ana", "Ruiz", "Willie"]]))
        self.assertEqual(got["n:anaruiz"], {B.CLASSROOM: "Willie"})

    def test_a_tab_with_no_chart_carries_nothing(self):
        self.assertEqual(FC.from_chart([["notes"], ["", ""]]), {})

    def test_stray_rows_below_the_chart_are_not_people(self):
        # obcl_charts' own rule 1 -- the 25 fake people of 2026-08-24.
        values = chart([
            ["1", "Ana", "Ruiz", "Willie", "AT&T", "The Colony", "a@x.com"],
        ]) + [[""] * 7, ["", "Someone", "Typed", "Bas", "Spectrum", "El Paso",
                         ""]]
        got = FC.from_chart(values)
        self.assertNotIn("n:someonetyped", got)


class TheCampaignValuesMatchThePickList(unittest.TestCase):
    def test_a_carried_campaign_reads_as_one_of_the_two(self):
        from automations.shared import campaign as CAMP
        got = FC.from_chart(chart([
            ["1", "Ana", "Ruiz", "", "AT&T", "", "a@x.com"],
            ["2", "Bo", "Pike", "", "Spectrum", "", "b@x.com"],
        ]))
        self.assertIs(CAMP.says_spectrum(got["e:a@x.com"][B.CAMPAIGN]), False)
        self.assertIs(CAMP.says_spectrum(got["e:b@x.com"][B.CAMPAIGN]), True)


if __name__ == "__main__":
    unittest.main()
