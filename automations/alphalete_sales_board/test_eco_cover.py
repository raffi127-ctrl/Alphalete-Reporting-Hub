"""eco_cover: the sweep announces for Raf's own computer only while it is dark.

    python -m unittest automations.alphalete_sales_board.test_eco_cover

Nothing here opens a sheet: the one read is patched.
"""
import datetime as dt
import unittest
from unittest import mock

from automations.alphalete_sales_board import eco_cover as E

NOW = dt.datetime(2026, 12, 21, 14, 30)
QUIET = lambda *_a, **_k: None  # noqa: E731


class Dark(unittest.TestCase):

    def _dark(self, last=None, now=NOW, boom=None):
        with mock.patch.object(E, "_last_handover",
                               side_effect=boom, return_value=last):
            return E.dark(now, log=QUIET)

    def test_checked_in_a_minute_ago_is_not_dark(self):
        self.assertFalse(self._dark(NOW - dt.timedelta(minutes=1)))
        self.assertFalse(self._dark(NOW - dt.timedelta(minutes=20)))

    def test_silent_since_the_morning_is_dark(self):
        self.assertTrue(self._dark(dt.datetime(2026, 12, 21, 10, 59)))
        self.assertTrue(self._dark(NOW - dt.timedelta(minutes=21)))

    def test_nothing_today_is_dark_only_once_the_day_is_under_way(self):
        self.assertTrue(self._dark(None))
        self.assertFalse(self._dark(None, now=NOW.replace(hour=10, minute=5)))

    def test_an_unreadable_sheet_is_never_dark(self):
        self.assertFalse(self._dark(boom=RuntimeError("quota")))
        self.assertFalse(self._dark(boom=ValueError("bad cell")))


class LastHandover(unittest.TestCase):

    def _ws(self, rows):
        ws = mock.Mock()
        ws.row_count = len(rows) + 1
        ws.get.return_value = rows
        return ws

    def test_reads_his_row_for_today_only(self):
        rows = [["kash", "2026-12-21", "{}", "12/21/2026 14:29:00"],
                ["raf", "2026-12-20", "{}", "12/21/2026 2:02:45"],
                ["raf", "2026-12-21", "{}", "12/21/2026 10:59:32"]]
        from automations.icd_alerts import post as P
        with mock.patch.object(P, "_relay_tab", return_value=self._ws(rows)):
            self.assertEqual(E._last_handover(NOW.date()),
                             dt.datetime(2026, 12, 21, 10, 59, 32))
            self.assertIsNone(E._last_handover(dt.date(2026, 12, 22)))

    def test_a_cell_it_cannot_read_raises_so_dark_says_no(self):
        rows = [["raf", "2026-12-21", "{}", "sometime"]]
        from automations.icd_alerts import post as P
        with mock.patch.object(P, "_relay_tab", return_value=self._ws(rows)):
            with self.assertRaises(ValueError):
                E._last_handover(NOW.date())
            self.assertFalse(E.dark(NOW, log=QUIET))


if __name__ == "__main__":
    unittest.main()
