"""Lucy's seasonal wording: on by the date, off again on its own.

Megan 2026-12-30, in order: "we should add in some new years verbiage for
lucy", "add in some more funny ones too", "the new year ones we should run for
the first week of jan", then "what's the next holiday or some Jan verbiage we
can use? Feb1st-14th we should be doing valentines".

    December 31            New Year's Eve
    January 1              "day one" + the new-year week
    January 2-7            the new-year week
    January 8-31           January (resolutions, playoffs)
    February 1-14          Valentine's (the 14th adds "Happy Valentine's Day")
    March 1-17             St. Patrick's (the 17th adds its greeting)
    March 18 - 1st Mon Apr March Madness
    Thu-Sun of Easter      Easter, whenever it falls (Sunday adds "Happy Easter")
    April 1                April Fools'
    May 5                  Cinco de Mayo

Then: "what is after valentines day?" -> "we can do all but president's day".

What this pins: which days each one is on, that a sentence true for one day
stays on that day, that every sentence formats, the lines Megan cut stay cut,
and the ordinary lines are untouched the rest of the year.
"""
import datetime as dt
import unittest

from automations.shared import sale_hype as H

EVE = dt.date(2026, 12, 31)
DAY = dt.date(2027, 1, 1)
WEEK = [dt.date(2027, 1, d) for d in range(2, 8)]
JAN = [dt.date(2027, 1, d) for d in range(8, 32)]
VAL = [dt.date(2027, 2, d) for d in range(1, 15)]
VDAY = dt.date(2027, 2, 14)
ON = [EVE, DAY] + WEEK + JAN + VAL
OFF = [dt.date(2026, 12, 30), dt.date(2027, 2, 15), dt.date(2027, 2, 28),
       dt.date(2027, 4, 6), dt.date(2027, 5, 4), dt.date(2027, 5, 6), dt.date(2027, 7, 4)]
KINDS = ("sale", "first_sale", "callout", "last_call", "last_call_all")
POOLS = (list(H.NEW_YEAR.values()) + [H.JANUARY] + list(H.VALENTINES.values())
         + list(H.ST_PATRICKS.values()) + [H.MARCH_MADNESS] + list(H.EASTER.values())
         + [H.APRIL_FOOLS, H.CINCO_DE_MAYO])
FMT = dict(first="Jordan", names="Jordan and Sam", m=40, year=2027, goal=25)


def every_line():
    for pool in POOLS:
        for kind, lines in pool.items():
            for t in lines:
                yield kind, t


def lines_of(pool):
    return {t for lines in pool.values() for t in lines}


class WhichDays(unittest.TestCase):
    def test_on_every_day_from_new_years_eve_through_valentines(self):
        for d in ON:
            for k in KINDS:
                self.assertTrue(H.season_lines(k, d), (k, d))

    def test_off_before_and_after(self):
        for d in OFF:
            for k in KINDS:
                self.assertEqual(H.season_lines(k, d), (), (k, d))
                self.assertEqual(H.season_once_a_day(k, d, "x"), (), (k, d))
            self.assertFalse(any(H.season_says_it(d, str(i)) for i in range(50)))

    def _raw(self, kind, d):
        return {t.replace(str(d.year), "{year}") for t in H.season_lines(kind, d)}

    def test_each_day_hears_its_own_season_and_no_other(self):
        ny_eve, ny_day, ny_week = (lines_of(H.NEW_YEAR[k]) for k in ("eve", "day", "week"))
        jan, v_day, v_all = lines_of(H.JANUARY), lines_of(H.VALENTINES["day"]), lines_of(H.VALENTINES["season"])
        want = {EVE: ny_eve, DAY: ny_day | ny_week, VDAY: v_day | v_all}
        for d in WEEK:
            want[d] = ny_week
        for d in JAN:
            want[d] = jan
        for d in VAL[:-1]:
            want[d] = v_all
        for d, pool in want.items():
            got = set()
            for k in KINDS:
                got |= self._raw(k, d)
            self.assertEqual(got, pool, d)

    def test_the_year_is_the_days_own(self):
        self.assertTrue(any("2026" in t for t in H.season_lines("sale", EVE)))
        self.assertFalse(any("2027" in t for t in H.season_lines("sale", EVE)))
        self.assertTrue(any("2027" in t for t in H.season_lines("sale", DAY)))
        for d in ON:
            for k in KINDS:
                for t in H.season_lines(k, d):
                    self.assertNotIn("{year}", t)

    def test_day_one_talk_stays_on_january_1(self):
        only_the_first = ("day one", "happy new year", "today", "first sale of",
                          "first time in", "undefeated", "is open")
        for t in lines_of(H.NEW_YEAR["week"]):
            for w in only_the_first:
                self.assertNotIn(w, t.lower(), t)

    def test_eve_talk_stays_on_the_31st(self):
        for d in ON[1:]:
            for k in KINDS:
                for t in H.season_lines(k, d):
                    self.assertNotIn("ball", t.lower().replace("football", ""), t)
                    self.assertNotIn("midnight", t.lower(), t)

    def test_happy_valentines_day_is_the_14th_only(self):
        for d in VAL[:-1]:
            for k in KINDS:
                self.assertFalse(any("Happy Valentine" in t for t in H.season_lines(k, d)))
        self.assertTrue(any("Happy Valentine" in t for t in H.season_lines("sale", VDAY)))

    def test_january_says_nothing_about_the_weather(self):
        for t in lines_of(H.JANUARY):
            for w in ("cold", "snow", "freez", "ice", "warm", "weather"):
                self.assertNotIn(w, t.lower(), t)


class Spring(unittest.TestCase):
    """2027: St. Patrick's Wed 3/17, Easter Sun 3/28, April Fools' Thu 4/1,
    first Monday of April 4/5, Cinco de Mayo Wed 5/5."""

    def _raw(self, d):
        return {t.replace(str(d.year), "{year}") for k in KINDS for t in H.season_lines(k, d)}

    def test_easter_is_worked_out_for_the_year(self):
        for y, (mo, da) in {2024: (3, 31), 2025: (4, 20), 2026: (4, 5), 2027: (3, 28),
                            2028: (4, 16), 2029: (4, 1), 2030: (4, 21)}.items():
            self.assertEqual(H._easter(y), dt.date(y, mo, da))

    def test_each_spring_day_hears_its_own_season(self):
        pat, pat_day = lines_of(H.ST_PATRICKS["season"]), lines_of(H.ST_PATRICKS["day"])
        mm = lines_of(H.MARCH_MADNESS)
        egg, egg_day = lines_of(H.EASTER["season"]), lines_of(H.EASTER["day"])
        want = {dt.date(2027, 3, 1): pat, dt.date(2027, 3, 16): pat,
                dt.date(2027, 3, 17): pat | pat_day,
                dt.date(2027, 3, 18): mm, dt.date(2027, 3, 24): mm,
                dt.date(2027, 3, 25): egg, dt.date(2027, 3, 27): egg,
                dt.date(2027, 3, 28): egg | egg_day,
                dt.date(2027, 3, 29): mm, dt.date(2027, 3, 31): mm,
                dt.date(2027, 4, 1): lines_of(H.APRIL_FOOLS),
                dt.date(2027, 4, 2): mm, dt.date(2027, 4, 5): mm,
                dt.date(2027, 5, 5): lines_of(H.CINCO_DE_MAYO),
                # Easter moves: in 2028 it is April 16, after the tournament.
                dt.date(2028, 4, 13): egg, dt.date(2028, 4, 16): egg | egg_day,
                # ...and in 2029 it IS April 1. Easter has the day.
                dt.date(2029, 4, 1): egg | egg_day}
        for d, pool in want.items():
            self.assertEqual(self._raw(d), pool, d)

    def test_the_holiday_itself_is_certain_once_a_day(self):
        for d in (dt.date(2027, 3, 17), dt.date(2027, 3, 27), dt.date(2027, 3, 28),
                  dt.date(2027, 4, 1), dt.date(2027, 5, 5)):
            for room in "abcdef":
                self.assertIn(H.first_sale_line("Jordan Lee", d, room),
                              [t.format(first="Jordan") for t in H.season_lines("first_sale", d)], d)

    def test_no_drinking_on_st_patricks_or_cinco_de_mayo(self):
        for pool in list(H.ST_PATRICKS.values()) + [H.CINCO_DE_MAYO]:
            for t in lines_of(pool):
                for w in ("pub", "pint", "green beer", "margarita", "tequila", "bar ", "hangover"):
                    self.assertNotIn(w, t.lower(), t)

    def test_presidents_day_is_an_ordinary_day(self):
        self.assertEqual(H.season_lines("sale", dt.date(2027, 2, 15)), ())


class EverySentence(unittest.TestCase):
    def test_every_sentence_formats_with_what_its_caller_gives_it(self):
        gives = {"sale": ("first",), "first_sale": ("first",),
                 "callout": ("names", "m", "goal"), "last_call": ("names",),
                 "last_call_all": ()}
        for kind, t in every_line():
            kw = {k: FMT[k] for k in gives[kind]}
            t.replace("{year}", "2027").format(**kw)

    def test_sale_and_first_sale_name_the_rep(self):
        for kind, t in every_line():
            if kind in ("sale", "first_sale"):
                self.assertIn("{first}", t)

    def test_call_outs_name_who_and_how_long(self):
        for kind, t in every_line():
            if kind == "callout":
                self.assertIn("{names}", t)
                self.assertIn("{m}+", t)
            if kind == "last_call":
                self.assertIn("{names}", t)

    def test_mild_enough_for_every_room(self):
        bad = ("champagne", "toast", "cheers", "drink", "beer", "shot", "wine",
               "guys", "ladies", "girls", "boys", "boyfriend", "girlfriend",
               "husband", "wife", "sexy", "single", "lonely", "your date")
        for _, t in every_line():
            for w in bad:
                self.assertNotIn(w, t.lower(), t)

    def test_sale_lines_never_say_doors(self):
        # Business offices on AT&T hear the same sale and first-sale lines.
        for kind, t in every_line():
            if kind in ("sale", "first_sale"):
                self.assertNotIn("door", t.lower(), t)
                self.assertNotIn("knock", t.lower(), t)

    def test_megans_cuts_stay_cut(self):
        for _, t in every_line():
            for gone in ("looks good on them", "Auld Lang Syne",
                         "one whole day", "skipped the gym",
                         "resolutions are gone by now", "Lucy's valentine knocks",
                         "One seed energy", "rabbit's not in the car",
                         "First one to tacos", "then tacos with Lucy"):
                self.assertNotIn(gone, t)

    def test_no_sentence_twice(self):
        seen = [t for _, t in every_line()]
        self.assertEqual(len(seen), len(set(seen)))


class WhereItShows(unittest.TestCase):
    def _is(self, line, kind, d, **kw):
        kw.setdefault("goal", 25)
        return line in [t.format(**kw) for t in H.season_lines(kind, d)]

    def test_first_sale_is_always_seasonal_on_the_holiday_itself(self):
        for d in (EVE, DAY, dt.date(2027, 2, 13), VDAY):
            for room in "abcdef":
                self.assertTrue(self._is(H.first_sale_line("Jordan Lee", d, room),
                                         "first_sale", d, first="Jordan"), d)

    def test_first_sale_is_seasonal_some_days_around_it(self):
        for days, lo, hi in ((WEEK, 15, 45), (JAN, 40, 125), (VAL[:12], 20, 65)):
            hits = sum(self._is(H.first_sale_line("Jordan Lee", d, room), "first_sale", d, first="Jordan")
                       for d in days for room in "abcdefghij")
            self.assertTrue(lo <= hits <= hi, (days[0], hits))

    def test_first_sale_is_ordinary_the_rest_of_the_year(self):
        for d in OFF:
            self.assertIn(H.first_sale_line("Jordan Lee", d, "room"),
                          [t.format(first="Jordan") for t in H.FIRST_SALE_LINES])

    def test_a_share_of_regular_sales_say_it(self):
        for d, lo, hi in ((EVE, 60, 140), (DAY, 60, 140), (WEEK[3], 60, 140),
                          (JAN[5], 35, 100), (VAL[5], 35, 100)):
            festive = {t.format(first="Rep") for t in H.season_lines("sale", d)}
            hits = sum(H.hype("Rep %d" % i, {"Int": 1}, d).split("\n")[0] in festive
                       for i in range(200))
            self.assertTrue(lo <= hits <= hi, (d, hits))

    def test_one_seasonal_sale_line_a_post(self):
        for d in (EVE, JAN[0], VAL[3]):
            festive = {t.format(first="Rep") for t in H.season_lines("sale", d)}
            reps = ["Rep %d" % i for i in range(8)]
            lines = H.hype_batch(reps, {r: {"Int": 1} for r in reps}, d)
            self.assertLessEqual(sum(l.split("\n")[0] in festive for l in lines), 1, lines)

    def test_box_keeps_its_own_words(self):
        for d in (EVE, JAN[0], VAL[3]):
            festive = {t.format(first="Rep") for t in H.season_lines("sale", d)}
            for i in range(60):
                line = H.hype("Rep %d" % i, {}, d, campaign="b2b_box")
                self.assertNotIn(line.split("\n")[0], festive)

    def test_a_regular_sale_is_never_seasonal_out_of_season(self):
        every = {t.replace("{year}", str(y)).format(first="Rep")
                 for kind, t in every_line() if kind == "sale" for y in (2026, 2027)}
        for d in OFF:
            for i in range(100):
                self.assertNotIn(H.hype("Rep %d" % i, {"Int": 1}, d).split("\n")[0], every)

    def test_door_call_outs_mix_it_in_and_business_rooms_never_do(self):
        from automations.icd_alerts import gap_callouts as G
        who = [{"name": "Jordan Lee", "mins": 42}]
        for d, lo, hi in ((EVE, 10, 38), (WEEK[2], 10, 38), (JAN[9], 6, 28), (VAL[7], 6, 28)):
            hits = 0
            for h in range(24):
                for mi in (0, 30):
                    now = dt.datetime(d.year, d.month, d.day, h, mi)
                    line = G.line("anyoffice", who, now, campaign="att", remember=False)
                    self.assertNotIn("{", line)
                    hits += self._is(line, "callout", d, names="Jordan", m=40)
                    b2b = G.line("anyoffice", who, now, campaign="b2b_box", remember=False)
                    self.assertFalse(self._is(b2b, "callout", d, names="Jordan", m=40))
            self.assertTrue(lo <= hits <= hi, (d, hits))
        ordinary = G.line("anyoffice", who, dt.datetime(2026, 12, 30, 14, 0),
                          campaign="att", remember=False)
        self.assertFalse(self._is(ordinary, "callout", EVE, names="Jordan", m=40))

    def test_the_knock_goal_comes_from_the_one_place_it_is_set(self):
        from automations.icd_alerts import gap_callouts as G
        who = [{"name": "Jordan Lee", "mins": 42}]
        want = "'%d doors an hour'" % G.PACE_KNOCKS_PER_HOUR
        seen = False
        for d in range(1, 8):
            for h in range(24):
                for mi in (0, 30):
                    line = G.line("anyoffice", who, dt.datetime(2027, 1, d, h, mi),
                                  campaign="att", remember=False)
                    seen = seen or want in line
        self.assertTrue(seen)

    def test_the_first_names_still_work(self):
        self.assertIs(H.new_year_lines, H.season_lines)
        self.assertIs(H.new_year_once_a_day, H.season_once_a_day)


if __name__ == "__main__":
    unittest.main()
