"""Raf's Sales Today page: only his Mac, only true numbers, no pile-ups."""
import datetime as dt
import json
import pathlib
import tempfile
import unittest
from unittest import mock

from automations.icd_alerts import office_jobs, sales_screen as S
from automations.lucy_screens import feeds, raf_screen as R

NOON = dt.datetime(2027, 1, 5, 12, 0).timestamp()
JOB = {"day": "2027-01-05", "at": NOON, "got": {"A Person": 3, "B Person": 1}}


class OnTheMac(unittest.TestCase):
    def setUp(self):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        f = pathlib.Path(d.name) / "s"
        for name, value in (("FOLDER", f), ("DATA", f / "sales.json"), ("PAGE", f / "sales.html")):
            p = mock.patch.object(S, name, value)
            p.start(), self.addCleanup(p.stop)
        for name in ("_build", "_running"):
            p = mock.patch.object(S, name, return_value=True)
            p.start(), self.addCleanup(p.stop)
        p = mock.patch.object(S.sys, "platform", "darwin")
        p.start(), self.addCleanup(p.stop)

    def test_every_other_office_shows_nothing(self):
        self.assertEqual(S.receive(JOB, "carlos")["status"], "error")
        self.assertFalse(S.FOLDER.exists())
        self.assertFalse(S.tick())

    def test_the_job_reaches_it_and_the_page_has_the_numbers(self):
        with mock.patch.object(S.time, "time", return_value=NOON + 60):
            res = office_jobs.work({"kind": "chrome_state", "mode": "live",
                                    "payload": {"sales_screen": JOB}}, "raf")
        self.assertEqual((res["status"], res["showing"]), ("ok", True))
        got = S.PAGE.read_text(encoding="utf-8")
        for words in ("A Person", "<b>4</b>", "as of 12:00"):
            self.assertIn(words, got)

    def test_an_older_job_never_replaces_newer_numbers(self):
        S.receive(JOB, "raf")
        S.receive(dict(JOB, at=NOON - 600, got={"A Person": 1}), "raf")
        self.assertEqual(json.loads(S.DATA.read_text())["got"], JOB["got"])

    def test_yesterdays_numbers_are_never_shown_as_today(self):
        got = S.page(JOB, NOON + 86400)
        self.assertNotIn("A Person", got)
        self.assertIn("Waiting for today", got)

    def test_old_numbers_say_so(self):
        self.assertNotIn("read newer", S.page(JOB, NOON + 3700))
        self.assertIn("read newer", S.page(JOB, NOON + S.LATE + 60))

    def test_off_takes_it_down(self):
        S.receive(JOB, "raf")
        with mock.patch.object(S, "_close") as closed:
            S.receive({"off": True}, "raf")
        closed.assert_called_once()
        self.assertFalse(S.tick())


class FromLucy3(unittest.TestCase):
    def _send(self, now, got, answered=True, day="2027-01-05"):
        with mock.patch.object(feeds, "sales", return_value={"day": day, "at": now, "got": got}), \
                mock.patch.object(R, "_answered", return_value=answered), \
                mock.patch.object(R, "_queue", return_value="job") as q:
            return R.send(now), q

    def setUp(self):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        p = mock.patch.object(R, "SENT", pathlib.Path(d.name) / "x" / "sent.json")
        p.start(), self.addCleanup(p.stop)

    def test_changes_every_10_minutes_otherwise_hourly(self):
        self.assertTrue(self._send(NOON, {"A": 1})[0])
        self.assertFalse(self._send(NOON + 300, {"A": 2})[0])
        self.assertTrue(self._send(NOON + 660, {"A": 2})[0])
        self.assertFalse(self._send(NOON + 1400, {"A": 2})[0])
        self.assertTrue(self._send(NOON + 660 + 3600, {"A": 2})[0])

    def test_does_not_pile_up_while_his_mac_is_off(self):
        self._send(NOON, {"A": 1})
        self.assertFalse(self._send(NOON + 700, {"A": 2}, answered=False)[0])
        self.assertTrue(self._send(NOON + R.UNANSWERED + 1, {"A": 2}, answered=False)[0])

    def test_unread_sales_and_night_send_nothing(self):
        self.assertFalse(R.due(None, {}, NOON))
        self.assertFalse(R.due({"day": "2027-01-05", "got": {}}, {}, dt.datetime(2027, 1, 5, 23).timestamp()))


if __name__ == "__main__":
    unittest.main()
