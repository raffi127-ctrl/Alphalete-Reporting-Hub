"""A board posted as its own channel post leaves the Metrics header list.

Megan 2027-01-02 (Jean Bueno's first day): "for any office - if the order log
is posted below this group then the group shouldn't say it's in that thread".

Run:  python -m unittest automations.shared.test_header_unlist
Pure: fake Slack client, no network. Python 3.9-safe.
"""
from __future__ import annotations

import datetime as dt
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from automations.shared import slack_metrics_post as smp

DAY = dt.date(2027, 1, 2)
HEADER = "\n".join([
    "*Metrics for: January 2nd 2027 — Jean Bueno*", "",
    ":clipboard: Order Log",
    ":calendar: Activations Scheduled Today",
    ":new: Rep Activations",
])


class HeaderWithout(unittest.TestCase):
    def test_takes_out_only_that_line(self):
        out = smp.header_without(HEADER, "Order Log")
        self.assertNotIn("Order Log", out)
        self.assertIn(":calendar: Activations Scheduled Today", out)
        self.assertIn(":new: Rep Activations", out)
        self.assertTrue(out.startswith("*Metrics for: January 2nd 2027 — Jean Bueno*\n"))

    def test_unicode_emoji_line_too(self):
        out = smp.header_without("*Metrics for: x*\n\n📋 Order Log\n🚫 Canceled Orders", "order log")
        self.assertEqual(out, "*Metrics for: x*\n\n🚫 Canceled Orders")

    def test_none_when_the_line_is_not_there(self):
        self.assertIsNone(smp.header_without("*Metrics for: x*\n\n:new: Rep Activations", "Order Log"))

    def test_whole_name_only(self):
        text = "*Metrics for: x*\n\n:satellite_antenna: Spectrum Order Log\n:clipboard: Weekly Knocks"
        self.assertIsNone(smp.header_without(text, "Order Log"))

    def test_title_line_is_never_touched(self):
        self.assertIsNone(smp.header_without("Order Log\n\n:new: Rep Activations", "Order Log"))


class _Client:
    def __init__(self, texts):
        self.texts, self.updates = dict(texts), []

    def conversations_replies(self, channel, ts, limit=1):
        return {"messages": [{"ts": ts, "text": self.texts[(channel, ts)]}]}

    def chat_update(self, channel, ts, text):
        self.updates.append((channel, ts, text))
        self.texts[(channel, ts)] = text
        return {"ok": True}


class Unlist(unittest.TestCase):
    def _run(self, client, mirrors=(), mirror_ts="9.9"):
        with mock.patch.object(smp, "_client", return_value=client), \
                mock.patch.object(smp, "_email_capture", return_value=None), \
                mock.patch.object(smp, "_postable_channel", side_effect=lambda c, ch: ch), \
                mock.patch.object(smp, "find_metrics_thread_ts", return_value="1.1"), \
                mock.patch.object(smp, "mirror_channels", return_value=list(mirrors)), \
                mock.patch.object(smp, "_mirror_thread_ts", return_value=mirror_ts) as twin:
            changed = smp.unlist_from_header("Order Log", DAY, channel_id="COFFICE",
                                             log=lambda *_: None)
        return changed, twin

    def test_header_loses_the_line(self):
        c = _Client({("COFFICE", "1.1"): HEADER})
        changed, _ = self._run(c)
        self.assertTrue(changed)
        self.assertEqual(len(c.updates), 1)
        self.assertNotIn("Order Log", c.updates[0][2])

    def test_second_run_changes_nothing(self):
        c = _Client({("COFFICE", "1.1"): smp.header_without(HEADER, "Order Log")})
        changed, _ = self._run(c)
        self.assertFalse(changed)
        self.assertEqual(c.updates, [])

    def test_mirror_header_too_and_never_created(self):
        c = _Client({("COFFICE", "1.1"): HEADER, ("CMIRROR", "9.9"): HEADER})
        changed, twin = self._run(c, mirrors=["CMIRROR"])
        self.assertTrue(changed)
        self.assertEqual({u[0] for u in c.updates}, {"COFFICE", "CMIRROR"})
        self.assertFalse(twin.call_args[1]["create"])

    def test_a_slack_error_never_raises(self):
        class Boom(_Client):
            def chat_update(self, **kw):
                raise RuntimeError("cant_update_message")
        c = Boom({("COFFICE", "1.1"): HEADER})
        changed, _ = self._run(c)
        self.assertFalse(changed)

    def test_emailed_office_is_left_alone(self):
        with mock.patch.object(smp, "_email_capture", return_value=object()), \
                mock.patch.object(smp, "_client", side_effect=AssertionError("no Slack")):
            self.assertFalse(smp.unlist_from_header("Order Log", DAY, channel_id="COFFICE"))


class LetterPosts(unittest.TestCase):
    """The Order Log's channel posts: no pointer reply, line off the list."""

    def _go(self, post_ok=True):
        from automations.uploaded import order_log, order_log_split as ols
        posted = []

        def post_threads(client, ch, parts, out_dir, stamp):
            if not post_ok:
                raise RuntimeError("boom")
            posted.append(ch)

        failures = []
        with tempfile.TemporaryDirectory() as d, \
                mock.patch.object(order_log, "REPO_ROOT", Path(d)), \
                mock.patch.object(ols, "split", return_value=[("A-F", Path(d) / "a.xlsx")]), \
                mock.patch.object(ols, "post_threads", side_effect=post_threads), \
                mock.patch.object(smp, "_client", return_value=object()), \
                mock.patch.object(smp, "mirror_channels", return_value=[]), \
                mock.patch.object(smp, "post_reply_text_only",
                                  side_effect=AssertionError("no pointer reply")), \
                mock.patch.object(smp, "unlist_from_header", return_value=True) as unlist:
            ok = order_log._post_letter_threads(Path(d) / "x.xlsx", DAY, failures, "COFFICE")
        return ok, failures, posted, unlist

    def test_line_comes_off_once_the_post_is_up(self):
        ok, failures, posted, unlist = self._go()
        self.assertTrue(ok)
        self.assertEqual((failures, posted), ([], ["COFFICE"]))
        unlist.assert_called_once()
        self.assertEqual(unlist.call_args[0][0], "Order Log")
        self.assertEqual(unlist.call_args[1]["channel_id"], "COFFICE")

    def test_failed_post_keeps_its_line(self):
        ok, failures, posted, unlist = self._go(post_ok=False)
        self.assertEqual(len(failures), 1)
        unlist.assert_not_called()


if __name__ == "__main__":
    unittest.main()
