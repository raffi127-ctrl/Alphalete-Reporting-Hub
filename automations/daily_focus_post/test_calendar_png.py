"""The LinkedIn calendar picture: drawn in the text schedule's look, not a
screenshot of AppStream (Megan, 2026-12-08).

Run:  PYTHONPATH=. .venv/bin/python -m unittest \
          automations.daily_focus_post.test_calendar_png

Nothing touches AppStream, Google or Slack.
"""
from __future__ import annotations

import datetime as dt
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from PIL import Image

from automations.daily_focus_post import calendar_png as CP, roster, run as R
from automations.daily_focus_post import schedule as S

TUE = dt.date(2026, 12, 8)
MON = dt.date(2026, 12, 7)
DATA = {"first": {"12:00 PM": 1, "9:00 AM": 1, "10:15 AM": 1, "11:00 AM": 1},
        "second": {"8:45 AM": 1},
        "totals": {"first": 4, "second": 1}, "problems": [], "starts": []}


class Rows(unittest.TestCase):
    def test_slots_in_clock_order_and_no_time_last(self):
        rows = CP._slot_rows({"1:00 PM": 2, "?": 1, "9:00 AM": 3, "10:00 AM": 0})
        self.assertEqual(rows, [("9:00 AM", 3), ("1:00 PM", 2), ("No time", 1)])

    def test_starts_time_column_only_when_a_start_has_a_time(self):
        cols, _w, rows = CP._start_rows([("", "Zoe Ray"), ("", "Al Bo")])
        self.assertEqual(cols, ["Name"])
        self.assertEqual(rows, [("Al Bo",), ("Zoe Ray",)])
        cols, _w, rows = CP._start_rows([("", "Zoe Ray"), ("9:00 AM", "Al Bo")])
        self.assertEqual(cols, ["Time", "Name"])
        self.assertEqual(rows, [("9:00 AM", "Al Bo"), ("—", "Zoe Ray")])


class Draw(unittest.TestCase):
    def _draw(self, data):
        with tempfile.TemporaryDirectory() as tmp:
            out = CP.draw(TUE, "LinkedIn", data, Path(tmp) / "x.png",
                          as_of="Mon 7:00 PM")
            return Image.open(out).size

    def test_three_columns_like_the_text_schedule(self):
        w3, _ = self._draw(DATA)
        w2, _ = self._draw({**DATA, "starts": None})
        self.assertGreater(w3, w2, "a failed new-starts read drops the column")

    def test_a_day_with_nothing_still_draws(self):
        self._draw({"first": {}, "second": {}, "totals": {}, "starts": []})


class _Page:
    pass


class Starts(unittest.TestCase):
    """An empty list is a proven zero; a table that does not match its own
    header is None, so the picture drops the column instead of saying None."""
    def _run(self, n, rows):
        with mock.patch("automations.sms_thread_dump.run._goto_week_containing"), \
                mock.patch.object(S, "_page_office", return_value="24226"), \
                mock.patch.object(S, "_band_count", return_value=n), \
                mock.patch.object(S, "_band_rows", return_value=rows):
            return S._starts(_Page(), "tok", TUE, "12-08-2026", "24226")

    def test_no_band_is_zero(self):
        self.assertEqual(self._run(0, []), [])

    def test_clean_rows(self):
        got = self._run(2, [{"time": "9:00 AM", "name": "Al Bo"},
                            {"time": "", "name": "Zoe Ray"}])
        self.assertEqual(got, [("9:00 AM", "Al Bo"), ("", "Zoe Ray")])

    def test_short_or_wrong_shaped_table_is_none(self):
        self.assertIsNone(self._run(2, [{"time": "9:00 AM", "name": "Al Bo"}]))
        self.assertIsNone(self._run(1, [{"time": "9:00 AM",
                                         "name": "13605255036"}]))


class Post(unittest.TestCase):
    """booked_office's LinkedIn reply: the drawn picture, its caption, and a
    failed read reported and retried rather than marked done."""
    def setUp(self):
        self.state = {f"raf|booked|{o}": MON.isoformat()
                      for o, _ in roster.RAF.booked_funnels}
        for x in (mock.patch.object(R, "_load_state", lambda: dict(self.state)),
                  mock.patch.object(R, "_save_state", self.state.update),
                  mock.patch.object(R, "_booked_thread",
                                    return_value=("DU.1", "Daily Update thread DU.1"))):
            x.start()
            self.addCleanup(x.stop)

    def test_draws_and_posts_with_counts_in_the_caption(self):
        with mock.patch.object(S, "read_calendar", return_value=DATA) as rd, \
                mock.patch.object(CP, "draw") as draw, \
                mock.patch.object(R.smp, "post_reply_with_image") as img:
            out = R.booked_office(roster.RAF, MON, "DF.1", dry_run=False)
        rd.assert_called_once_with(TUE, "24226")
        self.assertEqual(draw.call_args.args[1], "LinkedIn")
        self.assertEqual(out["posted"], ["linkedin"])
        cap = img.call_args.kwargs["comment"]
        self.assertIn("2nd rounds: *1*", cap)
        self.assertIn("1st rounds: *4*", cap)
        self.assertEqual(img.call_args.kwargs["thread_ts"], "DU.1")
        self.assertEqual(self.state["raf|linkedin"], MON.isoformat())

    def test_failed_read_is_reported_not_marked(self):
        with mock.patch.object(S, "read_calendar",
                               side_effect=RuntimeError("TimeoutError: cal")), \
                mock.patch.object(R.smp, "post_reply_with_image") as img:
            out = R.booked_office(roster.RAF, MON, "DF.1", dry_run=False)
        img.assert_not_called()
        self.assertIn("LinkedIn picture (24226)", out["error"])
        self.assertNotIn("raf|linkedin", self.state)


if __name__ == "__main__":
    unittest.main()
