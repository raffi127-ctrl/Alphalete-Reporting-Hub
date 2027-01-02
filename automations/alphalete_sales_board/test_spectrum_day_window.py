"""A Spectrum selling day is 4 AM to 4 AM Central, not midnight to midnight.

Sat 2027-01-02: Friday's final room tally (29 Spectrum) was posted at 12:56 AM
and counted as Saturday's -- the noon owners text showed Raf at 30 on a day
with 1 AT&T sale and no Spectrum yet (Raf: "That's for sure wrong").

Run:  python -m unittest automations.alphalete_sales_board.test_spectrum_day_window
Pure: fake Slack client. Python 3.9-safe.
"""
from __future__ import annotations

import datetime as dt
import unittest

from automations.alphalete_sales_board import spectrum_slack as S

try:
    from zoneinfo import ZoneInfo
    CT = ZoneInfo(S.TZ)
except Exception:  # noqa: BLE001
    CT = None

FRI, SAT = dt.date(2027, 1, 1), dt.date(2027, 1, 2)
FRIDAYS_FINAL = ":wireless:SPECTRUM:wireless:\n\nMo:wireless::wireless::wireless::iphone::iphone:\nKhalil :wireless::wireless::wireless:\n29/30"
SATURDAYS_FIRST = ":fire::wireless:SPECTRUM:wireless::fire:\nJordan / Myles :wireless:"


def _ts(day, h, m=0):
    return dt.datetime.combine(day, dt.time(h, m), tzinfo=CT).timestamp()


class _Client:
    """conversations.history honouring oldest/latest, like Slack."""

    def __init__(self, posts):
        self.posts = posts

    def conversations_history(self, channel, oldest, latest, limit, cursor=None):
        lo, hi = float(oldest), float(latest)
        return {"messages": [dict(ts="%.6f" % ts, user="U1", text=text)
                             for ts, text in self.posts if lo <= ts < hi]}


POSTS = [(_ts(FRI, 21, 30), ":wireless:SPECTRUM:wireless:\nMo:wireless::wireless:\n2/30"),
         (_ts(SAT, 0, 56), FRIDAYS_FINAL),
         (_ts(SAT, 12, 36), SATURDAYS_FIRST)]


@unittest.skipIf(CT is None, "no tz database on this machine")
class SellingDay(unittest.TestCase):
    def test_a_post_after_midnight_is_not_todays(self):
        rows = S.read_today(SAT, client=_Client(POSTS), log=lambda *_: None)
        self.assertEqual(S.total(rows), 1)
        self.assertEqual(rows[0]["names"], ["Jordan", "Myles"])

    def test_it_closes_the_day_before(self):
        rows = S.read_today(FRI, client=_Client(POSTS), log=lambda *_: None)
        self.assertEqual(S.total(rows), 8)          # Mo 3 + 2 lines, Khalil 3

    def test_nothing_before_four_is_a_new_day(self):
        early = [(_ts(SAT, 3, 59), FRIDAYS_FINAL)]
        self.assertEqual(S.read_today(SAT, client=_Client(early), log=lambda *_: None), [])
        self.assertEqual(S.total(S.read_today(FRI, client=_Client(early), log=lambda *_: None)), 8)

    def test_four_on_the_dot_is_today(self):
        at4 = [(_ts(SAT, 4, 0), SATURDAYS_FIRST)]
        self.assertEqual(S.total(S.read_today(SAT, client=_Client(at4), log=lambda *_: None)), 1)
        self.assertEqual(S.read_today(FRI, client=_Client(at4), log=lambda *_: None), [])


if __name__ == "__main__":
    unittest.main()
