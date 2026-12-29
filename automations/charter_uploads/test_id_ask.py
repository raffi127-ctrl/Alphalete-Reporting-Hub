"""A refused ID is asked for in the recruiting channel. Nothing here posts.

    python -m unittest automations.charter_uploads.test_id_ask
"""
from __future__ import annotations

import datetime as dt
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace as P
from unittest import mock

from automations.charter_uploads import config as C
from automations.charter_uploads import id_ask as A
from automations.charter_uploads import run as R

DAY = dt.date(2026, 12, 29)
CUT = "the card runs off the page"


class Slack:
    def __init__(self, fail=False):
        self.posts, self.marks, self.fail = [], [], fail

    def chat_postMessage(self, channel, text, thread_ts=None):
        if self.fail:
            raise RuntimeError("channel_not_found")
        self.posts.append((channel, thread_ts, text))
        return {"ok": True, "ts": "1.1"}

    def reactions_add(self, channel, timestamp, name):
        self.marks.append((timestamp, name))


class Base(unittest.TestCase):
    def setUp(self):
        m = mock.patch.object(C, "OUT_DIR", Path(tempfile.mkdtemp()))
        m.start()
        self.addCleanup(m.stop)

    def ask(self, cli, live=True, day=DAY):
        return A.ask("Ana Diaz", CUT, "drivers_license", day, live=live,
                     client=cli, log=lambda *a: None)


class TheWords(unittest.TestCase):
    def test_megans_wording(self):
        self.assertEqual(A.header("Ana Diaz"), "ID needed: Ana Diaz <@U0BBG374GE9>")
        self.assertEqual(A.reply(CUT, "drivers_license"),
                         'The license photo is cut off. Please get a new one '
                         'showing all four edges, MANUALLY upload it to '
                         'Charter, then tick "ID Uploaded" on the OBCL.')

    def test_every_reason_says_manually(self):
        for why in (CUT, "the crop cuts off part of the card",
                    "another document shows in the crop",
                    "the crop is not upright", "the crop reads A B, not C D"):
            self.assertIn("MANUALLY", A.reply(why))
            self.assertNotIn("crop", A.reply(why))


class OncePerPerson(Base):
    def test_header_then_reply_then_never_again(self):
        cli = Slack()
        self.assertTrue(self.ask(cli))
        self.assertTrue(self.ask(cli))
        self.assertTrue(self.ask(cli, day=DAY - dt.timedelta(days=1)))
        self.assertEqual([(c, t) for c, t, _ in cli.posts],
                         [(A.CHANNEL, None), (A.CHANNEL, "1.1")])

    def test_a_failed_post_can_be_tried_again(self):
        self.assertFalse(self.ask(Slack(fail=True)))
        self.assertFalse(A.asked("Ana Diaz", DAY))
        self.assertTrue(self.ask(Slack()))

    def test_dry_run_posts_nothing(self):
        cli = Slack()
        self.assertFalse(self.ask(cli, live=False))
        self.assertEqual(cli.posts, [])
        self.assertFalse(A.asked("Ana Diaz", DAY))

    def test_check_mark_once_when_ticked(self):
        cli = Slack()
        self.ask(cli)
        for done in (False, True, True):
            A.check_off([P(name="Ana Diaz", id_done=done)], DAY, live=True,
                        client=cli)
        self.assertEqual(cli.marks, [("1.1", "white_check_mark")])


class WhoHearsAboutIt(Base):
    def _ids(self, looks, again, posted=True):
        found = {"Ana Diaz": {"ok": False, "why": CUT, "path": "",
                              "kind": "drivers_license", "looks": looks}}
        with mock.patch("automations.charter_uploads.id_mail.todays",
                        return_value=["m"]), \
                mock.patch("automations.charter_uploads.obcl.open_week",
                           return_value=(None, [])), \
                mock.patch("automations.charter_uploads.obcl.showed",
                           return_value=[P(name="Ana Diaz", id_done=False)]), \
                mock.patch.object(R, "find_owed_ids", return_value=found), \
                mock.patch.object(R, "upload_ids", return_value=[]), \
                mock.patch.object(A, "ask", return_value=posted) as ask, \
                mock.patch.object(R.dt, "datetime", wraps=dt.datetime) as clock:
            clock.now.return_value = dt.datetime(2026, 12, 29, 15, 0)
            if again:
                return R.ids_again(DAY, live=True, log=lambda *a: None), ask
            return R.ids(DAY, live=True, log=lambda *a: None), ask

    def test_not_asked_while_lucy_still_has_looks(self):
        self._ids(1, False)[1].assert_not_called()

    def test_asked_when_the_looks_are_used_up(self):
        res, ask = self._ids(C.ID_LOOKS, False)
        ask.assert_called_once()
        self.assertEqual(res["asked"], ["Ana Diaz"])

    def test_last_tick_of_the_day_asks(self):
        self.assertTrue(R._done_looking({"looks": 1}, dt.datetime(2026, 12, 29, 19, 46)))

    def test_by_hand_fails_only_if_the_post_did_not_go(self):
        self.assertEqual(self._ids(1, True)[0], 0)
        self.assertEqual(self._ids(1, True, posted=False)[0], 1)

    def test_an_asked_id_does_not_hold_the_alert_open(self):
        with mock.patch("automations.charter_uploads.obcl.showed",
                        return_value=[P(name="Ana Diaz", id_done=False),
                                      P(name="Bo Lee", id_done=False)]), \
                mock.patch.object(R, "bg_owed", return_value=[]):
            self.assertEqual(len(R.still_owed([], DAY)), 2)
            self.ask(Slack())
            self.assertEqual(R.still_owed([], DAY), ["Bo Lee: ID"])


if __name__ == "__main__":
    unittest.main()
