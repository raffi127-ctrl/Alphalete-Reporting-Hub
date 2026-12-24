"""Spectrum sales off the reps' #alphalete-sales tally posts.

Every post below is a real one from the week of 12/7-12/14 (names and
emoji exactly as posted), so a format the room actually uses is pinned.

    python -m unittest automations.alphalete_sales_board.test_spectrum_slack
"""
import datetime as dt
import tempfile
import unittest
from pathlib import Path

from automations.alphalete_sales_board import notify as N
from automations.alphalete_sales_board import spectrum_slack as S
from automations.weekly_knock_dispositions import teams as T

# Mon 12/14 2:12 PM, Tori Whetsel -- the post Megan read out: "1 Spectrum
# internet for Erron, Gage, Khalil and Tori. And then Tori also got 2 lines."
TORI = """:dragon::money_with_wings:FIBER:money_with_wings::dragon:

Hank :up:

1/??

:wireless: Spectrum :wireless:

Erron:wireless:
Gage:wireless:
Khalil:wireless:
Tori :wireless: :iphone: :iphone:

7/32



S/O @Bas <@U060MNFQLJ1|Willie (mineiga) Henderson> for setting the standard"""

# Sat 12/12 -- bold names, a plain "*Spectrum*" header after the AT&T tally.
SATURDAY = """:fire::dog2:*FIBER*:dog2::fire:
*Macie* :kiss::iphone::iphone::iphone::iphone:
*Aidan* :crossed_swords::crossed_swords::iphone::iphone::iphone::iphone:
*28/54*
*Spectrum*
*Gage* :wireless::wireless:
*Rayner*:wireless::wireless::iphone:
Kaniyah:tv::wireless::wireless::telephone_receiver::calling::calling::calling::calling:"""

# Fri 12/11 -- AT&T first with its own :wireless: header, Spectrum after.
FRIDAY = """:wireless:FIBER:wireless:

Tony- :dragon::tv:
Aidan- :crossed_swords::iphone::iphone::iphone::iphone::iphone::iphone:
9/75

:wireless:SPECTRUM:wireless:
Ian/caden-:wireless:
Rayner:wireless:
2/39 (edited)"""

# Mon 12/7 -- notes in brackets, a second sale on the same line, a sticker.
MONDAY = """:wireless:FIBER/COAXE:eyes:

:wireless:Spectrum Cats:wireless:

Nik:wireless:(2gig)
Aric/Erron:wireless::wireless: (2gig + Home Wifi) (2gig)
Charlie :wireless: (2gig) +:wireless:(2gig)
Milagros :female_fairy::skin-tone-3:
Alex :wireless::iphone::iphone::iphone::phone:
28/35"""


def msg(text, ts, user="U0CPTFL13LJ"):
    return {"text": text, "ts": "%d.000100" % ts, "user": user}


def section(names_counts):
    """A tally post holding these lines: [('Tori', 1, 0, 2), ...]."""
    lines = [":wireless:Spectrum Cats:wireless:", ""]
    for nm, i, tv, nl in names_counts:
        lines.append(nm + ":wireless:" * i + ":tv:" * tv + ":iphone:" * nl)
    return "\n".join(lines + ["", "%d/30" % sum(i + tv + nl for _, i, tv, nl in names_counts)])


def book():
    pairs = [("tori whetsel", "Alphaletes"), ("erron ferrand", "Alphaletes"),
             ("gage schemet", "Alphaletes"), ("khalil lofton", "Alphaletes"),
             ("hank tran", "Se7en Sins"), ("alex one", "Ceaseless"),
             ("alex two", "Hashiras"), ("mohammad samandary", "Hashiras"),
             ("jordan ruiz", "Ceaseless")]
    return T.TeamBook(teams=["Alphaletes", "Ceaseless", "Hashiras", "Se7en Sins"],
                      _exact=dict(pairs), _plain=dict(pairs), _short={})


def counts(rows):
    return [("/".join(r["names"]), r["Int"], r["TV"], r["NL"]) for r in rows]


class ReadOnePost(unittest.TestCase):
    def test_megans_reading_of_todays_post(self):
        self.assertEqual(counts(S.parse_post(TORI)),
                         [("Erron", 1, 0, 0), ("Gage", 1, 0, 0),
                          ("Khalil", 1, 0, 0), ("Tori", 1, 0, 2)])

    def test_the_fiber_section_is_never_spectrum(self):
        # Hank's :up: and Aidan's six :iphone: are AT&T, above the header.
        self.assertEqual(S.total(S.parse_post(TORI)), 6)
        self.assertEqual(counts(S.parse_post(FRIDAY)),
                         [("Ian/Caden", 1, 0, 0), ("Rayner", 1, 0, 0)])

    def test_saturday_bold_names_and_mixed_marks(self):
        # Kaniyah: 1 TV, 2 Int, 4 lines; the home phone is not counted.
        self.assertEqual(counts(S.parse_post(SATURDAY)),
                         [("Gage", 2, 0, 0), ("Rayner", 2, 0, 1),
                          ("Kaniyah", 2, 1, 4)])

    def test_notes_second_sale_and_stickers(self):
        self.assertEqual(counts(S.parse_post(MONDAY)),
                         [("Nik", 1, 0, 0), ("Aric/Erron", 2, 0, 0),
                          ("Charlie", 2, 0, 0), ("Alex", 1, 0, 3)])

    def test_cheers_are_not_a_section(self):
        for text in ("SPECTRUM 25 GOAL CRUSHED :raised_hands:",
                     "Sold 2 Gigs (spectrum)",
                     "S/O Spectrum Team :clap: WISS Tearing It Up!!!",
                     "Bill said Spectrum is slow at changing"):
            self.assertIsNone(S.parse_post(text), text)

    def test_empty_section_reads_zero_not_none(self):
        self.assertEqual(S.parse_post(":wireless:FIBER:wireless:\n\n1/??\n\n"
                                      ":wireless:Spectrum Cats:wireless:"), [])


class ReadTheDay(unittest.TestCase):
    def test_posts_are_not_summed(self):
        ms = [msg(section([("Erron", 1, 0, 0)]), 1),
              msg(section([("Erron", 1, 0, 0), ("Gage", 1, 0, 0)]), 2)]
        rows, ts = S.day_rows(ms)
        self.assertEqual(S.total(rows), 2)
        self.assertEqual(ts, "2.000100")

    def test_a_stale_copy_does_not_lose_a_sale(self):
        # Fri 12/11 7:23 PM: a re-post from an older copy dropped two lines.
        ms = [msg(section([("Leo", 2, 0, 0), ("Jacob/Mo", 1, 0, 0),
                           ("Tori/Khalil", 1, 0, 0)]), 1),
              msg(section([("Leo", 3, 0, 0), ("Jacob/Mo", 1, 0, 0),
                           ("Tori/Khalil", 1, 0, 0)]), 2),
              msg(section([("Leo", 2, 0, 0)]), 3),            # the stale copy
              msg(section([("Leo", 2, 0, 0), ("Kaniyah/Madhu", 1, 0, 0)]), 4)]
        rows, _ = S.day_rows(ms)
        self.assertEqual(sorted(counts(rows)),
                         [("Jacob/Mo", 1, 0, 0), ("Kaniyah/Madhu", 1, 0, 0),
                          ("Leo", 3, 0, 0), ("Tori/Khalil", 1, 0, 0)])

    def test_a_renamed_line_is_one_sale(self):
        # Fri 12/11: "Amarea/Troy" re-posted as "Amarea", then her 2nd sale.
        ms = [msg(section([("Amarea/Troy", 1, 0, 0)]), 1),
              msg(section([("Amarea", 1, 0, 0)]), 2),
              msg(section([("Amarea", 2, 0, 0)]), 3)]
        self.assertEqual(counts(S.day_rows(ms)[0]), [("Amarea", 2, 0, 0)])

    def test_lines_that_shared_a_post_are_two_sales(self):
        ms = [msg(section([("Khalil/Jordan", 1, 0, 0), ("Khalil", 1, 0, 0)]), 1)]
        self.assertEqual(S.total(S.day_rows(ms)[0]), 2)

    def test_lucys_posts_are_ignored(self):
        ms = [msg(section([("Erron", 1, 0, 0)]), 1),
              msg(section([("Erron", 5, 0, 0)]), 2, user=S.LUCY)]
        self.assertEqual(S.total(S.day_rows(ms)[0]), 1)


class Moved(unittest.TestCase):
    def test_first_read_records_then_reports_increases(self):
        day = dt.date(2026, 12, 14)
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "seen.json"
            first = S.parse_post(TORI)
            self.assertEqual(S.moved(day, first, save=True, path=p), [])
            more = first[:3] + [dict(names=["Tori"], Int=2, TV=0, NL=2)]
            self.assertEqual(S.moved(day, more, save=False, path=p), ["tori"])
            self.assertEqual(S.moved(day, more, save=False, path=p), ["tori"],
                             "a dry run must not move the record")
            self.assertEqual(S.moved(day, None, save=True, path=p), [])


class Names(unittest.TestCase):
    def test_first_name_to_board_name_and_team(self):
        out = S.resolve(S.parse_post(TORI), book())
        self.assertEqual([(e["name"], e["team"]) for e in out],
                         [("Erron Ferrand", "Alphaletes"), ("Gage Schemet", "Alphaletes"),
                          ("Khalil Lofton", "Alphaletes"), ("Tori Whetsel", "Alphaletes")])

    def test_two_reps_with_that_first_name_is_left_as_posted(self):
        out = S.resolve([dict(names=["Alex"], Int=1, TV=0, NL=0)], book())
        self.assertEqual((out[0]["name"], out[0]["team"]), ("Alex", ""))

    def test_shared_sale_counts_for_the_first_name_the_board_places(self):
        out = S.resolve([dict(names=["Zed", "Tori"], Int=1, TV=0, NL=0)], book())
        self.assertEqual((out[0]["name"], out[0]["team"]), ("Zed / Tori Whetsel", "Alphaletes"))


class Scoreboard(unittest.TestCase):
    HANK = {"Hank Tran": {"Int": 0, "Int Up": 1, "DTV": 0, "NL": 0}}

    def test_todays_board_with_spectrum(self):
        text = N.leaderboard(self.HANK, [], None, (), flag_missing=False,
                             teams=book(), spectrum=S.parse_post(TORI),
                             spectrum_fired=["tori"])
        lines = text.split("\n")
        self.assertEqual(lines[0], "Tori Whetsel 3 (Spectrum: 1 Int, 2 NL) " + N.FIRE)
        self.assertIn("Hank Tran 1 (AT&T: 1 Up)", lines)
        self.assertIn("Erron Ferrand 1 (Spectrum: 1 Int)", lines)
        # Megan's own layout, 2026-12-14.
        i = lines.index("AT&T INT: 0")
        self.assertEqual(lines[i:i + 12],
                         ["AT&T INT: 0", "AT&T Upgrades: 1", "DTV: 0", "AT&T NL's: 0",
                          "", "Spectrum INT: 4", "Spectrum NL's: 2", "",
                          N.TROPHY + " *Total Units: 7*", "*AT&T Total: 1*",
                          "*Spectrum Total: 6*", ""])
        self.assertIn("Alphaletes: 6 " + N.GOLD, lines)
        self.assertIn("Se7en Sins: 1", lines)

    def test_tv_line_only_when_sold(self):
        text = N.leaderboard({}, [], spectrum=[dict(names=["Jeny"], Int=1, TV=1, NL=0)])
        self.assertIn("Spectrum TV: 1", text)
        self.assertIn(N.TROPHY + " *Total Units: 2*", text)
        self.assertNotIn("Spectrum TV", N.leaderboard({}, [], spectrum=S.parse_post(TORI)))

    def test_no_spectrum_read_is_the_old_board_exactly(self):
        old = N.leaderboard(self.HANK, [], None, (), flag_missing=False, teams=book())
        self.assertEqual(old, N.leaderboard(self.HANK, [], None, (), flag_missing=False,
                                            teams=book(), spectrum=None))
        self.assertNotIn("Spectrum", old)
        self.assertNotIn("AT&T", old)
        self.assertIn("Hank Tran 1 (1 Up)", old.split("\n"))
        self.assertIn("INT: 0\nUpgrades: 1\nDTV: 0\nNL's: 0\n" + N.TROPHY + " TOTALS: 1", old)

    def test_spectrum_alone_still_posts_on_the_eco_path(self):
        from automations.icd_alerts import post as P
        text = P.scoreboard_text({}, [], None, spectrum=S.parse_post(TORI))
        self.assertIn(N.TROPHY + " *Total Units: 6*", text)
        self.assertEqual(P.scoreboard_text({}, [], None, spectrum=[]), "")


class Nicknames(unittest.TestCase):
    """Megan 2026-12-14: "Mo is Mohammed -- add him to the right team"."""

    def test_mo_is_mohammad_on_hashiras(self):
        got = S.resolve([dict(names=["Mo"], Int=1, TV=0, NL=0)], book())
        self.assertEqual((got[0]["name"], got[0]["team"]),
                         ("Mohammad Samandary", "Hashiras"))

    def test_any_case_and_on_a_shared_line(self):
        got = S.resolve([dict(names=["MO", "Tori"], Int=1, TV=0, NL=0)], book())
        self.assertEqual(got[0]["name"], "Mohammad Samandary / Tori Whetsel")
        self.assertEqual(got[0]["team"], "Hashiras", "first placeable name's team")
        self.assertEqual(S.sellers([dict(names=["Mo"], Int=1, TV=0, NL=0)], book()),
                         ["mohammad samandary"])

    def test_every_nickname_names_someone_on_the_board(self):
        # A typo in NICKNAMES would quietly send that rep to Unassigned.
        from automations.weekly_knock_dispositions.teams import _plain
        for nick, full in S.NICKNAMES.items():
            self.assertEqual(nick, nick.strip().lower(), nick)
            self.assertEqual(len(_plain(full).split()) > 1, True, full)

    def test_the_two_michaels_and_two_alexes(self):
        both = T.TeamBook(
            teams=["Alphaletes", "Ceaseless", "Hashiras"],
            _exact={}, _short={},
            _plain={"michael lowing": "Alphaletes", "michael carroll clark": "Hashiras",
                    "alexis palma": "Alphaletes", "alejandro carmona": "Ceaseless",
                    "nick whitehead": "Alphaletes"})
        got = S.resolve([dict(names=["Nik", "Mike"], Int=1, TV=0, NL=0),
                         dict(names=["MiKe"], Int=1, TV=0, NL=0),
                         dict(names=["Michael"], Int=1, TV=0, NL=0),
                         dict(names=["Alex"], Int=1, TV=0, NL=0)], both)
        self.assertEqual([(g["name"], g["team"]) for g in got],
                         [("Nick Whitehead / Michael Lowing", "Alphaletes"),
                          ("Michael Lowing", "Alphaletes"),
                          ("Michael Carroll Clark", "Hashiras"),
                          ("Alexis Palma", "Alphaletes")])

    def test_jordy_is_jordan_on_ceaseless(self):
        got = S.resolve([dict(names=["Jordy"], Int=1, TV=0, NL=0)], book())
        self.assertEqual((got[0]["name"], got[0]["team"]), ("Jordan Ruiz", "Ceaseless"))

    def test_off_the_board_he_shows_as_posted(self):
        others = T.TeamBook(teams=["Alphaletes"], _exact={"tori whetsel": "Alphaletes"},
                            _plain={"tori whetsel": "Alphaletes"}, _short={})
        got = S.resolve([dict(names=["Mo"], Int=1, TV=0, NL=0)], others)
        self.assertEqual((got[0]["name"], got[0]["team"]), ("Mo", ""))

    def test_the_board_lands_him_on_his_team(self):
        text = N.leaderboard({}, [], teams=book(),
                             spectrum=[dict(names=["Mo"], Int=1, TV=0, NL=0)])
        self.assertIn("Mohammad Samandary 1 (Spectrum: 1 Int)", text)
        self.assertIn("Hashiras: 1", text)
        self.assertNotIn("Unassigned", text)


class Headcount(unittest.TestCase):
    """Megan 2026-12-14: "count spectrum-only reps as on the board too"."""

    # The block as the sheet read at 10:25 on 12/14.
    SHEET = [("Total Reps in the Field / Board / Zero", "83"),
             ("Reps that got on the Board", "0"),
             ("Reps that rolled a Zero", "83"),
             ("% of Reps on the Board", "0%"),
             ("New INT per Rep AVG", "0.0"),
             ("App per Rep AVG", "0.0")]

    def test_todays_four_spectrum_sellers(self):
        # Hank's upgrade alone is not on the board (Raf's rule), so he isn't
        # in att_on_board; Erron, Gage, Khalil and Tori move off a zero.
        got = dict(S.headcount(self.SHEET, S.parse_post(TORI), book()))
        self.assertEqual(got["Reps that got on the Board"], "4")
        self.assertEqual(got["Reps that rolled a Zero"], "79")
        self.assertEqual(got["% of Reps on the Board"], "5%")
        self.assertEqual(got["Total Reps in the Field / Board / Zero"], "83")
        self.assertEqual(got["App per Rep AVG"], "0.0", "averages stay the board's")

    def test_a_rep_already_on_the_board_for_att_is_not_counted_twice(self):
        got = dict(S.headcount(self.SHEET, S.parse_post(TORI), book(),
                               att_on_board=["TORI WHETSEL"]))
        self.assertEqual(got["Reps that got on the Board"], "3")
        self.assertEqual(got["Reps that rolled a Zero"], "80")

    def test_a_shared_line_is_one_person(self):
        rows = [dict(names=["Gage", "Anu", "MJ"], Int=2, TV=0, NL=0),
                dict(names=["Zed", "Tori"], Int=1, TV=0, NL=0),
                dict(names=["Tori"], Int=1, TV=0, NL=2)]
        self.assertEqual(S.sellers(rows, book()), ["gage schemet", "tori whetsel"])

    def test_no_roll_call_day_grows_the_field(self):
        sunday = [("Total Reps in the Field / Board / Zero", "2"),
                  ("Reps that got on the Board", "2"),
                  ("New INT per Rep AVG", "1.0"), ("App per Rep AVG", "1.5")]
        got = dict(S.headcount(sunday, S.parse_post(TORI), book()))
        self.assertEqual(got["Total Reps in the Field / Board / Zero"], "6")
        self.assertEqual(got["Reps that got on the Board"], "6")

    def test_nothing_to_add_leaves_the_block_alone(self):
        self.assertEqual(S.headcount(self.SHEET, None, book()), self.SHEET)
        self.assertEqual(S.headcount(self.SHEET, [], book()), self.SHEET)
        self.assertEqual(S.headcount([], S.parse_post(TORI), book()), [])

    def test_percent_keeps_the_sheets_decimals(self):
        block = [("Total Reps in the Field / Board / Zero", "8"),
                 ("Reps that got on the Board", "1"),
                 ("Reps that rolled a Zero", "7"),
                 ("% of Reps on the Board", "12.5%")]
        got = dict(S.headcount(block, [dict(names=["Tori"], Int=1, TV=0, NL=0)], book()))
        self.assertEqual(got["% of Reps on the Board"], "25.0%")


class TwoBrandons(unittest.TestCase):
    """Brandon Allen and Brandon Childs, both on the board (Eve 12/24)."""
    def names(self, posted, pairs=(("brandon allen", "Alphaletes"),
                                   ("brandon childs", "Alphaletes"),
                                   ("gage schemet", "Alphaletes"))):
        b = T.TeamBook(teams=["Alphaletes"], _exact=dict(pairs),
                       _plain=dict(pairs), _short={})
        return S.resolve([dict(names=posted, Int=2, TV=1, NL=0)], b)[0]["name"]

    def test_with_gage_he_is_childs(self):
        self.assertEqual(self.names(["Gage", "Brandon"]), "Gage Schemet / Brandon Childs")
        self.assertEqual(self.names(["Brandon", "Gage"]), "Brandon Childs / Gage Schemet")

    def test_the_initial_wins_even_with_gage(self):
        self.assertEqual(self.names(["Gage", "Brandon A"]), "Gage Schemet / Brandon Allen")
        self.assertEqual(self.names(["Brandon C"]), "Brandon Childs")

    def test_alone_or_with_someone_else_is_left_as_posted(self):
        self.assertEqual(self.names(["Brandon"]), "Brandon")
        self.assertEqual(self.names(["Jay", "Brandon"]), "Jay / Brandon")


if __name__ == "__main__":
    unittest.main()


class Cheer(unittest.TestCase):
    """Lucy cheers a Spectrum sale off the rep's own post (Megan 2026-12-14),
    in sale_hype's voice, under the room key the AT&T cheers use."""

    DAY = dt.date(2026, 12, 14)

    def setUp(self):
        from unittest import mock
        from automations.shared import sale_hype as H
        self._d = tempfile.TemporaryDirectory()
        d = Path(self._d.name)
        self.state = d / "hype.json"
        # sale_hype's own memory (lines the room heard, sale times) off disk.
        for name in ("RECENT_LINES_PATH", "SALE_TIMES_PATH", "GIFS_SENT_PATH"):
            p = mock.patch.object(H, name, d / (name.lower() + ".json"))
            p.start()
            self.addCleanup(p.stop)
        self.addCleanup(self._d.cleanup)
        on = mock.patch.object(S, "HYPE", True)   # these test the cheer itself
        on.start()
        self.addCleanup(on.stop)
        self.logs = []

    def cheer(self, rows, att=0, save=True):
        return S.hype_lines(self.DAY, rows, room="test-room", save=save,
                            att_sold_today=att, path=self.state,
                            now=dt.datetime(2026, 12, 14, 15, 0),
                            log=self.logs.append)

    def row(self, names, Int=0, TV=0, NL=0):
        return dict(names=list(names), Int=Int, TV=TV, NL=NL)

    def test_first_read_of_the_day_cheers_nobody(self):
        self.assertEqual(self.cheer([self.row(["Erron"], Int=1)]), [])
        self.assertTrue(self.state.exists())

    def test_a_new_line_gets_one_cheer_with_the_spectrum_mark(self):
        self.cheer([self.row(["Erron"], Int=1)], att=1)
        out = self.cheer([self.row(["Erron"], Int=1), self.row(["Gage"], Int=1)], att=1)
        self.assertEqual(len(out), 1)
        self.assertTrue(out[0].startswith(":wireless: "))
        self.assertIn("Gage", out[0])
        self.assertNotIn("Erron", out[0])

    def test_a_phone_added_to_a_line_is_a_sale(self):
        self.cheer([self.row(["Tori"], Int=1)], att=1)
        out = self.cheer([self.row(["Tori"], Int=1, NL=2)], att=1)
        self.assertEqual(len(out), 1)
        self.assertIn("Tori", out[0])

    def test_a_count_that_drops_is_a_correction_not_news(self):
        self.cheer([self.row(["Tori"], Int=1, NL=2)], att=1)
        self.assertEqual(self.cheer([self.row(["Tori"], Int=1, NL=1)], att=1), [])

    def test_the_same_read_twice_cheers_once(self):
        self.cheer([], att=1)
        rows = [self.row(["Khalil"], Int=1)]
        self.assertEqual(len(self.cheer(rows, att=1)), 1)
        self.assertEqual(self.cheer(rows, att=1), [])

    def test_a_renamed_line_is_the_same_sale(self):
        # 'Amarea/Troy' re-posted as 'Amarea' (Fri 12/11) -- day_rows folds it
        # into the new spelling; that is not a second sale.
        self.cheer([self.row(["Amarea", "Troy"], Int=1)], att=1)
        self.assertEqual(self.cheer([self.row(["Amarea"], Int=1)], att=1), [])

    def test_a_shared_line_shows_both_names(self):
        self.cheer([], att=1)
        out = self.cheer([self.row(["Aric", "Erron"], Int=1)], att=1)
        self.assertIn("Aric/Erron", out[0])

    def test_a_pile_of_lines_at_once_is_a_backlog(self):
        self.cheer([], att=1)
        rows = [self.row([n], Int=1) for n in ("A1", "B2", "C3", "D4", "E5")]
        self.assertEqual(self.cheer(rows, att=1), [])
        self.assertTrue(any("backlog" in l for l in self.logs))

    def test_a_dry_run_records_nothing(self):
        self.cheer([], att=1)
        rows = [self.row(["Caden"], Int=1)]
        self.assertEqual(len(self.cheer(rows, att=1, save=False)), 1)
        self.assertEqual(len(self.cheer(rows, att=1)), 1)   # still news

    def test_the_offices_first_sale_gets_the_first_sale_line(self):
        from automations.shared import sale_hype as H
        self.cheer([])
        out = self.cheer([self.row(["Erron"], Int=1)], att=0)
        firsts = {t.format(first="Erron") for t in H.FIRST_SALE_LINES}
        self.assertIn(out[0][len(S.HYPE_MARK):], firsts)

    def test_not_first_when_att_already_sold(self):
        from automations.shared import sale_hype as H
        self.cheer([])
        out = self.cheer([self.row(["Erron"], Int=1)], att=1)
        firsts = {t.format(first="Erron") for t in H.FIRST_SALE_LINES}
        self.assertNotIn(out[0][len(S.HYPE_MARK):], firsts)

    def test_slack_unread_cheers_nothing_and_keeps_the_state(self):
        self.cheer([self.row(["Erron"], Int=1)], att=1)
        before = self.state.read_text()
        self.assertEqual(self.cheer(None, att=1), [])
        self.assertEqual(self.state.read_text(), before)

    def test_switched_off_says_nothing(self):
        from unittest import mock
        self.cheer([], att=1)
        with mock.patch.object(S, "HYPE", False):
            self.assertEqual(self.cheer([self.row(["Gage"], Int=1)], att=1), [])


class CheersOff(unittest.TestCase):
    def test_raf_turned_the_cheers_off(self):
        # Raf 2026-12-17: Lucy's Spectrum cheer only ever lands after the rep's
        # own post. Ships off; the scoreboard still counts Spectrum.
        self.assertFalse(S.HYPE)
        self.assertEqual(S.hype_lines(dt.date(2026, 12, 17),
                                      [dict(names=["Alex"], Int=1, TV=0, NL=0)],
                                      room="test-room", save=False), [])
