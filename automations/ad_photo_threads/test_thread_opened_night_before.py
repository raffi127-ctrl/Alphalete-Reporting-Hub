"""Jennifer 12/17: the "... 1ST ROUNDS - 12/17" thread went up 12/16 at 6 PM,
and "12/18" went up 12/17 at 6 PM -- so the posted-that-day rule read the
empty 12/18 thread on 12/17 and skipped the day's 10 candidates."""
import datetime as dt
import unittest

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

    def test_typo_date_still_counts_by_post_day(self):
        cl = _Cl([{"ts": _ts(dt.date(2026, 12, 16), 14), "text": T % "11/16"}])
        got = collect.find_thread(cl, self.rx, dt.date(2026, 12, 16))
        self.assertEqual(got["text"], T % "11/16")

    def test_year_rollover(self):
        self.assertEqual(collect._title_day({"text": T % "1/1"}, dt.date(2026, 12, 31)),
                         dt.date(2027, 1, 1))


if __name__ == "__main__":
    unittest.main()
