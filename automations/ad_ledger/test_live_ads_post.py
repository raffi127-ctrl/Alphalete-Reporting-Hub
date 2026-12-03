"""The live-ads picture Lucy sends on request: what goes on it, and that a
request is sent once, by Lucy, and never late. No sheet, no Slack."""
from __future__ import annotations

import datetime as dt
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from automations.ad_ledger import live_ads_post as L

HEAD = ["Week Ending", "Date Posted", "Closed Date", "Indeed Account", "Active", "Ad Title", "Daily Budget", "Premium", "Location"]
ROWS = [HEAD,
        ["12/6/2026", "12/3/2026 12:54 PM", "", "Revolt Consulting Marketing", "Yes", "Event Marketing & Sales Assistant (Spanish Needed)", "$60", "No", "Dallas, TX 75216"],
        ["12/6/2026", "11/27/2026 6:02 PM", "", "Peak Sales Strategies", "Yes", "Verizon Sales Representative", "$68", "No", "Midlothian, TX 76065"],
        ["12/6/2026", "12/1/2026 2:06 PM", "", "Ascendra", "Yes", "Verizon Wireless Associate (Spanish Required)", "$1,041", "No", "Grand Prairie, TX 75050"],
        ["12/6/2026", "11/4/2026 9:00 AM", "12/2/2026 5:00 PM", "Titanium TX", "No", "Wireless Associate (Spanish Required)", "$50", "No", "Fort Worth, TX 76179"],
        ["11/29/2026", "11/13/2026 6:39 PM", "", "Kinetic Marketing Partners", "Yes", "Retail Associate - AT&T", "$44", "No", "Dallas, TX 75217"]]
ACCOUNTS = ["Peak Sales Strategies", "Titanium TX", "Revolt Consulting Marketing", "Kinetic Marketing Partners", "Ascendra", "VividReach"]
NOW = dt.datetime(2026, 12, 3, 13, 35)


class Build(unittest.TestCase):
    def test_open_ads_of_the_newest_block_and_the_accounts_with_none(self):
        d = L.build(ROWS, ACCOUNTS)
        self.assertEqual([a["city"] for a in d["ads"]], ["Dallas 75216", "Midlothian 76065", "Grand Prairie 75050"])
        self.assertEqual(d["daily"], 60 + 68 + 1041)
        self.assertEqual(d["weekly"], (60 + 68 + 1041) * 7)
        self.assertEqual(d["empty"], ["Titanium TX", "Kinetic Marketing Partners", "VividReach"],
                         "a closed ad and an ad in an older block are not live ads")

    def test_a_tracker_that_reads_empty_sends_nothing(self):
        with self.assertRaises(ValueError):
            L.build([HEAD], ACCOUNTS)
        with self.assertRaises(ValueError):
            L.build(ROWS[:2], ACCOUNTS)

    def test_the_profile_list_gives_the_tracker_spelling(self):
        names = L.all_accounts()
        self.assertIn("Ascendra", names)
        self.assertIn("VividReach", names)
        self.assertNotIn("New Ascendra", names)
        self.assertEqual(len(names), len(set(names)))

    def test_the_caption_reads_without_the_picture(self):
        t = L.caption(L.build(ROWS, ACCOUNTS), NOW)
        self.assertIn("3 ads live", t)
        self.assertIn("$1,169 a day", t)
        self.assertIn("Titanium TX, Kinetic Marketing Partners, VividReach", t)
        self.assertIn("Thu 12/3, 1:35 PM", t)

    def test_it_draws(self):
        with tempfile.TemporaryDirectory() as d:
            p = L.render(L.build(ROWS, ACCOUNTS), NOW, Path(d) / "x.png")
            self.assertGreater(p.stat().st_size, 5000)


class Request(unittest.TestCase):
    def setUp(self):
        self.d = Path(tempfile.mkdtemp())
        for name, val in (("REQUEST_PATH", self.d / "req.txt"), ("STATE_PATH", self.d / "state.json"), ("PNG_PATH", self.d / "a.png")):
            p = mock.patch.object(L, name, val)
            p.start(); self.addCleanup(p.stop)
        self.sent = []

    def ask(self, line):
        L.REQUEST_PATH.write_text("# one line per request\n" + line + "\n")

    def go(self, now=NOW, upload=None):
        return L.deliver_if_asked(now, log=lambda m: None, read=lambda: ROWS,
                                  upload=upload or (lambda png, text: self.sent.append(text)))

    def test_a_request_is_sent_once(self):
        self.ask("2026-12-03 13:12  carlos asked in chat")
        self.assertTrue(self.go())
        self.assertFalse(self.go(NOW + dt.timedelta(minutes=30)))
        self.assertEqual(len(self.sent), 1)

    def test_no_request_or_an_old_one_sends_nothing(self):
        self.assertFalse(self.go())
        self.ask("2026-12-01 09:00  two days old")
        self.assertFalse(self.go())
        self.ask("not a date")
        self.assertFalse(self.go())
        self.ask("2026-12-04 09:00  dated ahead")
        self.assertFalse(self.go())
        self.assertEqual(self.sent, [])

    def test_a_new_request_line_sends_again(self):
        self.ask("2026-12-03 13:12  first")
        self.go()
        self.ask("2026-12-03 13:30  second")
        self.assertTrue(self.go())
        self.assertEqual(len(self.sent), 2)

    def test_a_failing_upload_is_tried_twice_and_no_more(self):
        self.ask("2026-12-03 13:12  carlos asked in chat")
        calls = []
        def boom(png, text):
            calls.append(1)
            raise RuntimeError("slack said no")
        for _ in range(4):
            try:
                self.go(upload=boom)
            except RuntimeError:
                pass
        self.assertEqual(len(calls), 2)

    def test_it_goes_to_carlos_and_the_maddie_buck_account_she_uses(self):
        self.assertEqual(L.PEOPLE, ("U046G04P5LG", "U09HN07PPU5"))
        from automations.ad_ledger import intake_watch
        self.assertEqual(L.PEOPLE, tuple(intake_watch.PEOPLE))

    def test_only_lucy_sends(self):
        import inspect
        src = inspect.getsource(L._upload)
        self.assertLess(src.index("_require_lucy()"), src.index("files_upload_v2"))


if __name__ == "__main__":
    unittest.main()
