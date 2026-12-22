import datetime as dt
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from automations.daily_update_audit import audit as A
from automations.daily_update_audit import followups as F

D = dt.date


class Recheck(unittest.TestCase):
    def test_seed_from_sent_day_is_night_before(self):
        sent = {"vincent|status|cara diaz": "2026-12-15",
                "vincent|missing|old one": "2026-12-01"}
        p = F.seed_from_sent(sent, D(2026, 12, 16))
        self.assertEqual(p, [{"office": "vincent", "day": "2026-12-14",
                              "names": ["Cara Diaz"],
                              "posted_on": "2026-12-15"}])

    def test_due_after_two_days(self):
        p = [{"office": "v", "day": "2026-12-14", "names": ["A B"],
              "posted_on": "2026-12-15"}]
        self.assertEqual(F.due(p, D(2026, 12, 16)), [])
        self.assertEqual(F.due(p, D(2026, 12, 17)), p)

    def test_add_pending_merges_same_day(self):
        p = []
        F.add_pending(p, "v", D(2026, 12, 14), ["Ana  Lopez"], D(2026, 12, 15))
        F.add_pending(p, "v", D(2026, 12, 14), ["Bo Ray"], D(2026, 12, 15))
        self.assertEqual(len(p), 1)
        self.assertEqual(p[0]["names"], ["Ana Lopez", "Bo Ray"])

    def test_still_wrong_and_lines(self):
        fs = [A.Finding(A.STATUS, "cara  diaz",
                        "sheet says NO SHOW, AppStream says BOB", 76)]
        wrong = F.still_wrong(["Cara Diaz", "Ana Lopez"], fs)
        self.assertEqual(list(wrong), ["Cara Diaz"])
        txt = "\n".join(F.recheck_lines("Vincent Dodson", D(2026, 12, 14),
                                        ["Cara Diaz", "Ana Lopez"], wrong))
        self.assertIn("Still not fixed", txt)
        self.assertIn("Fixed: Ana Lopez", txt)
        ok = F.recheck_lines("V", D(2026, 12, 14), ["Ana Lopez"], {})
        self.assertIn("Fixed", ok[1])


class Replies(unittest.TestCase):
    def test_only_new_human_messages(self):
        msgs = [{"ts": "3", "user": "UBOT", "text": "alert"},
                {"ts": "4", "user": "U2", "text": "x", "bot_id": "B1"},
                {"ts": "5", "user": "U3", "subtype": "channel_join"},
                {"ts": "7", "user": "USER", "text": "AppStream is wrong"},
                {"ts": "6", "user": "USER", "text": "already sent"}]
        got = F.human_replies(msgs, "UBOT", seen=["6"])
        self.assertEqual([m["ts"] for m in got], ["7"])

    def test_read_group_includes_thread_replies(self):
        c = mock.Mock()
        c.conversations_history.return_value = {"messages": [
            {"ts": "1", "user": "UBOT", "reply_count": 1}]}
        c.conversations_replies.return_value = {"messages": [
            {"ts": "1", "user": "UBOT"}, {"ts": "2", "user": "U9"}]}
        self.assertEqual([m["ts"] for m in F.read_group(c, "G", 0)],
                         ["1", "2"])

    def test_eve_message_empty_when_nothing(self):
        self.assertEqual(F.eve_message([]), "")
        txt = F.eve_message([F.reply_lines("V", [{"user": "U9", "text": "hi"}],
                                           {"U9": "Admin"})])
        self.assertIn("Admin: hi", txt)


class RunFollowups(unittest.TestCase):
    def test_recheck_and_reply_go_to_eve_once(self):
        from automations.daily_update_audit import config as C
        from automations.daily_update_audit import run as R
        tmp = Path(tempfile.mkdtemp())
        client = mock.Mock()
        client.auth_test.return_value = {"user_id": "UBOT"}
        client.conversations_open.side_effect = lambda users: {
            "channel": {"id": "DEVE" if users == C.EVE else "GVIN"}}
        client.conversations_history.return_value = {"messages": [
            {"ts": "10", "user": "UBOT", "text": "alert"},
            {"ts": "11", "user": "U0CKSM4E5Q8", "text": "she came"}]}
        client.users_info.return_value = {"user": {"real_name": "Admin"}}
        fs = [A.Finding(A.STATUS, "Cara Diaz", "sheet NO SHOW, AS BOB", 76)]
        with mock.patch.object(R, "OUT_DIR", tmp), \
                mock.patch.object(R, "SENT", tmp / "sent.json"), \
                mock.patch.object(R, "PENDING", tmp / "pending.json"), \
                mock.patch.object(R, "SEEN", tmp / "seen.json"), \
                mock.patch.object(R, "_slack", return_value=client), \
                mock.patch.object(R, "read_sheet", return_value=([], [], [])), \
                mock.patch.object(R, "read_appstream", return_value=[]), \
                mock.patch.object(R.A, "audit", return_value=fs):
            (tmp / "sent.json").write_text(
                '{"vincent|status|cara diaz": "2026-12-15"}')
            txt = R.run_followups(D(2026, 12, 17))
            self.assertIn("Admin: she came", txt)
            self.assertIn("Still not fixed", txt)
            client.chat_postMessage.assert_called_once()
            self.assertEqual(
                client.chat_postMessage.call_args.kwargs["channel"], "DEVE")
            # next night: reply already forwarded, recheck done -> silence
            client.chat_postMessage.reset_mock()
            self.assertEqual(R.run_followups(D(2026, 12, 18)), "")
            client.chat_postMessage.assert_not_called()


if __name__ == "__main__":
    unittest.main()
