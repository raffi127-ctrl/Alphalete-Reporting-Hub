"""A blank Campaign is a HEADS-UP with a deadline, not "could not send".

Megan 2026-12-14, about the 6am post: "the alert we got today before 8am said
digi docs couldn't be sent but that shouldn't be correct if we're not sending
until 45 min before their start".

    python -m unittest automations.digi_docs.test_campaign_heads_up
"""
import datetime as dt
import os
import plistlib
import tempfile
import unittest
from unittest import mock
from zoneinfo import ZoneInfo

from automations.digi_docs import config
from automations.digi_docs import run as R
from automations.digi_docs import slack_post as S
from automations.shared import slack_metrics_post as smp

CT = ZoneInfo("America/Chicago")
REPO = os.path.dirname(os.path.dirname(os.path.dirname(
    os.path.abspath(__file__))))


def _at(h, m):
    return dt.datetime(2026, 12, 14, h, m, tzinfo=CT)


class TheWords(unittest.TestCase):
    def test_before_the_add_names_the_add_as_the_deadline(self):
        head, say = R._campaign_heads_up("D2D OBCL 12.14", "", now=_at(6, 1))
        self.assertEqual(head.format(n=68, people="people"),
                         "Digi Docs — no Campaign for 68 people")
        self.assertEqual(say, "Pick AT&T or Spectrum on the OBCL by 10:30.")
        for wrong in ("could not send", "on hold"):
            self.assertNotIn(wrong, (head + say).lower())

    def test_after_the_add_the_deadline_is_their_own_send(self):
        head, say = R._campaign_heads_up("D2D OBCL 12.14", "", now=_at(11, 0))
        self.assertNotIn("10:30", head + say)
        self.assertEqual(
            say, "Pick AT&T or Spectrum on the OBCL to send their documents.")

    def test_an_office_with_no_add_pass_of_its_own(self):
        head, say = R._campaign_heads_up("D2D OBCL 12.14", "omar",
                                         now=_at(6, 1))
        self.assertNotIn("10:30", head + say)


class TheDeadlineIsTheRealAddTime(unittest.TestCase):
    def test_add_pass_time_matches_the_plist_that_fires(self):
        """It said "08:00" for months while the add ran at 11:00, then 10:30,
        because nothing read it. Now the post quotes it, so it must match."""
        path = os.path.join(REPO, "deploy", "com.alphalete.digi-docs-add.plist")
        with open(path, "rb") as fh:
            cal = plistlib.load(fh)["StartCalendarInterval"]
        cal = cal[0] if isinstance(cal, list) else cal
        self.assertEqual(f"{cal['Hour']:02d}:{cal['Minute']:02d}",
                         config.ADD_PASS_TIME)


class OnePostStillOnePost(unittest.TestCase):
    def setUp(self):
        self.posts = []
        path = os.path.join(tempfile.mkdtemp(), "alerted.json")
        for p in (
            mock.patch.object(S, "_alerted_today_path", lambda: path),
            mock.patch.object(S, "_thread_ts", lambda _smp: "1.0"),
            mock.patch.object(S, "_mark_reported", lambda: None),
            mock.patch.object(smp, "post_reply_text_only",
                              lambda body, **kw: self.posts.append(body)),
        ):
            p.start()
            self.addCleanup(p.stop)

    def _go(self, n):
        head, need = R._campaign_heads_up("D2D OBCL 12.14", "", now=_at(6, 1))
        refused = []
        R._refuse_together(
            refused, [f"Person{i} Test: no Campaign picked" for i in range(n)],
            False, what="no Campaign picked", need=need, head=head)
        return refused

    def test_sixty_eight_people_one_heads_up(self):
        self.assertEqual(len(self._go(68)), 68)
        self.assertEqual(len(self.posts), 1)
        post = self.posts[0]
        self.assertTrue(post.startswith(
            "*Digi Docs — no Campaign for 68 people*\n"
            "Pick AT&T or Spectrum on the OBCL by 10:30.\nPerson0 Test"))
        self.assertIn("Person67 Test", post)
        self.assertNotIn("What's needed", post)

    def test_the_next_tick_stays_quiet(self):
        self._go(3)
        self._go(3)
        self.assertEqual(len(self.posts), 1)


if __name__ == "__main__":
    unittest.main()
