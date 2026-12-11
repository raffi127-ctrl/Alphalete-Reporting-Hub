"""Lucy -> auditor hand-off (lucy_intake.py) and the scorecard credit for it.

    python -m unittest automations.audit_bot.test_lucy_intake

No network: Slack clients and the download are fakes; every path points into a
temp folder.
"""
import json
import re
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

from automations.audit_bot import lucy_intake as li

RAF = Path(__file__).resolve().parent / "raf"
sys.path.insert(0, str(RAF))

REP = "U0REP00001"
LUCY_DM = "D0LUCYREP1"
BOT_DM = "D0BOTREP01"


def _file(**kw):
    f = {"id": "F0ABC123", "name": "New Recording 12.m4a", "mimetype": "audio/x-m4a",
         "user": REP, "ims": [LUCY_DM], "created": 1765400000, "size": 9_000_000,
         "url_private_download": "https://files.slack.com/x"}
    f.update(kw)
    return f


class FakeSlack:
    def __init__(self, ts="1765400100.000200"):
        self.posts = []
        self.opened = []
        self._ts = ts

    def conversations_open(self, users):
        self.opened.append(users)
        return {"channel": {"id": BOT_DM}}

    def chat_postMessage(self, channel, text, **kw):
        self.posts.append((channel, text))
        return {"ts": self._ts}


def _fake_download(url, token, dest, expected):
    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.write_bytes(b"\x00" * 1024)
    return True, "1,024 bytes"


class Paths(unittest.TestCase):
    """Every module path inside a temp bot folder."""

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        rt = self.tmp / ".runtime"
        rt.mkdir()
        self.p = {"BOT_ROOT": self.tmp, "RUNTIME": rt, "INBOX": self.tmp / "inbox",
                  "STAGING": self.tmp / ".lucy_intake_staging",
                  "PENDING": rt / "slack_pending.json",
                  "COMPLETIONS": rt / "completions.jsonl",
                  "REJECTED": rt / "rejected", "LEDGER": rt / "lucy_intake.jsonl"}
        self.patches = [mock.patch.object(li, k, v) for k, v in self.p.items()]
        for pt in self.patches:
            pt.start()
        # ensure_pending/guard_queue take their path as a default argument,
        # bound at import: hand them the temp one explicitly through a wrapper.
        real_ensure = li.ensure_pending
        self.patches.append(mock.patch.object(
            li, "ensure_pending",
            lambda key, entry, path=None: real_ensure(key, entry, path or self.p["PENDING"])))
        self.patches[-1].start()
        self.addCleanup(lambda: [pt.stop() for pt in self.patches])


class Naming(unittest.TestCase):
    def test_prefix_is_the_two_segment_key_the_bot_parses(self):
        f = _file()
        key = li.prefix_for(f)
        self.assertRegex(key, r"^slack-1765400000_\d{6}$")
        self.assertEqual(key, li.prefix_for(dict(f)))            # same file, same key
        self.assertNotEqual(key, li.prefix_for(_file(id="F0OTHER")))
        name = li.inbox_name_for(f)
        # audit._slack_key: first two '_' segments; scorecards: ^slack-\d+_\d+_(.+)$
        self.assertEqual("_".join(name.split("_")[:2]), key)
        self.assertTrue(re.match(r"^slack-\d+_\d+_(.+)$", name))
        self.assertEqual(name, key + "_New_Recording_12.m4a")

    def test_name_without_extension_gets_one(self):
        self.assertTrue(li.inbox_name_for(_file(name="memo")).endswith(".m4a"))
        self.assertTrue(li.inbox_name_for(_file(name="clip", mimetype="video/mp4")).endswith(".mp4"))


class WhichFiles(unittest.TestCase):
    def dm_with(self, user):
        return LUCY_DM if user == REP else "D0SOMEONE9"

    def test_rep_share_in_lucys_chat(self):
        self.assertEqual(li.lucy_dm_of(_file(), self.dm_with), LUCY_DM)

    def test_lucys_own_upload_is_ignored(self):
        self.assertIsNone(li.lucy_dm_of(_file(user=li.LUCY_USER_ID), self.dm_with))

    def test_channel_upload_is_ignored(self):
        self.assertIsNone(li.lucy_dm_of(_file(ims=[], channels=["C0REPORTS"]), self.dm_with))

    def test_file_shared_in_someone_elses_chat_is_ignored(self):
        self.assertIsNone(li.lucy_dm_of(_file(ims=["D0NOTLUCY1"]), self.dm_with))

    def test_pick_skips_non_audio_and_finished(self):
        files = [_file(id="F1"), _file(id="F2", name="board.png", mimetype="image/png"),
                 _file(id="F3"), _file(id="F4")]
        seen = {"F3": {"status": "done"}, "F4": {"status": "retry", "tries": 1}}
        got = [f["id"] for f, _ in li.pick(files, self.dm_with, seen)]
        self.assertEqual(got, ["F1", "F4"])


class Queue(Paths):
    def test_never_writes_after_a_bad_read(self):
        self.p["PENDING"].write_text('{"slack-1_000001": {"chan')   # mid-write
        with mock.patch.object(li.time, "sleep"):
            self.assertFalse(li.ensure_pending("slack-2_000002", {"user": REP}))
        self.assertEqual(self.p["PENDING"].read_text(), '{"slack-1_000001": {"chan')

    def test_keeps_the_bots_entries(self):
        self.p["PENDING"].write_text(json.dumps({"slack-1_000001": {"user": "U0OTHER"}}))
        with mock.patch.object(li.time, "sleep"):
            self.assertTrue(li.ensure_pending("slack-2_000002", {"user": REP}))
        data = json.loads(self.p["PENDING"].read_text())
        self.assertEqual(set(data), {"slack-1_000001", "slack-2_000002"})


class HandOff(Paths):
    def run_once(self, row, bot=None, lucy=None):
        bot = bot or FakeSlack()
        lucy = lucy or FakeSlack()
        with mock.patch.object(li.time, "sleep"):
            status, _ = li.hand_off(_file(), LUCY_DM, lucy=lucy, bot=bot, token="xoxp-test",
                                    now=time.time(), row=row, downloader=_fake_download)
        return status, bot, lucy

    def test_queued_like_a_normal_upload(self):
        status, bot, lucy = self.run_once({})
        self.assertEqual(status, "done")
        name = li.inbox_name_for(_file())
        self.assertTrue((self.p["INBOX"] / name).exists())
        self.assertFalse((self.p["STAGING"] / name).exists())
        entry = json.loads(self.p["PENDING"].read_text())[li.prefix_for(_file())]
        self.assertEqual((entry["channel"], entry["user"], entry["thread_ts"]),
                         (BOT_DM, REP, "1765400100.000200"))
        self.assertEqual(bot.opened, [REP])
        self.assertEqual(len(bot.posts), 1)                          # the "running" ack
        self.assertEqual(lucy.posts, [(LUCY_DM, li.LUCY_RECEIPT)])
        row = json.loads(self.p["LEDGER"].read_text().splitlines()[0])
        self.assertEqual((row["inbox_name"], row["user"]), (name, REP))

    def test_no_queue_entry_means_nothing_in_inbox_and_no_second_ack(self):
        self.p["PENDING"].write_text("{not json")
        row = {}
        bot = FakeSlack()
        status, _, lucy = self.run_once(row, bot=bot)
        self.assertEqual(status, "retry")
        self.assertFalse(self.p["INBOX"].exists() and any(self.p["INBOX"].iterdir()))
        self.assertEqual(lucy.posts, [])
        self.p["PENDING"].write_text("{}")                           # bot finished writing
        status, _, _ = self.run_once(row, bot=bot)
        self.assertEqual(status, "done")
        self.assertEqual(len(bot.posts), 1)                          # ack reused, not re-posted


class Guard(Paths):
    def ledger_row(self, at, name="slack-1765400000_123456_a.m4a"):
        return {"at": at, "inbox_name": name, "prefix": "slack-1765400000_123456",
                "original_name": "a.m4a", "pending": {"channel": BOT_DM, "user": REP}}

    def test_puts_back_an_entry_the_bot_wrote_over(self):
        self.p["PENDING"].write_text("{}")
        now = time.time()
        with mock.patch.object(li.time, "sleep"):
            n = li.guard_queue(now, ledger=[self.ledger_row(now - 30)], done=set(),
                               pending_path=self.p["PENDING"],
                               rejected_dir=self.p["REJECTED"])
        self.assertEqual(n, 1)
        self.assertIn("slack-1765400000_123456", json.loads(self.p["PENDING"].read_text()))

    def test_leaves_finished_and_old_ones_alone(self):
        self.p["PENDING"].write_text("{}")
        now = time.time()
        rows = [self.ledger_row(now - 30), self.ledger_row(now - 3 * 3600, name="slack-1_2_b.m4a")]
        n = li.guard_queue(now, ledger=rows, done={"slack-1765400000_123456_a.m4a"},
                           pending_path=self.p["PENDING"], rejected_dir=self.p["REJECTED"])
        self.assertEqual(n, 0)
        self.assertEqual(json.loads(self.p["PENDING"].read_text()), {})


class NoTokenYet(unittest.TestCase):
    def test_quiet_until_lucys_token_is_installed(self):
        missing = Path(tempfile.mkdtemp()) / "slack-lucy-inbox-token"
        with mock.patch.object(li, "LUCY_TOKEN_PATH", missing), \
                mock.patch.object(li, "lucy_client") as client:
            self.assertEqual(li.run(), 0)
        client.assert_not_called()

    def test_reads_the_token_file(self):
        f = Path(tempfile.mkdtemp()) / "tok"
        f.write_text("\ufeffxoxp-abc\n", encoding="utf-8")
        self.assertEqual(li.lucy_token(f), "xoxp-abc")


class CatchUpSince(unittest.TestCase):
    def _window(self, since):
        who = mock.MagicMock()
        who.headers = {"x-oauth-scopes": "files:read,im:write,chat:write"}
        who.get.side_effect = {"user_id": li.LUCY_USER_ID, "user": "lucy"}.get
        client = mock.MagicMock()
        client.auth_test.return_value = who
        seen = {}
        def fake_list(cl, ts_from):
            seen["ts_from"] = ts_from
            return []
        now = time.time()
        with mock.patch.object(li, "lucy_token", return_value="xoxp-x"), \
                mock.patch.object(li, "lucy_client", return_value=client), \
                mock.patch.object(li, "load_state", return_value={"watermark": now}), \
                mock.patch.object(li, "list_recent_files", side_effect=fake_list):
            self.assertEqual(li.run(dry_run=True, since=since), 0)
        return now, seen["ts_from"]

    def test_normal_tick_reads_ten_minutes_back(self):
        now, ts_from = self._window(None)
        self.assertAlmostEqual(ts_from, now - li.CATCHUP_OVERLAP, delta=2)

    def test_since_reaches_further_back_once(self):
        now, ts_from = self._window(time.time() - 7200)
        self.assertAlmostEqual(ts_from, now - 7200, delta=2)


class Paging(unittest.TestCase):
    def _client(self, pages):
        cl = mock.MagicMock()
        cl.files_list.side_effect = lambda **kw: {
            "files": [{"id": f"F{kw['page']}"}], "paging": {"pages": pages}}
        return cl

    def test_reads_past_ten_pages(self):
        cl = self._client(14)
        self.assertEqual(len(li.list_recent_files(cl, 0)), 14)

    def test_says_so_when_cut_off(self):
        cl = self._client(9)
        with mock.patch.object(li, "log") as log:
            self.assertEqual(len(li.list_recent_files(cl, 0, max_pages=3)), 3)
        self.assertIn("not checked", log.call_args[0][0])


class ScorecardCredit(unittest.TestCase):
    def test_lucy_handoffs_are_credited_to_the_rep(self):
        import scorecards
        tmp = Path(tempfile.mkdtemp()) / "lucy_intake.jsonl"
        tmp.write_text(json.dumps({"inbox_name": "slack-1765400000_123456_a.m4a",
                                   "user": REP}) + "\n")
        recs = [{"audio_filename": "slack-1765400000_123456_a.m4a"},
                {"audio_filename": "slack-1765400999_000001_b.m4a"}]
        # No slack_watcher here (it lives only on Lucy 1): the Lucy credit
        # must land anyway, and the other record is left alone.
        with mock.patch.object(scorecards, "LUCY_INTAKE_LEDGER", tmp), \
                mock.patch.dict(sys.modules, {"slack_watcher": None}):
            out = scorecards._enrich_with_slack_uploaders(recs)
        self.assertEqual(out[0].get("_uploader_user_id"), REP)
        self.assertNotIn("_uploader_user_id", out[1])


if __name__ == "__main__":
    unittest.main()
