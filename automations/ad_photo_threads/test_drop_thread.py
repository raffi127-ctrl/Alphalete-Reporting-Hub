"""Eve 12/8 (Tre): the typo thread folds into the real ad and comes out."""
import unittest
from unittest import mock

from automations.ad_photo_threads import config, post
from automations.ad_photo_threads.titles import TitleBook, norm

ME = "ULUCY"


class FakeClient:
    def __init__(self, msgs):
        self.msgs = msgs
        self.deleted, self.files = [], []

    def auth_test(self):
        return {"user_id": ME}

    def conversations_replies(self, channel, ts, limit=200, cursor=None):
        return {"messages": list(self.msgs)}

    def chat_delete(self, channel, ts):
        self.deleted.append(ts)

    def files_delete(self, file):
        self.files.append(file)


class TreAliasTests(unittest.TestCase):
    def test_accoutn_typo_goes_to_customer_account_representative(self):
        aliases = config.office("tre")["title_aliases"]
        book = TitleBook(["Customer Account Representative"] * 3
                         + ["Customer Accoutn Representative, Houston tx"],
                         aliases=aliases)
        want = norm("Customer Account Representative")
        self.assertEqual(book.resolve("Customer Accoutn Representative, Houston tx"), want)
        self.assertEqual(book.resolve("Customer Accoutn rep, Houston tx"), want)


    def test_cityless_sales_associate_goes_to_houston(self):
        book = TitleBook(["AT&T Sales Associate, Houston Tx", "AT&T Sales Associate \u2013 Spring TX"],
                         aliases=config.office("tre")["title_aliases"])
        self.assertEqual(book.resolve("AT&T Sales Associate"),
                         norm("AT&T Sales Associate, Houston Tx"))
        self.assertEqual(book.resolve("AT&T Sales Associate \u2013 Spring TX"),
                         norm("AT&T Sales Associate \u2013 Spring TX"))


class DropThreadTests(unittest.TestCase):
    def _run(self, msgs, state):
        cl = FakeClient(msgs)
        saved = {}
        with mock.patch.object(post, "_load_state", return_value=state), \
             mock.patch.object(post, "_save_state", side_effect=saved.update):
            got = post.drop_thread("C1", "100.1", cl=cl)
        return got, cl, saved

    def test_lucys_thread_is_deleted_and_forgotten(self):
        msgs = [{"ts": "100.1", "user": ME},
                {"ts": "100.2", "user": ME, "files": [{"id": "F1"}]},
                {"ts": "100.3", "user": ME}]
        state = {"C1": {"weeks": {"forever": {
            "typo": {"thread_ts": "100.1"}, "real": {"thread_ts": "200.1"}}}}}
        got, cl, saved = self._run(msgs, state)
        self.assertEqual(cl.deleted, ["100.2", "100.3", "100.1"])   # header last
        self.assertEqual(cl.files, ["F1"])
        self.assertEqual(got["forgotten"], 1)
        self.assertEqual(list(saved["C1"]["weeks"]["forever"]), ["real"])

    def test_a_persons_reply_keeps_the_whole_thread(self):
        msgs = [{"ts": "100.1", "user": ME}, {"ts": "100.2", "user": "UCAMILA"}]
        state = {"C1": {"weeks": {"forever": {"typo": {"thread_ts": "100.1"}}}}}
        got, cl, saved = self._run(msgs, state)
        self.assertEqual(got["kept_touched"], 1)
        self.assertEqual(cl.deleted, [])
        self.assertEqual(saved, {})


if __name__ == "__main__":
    unittest.main()
