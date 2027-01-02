import json
import pathlib
import sqlite3
import tempfile
import time
import unittest
from unittest import mock

from automations.lucy_screens import replies as R

NOW = 1798657200.0      # 2026-12-30


def row(text, **k):
    return {**{"kind": "text", "where": "A Players", "icd": "Pat Doe", "who": "", "ts": NOW - 60,
               "text": text}, **k}


def have(*rows, at=NOW):
    return {"texts": {"at": at, "tried": at, "rows": list(rows)}}


def setUpModule():
    p = mock.patch.object(R, "REVIEWED", 0)      # these tests live before it
    p.start()
    unittest.addModuleCleanup(p.stop)


class Sorting(unittest.TestCase):
    def test_complaints_and_thanks(self):
        for t in ("Lucy hasn't updated", "Is Lucy down", "That's not true Lucy", "lucy so slow thank god", "Lucy trippin",
                  "Lucy ain\u2019t post my line", "lucy didn't post it"):
            self.assertEqual(R.group_of(t), "fix", t)
        for t in ("Thank you Lucy", "Tell them Lucy", "Lucy is working just fine"):
            self.assertEqual(R.group_of(t), "love", t)
        self.assertEqual(R.group_of("Rehashing Lucy"), "talk")

    def test_tidy(self):
        self.assertEqual(R.tidy("<@U1> Tell them Lucy :smiling_imp: &amp; go"), "Tell them Lucy 😈 & go")
        self.assertNotIn("555", R.tidy("lucy call me 214-555-0100"))
        self.assertNotIn("5550100", R.tidy("lucy call +12145550100"))
        self.assertEqual(R.tidy("Lucy pushing to 9:00 at 12:30:45"), "Lucy pushing to 9:00 at 12:30:45")


class Offices(unittest.TestCase):
    A = ("Ann", {"group": "A Players", "require_handles": ["+12145550101"]})
    B = ("Bo", {"group": "A Players", "chat_guid": "x;+;chat22222222"})

    def test_same_name_groups_are_told_apart(self):
        self.assertEqual(R.group_owner("x;+;chat11111111", "A Players", ["2145550101"], [self.A, self.B]), "Ann")
        self.assertEqual(R.group_owner("x;+;chat22222222", "Renamed", [], [self.A, self.B]), "Bo")

    def test_unknown_or_shared_group_is_left_out(self):
        self.assertEqual(R.group_owner("g", "Admin Staff", [], [self.A, self.B]), "")
        two = [("Ann", {"group": "A Players"}), ("Bo", {"group": "A Players"})]
        self.assertEqual(R.group_owner("g", "A Players", [], two), "")

    def test_phone_numbers_never_leave(self):
        got = {"messages": [{"phone": "+12145550101", "guid": "g1", "ts": NOW, "text": "lucy down?"}],
               "groups": {"g1": {"name": "A Players", "handles": ["+12145550101"]}}}
        out = R.place_texts(got, [self.A], {"2145550101": "Kim"})
        self.assertEqual((out[0]["who"], out[0]["icd"]), ("Kim", "Ann"))
        self.assertNotIn("0101", json.dumps(out))


class Collect(unittest.TestCase):
    def run_it(self, now, *sources):
        return R.collect(now, sources)

    def test_failure_keeps_the_last_good_read(self):
        def bad(now, since):
            raise RuntimeError("x")
        with tempfile.TemporaryDirectory() as d, mock.patch.object(R, "CACHE", pathlib.Path(d) / "c.json"):
            self.run_it(NOW, ("Slack", 900, lambda n, s: ([row("a")], n)))
            got = self.run_it(NOW + 1000, ("Slack", 900, bad))["Slack"]
            self.assertEqual((got["at"], len(got["rows"])), (NOW, 1))
            again = self.run_it(NOW + 2000, ("Slack", 900, lambda n, s: ([row("b", ts=NOW + 5)], n)))["Slack"]
            self.assertEqual(len(again["rows"]), 2)
            later = self.run_it(NOW + 9 * 86400, ("Slack", 900, lambda n, s: ([], n)))["Slack"]
            self.assertEqual(later["rows"], [])


class Page(unittest.TestCase):
    def test_all_in_full_with_who_office_and_place(self):
        words = "Lucy is wrong " + "word " * 50 + "end"
        h = R.page(have(row(words, who="kim lee"), row("thank you Lucy <b>")), NOW)
        self.assertIn(words, h)
        self.assertIn("<b>Kim Lee</b>", h)
        self.assertIn("Pat Doe\u2019s office", h)
        self.assertIn("Lucy &lt;b&gt;", h)

    def test_an_answered_complaint_needs_no_look(self):
        for answered, spot in ((True, "Just Talking"), (False, "Needs a Look")):
            h = R.page(have(row("the name is wrong", kind="email", answered=answered)), NOW)
            self.assertIn(spot + "</span><b>1</b>", h)

    def test_essays_and_old_ones_stay_off(self):
        h = R.page(have(row("lucy " + "x" * 400), row("old lucy", ts=NOW - 8 * 86400)), NOW)
        self.assertNotIn("xxx", h)
        self.assertNotIn("old lucy", h)

    def test_says_so_when_it_cannot_read(self):
        self.assertIn("read the replies right now", R.page({}, NOW))
        self.assertIn("texts not read since", R.page(have(row("hi lucy"), at=NOW - 7200), NOW))


class Slack(unittest.TestCase):
    def test_only_threads_under_lucys_own_posts(self):
        post = {"text": "x", "reply_count": 1, "latest_reply": str(NOW), "reply_users": ["U_REP"]}
        opened = []

        class C:
            def auth_test(self):
                return {"user_id": "U_LUCY"}

            def conversations_history(self, **k):
                return {"messages": [{**post, "ts": "1", "user": "U_LUCY"},
                                     {**post, "ts": "2", "user": "U_OTHER", "bot_id": "B2"}]}

            def conversations_replies(self, ts, **k):
                opened.append(ts)
                return {"messages": [{}, {"user": "U_REP", "ts": str(NOW), "text": "nope"}]}

            def users_info(self, **k):
                return {"user": {"real_name": "Kim"}}

            def conversations_info(self, **k):
                return {"channel": {"name": "sales"}}

        from automations.icd_alerts import offices, post as P
        from automations.shared import slack_metrics_post as smp
        with mock.patch.object(smp, "_client", return_value=C()), mock.patch.object(R, "THREAD_GAP", 0), \
                mock.patch.object(P, "approved_channels", return_value={"a": [mock.Mock(id="C1")]}), \
                mock.patch.object(offices, "is_enrolled", return_value=True), \
                mock.patch.object(offices, "get", return_value=mock.Mock(owner="Pat Doe")):
            rows, _ = R.read_slack(NOW, NOW - 86400)
        self.assertEqual(opened, ["1"])
        self.assertEqual([(x["who"], x["where"], x["text"]) for x in rows], [("Kim", "#sales", "nope")])


class Clearing(unittest.TestCase):
    def test_reviewed_complaints_are_gone_and_later_ones_show(self):
        with mock.patch.object(R, "REVIEWED", NOW - 100), mock.patch.object(R, "_cleared", set):
            page = R.page(have(row("Is Lucy down", ts=NOW - 200), row("Lucy so slow")), NOW)
        self.assertNotIn("Is Lucy down", page)
        self.assertIn("Lucy so slow", page)

    def test_clears_what_was_there_and_nothing_newer(self):
        with tempfile.TemporaryDirectory() as d, \
                mock.patch.object(R, "CACHE", pathlib.Path(d) / "c.json"), \
                mock.patch.object(R, "CLEARED", pathlib.Path(d) / "x" / "done.json"):
            old, love = row("Is Lucy down"), row("thank you Lucy", ts=NOW - 50)
            R.CACHE.write_text(json.dumps(have(old, love)))
            self.assertEqual(R.clear(NOW), 1)
            self.assertEqual(R.clear(NOW), 0)
            page = R.page(have(old, love), NOW)
            self.assertNotIn("Is Lucy down", page)
            self.assertIn("All clear", page)
            self.assertIn("thank you Lucy", page)
            # same minute, another office: never seen, so it shows
            self.assertIn("Lucy so slow", R.page(have(old, row("Lucy so slow", where="B")), NOW))


class Reader(unittest.TestCase):
    def test_only_group_lines_naming_lucy(self):
        import importlib.util
        p = R.REPO / "deploy" / "sales_text_read_chat.py"
        spec = importlib.util.spec_from_file_location("reader", p)
        reader = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(reader)
        with tempfile.TemporaryDirectory() as d:
            db, out = pathlib.Path(d) / "chat.db", pathlib.Path(d) / "m.json"
            c = sqlite3.connect(str(db))
            c.executescript("""create table message(date,text,attributedBody,is_from_me,associated_message_type,handle_id);
                create table chat(guid,display_name,style); create table handle(id);
                create table chat_message_join(message_id,chat_id); create table chat_handle_join(chat_id,handle_id);
                insert into chat values('g;group','Crew',43),('g;one','',45);
                insert into handle values('+12145550101'); insert into chat_handle_join values(1,1);""")
            t = int((time.time() - 978307200 - 60) * 1e9)
            blob = b"..NSString\x01\x94\x84\x01+\x09Lucy down\x86"
            for i, (text, b, chat, mine) in enumerate((("lucy hi", None, 1, 0), (None, blob, 1, 0), ("no name", None, 1, 0),
                                                       ("lucy private", None, 2, 0), ("lucy mine", None, 1, 1)), 1):
                c.execute("insert into message values(?,?,?,?,0,1)", (t, text, b, mine))
                c.execute("insert into chat_message_join values(?,?)", (i, chat))
            c.commit()
            c.close()
            with mock.patch.object(reader, "DB", str(db)), mock.patch.object(reader, "MENTIONS_OUT", str(out)):
                reader.dump_mentions()
            got = json.loads(out.read_text())
            self.assertEqual([m["text"] for m in got["messages"]], ["lucy hi", "Lucy down"])
            self.assertEqual(got["groups"]["g;group"]["handles"], ["+12145550101"])
            self.assertEqual(out.stat().st_mode & 0o777, 0o600)


if __name__ == "__main__":
    unittest.main()
