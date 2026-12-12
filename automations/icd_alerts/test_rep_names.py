"""The spelling tab: what it fixes, and what it must never touch.

The one that matters is the LAST test. A name fix that reached the relay's
state keys would read as a brand-new rep with a count of zero and re-announce
her whole day in front of her office -- which is the exact failure the baseline
and only-ever-up rules exist to prevent, arriving through a different door.
"""
from __future__ import annotations

import datetime as dt
import unittest
from unittest import mock

from automations.icd_alerts import post, rep_names as RN


class FakeTab:
    def __init__(self, rows):
        self._rows = rows

    def get_all_values(self):
        return self._rows


class FakeBook:
    def __init__(self, rows=None, raise_=False):
        self._rows = rows or []
        self._raise = raise_

    def worksheet(self, title):
        if self._raise or title != RN.TAB:
            raise RuntimeError("no such tab: %s" % title)
        return FakeTab([RN.HEADERS] + self._rows)


ROWS = [
    ["kash", "CALLISA FLYTHE", "Callista Flythe", "Megan", "SaraPlus typo"],
    ["Cyrus", "  jordan  banks ", "Jordan Banks-Okoro", "Megan", ""],
    ["kash", "NOBODY", "", "Megan", "no replacement -- ignore"],
    ["", "ORPHAN NAME", "Somebody", "Megan", "no office -- ignore"],
]


class Loading(unittest.TestCase):

    def test_reads_the_rows_it_should(self):
        fixes = RN.load(FakeBook(ROWS))
        self.assertEqual(fixes[("kash", "CALLISA FLYTHE")], "Callista Flythe")
        # a person types these: case and inside spacing are forgiven
        self.assertEqual(fixes[("cyrus", "JORDAN BANKS")], "Jordan Banks-Okoro")

    def test_a_half_filled_row_is_ignored(self):
        fixes = RN.load(FakeBook(ROWS))
        # Renaming a rep in an office nobody meant is worse than not renaming
        # her, so a row missing its office or its replacement does nothing.
        self.assertNotIn(("kash", "NOBODY"), fixes)
        self.assertEqual([k for k in fixes if k[1] == "ORPHAN NAME"], [])

    def test_no_tab_is_not_a_failure(self):
        # An office must never lose its alerts to a missing spelling tab.
        self.assertEqual(RN.load(FakeBook(raise_=True)), {})


class Resolving(unittest.TestCase):

    def test_an_office_with_no_fixes_gets_none(self):
        # None, not an identity function -- the caller's own default
        # title-cases, and a no-op would silently replace it.
        self.assertIsNone(RN.resolver(RN.load(FakeBook(ROWS)), "jamis"))

    def test_one_office_cannot_rename_anothers_rep(self):
        fixes = RN.load(FakeBook(
            ROWS + [["jamis", "CALLISA FLYTHE", "Someone Else", "", ""]]))
        self.assertEqual(RN.resolver(fixes, "kash")("CALLISA FLYTHE"),
                         "Callista Flythe")
        self.assertEqual(RN.resolver(fixes, "jamis")("CALLISA FLYTHE"),
                         "Someone Else")

    def test_a_rep_with_no_fix_is_left_alone(self):
        show = RN.resolver(RN.load(FakeBook(ROWS)), "kash")
        self.assertEqual(show("CALEB RICHARDS"), "CALEB RICHARDS")


class WhatGoesOut(unittest.TestCase):

    def _show(self, office="kash"):
        return RN.resolver(RN.load(FakeBook(ROWS)), office)

    def test_the_credit_check_line_uses_the_office_spelling(self):
        lines, _merged, _base = post.decide(
            {"CALLISA FLYTHE": 2}, {"CALLISA FLYTHE": 1}, self._show())
        self.assertEqual(
            lines, [":mag: Callista Flythe just ran 1 credit check (2 today)."])

    def test_an_unfixed_rep_still_gets_cased(self):
        lines, _m, _b = post.decide({"CALEB RICHARDS": 1}, {}, self._show())
        self.assertIn("Caleb Richards", lines[0])
        self.assertNotIn("CALEB RICHARDS", lines[0])

    def test_the_hype_line_uses_it_too(self):
        """The CORRECTED, CASED name has to reach the line -- not the raw
        SaraPlus one, which arrives shouting.

        IT NO LONGER HAS TO BE THE FIRST WORD. This asserted startswith(),
        which pinned the sentence shape rather than the name, and broke the
        moment a line began "WINNER!!" or "One for" (2026-09-16). What
        matters is that Callista is named and CALLISA is not.
        """
        from automations.shared import sale_hype as H
        for day in range(1, 29):
            said = H.hype(self._show()("CALLISA FLYTHE"),
                          {"Int": 1, "Int Up": 0, "DTV": 0, "NL": 0},
                          dt.date(2026, 9, day))
            self.assertIn("Callista", said)
            self.assertNotIn("CALLISA", said)

    def test_no_resolver_behaves_exactly_as_before(self):
        self.assertEqual(post.decide({"A B": 2}, {"A B": 1}),
                         post.decide({"A B": 2}, {"A B": 1}, None))

    def test_the_fix_NEVER_reaches_the_state_keys(self):
        # THE ONE THAT MATTERS. 'Last Posted' is keyed by SaraPlus's spelling.
        # If a fix leaked into it, the next tick would see a rep it had never
        # heard of, at zero, and announce her whole day over again.
        _lines, merged, _base = post.decide(
            {"CALLISA FLYTHE": 2}, {"CALLISA FLYTHE": 1}, self._show())
        self.assertEqual(merged, {"CALLISA FLYTHE": 2})
        self.assertNotIn("Callista Flythe", merged)


class SoldUnder(unittest.TestCase):
    """2026-11-19: Jacob rang his sales under Esmeralda's SaraPlus login."""

    @mock.patch.dict("automations.icd_alerts.rep_names.SOLD_UNDER_FROM", {}, clear=True)
    def test_today_only_and_this_office_only(self):
        import datetime as dt
        from automations.icd_alerts import rep_names as RN
        with mock.patch.dict(RN.SOLD_UNDER, {("carlos-b2batt", "2026-11-19"):
                                             {"ESMERALDA": "Jacob Ortega"}}, clear=True):
            show = RN.day_resolver(None, "carlos-b2batt", dt.date(2026, 11, 19))
            self.assertEqual(show("ESMERALDA GONZALEZ LOPEZ"), "Jacob Ortega")
            self.assertEqual(show("Esmeralda Gonzalez"), "Jacob Ortega")
            self.assertEqual(show("Roseanna Jurado"), "Roseanna Jurado")
            base = lambda n: n.title()
            show = RN.day_resolver(base, "carlos-b2batt", dt.date(2026, 11, 19))
            self.assertEqual(show("ROSEANNA JURADO"), "Roseanna Jurado")
            self.assertIs(RN.day_resolver(base, "carlos-b2batt", dt.date(2026, 11, 23)), base)
            self.assertIsNone(RN.day_resolver(None, "raf", dt.date(2026, 11, 19)))



if __name__ == "__main__":
    unittest.main()


class StandingSoldUnder(unittest.TestCase):
    """Carlos 2026-11-25: Esmeralda's login is Jacob's from 11/16 on, no end."""

    def test_after_the_dated_week(self):
        self.assertEqual(RN.sold_under_for("carlos-b2batt", "2026-11-25",
                                           "ESMERALDA GONZALEZ"), "Jacob Ortega")
        self.assertEqual(RN.day_resolver(None, "carlos-b2batt", "2026-12-03")(
            "Esmeralda Gonzalez"), "Jacob Ortega")

    def test_not_before_it_started_or_other_offices(self):
        self.assertEqual(RN.sold_under_for("carlos-b2batt", "2026-11-15",
                                           "ESMERALDA GONZALEZ"), "")
        self.assertEqual(RN.sold_under_for("raf", "2026-11-25",
                                           "ESMERALDA GONZALEZ"), "")
        self.assertEqual(RN.sold_under_for("carlos-b2batt", "2026-11-25",
                                           "JACOB ORTEGA"), "")


class OneLinePerPerson(unittest.TestCase):
    """Carlos 2026-11-25: Jacob's own login + Esmeralda's = one Jacob line."""

    def test_swapped_login_and_own_login_sum(self):
        sales = {"JACOB ISAIAH ORTEGA": {"NL": 2}, "ESMERALDA GONZALEZ": {"NL": 2},
                 "ANNETT CLIMACO": {"NL": 4}}
        show = RN.day_resolver(lambda n: n.title(), "carlos-b2batt", "2026-11-25")
        text = post.scoreboard_text(sales, ["ESMERALDA GONZALEZ"], "att", show)
        jacob = [l for l in text.splitlines() if "Jacob" in l]
        self.assertEqual(len(jacob), 1, text)
        self.assertIn("4", jacob[0])
        self.assertNotIn("Esmeralda", text)


class OneDayLogin(unittest.TestCase):
    """Carlos 2026-12-10 + 12-11: Isadora is on Sandy's logins, those days only."""
    O = "carlos-b2batt"

    def test_that_day_only(self):
        show = RN.day_resolver(None, self.O, "2026-12-10")
        self.assertEqual(show("SANDY SAMANIEGO"), "Isadora Bazan Puga")
        self.assertEqual(RN.sold_under_for(self.O, "2026-12-11", "SANDY SAMANIEGO"),
                         "Isadora Bazan Puga")
        self.assertEqual(RN.sold_under_for(self.O, "2026-12-12", "SANDY SAMANIEGO"), "")
        self.assertEqual(RN.sold_under_for(self.O, "2026-12-09", "SANDY SAMANIEGO"), "")
        # another Sandy is nobody's swap
        self.assertEqual(show("SANDY EXAMPLE"), "SANDY EXAMPLE")

    def test_customer_thread_rep(self):
        self.assertEqual(RN.one_day_seller(self.O, "2026-12-10", "Sandy Samaniego"),
                         "Isadora Bazan Puga")
        self.assertEqual(RN.one_day_seller(self.O, "2026-12-12", "Sandy Samaniego"),
                         "Sandy Samaniego")
        # a standing swap does not change who is in a customer's thread
        self.assertEqual(RN.one_day_seller(self.O, "2026-12-10", "Esmeralda Gonzalez"),
                         "Esmeralda Gonzalez")

    def test_credit_checks_sum_under_the_real_seller(self):
        got = RN.as_real_sellers({"SANDY SAMANIEGO": 2, "ISADORA BAZAN PUGA": 1, "A B": 3},
                                 self.O, "2026-12-10")
        self.assertEqual(got, {"ISADORA BAZAN PUGA": 3, "A B": 3})
        self.assertEqual(RN.as_real_sellers({"SANDY SAMANIEGO": 2}, self.O, "2026-12-10"),
                         {"Isadora Bazan Puga": 2})
        self.assertEqual(RN.as_real_sellers({"SANDY SAMANIEGO": 2}, self.O, "2026-12-12"),
                         {"SANDY SAMANIEGO": 2})

    def test_board_row_and_payroll(self):
        import datetime as dt
        from automations.vantura_nds_sara.run import board_key
        from automations.vantura_payroll import run as VP
        rows = {"isadora bazan puga": 10, "jacob ortega": 9}
        self.assertEqual(board_key("SANDY SAMANIEGO", rows, dt.date(2026, 12, 10)),
                         "isadora bazan puga")
        self.assertIsNone(board_key("SANDY SAMANIEGO", rows, dt.date(2026, 12, 12)))
        log = [["Order Date", "Rep", "Customer"],
               ["12/10/2026", "Sandy Samaniego", "Test One"],
               ["12/11/2026", "Sandy Samaniego", "Test Two"],
               ["12/12/2026", "Sandy Samaniego", "Test Three"]]
        frm, to, a, b, _ = [x for x in VP.SOLD_UNDER_PAYROLL if x[0] == "Sandy Samaniego"][0]
        self.assertEqual(to, "Isadora Bazan Puga")
        self.assertEqual([c for c, _d in VP.sold_under_customers(log, frm, a, b)], ["Test One", "Test Two"])
