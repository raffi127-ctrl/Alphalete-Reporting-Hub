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


LEDGER = [["Key", "Indeed Account", "Ad Title", "City", "Zip", "Posted", "Status", "Plan", "Daily Budget",
           "Applicants (Indeed)", "Impressions", "Clicks", "Apply Starts", "Applies", "Spend", "Cost / Apply",
           "First Day", "Last Activity"],
          # Titanium: 42 on Indeed, 42 arrived (19 + 23) -> forwards
          ["k", "Titanium TX", "Wireless Associate (Spanish Required)", "Fort Worth", "76179", "2026-11-11", "Closed", "", "50",
           "42", "", "", "", "42", "", "", "2026-11-11", "2026-11-22"],
          # Kinetic: newest ad forwarded, an OLDER one did not -> fixed, no note
          ["k", "Kinetic Marketing Partners", "Retail Associate - AT&T", "Dallas", "75217", "2026-11-13", "Closed", "", "44",
           "29", "", "", "", "28", "", "", "2026-11-13", "2026-11-19"],
          ["k", "Kinetic Marketing Partners", "AT&T Sales Representative (Spanish Required)", "Dallas", "75211", "2026-10-06", "Closed", "", "72",
           "13", "", "", "", "13", "", "", "2026-10-06", "2026-10-14"],
          # VividReach: the two newest took 60 on Indeed and nothing arrived; a 3-applicant ad proves nothing
          ["k", "VividReach - Active", "Verizon Retail Associate", "Dallas", "75217", "2026-10-20", "Closed", "", "65",
           "8", "", "", "", "8", "", "", "2026-10-20", "2026-10-21"],
          ["k", "VividReach - Active", "Verizon Sales Representative (Spanish Required)", "Fort Worth", "76119", "2026-10-06", "Closed", "", "60",
           "52", "", "", "", "52", "", "", "2026-10-06", "2026-10-13"],
          ["k", "VividReach - Active", "Tiny", "Fort Worth", "76119", "2026-11-20", "Closed", "", "60",
           "3", "", "", "", "3", "", "", "2026-11-20", "2026-11-21"]]


def _f(acct, week_start, pull, title="x"):
    return ["Carlos Hidalgo", "wk", acct, "", title, "Dallas, TX", str(pull), "0", "", "", week_start]


FEED = [["Manager", "Week", "Account", "", "Ad Title", "City", "Pull", "To Call List", "", "", "Week Start"],
        _f("Titanium Tx", "2026-11-09", 19), _f("Titanium Tx", "2026-11-16", 23),
        _f("Kineticmarketingpartners", "2026-11-09", 12), _f("Kineticmarketingpartners", "2026-11-16", 17),
        _f("Vivid Reach Arlington", "2026-09-28", 71),          # before the break: a pull, but not in those ads' weeks
        _f("Vivid Reach Arlington", "2026-10-05", 0),
        _f("Peaksalesstrategiestx", "2026-10-05", 40)]


class Notes(unittest.TestCase):
    def test_a_note_only_where_the_newest_ads_did_not_forward(self):
        d = L.build(ROWS, ACCOUNTS, LEDGER, FEED)
        self.assertEqual(list(d["notes"]), ["VividReach"])
        note = d["notes"]["VividReach"]
        self.assertIn("last 2 ads", note)
        self.assertIn("60 applicants on Indeed since 10/6", note)
        self.assertIn("0 reached ApplicantStream", note)
        self.assertNotIn("Kinetic Marketing Partners", d["notes"], "the older ad that did not arrive was followed by one that did")
        self.assertNotIn("Titanium TX", d["notes"])

    def test_the_board_renaming_a_title_is_not_a_break(self):
        feed = FEED + [_f("Kineticmarketingpartners", "2026-10-05", 12, "AT&T Sales Representative")]
        led = [LEDGER[0], LEDGER[3]]              # only the 10/6 ad, whose title the board shortens
        self.assertEqual(L.forwarding_notes(led, feed, ["Kinetic Marketing Partners"]), {})

    def test_an_empty_feed_or_ledger_judges_nobody(self):
        self.assertEqual(L.forwarding_notes(LEDGER, [FEED[0]], ACCOUNTS), {})
        self.assertEqual(L.forwarding_notes([], FEED, ACCOUNTS), {})
        self.assertEqual(L.build(ROWS, ACCOUNTS)["notes"], {})

    def test_the_caption_and_the_picture_carry_the_note(self):
        d = L.build(ROWS, ACCOUNTS, LEDGER, FEED)
        self.assertIn("VividReach (not forwarding resumes)", L.caption(d, NOW))
        self.assertNotIn("Titanium TX (not", L.caption(d, NOW))
        with tempfile.TemporaryDirectory() as tmp:
            from PIL import Image
            a = Image.open(L.render(d, NOW, Path(tmp) / "a.png")).size
            b = Image.open(L.render(L.build(ROWS, ACCOUNTS), NOW, Path(tmp) / "b.png")).size
            self.assertGreater(a[1], b[1], "the note takes its own line")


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
        return L.deliver_if_asked(now, log=lambda m: None, read=lambda: (ROWS, LEDGER, FEED),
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
