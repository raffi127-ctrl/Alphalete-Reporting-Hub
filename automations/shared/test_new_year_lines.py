"""Lucy's New Year's wording: New Year's Eve through January 7, then gone.

Megan 2026-12-30: "we should add in some new years verbiage for lucy", "add in
some more funny ones too", "the new year ones we should run for the first week
of jan". What this pins: which days it is on, that the year in a sentence is
that day's year, that "day one" talk stays on January 1, that every sentence
formats, and that the ordinary lines are untouched the rest of the year.
"""
import datetime as dt
import unittest

from automations.shared import sale_hype as H

EVE = dt.date(2026, 12, 31)
DAY = dt.date(2027, 1, 1)
WEEK = [dt.date(2027, 1, d) for d in range(2, 8)]
ON = [EVE, DAY] + WEEK
OFF = [dt.date(2026, 12, 30), dt.date(2027, 1, 8), dt.date(2027, 7, 4)]
KINDS = ("sale", "first_sale", "callout", "last_call", "last_call_all")


class WhichDays(unittest.TestCase):
    def test_on_from_new_years_eve_through_january_7(self):
        for d in ON:
            for k in KINDS:
                self.assertTrue(H.new_year_lines(k, d), (k, d))

    def test_off_the_day_before_and_from_january_8(self):
        for d in OFF:
            for k in KINDS:
                self.assertEqual(H.new_year_lines(k, d), (), (k, d))
                self.assertEqual(H.new_year_once_a_day(k, d, "x"), (), (k, d))

    def test_the_year_is_the_days_own(self):
        self.assertTrue(any("2026" in t for t in H.new_year_lines("sale", EVE)))
        self.assertFalse(any("2027" in t for t in H.new_year_lines("sale", EVE)))
        self.assertTrue(any("2027" in t for t in H.new_year_lines("sale", DAY)))
        for d in ON:
            for k in KINDS:
                for t in H.new_year_lines(k, d):
                    self.assertNotIn("{year}", t)

    def test_day_one_talk_stays_on_january_1(self):
        only_the_first = ("day one", "happy new year", "today", "first sale of",
                          "first time in", "undefeated", "is open", "one whole day")
        for pool in H.NEW_YEAR["week"].values():
            for t in pool:
                for w in only_the_first:
                    self.assertNotIn(w, t.lower(), t)
        jan1 = H.new_year_lines("callout", DAY)
        self.assertTrue(any("Day one" in t for t in jan1))
        for d in WEEK:
            self.assertFalse(any("Day one" in t for t in H.new_year_lines("callout", d)))

    def test_eve_talk_stays_on_the_31st(self):
        for d in [DAY] + WEEK:
            for k in KINDS:
                for t in H.new_year_lines(k, d):
                    self.assertNotIn("ball", t.lower(), t)
                    self.assertNotIn("midnight", t.lower(), t)


class EverySentence(unittest.TestCase):
    def _all(self):
        for part in H.NEW_YEAR.values():
            for kind, pool in part.items():
                for t in pool:
                    yield kind, t

    def test_sale_and_first_sale_take_a_first_name(self):
        for kind, t in self._all():
            if kind in ("sale", "first_sale"):
                self.assertIn("Jordan", t.format(first="Jordan", year=2027))

    def test_call_outs_take_names_and_minutes(self):
        for kind, t in self._all():
            if kind == "callout":
                out = t.format(names="Jordan and Sam", m=40, year=2027, goal=25)
                self.assertIn("Jordan and Sam", out)
                self.assertIn("40+", out)

    def test_the_knock_goal_comes_from_the_one_place_it_is_set(self):
        from automations.icd_alerts import gap_callouts as G
        who = [{"name": "Jordan Lee", "mins": 42}]
        want = "Put '%d doors an hour' at the top" % G.PACE_KNOCKS_PER_HOUR
        seen = set()
        for d in range(1, 8):
            for h in range(24):
                for mi in (0, 30):
                    line = G.line("anyoffice", who, dt.datetime(2027, 1, d, h, mi),
                                  campaign="att", remember=False)
                    self.assertNotIn("{goal}", line)
                    seen.add(want in line)
        self.assertIn(True, seen)

    def test_last_calls_format(self):
        for kind, t in self._all():
            if kind == "last_call":
                self.assertIn("Jordan", t.format(names="Jordan", year=2027))
            if kind == "last_call_all":
                self.assertNotIn("{names}", t)
                t.format(year=2027)

    def test_no_drinks_and_no_gendered_words(self):
        bad = ("champagne", "toast", "cheers", "drink", "beer", "shot",
               "guys", "ladies", "girls", "boys")
        for _, t in self._all():
            for w in bad:
                self.assertNotIn(w, t.lower(), t)

    def test_sale_lines_never_say_doors(self):
        # Business offices on AT&T hear the same sale and first-sale lines.
        for kind, t in self._all():
            if kind in ("sale", "first_sale"):
                self.assertNotIn("door", t.lower(), t)
                self.assertNotIn("knock", t.lower(), t)

    def test_megans_cut_stays_cut(self):
        for _, t in self._all():
            self.assertNotIn("looks good on them", t)
            self.assertNotIn("Auld Lang Syne", t)

    def test_no_sentence_twice(self):
        seen = [t for _, t in self._all()]
        self.assertEqual(len(seen), len(set(seen)))


class WhereItShows(unittest.TestCase):
    def _is(self, line, kind, d, **kw):
        kw.setdefault("goal", 25)
        return line in [t.format(**kw) for t in H.new_year_lines(kind, d)]

    def test_first_sale_is_always_festive_on_the_eve_and_the_first(self):
        for d in (EVE, DAY):
            for room in ("a", "b", "c", "d", "e", "f"):
                self.assertTrue(self._is(H.first_sale_line("Jordan Lee", d, room),
                                         "first_sale", d, first="Jordan"))

    def test_first_sale_is_festive_some_days_the_rest_of_the_week(self):
        hits = sum(self._is(H.first_sale_line("Jordan Lee", d, room), "first_sale", d, first="Jordan")
                   for d in WEEK for room in "abcdefghij")
        self.assertTrue(15 <= hits <= 45, hits)

    def test_first_sale_is_ordinary_the_rest_of_the_year(self):
        for d in OFF:
            self.assertIn(H.first_sale_line("Jordan Lee", d, "room"),
                          [t.format(first="Jordan") for t in H.FIRST_SALE_LINES])

    def test_a_regular_sale_is_festive_about_half_the_time(self):
        for d in (EVE, DAY, WEEK[3]):
            festive = {t.format(first="Rep") for t in H.new_year_lines("sale", d)}
            hits = sum(H.hype("Rep %d" % i, {"Int": 1}, d).split("\n")[0] in festive
                       for i in range(200))
            self.assertTrue(60 <= hits <= 140, (d, hits))

    def test_one_festive_sale_line_a_post(self):
        festive = {t.format(first="Rep") for t in H.new_year_lines("sale", EVE)}
        reps = ["Rep %d" % i for i in range(8)]
        lines = H.hype_batch(reps, {r: {"Int": 1} for r in reps}, EVE)
        self.assertLessEqual(sum(l.split("\n")[0] in festive for l in lines), 1, lines)

    def test_box_keeps_its_own_words(self):
        festive = {t.format(first="Rep") for t in H.new_year_lines("sale", EVE)}
        for i in range(60):
            line = H.hype("Rep %d" % i, {}, EVE, campaign="b2b_box")
            self.assertNotIn(line.split("\n")[0], festive)

    def test_a_regular_sale_is_never_festive_on_an_ordinary_day(self):
        every = {t.format(first="Rep", year=y) for part in H.NEW_YEAR.values()
                 for t in part["sale"] for y in (2026, 2027)}
        for d in OFF:
            for i in range(100):
                self.assertNotIn(H.hype("Rep %d" % i, {"Int": 1}, d).split("\n")[0], every)

    def test_door_call_outs_mix_it_in_and_business_rooms_never_do(self):
        from automations.icd_alerts import gap_callouts as G
        who = [{"name": "Jordan Lee", "mins": 42}]
        for d in (EVE, WEEK[2]):
            hits = 0
            for h in range(24):
                for mi in (0, 30):
                    now = dt.datetime(d.year, d.month, d.day, h, mi)
                    line = G.line("anyoffice", who, now, campaign="att", remember=False)
                    hits += self._is(line, "callout", d, names="Jordan", m=40)
                    b2b = G.line("anyoffice", who, now, campaign="b2b_box", remember=False)
                    self.assertFalse(self._is(b2b, "callout", d, names="Jordan", m=40))
            self.assertTrue(10 <= hits <= 38, (d, hits))
        ordinary = G.line("anyoffice", who, dt.datetime(2026, 12, 30, 14, 0),
                          campaign="att", remember=False)
        self.assertFalse(self._is(ordinary, "callout", EVE, names="Jordan", m=40))


if __name__ == "__main__":
    unittest.main()
