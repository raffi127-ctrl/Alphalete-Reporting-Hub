"""A cell nobody filled in is ONE post, not one per person.

2026-12-14: the Campaign column was blank for the whole cohort and the office
thread got 60+ posts in a minute; Slack started hiding Lucy's messages.
"""
import os
import tempfile
import unittest
from unittest import mock

from automations.digi_docs import run as R
from automations.digi_docs import slack_post as S
from automations.shared import slack_metrics_post as smp


class OnePost(unittest.TestCase):
    def setUp(self):
        self.posts = []
        path = os.path.join(tempfile.mkdtemp(), "alerted.json")
        for p in (
            mock.patch.object(S, "_alerted_today_path", lambda: path),
            mock.patch.object(S, "_thread_ts", lambda _smp: "1.0"),
            mock.patch.object(S, "_mark_reported", lambda: None),
            mock.patch.object(
                smp, "post_reply_text_only",
                lambda body, **kw: self.posts.append(body)),
        ):
            p.start()
            self.addCleanup(p.stop)

    def _go(self, n, dry=False):
        refused = []
        R._refuse_together(
            refused, [f"Person{i} Test: no Campaign picked" for i in range(n)],
            dry, what="no Campaign picked", need="pick one.")
        return refused

    def test_sixty_people_is_one_post_and_everyone_is_recorded(self):
        refused = self._go(60)
        self.assertEqual(len(refused), 60)
        self.assertEqual(len(self.posts), 1)
        self.assertIn("60 people", self.posts[0])
        self.assertIn("Person59 Test", self.posts[0])

    def test_next_tick_is_silent_and_names_only_somebody_new(self):
        self._go(3)
        self._go(3)
        self.assertEqual(len(self.posts), 1)
        self._go(4)
        self.assertEqual(len(self.posts), 2)
        self.assertIn("1 person on hold", self.posts[1])
        self.assertIn("Person3 Test", self.posts[1])
        self.assertNotIn("Person0 Test", self.posts[1])

    def test_dry_run_and_nobody_post_nothing(self):
        self._go(5, dry=True)
        self._go(0)
        self.assertEqual(self.posts, [])


if __name__ == "__main__":
    unittest.main()
