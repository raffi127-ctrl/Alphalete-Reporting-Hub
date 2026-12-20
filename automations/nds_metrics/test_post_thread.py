"""One bad Slack upload never costs the morning file or the other boards. No
network: a made-up Slack.

2026-12-20: the 15th upload of the thread hung at 6:23, the run ended there, and
the 7:30 Morning Reports PDF went without its six NDS pages -- all six already
built, waiting to be handed over after the last board.

  python -m unittest automations.nds_metrics.test_post_thread
"""
import datetime as dt
import json
import socket
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

from automations.nds_metrics import run as R

D = dt.date(2026, 12, 20)
PAGES = ("customer_churn", "revenue_board", "team_leaderboard")       # morning-file pages
ARTS = PAGES + ("pct_on_board", "churn_by_rep", "top_reps", "team_tree")


class Slack:
    """bad = {file name: [what each try does]}: an Exception is raised; "landed"
    raises a timeout AFTER the picture reached the thread."""

    def __init__(self, bad=None, open_error=None, read_error=None):
        self.bad, self.open_error, self.read_error = dict(bad or {}), open_error, read_error
        self.said, self.files, self.tries = [], [], []

    def chat_postMessage(self, **kw):
        if self.open_error:
            raise self.open_error
        self.said.append(kw)
        return {"ts": "1797769316.0%05d" % len(self.said)}

    def files_upload_v2(self, **kw):
        names = [f["filename"] for f in kw["file_uploads"]]
        self.tries += names
        todo = self.bad.get(names[0]) or []
        what = todo.pop(0) if todo else None
        if isinstance(what, Exception):
            raise what
        self.files.append({"ts": "%.6f" % time.time(), "files": [{"name": n} for n in names]})
        if what == "landed":
            raise socket.timeout("The read operation timed out")

    def conversations_replies(self, **_kw):
        if self.read_error:
            raise self.read_error
        return {"messages": list(self.files)}

    def names(self):
        return [m["files"][0]["name"] for m in self.files]


class Refused(Exception):
    """slack_sdk's SlackApiError: Slack answered, and said no."""
    response = type("Resp", (), {"status_code": 200})()


HUNG = socket.timeout("The read operation timed out")


class PostThread(unittest.TestCase):
    def setUp(self):
        self._d = tempfile.TemporaryDirectory()
        self.addCleanup(self._d.cleanup)
        self.sp = Path(self._d.name) / "thread.json"
        self.arts = {sid: "/x/%s.png" % sid for sid in ARTS}
        self.handed, self.before = [], []

    def post(self, slack, **kw):
        def hand(sid, *_a, **_k):
            self.handed.append(sid)
            self.before.append(len(slack.tries))
            return True
        with mock.patch.object(R, "_state_path", return_value=self.sp), \
                mock.patch.object(R.time, "sleep") as self.slept, \
                mock.patch("automations.shared.slack_metrics_post._client", return_value=slack), \
                mock.patch("automations.shared.slack_metrics_post.pin_message", lambda *a, **k: None), \
                mock.patch.object(R, "_text_section", hand):
            return R.post_thread(self.arts, D, log=lambda _m: None, **kw)

    def state(self):
        return json.loads(self.sp.read_text())

    def test_the_morning_file_gets_its_pages_before_the_first_upload(self):
        slack = Slack()
        self.assertEqual(self.post(slack), [])
        self.assertEqual([s for s in self.handed if s in PAGES], sorted(PAGES))
        self.assertEqual(set(self.before), {0})
        self.assertEqual(len(slack.files), len(ARTS))

    def test_an_upload_that_hangs_once_is_tried_again(self):
        slack = Slack({"churn_by_rep.png": [HUNG]})
        self.assertEqual(self.post(slack), [])
        self.assertEqual(sorted(slack.names()), sorted("%s.png" % s for s in ARTS))
        self.assertEqual(slack.tries.count("churn_by_rep.png"), 2)

    def test_one_that_posted_before_it_hung_is_not_posted_twice(self):
        slack = Slack({"churn_by_rep.png": ["landed"]})
        self.assertEqual(self.post(slack), [])
        self.assertEqual(slack.names().count("churn_by_rep.png"), 1)
        self.assertEqual(slack.tries.count("churn_by_rep.png"), 1)
        self.assertIn("churn_by_rep", self.state()["posted"])

    def test_never_sent_again_blind(self):
        slack = Slack({"churn_by_rep.png": ["landed"]}, read_error=HUNG)
        self.assertEqual(self.post(slack), ["churn_by_rep"])                  # it may be there: a person looks
        self.assertEqual(slack.tries.count("churn_by_rep.png"), 1)

    def test_a_board_slack_refuses_costs_only_itself(self):
        slack = Slack({"churn_by_rep.png": [Refused("invalid_arguments")]})
        self.assertEqual(self.post(slack), ["churn_by_rep"])
        self.assertEqual(slack.tries.count("churn_by_rep.png"), 1)            # a no is a no: not tried again
        self.assertEqual(len(slack.files), len(ARTS) - 1)
        n = len(self.handed)
        slack.bad.clear()
        self.assertEqual(self.post(slack), [])                                # the re-run: that board, nothing else
        self.assertEqual(slack.names()[-1], "churn_by_rep.png")
        self.assertEqual(len(slack.files), len(ARTS))
        self.assertEqual(len(self.handed), n)

    def test_slack_out_stops_after_two_boards(self):
        slack = Slack({"%s.png" % s: [HUNG] * 9 for s in ARTS})
        self.assertEqual(set(self.post(slack)), set(ARTS))
        self.assertEqual(len(set(slack.tries)), 2)
        self.assertLessEqual(sum(c.args[0] for c in self.slept.call_args_list), 2 * sum(R.UPLOAD_WAITS))
        self.assertTrue(set(PAGES) <= set(self.handed))

    def test_a_thread_that_will_not_open_still_hands_over_the_pages_once(self):
        self.assertEqual(self.post(Slack(open_error=HUNG)), ["the thread"])
        self.assertTrue(set(PAGES) <= set(self.handed))
        n = len(self.handed)
        slack = Slack()
        self.assertEqual(self.post(slack), [])                                # later: the thread, not the pages again
        self.assertEqual(len(slack.files), len(ARTS))
        self.assertEqual(len(self.handed), n)

    def test_the_run_says_so(self):
        secs = [(sid, e, t, (lambda sid: lambda *a, **k: "/x/%s.png" % sid)(sid)) for sid, e, t, _fn in R.SECTIONS]
        for short, rc in ((["churn_by_rep"], 1), ([], 0)):
            with mock.patch.object(R, "SECTIONS", secs), mock.patch.object(R, "pull", lambda today: "p"), \
                    mock.patch.object(R, "load_crew", lambda path: ({}, [])), \
                    mock.patch.object(R, "post_thread", return_value=short), \
                    mock.patch("automations.nds_metrics.order_log_tab.refresh") as tab:
                self.assertEqual(R.main(["--today", "2026-12-20", "--only", "churn_by_rep", "--post"]), rc)
            tab.assert_called_once()                                          # the order log tab either way


if __name__ == "__main__":
    unittest.main()
