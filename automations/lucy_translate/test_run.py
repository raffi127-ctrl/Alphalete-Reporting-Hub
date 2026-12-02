"""Offline tests for Lucy Translate — no Slack, no Claude, nothing sent.

    python -m unittest automations.lucy_translate.test_run
"""
from __future__ import annotations

import tempfile
import unittest
from pathlib import Path
from unittest import mock

from automations.lucy_translate import config, run

LUCY = config.LUCY_USER_ID
CH = "C0TEST"
NOW = 2_000_000_000.0


def msg(ts_ago: float, text: str, user: str = "U_PERLA", **kw) -> dict:
    m = {"ts": "%.6f" % (NOW - ts_ago), "text": text, "user": user}
    m.update(kw)
    return m


class FakeSlack:
    def __init__(self, messages, me=LUCY, replies=None):
        self.messages = messages
        self.me = me
        self.replies = replies or {}
        self.posted, self.updated = [], []
        self._n = 0

    def auth_test(self):
        return {"user_id": self.me}

    def conversations_history(self, channel, limit, cursor=None, **_):
        return {"messages": list(self.messages)[:limit]}

    def conversations_replies(self, channel, ts, limit=100):
        return {"messages": [{"ts": ts}] + self.replies.get(ts, [])}

    def users_info(self, user):
        return {"user": {"profile": {"display_name": {"U0VALEN": "Valentina Rusconi"}
                                     .get(user, "Someone")}}}

    def chat_postMessage(self, channel, thread_ts, text, **_):
        self._n += 1
        self.posted.append({"thread_ts": thread_ts, "text": text})
        return {"ts": "9%d.000000" % self._n}

    def chat_update(self, channel, ts, text):
        self.updated.append({"ts": ts, "text": text})
        return {"ok": True}


def spanish_only(text):
    """Stand-in for Claude: 'translates' anything with a Spanish marker."""
    if any(w in text.lower() for w in ("hola", "equipo", "siii", "gracias")):
        return "EN(" + text + ")"
    return None


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        d = Path(self.tmp.name)
        self.patches = [mock.patch.object(run, "_STATE", d / "state.json"),
                        mock.patch.object(run, "_LOCK", d / "lock")]
        for p in self.patches:
            p.start()

    def tearDown(self):
        for p in self.patches:
            p.stop()
        self.tmp.cleanup()

    def scan(self, cl, *, dry_run=False, translator=spanish_only):
        return run.scan(dry_run=dry_run, channels={CH: "test"}, cl=cl,
                        translator=translator, now=NOW)

    def go_live(self, cl):
        """First live run baselines; mark it done so the next run acts."""
        run._save_state({"_baselined": {CH: True}})


class TestWhatCounts(Base):
    def test_skips_bots_lucy_joins_blank_and_unsettled(self):
        cl = FakeSlack([
            msg(600, "Hola equipo", bot_id="B1", subtype="bot_message"),   # workflow
            msg(600, "Hola equipo", user=LUCY, bot_id="B2"),                # Lucy herself
            msg(600, "<@U1> has joined", subtype="channel_join"),
            msg(600, "   ", files=[{"name": "pic.png"}]),                   # picture only
            msg(5, "Hola equipo"),                                          # still settling
        ])
        self.go_live(cl)
        acts = self.scan(cl)
        self.assertEqual(acts, [])
        self.assertEqual(cl.posted, [])

    def test_english_posts_get_no_reply(self):
        cl = FakeSlack([msg(600, "Yes!")])
        self.go_live(cl)
        acts = self.scan(cl)
        self.assertEqual([a["action"] for a in acts], ["already_english"])
        self.assertEqual(cl.posted, [])
        self.assertEqual(self.scan(cl), [])          # and isn't asked again

    def test_too_old_is_never_translated(self):
        cl = FakeSlack([msg(config.MAX_POST_AGE_HOURS * 3600 + 60, "Hola equipo")])
        self.go_live(cl)
        self.assertEqual(self.scan(cl), [])


class TestReplies(Base):
    def test_replies_in_thread_once(self):
        cl = FakeSlack([msg(600, "Hola equipo")])
        self.go_live(cl)
        acts = self.scan(cl)
        self.assertEqual([a["action"] for a in acts], ["posted"])
        self.assertEqual(cl.posted[0]["thread_ts"], cl.messages[0]["ts"])
        self.assertTrue(cl.posted[0]["text"].startswith(config.REPLY_HEADER + "\n"))
        self.assertEqual(self.scan(cl), [])          # second run: nothing new
        self.assertEqual(len(cl.posted), 1)

    def test_first_live_run_baselines_and_posts_nothing(self):
        cl = FakeSlack([msg(600, "Hola equipo")])
        acts = self.scan(cl)
        self.assertEqual([a["action"] for a in acts], ["baselined"])
        self.assertEqual(cl.posted, [])
        self.assertEqual(self.scan(cl), [])
        cl.messages.insert(0, msg(100, "Gracias equipo"))   # a NEW post
        self.assertEqual([a["action"] for a in self.scan(cl)], ["posted"])

    def test_edit_updates_the_same_reply(self):
        cl = FakeSlack([msg(600, "Hola equipo")])
        self.go_live(cl)
        self.scan(cl)
        cl.messages[0]["text"] = "Hola equipo, gracias"
        cl.messages[0]["edited"] = {"ts": "x"}
        acts = self.scan(cl)
        self.assertEqual([a["action"] for a in acts], ["updated"])
        self.assertEqual(len(cl.posted), 1)
        self.assertEqual(cl.updated[0]["ts"], "91.000000")

    def test_wiped_state_never_double_posts(self):
        cl = FakeSlack([msg(600, "Hola equipo", reply_count=1)])
        ts = cl.messages[0]["ts"]
        cl.replies[ts] = [{"ts": "77.0", "user": LUCY,
                           "text": config.REPLY_HEADER + "\nHi team"}]
        self.go_live(cl)                             # state has no record of it
        acts = self.scan(cl)
        self.assertEqual([a["action"] for a in acts], ["found_existing"])
        self.assertEqual(cl.posted, [])

    def test_dry_run_posts_nothing_and_saves_nothing(self):
        cl = FakeSlack([msg(600, "Hola equipo")])
        acts = self.scan(cl, dry_run=True)
        self.assertEqual([a["action"] for a in acts], ["would_post"])
        self.assertEqual(cl.posted, [])
        self.assertFalse(run._STATE.exists())


class TestSafety(Base):
    def test_live_run_refuses_a_non_lucy_token(self):
        cl = FakeSlack([msg(600, "Hola equipo")], me="U_MEGAN")
        with self.assertRaises(run.TranslateError):
            self.scan(cl)
        self.assertEqual(cl.posted, [])

    def test_dry_run_works_from_a_laptop_token(self):
        cl = FakeSlack([msg(600, "Hola equipo")], me="U_MEGAN")
        self.assertEqual([a["action"] for a in self.scan(cl, dry_run=True)],
                         ["would_post"])

    def test_reply_never_pings_anyone(self):
        seen = {}

        def capture(text):
            seen["text"] = text
            return text + " <!here> <@U999>"         # even if Claude echoed markup
        cl = FakeSlack([msg(600, "Hola <@U0VALEN> equipo <!channel>")])
        self.go_live(cl)
        self.scan(cl, translator=capture)
        self.assertEqual(seen["text"], "Hola @Valentina Rusconi equipo")
        body = cl.posted[0]["text"]
        self.assertNotIn("<@", body)
        self.assertNotIn("<!", body)

    def test_claude_failure_retries_then_gives_up(self):
        def boom(_):
            raise RuntimeError("api down")
        cl = FakeSlack([msg(600, "Hola equipo")])
        self.go_live(cl)
        for i in range(config.MAX_ATTEMPTS):
            acts = self.scan(cl, translator=boom)
            self.assertEqual(acts[0]["action"], "failed")
        self.assertTrue(acts[0]["gave_up"])
        self.assertEqual(self.scan(cl, translator=boom), [])   # left alone now
        self.assertEqual(cl.posted, [])


class TestHubNeverBlocks(Base):
    """Go-live day: a Hub publish per post hit Sheets 429s and stalled a tick
    ~3 min. Now: detached, and a green row at most once an hour."""

    def test_publishes_detached_at_most_hourly(self):
        spawned = []
        posted = [{"action": "posted"}]
        self.assertEqual(run._hub(posted, False, spawn=spawned.append, now=NOW),
                         "success")
        self.assertIsNone(run._hub(posted, False, spawn=spawned.append, now=NOW + 60))
        self.assertEqual(run._hub(posted, False, spawn=spawned.append,
                                  now=NOW + run.HUB_EVERY_SECONDS + 1), "success")
        self.assertEqual(spawned, ["success", "success"])

    def test_quiet_ticks_and_dry_runs_publish_nothing(self):
        spawned = []
        self.assertIsNone(run._hub([], False, spawn=spawned.append, now=NOW))
        self.assertIsNone(run._hub([{"action": "posted"}], True,
                                   spawn=spawned.append, now=NOW))
        self.assertEqual(spawned, [])

    def test_give_up_publishes_even_inside_the_hour(self):
        spawned = []
        run._hub([{"action": "posted"}], False, spawn=spawned.append, now=NOW)
        run._hub([{"action": "failed", "gave_up": True}], False,
                 spawn=spawned.append, now=NOW + 60)
        self.assertEqual(spawned, ["success", "failed"])


class TestGreetings(Base):
    """Megan 2026-12-02: "skip one-word greetings like hola"."""

    def test_one_word_greetings_are_skipped(self):
        for t in ("Hola", "Holaaaa <@U0B6BPSFKEY>", "hola :wave::skin-tone-2:",
                  "Buenasss!!", "CHAU", "adiós", "holis 😊"):
            self.assertTrue(run.is_lone_greeting(t), t)

    def test_anything_more_still_gets_translated(self):
        for t in ("hola eveee", "Hola a todos", "gracias", "siiii",
                  "<!channel>!! Les presento a <@U1>", "Buen día"):
            self.assertFalse(run.is_lone_greeting(t), t)

    def test_greeting_post_gets_no_reply_and_no_claude_call(self):
        called = []

        def translator(text):
            called.append(text)
            return "EN"
        cl = FakeSlack([msg(600, "Holaaaa <@U0VALEN>")])
        self.go_live(cl)
        acts = self.scan(cl, translator=translator)
        self.assertEqual([a["action"] for a in acts], ["greeting"])
        self.assertEqual((cl.posted, called), ([], []))
        self.assertEqual(self.scan(cl, translator=translator), [])


class TestPrepare(unittest.TestCase):
    def test_leading_channel_ping_leaves_no_stray_punctuation(self):
        self.assertEqual(run.prepare("<!channel>!! Les presento a Eve"),
                         "Les presento a Eve")


    def test_mentions_links_and_specials(self):
        out = run.prepare("Hola <@U1>! <!subteam^S1|@ars> mirá <https://x.com|esto> "
                          "en <#C1|general> <!here>", {"U1": "Valen"})
        self.assertEqual(out, "Hola @Valen! @ars mirá <https://x.com|esto> "
                              "en <#C1|general>")


if __name__ == "__main__":
    unittest.main()
