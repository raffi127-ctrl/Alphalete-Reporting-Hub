"""The weekly post can go up before Friday in a holiday week.

2026-12-24: Aisha posted on Thursday because Friday was Christmas. The lookup
only accepted Friday, so Saturday's texts to the leaders never went out.
"""
import datetime as dt
import unittest
from unittest import mock

from automations.new_start_followup import thread as TH

FRI = dt.date(2026, 12, 25)
AISHA, TIFFANI = "UAISHA", "UTIFF"


def _msg(day, hour=17, user=AISHA, text="*D2D Alphalete New Starts Scheduled for Monday*"):
    ts = dt.datetime.combine(day, dt.time(hour)).timestamp()
    return {"ts": "%.6f" % ts, "user": user, "text": text}


class _Client:
    def __init__(self, *msgs):
        self.msgs = list(msgs)

    def conversations_history(self, **kw):
        return {"messages": sorted(self.msgs, key=lambda m: -float(m["ts"]))}


def _find(*msgs, **kw):
    return TH.find_anchor(_Client(*msgs), "C1", FRI, **kw)


class EarlyPost(unittest.TestCase):
    def test_thursday_post_counts_when_there_is_no_friday_one(self):
        thu = _msg(FRI - dt.timedelta(days=1))
        self.assertEqual(_find(thu, poster=AISHA), thu)

    def test_friday_still_wins_over_an_earlier_post(self):
        thu, fri = _msg(FRI - dt.timedelta(days=1)), _msg(FRI)
        self.assertEqual(_find(thu, fri, poster=AISHA), fri)

    def test_last_weeks_post_never_counts(self):
        self.assertIsNone(_find(_msg(FRI - dt.timedelta(days=7)), poster=AISHA))

    def test_a_post_after_friday_never_counts(self):
        self.assertIsNone(_find(_msg(FRI + dt.timedelta(days=1)), poster=AISHA))

    def test_the_other_funnels_early_post_is_not_borrowed(self):
        thu = _msg(FRI - dt.timedelta(days=1), user=TIFFANI)
        self.assertIsNone(_find(thu, poster=AISHA))

    def test_friday_tags_under_a_thursday_post_are_not_the_roll_call(self):
        anchor = _msg(FRI - dt.timedelta(days=1))
        tags = " ".join("<@U%d>" % i for i in range(6))
        fri = _msg(FRI, text=tags)
        sat = _msg(FRI + dt.timedelta(days=1), hour=8, text=tags)
        self.assertIsNone(TH.find_roll_call([anchor, fri], anchor["ts"]))
        self.assertEqual(TH.find_roll_call([anchor, fri, sat], anchor["ts"]), sat)

    def test_a_friday_anchor_keeps_the_next_day_as_saturday(self):
        anchor = _msg(FRI)
        tags = " ".join("<@U%d>" % i for i in range(6))
        sat = _msg(FRI + dt.timedelta(days=1), hour=8, text=tags)
        self.assertEqual(TH.find_roll_call([anchor, sat], anchor["ts"]), sat)


class DryRunWins(unittest.TestCase):
    def _live(self, *argv):
        seen = {}
        from automations.new_start_followup import run as R
        with mock.patch.object(R, "_run", lambda a: seen.update(live=a.live) or 0), \
                mock.patch.object(R, "_hub_done"), \
                mock.patch("automations.day_orchestrator.hub_publish."
                           "publish_running", return_value=None):
            R.main(list(argv))
        return seen["live"]

    def test_dry_run_appended_to_a_live_entry_sends_nothing(self):
        self.assertFalse(self._live("--mode", "sat-texts", "--live", "--dry-run"))

    def test_live_alone_is_still_live(self):
        self.assertTrue(self._live("--mode", "sat-texts", "--live"))


if __name__ == "__main__":
    unittest.main()
