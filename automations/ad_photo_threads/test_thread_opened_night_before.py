"""Jennifer 12/17: the "... 1ST ROUNDS - 12/17" thread went up 12/16 at 6 PM,
and "12/18" went up 12/17 at 6 PM -- so the posted-that-day rule read the
empty 12/18 thread on 12/17 and skipped the day's 10 candidates."""
import datetime as dt
import unittest
from unittest import mock

from automations.ad_photo_threads import collect, config

T = "*FIGSPIRE MANAGEMENT - 1ST ROUNDS - %s*"


class _Cl:
    def __init__(self, msgs):
        self.msgs = msgs

    def conversations_history(self, channel, oldest, latest, limit=200):
        return {"messages": [m for m in self.msgs
                             if float(oldest) <= float(m["ts"]) <= float(latest)]}


def _ts(day, hour):
    lo, _ = collect._day_bounds(day)
    return "%.6f" % (lo + hour * 3600)


class ThreadOpenedNightBefore(unittest.TestCase):
    def setUp(self):
        config.use(config.office("jennifer"))
        self.rx = config.office("jennifer")["sources"][0]["thread_re"]
        d16, d17 = dt.date(2026, 12, 16), dt.date(2026, 12, 17)
        self.cl = _Cl([
            {"ts": _ts(d16, 14), "text": T % "12/16"},
            {"ts": _ts(d16, 18), "text": T % "12/17"},
            {"ts": _ts(d17, 18), "text": T % "12/18"}])

    def pick(self, y, m, d):
        got = collect.find_thread(self.cl, self.rx, dt.date(y, m, d))
        return got and got["text"]

    def test_each_day_reads_its_own_title(self):
        self.assertEqual(self.pick(2026, 12, 16), T % "12/16")
        self.assertEqual(self.pick(2026, 12, 17), T % "12/17")
        self.assertEqual(self.pick(2026, 12, 18), T % "12/18")

    def test_monday_thread_opened_on_friday(self):
        d18 = dt.date(2026, 12, 18)
        cl = _Cl([{"ts": _ts(dt.date(2026, 12, 17), 18), "text": T % "12/18"},
                  {"ts": _ts(d18, 17), "text": T % "12/21"},
                  {"ts": _ts(dt.date(2026, 12, 21), 18), "text": T % "12/22"}])
        for day, want in ((d18, "12/18"), (dt.date(2026, 12, 21), "12/21")):
            self.assertEqual(collect.find_thread(cl, self.rx, day)["text"], T % want)

    def test_friday_without_its_own_thread_does_not_take_mondays(self):
        d18 = dt.date(2026, 12, 18)
        cl = _Cl([{"ts": _ts(d18, 17), "text": T % "12/21"}])
        self.assertIsNone(collect.find_thread(cl, self.rx, d18))

    def test_old_thread_of_another_date_is_not_used(self):
        cl = _Cl([{"ts": _ts(dt.date(2026, 12, 18), 9), "text": T % "12/18"}])
        self.assertIsNone(collect.find_thread(cl, self.rx, dt.date(2026, 12, 21)))

    def test_typo_date_still_counts_by_post_day(self):
        cl = _Cl([{"ts": _ts(dt.date(2026, 12, 16), 14), "text": T % "11/16"}])
        got = collect.find_thread(cl, self.rx, dt.date(2026, 12, 16))
        self.assertEqual(got["text"], T % "11/16")

    def test_year_rollover(self):
        self.assertEqual(collect._title_day({"text": T % "1/1"}, dt.date(2026, 12, 31)),
                         dt.date(2027, 1, 1))


class TwoThreadsOneDay(unittest.TestCase):
    """Vincent 12/21: Angela's thread at 8:13 and Daniela's at 12:22."""
    V = ":zap:RELEVANT SPECIALIZED CONNECTIONS- 1ST ROUNDS-DECEMBER %s:zap:"

    def pick(self, key, msgs, d):
        o = config.office(key)
        config.use(o)
        return collect.find_thread(_Cl(msgs), o["sources"][0]["thread_re"], d)

    def test_both_are_read(self):
        d = dt.date(2026, 12, 21)
        a, b = _ts(d, 8), _ts(d, 12)
        got = self.pick("vincent", [
            {"ts": b, "text": self.V % "21ST"}, {"ts": a, "text": self.V % "21TH"},
            {"ts": _ts(d, 16), "text": self.V.replace("RELEVANT", "EOD-RELEVANT") % "21TH"},
            {"ts": _ts(d, 17), "text": self.V % "22nd"}], d)
        self.assertEqual((got["ts"], [t for t, _ in got["_also"]]), (a, [b]))
        with mock.patch.object(collect, "_replies", side_effect=lambda cl, ts, ch=None: [ts]):
            self.assertEqual(collect.day_replies(None, got), [a, b])

    def test_eod_twin_is_not_read(self):
        d = dt.date(2026, 12, 15)
        t = "*EOD - 12/15 - SE7EN SUMMIT ACQUISITIONS*"
        got = self.pick("algemar", [{"ts": _ts(d, 8), "text": t}, {"ts": _ts(d, 16), "text": t}], d)
        self.assertFalse(got.get("_also"))


if __name__ == "__main__":
    unittest.main()
