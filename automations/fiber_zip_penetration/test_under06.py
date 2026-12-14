"""Raf's daily 'zips under 0.6%' message: right count, once a day, never on
numbers that aren't in yet.

    python -m unittest automations.fiber_zip_penetration.test_under06 -v
"""
from __future__ import annotations

import datetime as dt
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from automations.fiber_zip_penetration import feed, under06

H = ["Current Penetration Rate", "Sales Needed for 1.5%", "Current Sales"]
SHEET = [
    ["Local Office", "", "Mon 12/14/26", "", "", "Sun 12/13/26", "", ""],
    ["Zip Code Tracker", ""] + H + H,
    ["SCI level", "", "0.10%", "1", "1", "0.10%", "1", "1"],
    ["Office Level", "", "0.10%", "1", "1", "0.10%", "1", "1"],
    [" Zip Code", "", "CPN", "SN", "CS", "CPN", "SN", "CS"],
    ["A, TX", "75001", "0.59%", "1", "1", "0.58%", "1", "1"],
    ["B, TX", "75002", "0.60%", "1", "1", "0.59%", "1", "1"],
    ["C, TX", "75003", "0.00%", "1", "0", "0.00%", "1", "0"],
    ["D, TX", "75004", "", "1", "", "", "1", ""],
    ["E, TX", "75005", "1.20%", "1", "9", "1.20%", "1", "9"],
]
MON = dt.date(2026, 12, 14)


class Days(unittest.TestCase):

    def test_under_is_strict_blank_is_not_zero_and_office_rows_dont_count(self):
        self.assertEqual(under06.days_under(SHEET), [
            (dt.date(2026, 12, 13), ["75003", "75001", "75002"]),
            (MON, ["75003", "75001"])])

    def test_a_day_without_percentages_is_left_out(self):
        v = [list(r) for r in SHEET]
        for r in v[5:]:
            r[2] = ""
        self.assertEqual([d for d, _ in under06.days_under(v)], [dt.date(2026, 12, 13)])

    def test_message_is_the_count_and_the_zips_only(self):
        self.assertEqual(under06.message(["75003", "75001"]),
                         "*Zip codes under 0.6%: 2*\n75003\n75001")
        self.assertEqual(under06.message([]), "*Zip codes under 0.6%: 0*")

    def test_picture_renders(self):
        with tempfile.TemporaryDirectory() as t:
            p = under06.render(under06.days_under(SHEET), Path(t) / "x.png")
            self.assertGreater(p.stat().st_size, 1000)


class Tick(unittest.TestCase):

    def setUp(self):
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.state, self.feed = Path(t.name) / "s.json", Path(t.name) / "f.json"
        self.sent = []
        for p in (mock.patch.object(under06, "ENABLED", True),
                  mock.patch.object(under06, "render", lambda days, path: path)):
            p.start()
            self.addCleanup(p.stop)

    def tick(self, hour=6, sheet=SHEET, send=None, day=MON):
        def ok(users, text, png):
            self.sent.append((users, text))
            return True
        return under06.tick(dt.datetime(day.year, day.month, day.day, hour),
                            read=lambda: under06.days_under(sheet), send=send or ok,
                            path=self.state, feed_path=self.feed, log=lambda *_: None)

    def test_once_a_day_to_raf_and_tiffani_only(self):
        self.assertEqual([self.tick(), self.tick(7)], ["sent", "already"])
        self.assertEqual(len(self.sent), 1)
        self.assertEqual(self.sent[0][0], [feed.RAF, under06.TIFFANI])

    def test_todays_numbers_not_on_the_tab_waits(self):
        self.assertEqual(self.tick(day=dt.date(2026, 12, 15)), "not filled")
        self.assertEqual(self.sent, [])

    def test_late_tableau_waits_then_goes_at_noon_saying_so(self):
        feed.save({"waiting": True, "newest": "2026-12-12"}, MON, self.feed)
        self.assertEqual(self.tick(11), "waiting")
        self.assertEqual(self.tick(12), "sent")
        self.assertIn("sales through Sat 12/12", self.sent[0][1])

    def test_a_failed_send_is_tried_again_next_tick(self):
        def boom(*_):
            raise RuntimeError("slack down")
        self.assertEqual(self.tick(send=boom), "failed")
        self.assertEqual(self.tick(7), "sent")

    def test_off_sends_nothing(self):
        with mock.patch.object(under06, "ENABLED", False):
            self.assertEqual(self.tick(), "off")
        self.assertEqual(self.sent, [])


if __name__ == "__main__":
    unittest.main()
