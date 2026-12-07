"""mirror's watch on the board's live feed, on made-up rows. Run:
.venv/bin/python -m unittest automations.ad_ledger.test_mirror_feed"""
import unittest

from automations.ad_ledger import mirror as M

FORMULA = ('=ARRAYFORMULA(IFERROR(LET(u,"https://docs.google.com/spreadsheets/d/HUB/edit",d,VSTACK('
           'IMPORTRANGE(u,"\'Ad Sales Data\'!A1:AR6000"),IMPORTRANGE(u,"\'Ad Sales Data\'!A6001:AR12000"),'
           'IMPORTRANGE(u,"\'Ad Sales Data\'!A12001:AR20000")),d),\'Ad Sales Data (sync)\'!$A$1:$AR$3000))')


def row(title, city, pull, scl, week="2026-12-07"):
    return ["Carlos Hidalgo", "Dec 7 – 13, 2026", "Acct", "", title, city, pull, scl, "", "", week, 3, ""]


class Feed(unittest.TestCase):
    def test_a_number_through_the_import_equals_the_same_number_off_the_hub(self):
        hub = [row("Verizon Sales Representative", "Midlothian, TX", 11, 11), row("TOTAL", "", 83, 85)]
        live = [row("Verizon Sales Representative", "Midlothian, TX", 11.0, "11"), row("TOTAL", "", "83", 85.0),
                [], ["", "", ""]]                           # an import pads with empty rows
        self.assertEqual(M.feed_print(hub), M.feed_print(live))

    def test_the_morning_number_is_not_the_afternoon_number(self):
        # 2026-12-07: the board sat on 5 while the hub held 83
        self.assertNotEqual(M.feed_print([row("TOTAL", "", 5, 0)]), M.feed_print([row("TOTAL", "", 83, 85)]))

    def test_only_what_the_board_shows_is_compared(self):
        a, b = row("TOTAL", "", 83, 85), row("TOTAL", "", 83, 85)
        b[3], b[8], b[9] = "an inbox", 4, "names the copy leaves out"
        self.assertEqual(M.feed_print([a]), M.feed_print([b]))

    def test_one_pass_behind_is_normal_three_in_a_row_is_a_refetch(self):
        self.assertEqual(M.strike(0, True), (0, False))
        self.assertEqual(M.strike(0, False), (1, False))
        self.assertEqual(M.strike(1, False), (2, False))
        self.assertEqual(M.strike(2, False), (0, True))       # re-fetched, the count starts over
        self.assertEqual(M.strike(2, True), (0, False))       # it caught up by itself

    def test_a_refetch_moves_the_ranges_and_keeps_every_row_once(self):
        seen, f = [], FORMULA
        for _ in range(len(M.FEED_RANGES)):
            f = M.next_ranges(f)
            self.assertTrue(f)
            seen.append(f)
        self.assertEqual(f, FORMULA)                          # the sets go round
        self.assertEqual(len(set(seen)), len(M.FEED_RANGES))
        for rngs in M.FEED_RANGES:                             # rows 1..20000, no gap, no row twice
            cover = []
            for r in rngs:
                lo, hi = [int("".join(ch for ch in part if ch.isdigit())) for part in r.split(":")]
                cover += list(range(lo, hi + 1))
            self.assertEqual(cover, list(range(1, 20001)))
        self.assertEqual(len(f), len(FORMULA))

    def test_a_formula_it_does_not_know_is_left_alone(self):
        self.assertEqual(M.next_ranges("='Ad Sales Data (sync)'!A1:AR3000"), "")
        self.assertEqual(M.next_ranges(FORMULA.replace("A6001:AR12000", "A6001:AR9000")), "")


if __name__ == "__main__":
    unittest.main()
