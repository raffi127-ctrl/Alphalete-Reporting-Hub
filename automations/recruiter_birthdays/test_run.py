import datetime as dt
import unittest

from automations.recruiter_birthdays import run

HEAD = ["id", "fullName", "month", "day", "createdAt", "editedAt", "ownerToken"]


class TestBirthdays(unittest.TestCase):
    def test_parse_by_header_and_dedupe(self):
        vals = [HEAD,
                ["a", "valentina rusconi", "12", "13", "2026-12-03T10:00Z", "", "t"],
                ["b", "Valentina Rusconi", "12", "14", "2026-12-03T11:00Z", "", "t"],
                ["c", "Bad", "13", "40", "", "", ""],
                ["d", "", "1", "1", "", "", ""]]
        got = run.parse(vals)
        self.assertEqual(got, [{"name": "Valentina Rusconi", "month": 12, "day": 14}])

    def test_columns_moved(self):
        vals = [["fullName", "day", "month"], ["Ana", "7", "1"]]
        self.assertEqual(run.parse(vals), [{"name": "Ana", "month": 1, "day": 7}])

    def test_monday_greets_past_weekend(self):
        b = [{"name": "Sat", "month": 12, "day": 5}, {"name": "Mon", "month": 12, "day": 7}]
        self.assertEqual(run.due(b, dt.date(2026, 12, 4)), ([], []))      # Friday: nothing
        today, weekend = run.due(b, dt.date(2026, 12, 7))
        self.assertEqual(today, ["Mon"])
        self.assertEqual(weekend, [("Sat", dt.date(2026, 12, 5))])
        self.assertIn("sábado", run.message(today, weekend, dt.date(2026, 12, 7)))

    def test_tags_known_names_only(self):
        ids = {run._norm("Lucía Domínguez"): "U1"}
        msg = run.message(["Lucia Dominguez", "Nueva Persona"], [], dt.date(2026, 12, 3), ids)
        self.assertIn("<@U1>", msg)
        self.assertIn("Nueva Persona", msg)

    def test_ids_file_covers_sheet_spelling(self):
        ids = run.load_ids()
        self.assertEqual(ids[run._norm("Luciana Garcia")], "U0CE2CY1YH5")

    def test_feb29_non_leap(self):
        b = [{"name": "X", "month": 2, "day": 29}]
        self.assertEqual(run.due(b, dt.date(2027, 2, 28))[0], ["X"])

    def test_nobody(self):
        self.assertEqual(run.message([], [], dt.date(2026, 12, 3)), "")

    def test_mark_in_every_message(self):
        D = dt.date(2026, 12, 4)
        for args in ((["A"], []), (["A", "B"], []), ([], [("C", D)])):
            for k in range(6):
                msg = run.message(*args, D + dt.timedelta(days=k))
                self.assertTrue(run.MARK_RE.match(msg), msg)


class FakeSlack:
    def __init__(self, replies):
        self.replies, self.posts = replies, []

    def chat_postMessage(self, **kw):
        self.posts.append(kw)
        return {"channel": "D1", "ts": f"{len(self.posts)}.0"}

    def conversations_replies(self, channel, ts, limit):
        return {"messages": self.replies.get(ts, [])}


class TestLearnFromReplies(unittest.TestCase):
    def setUp(self):
        import tempfile
        from pathlib import Path
        from unittest import mock
        d = Path(tempfile.mkdtemp())
        self.p = [mock.patch.object(run, "STATE", d),
                  mock.patch.object(run, "ASKED_FILE", d / "asked.json"),
                  mock.patch.object(run, "LEARNED_FILE", d / "learned_ids.json"),
                  mock.patch.object(run, "IDS_FILE", d / "slack_ids.json")]
        for x in self.p:
            x.start()

    def tearDown(self):
        for x in self.p:
            x.stop()

    def test_id_in_reply(self):
        self.assertEqual(run.id_in_reply("U0CEMF57Z0U"), "U0CEMF57Z0U")
        self.assertEqual(run.id_in_reply("es <@U0CEMF57Z0U> gracias"), "U0CEMF57Z0U")
        self.assertEqual(run.id_in_reply("no sé"), "")

    def test_one_dm_per_name_then_learns_eves_reply(self):
        cl = FakeSlack({})
        run._flag_unmapped(cl, ["Sofía Pérez", "Ana Gil"], {})
        self.assertEqual(len(cl.posts), 2)                      # one DM each
        run._flag_unmapped(cl, ["Sofía Pérez"], {})
        self.assertEqual(len(cl.posts), 2)                      # never twice
        cl.replies = {"1.0": [{"user": "UBOT", "text": "ask"},
                              {"user": "UOTHER", "text": "U0AAAAAAAAA"},   # not Eve: ignored
                              {"user": run.EVE, "text": "U0CEMF57Z0U"}]}
        self.assertEqual(run.learn_from_replies(cl), {"Sofía Pérez": "U0CEMF57Z0U"})
        self.assertEqual(run.load_ids()[run._norm("Sofia Perez")], "U0CEMF57Z0U")
        self.assertIn("<@U0CEMF57Z0U>", cl.posts[-1]["text"])   # confirmed in thread
        self.assertEqual(cl.posts[-1]["thread_ts"], "1.0")
        self.assertEqual(run.learn_from_replies(cl), {})        # Ana: no reply yet

    def test_repo_file_wins_over_learned(self):
        run._write_json(run.LEARNED_FILE, {"Ana": "U0LEARNED00"})
        run._write_json(run.IDS_FILE, {"Ana": "U0REPO00000"})
        self.assertEqual(run.load_ids()["ana"], "U0REPO00000")


if __name__ == "__main__":
    unittest.main()
