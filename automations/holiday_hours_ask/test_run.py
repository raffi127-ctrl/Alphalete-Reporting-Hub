"""python -m unittest automations.holiday_hours_ask.test_run"""
import datetime as dt
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from automations.holiday_hours_ask import run as R

D = dt.date


def office(key, owner, uid, **kw):
    base = dict(key=key, owner=owner, slack_user_id=uid, day_start="13:30", day_end="20:30",
                sat_start="10:45", sat_end="17:00", saturday=True)
    base.update(kw)
    return SimpleNamespace(**base)


class CalendarTest(unittest.TestCase):
    def test_2027_dates(self):
        got = [[d for d, _n in h] for h in R.holidays(2027)]
        self.assertEqual(got, [
            [D(2027, 5, 31)], [D(2027, 7, 4)], [D(2027, 9, 6)],
            [D(2027, 11, 25), D(2027, 11, 26)],
            [D(2027, 12, 24), D(2027, 12, 25)],
            [D(2027, 12, 31), D(2028, 1, 1)]])

    def test_asked_three_days_ahead(self):
        self.assertEqual(R.ask_day(D(2027, 5, 31)), D(2027, 5, 28))
        self.assertEqual(R.ask_day(D(2027, 12, 31)), D(2027, 12, 28))

    def test_a_sunday_ask_moves_to_saturday(self):
        # July 4, 2029 is a Wednesday: three days ahead is Sunday, July 1.
        self.assertEqual(R.ask_day(D(2029, 7, 4)), D(2029, 6, 30))

    def test_due_only_from_the_ask_day_until_the_holiday(self):
        self.assertIsNone(R.due(D(2027, 5, 27)))
        for day in (D(2027, 5, 28), D(2027, 5, 29), D(2027, 5, 30)):   # a missed day catches up
            self.assertEqual(R.holiday_id(R.due(day)), "2027-05-31")
        self.assertIsNone(R.due(D(2027, 5, 31)))

    def test_new_years_is_asked_in_december(self):
        self.assertEqual(R.holiday_id(R.due(D(2027, 12, 28))), "2027-12-31")

    def test_no_presidents_day_or_others(self):
        names = " ".join(n for h in R.holidays(2027) for _d, n in h)
        for no in ("President", "Easter", "Halloween", "Valentine"):
            self.assertNotIn(no, names)


class WordsTest(unittest.TestCase):
    def test_one_day(self):
        t = R.message(R.holidays(2027)[0], "U1", [office("a", "A", "U1")])
        self.assertIn("Hi <@U1>!", t)
        self.assertIn("*Memorial Day is Monday, May 31.*", t)
        self.assertIn("hours changing that day?", t)
        self.assertIn("Right now I have you at 1:30 PM to 8:30 PM.", t)
        self.assertIn('"off" if you\'re closed', t)

    def test_two_days_names_both(self):
        t = R.message(R.holidays(2027)[4], "U1", [office("a", "A", "U1")])
        self.assertIn("*Christmas Eve (Friday, December 24) and Christmas Day (Saturday, December 25) "
                      "are coming up.*", t)
        self.assertIn("either day?", t)
        self.assertIn("1:30 PM to 8:30 PM on Friday and 10:45 AM to 5:00 PM on Saturday", t)

    def test_no_hours_line_when_offices_disagree_or_the_day_is_off(self):
        a, b = office("a", "A", "U1"), office("b", "A", "U1", day_start="11:30")
        self.assertNotIn("Right now", R.message(R.holidays(2027)[0], "U1", [a, b]))
        self.assertNotIn("Right now", R.message(R.holidays(2027)[1], "U1", [a]))   # July 4, 2027: Sunday

    def test_nothing_left_unfilled(self):
        for h in R.holidays(2027):
            t = R.message(h, "U1", [office("a", "A", "U1")])
            for bad in ("%s", "%d", "{", "}", "None"):
                self.assertNotIn(bad, t)


class RunTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        for name, val in (("MARKER", Path(self.tmp.name) / "asked.json"), ("GAP_SECONDS", 0)):
            p = mock.patch.object(R, name, val); p.start(); self.addCleanup(p.stop)
        p = mock.patch.object(R, "_publish"); self.pub = p.start(); self.addCleanup(p.stop)
        from automations.icd_alerts import offices as O
        p = mock.patch.object(O, "helpers_for", lambda k: ("UH",) if k == "a" else ()); p.start(); self.addCleanup(p.stop)
        self.offices = [office("a", "Ann", "U1"), office("a2", "Ann", "U1"), office("b", "Bo", "U2"),
                        office("c", "Cy", "")]
        self.posts = []

    def go(self, day, send=True, live=True):
        with mock.patch.object(R, "LIVE", live):
            return R.run(day, send=send, log=lambda *_: None, offices=self.offices,
                         post=lambda people, text: self.posts.append((people, text)))

    def test_one_message_per_owner_with_megan_and_eve(self):
        self.go(D(2027, 5, 28))
        self.assertEqual(len(self.posts), 2)                       # Ann once, Bo once; Cy has no Slack id
        people = self.posts[0][0]
        self.assertEqual(people[:2], ["U1", "UH"])
        self.assertIn("U04G5HJBGFN", people); self.assertIn("U088E2KJEV8", people)

    def test_nobody_is_asked_twice(self):
        self.go(D(2027, 5, 28)); self.go(D(2027, 5, 29)); self.go(D(2027, 5, 28))
        self.assertEqual(len(self.posts), 2)

    def test_the_next_holiday_asks_again(self):
        self.go(D(2027, 5, 28)); self.go(D(2027, 7, 1))
        self.assertEqual(len(self.posts), 4)

    def test_a_failed_owner_is_retried_and_the_rest_still_go(self):
        def post(people, text):
            if people[0] == "U1" and not self.posts:
                self.posts.append("boom"); raise RuntimeError("slack")
            self.posts.append((people, text))
        with mock.patch.object(R, "LIVE", True):
            rc = R.run(D(2027, 5, 28), send=True, log=lambda *_: None, offices=self.offices, post=post)
            self.assertEqual(rc, 1)
            self.assertEqual([p[0][0] for p in self.posts[1:]], ["U2"])
            R.run(D(2027, 5, 29), send=True, log=lambda *_: None, offices=self.offices, post=post)
        self.assertEqual(self.posts[-1][0][0], "U1")

    def test_switched_off_asks_nobody_and_paints_nothing(self):
        self.go(D(2027, 5, 28), live=False)
        self.assertEqual(self.posts, []); self.pub.assert_not_called()

    def test_a_dry_run_asks_nobody(self):
        self.go(D(2027, 5, 28), send=False)
        self.assertEqual(self.posts, []); self.pub.assert_not_called()

    def test_an_ordinary_day_asks_nobody(self):
        self.go(D(2027, 3, 3))
        self.assertEqual(self.posts, [])


if __name__ == "__main__":
    unittest.main()
