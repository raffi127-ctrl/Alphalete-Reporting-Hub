"""Valentina's day PDF under the New Script Tracker's 7 PM post (Megan
2026-12-14). Fake Slack, fake ledger: nothing is sent."""
import datetime as dt
import unittest
from pathlib import Path
from unittest import mock

from automations.first_round_scorecards import tracker_reply as tr

DAY = dt.date(2026, 12, 14)
KEY = "2026-12-14|Valentina"
TITLE = "📈 *Valentina Rusconi · New 1st Round Script* — Mon 12/14\n• Goal *80%*"


class FakeSlack:
    def __init__(self, posts=()):
        self.posts = list(posts)
        self.uploads, self.deleted = [], []

    def conversations_history(self, **kw):
        return {"messages": self.posts}

    def files_upload_v2(self, **kw):
        self.uploads.append(kw)
        return {"ok": True, "file": {"id": f"F{len(self.uploads)}"}}

    def files_delete(self, file):
        self.deleted.append(file)


class AttachTest(unittest.TestCase):
    def setUp(self):
        self.data = {"_day_pdf": {KEY: {"ids": ["1", "2"]}}}
        self.rows = [({"recording_id": 1}, {"x": 1}, ""), ({"recording_id": 2}, {"x": 1}, "")]
        p = [mock.patch.object(tr, "_people", return_value=[
                 {"name": "Valentina Rusconi", "send_to": [tr.CHANNEL]}]),
             mock.patch.object(tr.day_pdf, "make", return_value=Path("/tmp/v.pdf"))]
        for x in p:
            x.start()
            self.addCleanup(x.stop)

    def _attach(self, slack):
        def save(d):
            self.data = d
        return tr.attach(slack, DAY, ledger=lambda: self.data, save=save,
                         rows_for=lambda name: self.rows)

    def test_replies_under_her_tracker_post(self):
        slack = FakeSlack([{"user": "U999", "ts": "1.0", "text": TITLE},       # not Lucy
                           {"user": tr.LUCY_USER_ID, "ts": "2.0", "text": TITLE}])
        self.assertEqual(self._attach(slack), 1)
        up = slack.uploads[0]
        self.assertEqual((up["channel"], up["thread_ts"]), (tr.CHANNEL, "2.0"))
        self.assertIn("top 3 focus points", up["initial_comment"])
        self.assertEqual(self.data["_tracker_pdf"][KEY]["ids"], ["1", "2"])

    def test_once_a_day(self):
        slack = FakeSlack([{"user": tr.LUCY_USER_ID, "ts": "2.0", "text": TITLE}])
        self._attach(slack)
        self.assertEqual(self._attach(slack), 0)
        self.assertEqual(len(slack.uploads), 1)

    def test_more_interviews_later_swaps_the_pdf(self):
        slack = FakeSlack([{"user": tr.LUCY_USER_ID, "ts": "2.0", "text": TITLE}])
        self._attach(slack)
        self.data["_day_pdf"][KEY]["ids"] = ["1", "2", "3"]
        self.rows.append(({"recording_id": 3}, {"x": 1}, ""))
        self.assertEqual(self._attach(slack), 1)
        self.assertEqual(slack.deleted, ["F1"])

    def test_waits_for_the_7pm_post(self):
        slack = FakeSlack([{"user": tr.LUCY_USER_ID, "ts": "2.0",
                            "text": TITLE.replace("Mon 12/14", "Sat 12/12")}])
        self.assertEqual(self._attach(slack), 0)
        self.assertNotIn("_tracker_pdf", self.data)

    def test_no_scorecard_no_slack(self):
        self.data = {}
        slack = mock.Mock()
        self.assertEqual(self._attach(slack), 0)
        slack.conversations_history.assert_not_called()

    def test_title_matches_the_tracker(self):
        from automations.new_script_tracker import run as tracker
        s = {"name": "Valentina Rusconi", "day": DAY, "firsts": 3,
             "today": {"booked": 0, "marked": 0, "showed": 0},
             "total": {"marked": 0, "showed": 0, "unmarked": 0},
             "goal": 0.8, "baseline": 0.61, "start": dt.date(2026, 12, 11)}
        self.assertIn(tr.tracker_title("Valentina Rusconi", DAY), tracker.message(s))

    def test_the_tracker_still_sends_there(self):
        from automations.new_script_tracker import run as tracker
        self.assertIn(tr.CHANNEL, tracker.load_config()[0]["send_to"])


if __name__ == "__main__":
    unittest.main()
