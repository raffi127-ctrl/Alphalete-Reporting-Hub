"""Half-year thread choice for the Penetration Reports Slack note.
Run: python -m unittest automations.int_wow_penetration.test_slack_post
No real Slack: a fake client records what would be posted."""
import datetime as dt
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from automations.int_wow_penetration import slack_post as S


class FakeClient:
    def __init__(self, history=None, history_error=False):
        self.history = history or []
        self.history_error = history_error
        self.posts = []

    def conversations_history(self, **kw):
        if self.history_error:
            raise RuntimeError("missing_scope")
        return {"messages": self.history, "has_more": False}

    def chat_postMessage(self, **kw):
        self.posts.append(kw)
        return {"ok": True, "ts": f"900.{len(self.posts)}"}


class TitleTest(unittest.TestCase):
    def test_titles(self):
        self.assertIsNone(S.thread_title(dt.date(2026, 12, 27)))
        self.assertEqual(S.thread_title(dt.date(2027, 1, 3)),
                         "Penetration Reports 2027 (Jan through June)")
        self.assertEqual(S.thread_title(dt.date(2027, 6, 27)),
                         "Penetration Reports 2027 (Jan through June)")
        self.assertEqual(S.thread_title(dt.date(2027, 7, 4)),
                         "Penetration Reports 2027 (July through Dec)")


class ResolveTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        p = mock.patch.object(S, "CACHE", Path(self.tmp.name) / "c.json")
        p.start()
        self.addCleanup(p.stop)
        self.addCleanup(self.tmp.cleanup)

    def test_2026_uses_old_thread_no_lookup(self):
        c = FakeClient(history_error=True)
        self.assertEqual(S.resolve_thread(c, dt.date(2026, 12, 27)),
                         (S.THREAD_TS, False))
        self.assertEqual(c.posts, [])

    def test_opens_untagged_thread_first_week(self):
        c = FakeClient()
        ts, created = S.resolve_thread(c, dt.date(2027, 1, 3))
        self.assertTrue(created)
        self.assertEqual(c.posts, [{"channel": S.CHANNEL_ID,
                                    "text": "*Penetration Reports 2027 (Jan through June)*"}])
        self.assertNotIn("<@", c.posts[0]["text"])

    def test_reuses_existing_parent(self):
        c = FakeClient(history=[
            {"ts": "5.0", "text": "*Penetration Reports 2027 (Jan through June)*"},
            # a reply with the same text is not a parent
            {"ts": "6.0", "thread_ts": "1.0",
             "text": "*Penetration Reports 2027 (July through Dec)*"}])
        self.assertEqual(S.resolve_thread(c, dt.date(2027, 3, 7)), ("5.0", False))
        ts, created = S.resolve_thread(c, dt.date(2027, 7, 4))
        self.assertTrue(created)

    def test_unreadable_channel_falls_back_to_cache(self):
        c = FakeClient(history_error=True)
        ts1, created1 = S.resolve_thread(c, dt.date(2027, 1, 3))
        ts2, created2 = S.resolve_thread(c, dt.date(2027, 1, 10))
        self.assertTrue(created1)
        self.assertFalse(created2)
        self.assertEqual(ts1, ts2)
        self.assertEqual(len(c.posts), 1)

    def test_post_update_never_raises(self):
        with mock.patch.object(S._smp, "_client", side_effect=RuntimeError("x")):
            r = S.post_update("WE 1.3", week_end=dt.date(2027, 1, 3))
        self.assertFalse(r["ok"])


if __name__ == "__main__":
    unittest.main()
