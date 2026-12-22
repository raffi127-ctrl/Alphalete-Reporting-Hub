"""Raf's twice-a-day DM of Vincent's and Rashad's Daily Update (owner_dm.py)."""
import datetime as dt
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from automations.raf_daily_update import owner_dm as OD

TUE = dt.date(2026, 12, 22)


def cand(name, show="Showed", bob=""):
    return {"day": TUE, "name": name, "first": name, "last": "X", "email": "",
            "phone": "5551234567", "first_round": "", "second_round": "Lead",
            "ad": "", "show": show, "offered": "Y" if show == "Showed" else "",
            "bob_status": bob, "orientation": ""}


class Days(unittest.TestCase):
    def test_pm_is_today_am_is_yesterday(self):
        now = dt.datetime(2026, 12, 22, 3, 45)
        self.assertEqual(OD.report_day("am", now), dt.date(2026, 12, 21))
        self.assertEqual(OD.report_day("pm", now), TUE)

    def test_words(self):
        self.assertEqual(OD.header(TUE, "am"),
                         "*Daily Update \u2014 Tuesday 12/22* (final)")
        self.assertIn("no 2nd rounds", OD.caption("Rashad Reed", []))


class Run(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.client = mock.Mock()
        self.client.conversations_open.return_value = {"channel": {"id": "G1"}}
        self.up = mock.Mock(return_value={"ok": True})
        for p in (mock.patch.object(OD, "STATE", Path(tmp.name) / "s.json"),
                  mock.patch.object(OD.DU, "OUT_DIR", Path(tmp.name)),
                  mock.patch.object(OD.time, "sleep"),
                  mock.patch("automations.shared.slack_metrics_post._client",
                             return_value=self.client),
                  mock.patch("automations.shared.slack_metrics_post."
                             "post_reply_with_image", self.up)):
            p.start()
            self.addCleanup(p.stop)

    def go(self, harvest, *extra):
        with mock.patch.object(OD.DU, "_harvest_with_retry", side_effect=harvest):
            return OD.main(["--slot", "pm", "--date", "2026-12-22", *extra])

    def test_dry_run_sends_nothing(self):
        self.assertEqual(self.go(lambda d, o: [cand("A")]), 0)
        self.client.chat_postMessage.assert_not_called()
        self.up.assert_not_called()

    def test_both_offices_once(self):
        self.assertEqual(self.go(lambda d, o: [cand("A", bob="BOB")], "--post"), 0)
        self.assertEqual(self.up.call_count, 2)
        self.assertEqual(self.client.chat_postMessage.call_count, 1)
        self.client.conversations_open.assert_called_with(users="U045Z8N0ZQC")
        self.go(lambda d, o: [cand("A")], "--post")
        self.assertEqual(self.up.call_count, 2)

    def test_one_failure_sends_the_other_and_rerun_sends_the_missing(self):
        def bad(d, o):
            if o == "23411":
                raise RuntimeError("boom")
            return [cand("A")]
        self.assertEqual(self.go(bad, "--post"), 1)
        self.assertEqual(self.up.call_count, 1)
        self.assertEqual(self.go(lambda d, o: [cand("B")], "--post"), 0)
        self.assertEqual(self.up.call_count, 2)
        self.assertEqual(self.client.chat_postMessage.call_count, 1)  # one header

    def test_nobody_showed_is_text_not_a_blank_picture(self):
        self.go(lambda d, o: [cand("A", show="No Show")], "--post")
        self.up.assert_not_called()
        self.assertEqual(self.client.chat_postMessage.call_count, 3)


if __name__ == "__main__":
    unittest.main()
