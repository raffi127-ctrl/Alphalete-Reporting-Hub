"""Today's Metrics header lists every board in its thread (Megan 2026-12-17:
"we need to add 'team leaderboard' to this if it's in the thread").

  python -m unittest automations.office_metrics.test_header_sync
"""
import datetime as dt
import unittest

from automations.office_metrics import header_sync as HS

DAY = dt.date(2026, 12, 17)
LABELS = ["📊 Wireless Churn", "🏆 Team Leaderboard", "🆕 Rep Activations",
          "⏳ Pending Orders", "📋 Order Log"]
# How Slack hands the header back: unicode emoji stored as :shortcodes:.
HEADER = ("*Metrics for: December 17th 2026 — Khalil Mansour*\n\n"
          ":bar_chart: Wireless Churn\n:new: Rep Activations\n"
          ":hourglass_flowing_sand: Pending Orders\n:clipboard: Order Log")
REPLIES = [":bar_chart: Wireless Churn — Dec 17", ":new: Rep Activations — Dec 17",
           ":hourglass_flowing_sand: Pending Orders — Dec 17 (1 of 2)",
           ":clipboard: Order Log — Dec 17", ":trophy: Team Leaderboard — Dec 17"]


class WithMissing(unittest.TestCase):
    def test_board_in_the_thread_gets_its_line_in_board_order(self):
        new = HS.with_missing(HEADER, REPLIES, LABELS)
        self.assertEqual(new.split("\n"), [
            "*Metrics for: December 17th 2026 — Khalil Mansour*", "",
            ":bar_chart: Wireless Churn", "🏆 Team Leaderboard", ":new: Rep Activations",
            ":hourglass_flowing_sand: Pending Orders", ":clipboard: Order Log"])

    def test_nothing_missing_is_none(self):
        self.assertIsNone(HS.with_missing(HEADER, REPLIES[:4], LABELS))

    def test_a_board_not_in_the_thread_never_gets_a_line(self):
        self.assertIsNone(HS.with_missing(HEADER, REPLIES[:4], LABELS + ["❎ Disconnected Orders"]))

    def test_last_board_goes_at_the_end(self):
        hdr = "*Metrics for: December 17th 2026*\n\n:bar_chart: Wireless Churn\n"
        new = HS.with_missing(hdr, REPLIES, ["📊 Wireless Churn", "🏆 Team Leaderboard"])
        self.assertEqual(new.split("\n")[-2:], [":bar_chart: Wireless Churn", "🏆 Team Leaderboard"])

    def test_names_ignore_emoji_either_way(self):
        self.assertEqual(HS.name_of("🏆 Team Leaderboard"), "team leaderboard")
        self.assertEqual(HS.name_of(":trophy: Team Leaderboard"), "team leaderboard")
        self.assertEqual(HS.name_of("*Metrics for: x*"), "metrics for: x")


class FakeClient:
    def __init__(self, history, replies):
        self.history, self.replies, self.updates = history, replies, []

    def conversations_history(self, **_kw):
        return {"messages": self.history}

    def conversations_replies(self, *, channel, ts, **_kw):
        return {"messages": [{"ts": ts, "text": "parent"}] + self.replies}

    def chat_update(self, **kw):
        self.updates.append(kw)
        return {"ok": True}


ISAIAH = {"ts": "1.0", "text": HEADER.replace("Khalil Mansour", "Isaiah Revelle")}
KHALIL = {"ts": "2.0", "text": HEADER}


class Sync(unittest.TestCase):
    def _sync(self, client, **kw):
        from unittest import mock
        with mock.patch("automations.shared.slack_metrics_post._postable_channel",
                        lambda c, ch: ch):
            return HS.sync("C1", "Khalil Mansour", LABELS, DAY, client=client,
                           log=lambda *_a: None, **kw)

    def test_edits_only_this_offices_header_in_a_shared_channel(self):
        c = FakeClient([ISAIAH, KHALIL], [{"ts": "3.0", "text": t} for t in REPLIES])
        self.assertEqual(self._sync(c), "edited")
        self.assertEqual([u["ts"] for u in c.updates], ["2.0"])
        self.assertIn("🏆 Team Leaderboard", c.updates[0]["text"])

    def test_dry_run_edits_nothing(self):
        c = FakeClient([KHALIL], [{"ts": "3.0", "text": t} for t in REPLIES])
        self.assertEqual(self._sync(c, dry_run=True), "would-edit")
        self.assertEqual(c.updates, [])

    def test_no_header_today_does_nothing(self):
        c = FakeClient([ISAIAH], [])
        self.assertEqual(self._sync(c), "no-header")
        self.assertEqual(c.updates, [])

    def test_a_reply_is_never_taken_for_the_header(self):
        reply = dict(KHALIL, ts="5.0", thread_ts="2.0")
        c = FakeClient([reply], [])
        self.assertEqual(self._sync(c), "no-header")

    def test_waits_for_a_just_posted_board_to_show(self):
        # 12/17: the reply showed a few seconds after the upload returned
        class Late(FakeClient):
            reads = 0

            def conversations_replies(self, *, channel, ts, **_kw):
                Late.reads += 1
                shown = REPLIES if Late.reads >= 3 else REPLIES[:4]
                return {"messages": [{"ts": ts, "text": "parent"}]
                        + [{"ts": "3.0", "text": t} for t in shown]}
        c, naps = Late([KHALIL], []), []
        self.assertEqual(self._sync(c, expect=["🏆 Team Leaderboard"], sleep=naps.append), "edited")
        self.assertEqual(len(naps), 2)
        self.assertIn("🏆 Team Leaderboard", c.updates[0]["text"])

    def test_gives_up_waiting_and_adds_nothing(self):
        c, naps = FakeClient([KHALIL], [{"ts": "3.0", "text": t} for t in REPLIES[:4]]), []
        self.assertEqual(self._sync(c, expect=["🏆 Team Leaderboard"], sleep=naps.append), "in-sync")
        self.assertEqual(len(naps), HS.TRIES - 1)
        self.assertEqual(c.updates, [])

    def test_office_failure_never_raises(self):
        from unittest import mock
        with mock.patch.object(HS, "sync", side_effect=RuntimeError("not_in_channel")):
            out = HS.sync_office([{"channel_id": "C1", "header_label": "X"}], LABELS,
                                 log=lambda *_a: None)
        self.assertEqual(out, ["failed"])


if __name__ == "__main__":
    unittest.main()
