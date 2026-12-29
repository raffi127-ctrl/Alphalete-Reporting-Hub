import datetime as dt
import unittest

from automations.nds_oof import run as R
from automations.total_knocks import pull as knocks


def row(rep, last):
    return {knocks.COL_REP: rep, knocks.COL_LAST_KNOCK: last, "Total Knocks": 5}


class BorrowedGaps(unittest.TestCase):
    at = dt.datetime(2026, 12, 28, 14, 15)
    now = dt.datetime(2026, 12, 28, 14, 16)

    def test_gap_is_snapshot_minus_last_knock(self):
        rows = [row("Jacob O GP", "1:50 PM"), row("andrew GP", "2:11 PM")]
        got = R.borrowed_gaps(rows, {"Jacob O GP": self.at, "andrew GP": self.at}, [], self.now)
        self.assertEqual(got, [{"name": "Jacob O GP", "minutesSinceLastKnock": 25}])

    def test_stale_snapshot_is_skipped(self):
        rows = [row("Jacob O GP", "1:00 PM")]
        late = self.at + dt.timedelta(minutes=45)
        self.assertEqual(R.borrowed_gaps(rows, {"Jacob O GP": self.at}, [], late), [])

    def test_name_on_our_own_feed_is_not_doubled(self):
        rows = [row("Cinthya Reyes", "1:00 PM")]
        self.assertEqual(R.borrowed_gaps(rows, {"Cinthya Reyes": self.at}, ["Cinthya Reyes"], self.now), [])

    def test_text_lists_them_longest_first(self):
        over = [{"name": "Own Rep", "minutesSinceLastKnock": 18}]
        over += R.borrowed_gaps([row("elvis GP", "1:40 PM")], {"elvis GP": self.at}, ["Own Rep"], self.now)
        body = R.gaps_text(over, self.now)
        self.assertLess(body.index("elvis GP - 35 min"), body.index("Own Rep - 18 min"))


if __name__ == "__main__":
    unittest.main()
