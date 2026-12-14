"""Whoever the 10:30 add could not add is ALWAYS said, even when the pass
hands over to the send tick before checking everyone (Megan 2026-12-14:
"anyone unable to be added should show up as an alert").

    python -m unittest automations.digi_docs.test_add_failures_post
"""
import inspect
import unittest
from unittest import mock

from automations.digi_docs import run as R
from automations.digi_docs import slack_post as S
from automations.shared import slack_metrics_post as smp


class ThePost(unittest.TestCase):
    def setUp(self):
        self.posts = []
        for p in (
            mock.patch.object(S, "_thread_ts", lambda _smp: "1.0"),
            mock.patch.object(S, "_mark_reported", lambda: None),
            mock.patch.object(smp, "post_reply_text_only",
                              lambda body, **kw: self.posts.append(body)),
        ):
            p.start()
            self.addCleanup(p.stop)

    def test_names_each_failure_with_the_one_instruction(self):
        ok = S.post_add_failures(
            ["Billy Garvin could not be created in OwnerVille — no email on "
             "the board. No documents have gone out to them.",
             "Ana Ruiz: TimeoutError: Locator.wait_for — not added here; the "
             "send tick will try again before their start."], dry_run=False)
        self.assertTrue(ok)
        self.assertEqual(len(self.posts), 1)
        post = self.posts[0]
        self.assertIn("couldn't add 2 to OwnerVille", post)
        self.assertIn("• Billy Garvin could not be created", post)
        self.assertIn("• Ana Ruiz:", post)
        self.assertIn("45 minutes before their start time", post)
        self.assertNotIn("/", post.splitlines()[0],
                         "a handed-over pass must not claim an N/N count")

    def test_nothing_failed_posts_nothing(self):
        self.assertFalse(S.post_add_failures([], dry_run=False))
        self.assertFalse(S.post_add_failures(["", "  "], dry_run=False))
        self.assertEqual(self.posts, [])

    def test_dry_run_posts_nothing(self):
        self.assertFalse(S.post_add_failures(["X Y: boom"], dry_run=True))
        self.assertEqual(self.posts, [])


class SameReasonOneBullet(unittest.TestCase):
    def test_two_people_one_reason_share_a_bullet(self):
        out = S.group_by_reason([
            "Ana Ruiz: TimeoutError: Locator.wait_for — not added here; the "
            "send tick will try again before their start.",
            "Bo Lee: TimeoutError: Locator.wait_for — not added here; the "
            "send tick will try again before their start.",
            "Cy Diaz: two employees match this name — add by hand.",
        ], names=["Ana Ruiz", "Bo Lee", "Cy Diaz"])
        self.assertEqual(out, [
            "Ana Ruiz, Bo Lee: TimeoutError: Locator.wait_for — not added "
            "here; the send tick will try again before their start.",
            "Cy Diaz: two employees match this name — add by hand."])

    def test_a_name_with_no_colon_after_it_is_still_found(self):
        out = S.group_by_reason([
            "Billy Garvin could not be created in OwnerVille — no email on "
            "the board. No documents have gone out to them.",
            "Jo Park could not be created in OwnerVille — no email on the "
            "board. No documents have gone out to them.",
        ], names=["Billy Garvin", "Jo Park"])
        self.assertEqual(out, [
            "Billy Garvin, Jo Park: could not be created in OwnerVille — no "
            "email on the board. No documents have gone out to them."])

    def test_changing_evidence_and_numbers_do_not_split_a_group(self):
        out = S.group_by_reason([
            "Ana Ruiz: created in OwnerVille, but the campaign picker has not "
            "caught up yet (saw 584 options). The send tick will add them.",
            "Bo Lee: created in OwnerVille, but the campaign picker has not "
            "caught up yet (saw 591 options). The send tick will add them.",
        ], names=["Ana Ruiz", "Bo Lee"])
        self.assertEqual(len(out), 1)
        self.assertTrue(out[0].startswith("Ana Ruiz, Bo Lee: created"))

    def test_a_line_with_no_person_stays_as_written(self):
        out = S.group_by_reason(["ownerville mint failed (exit 1)"],
                                names=["Ana Ruiz"])
        self.assertEqual(out, ["ownerville mint failed (exit 1)"])

    def test_the_post_uses_the_groups(self):
        posts = []
        with mock.patch.object(S, "_thread_ts", lambda _smp: "1.0"), \
                mock.patch.object(S, "_mark_reported", lambda: None), \
                mock.patch.object(smp, "post_reply_text_only",
                                  lambda body, **kw: posts.append(body)):
            S.post_add_failures(
                ["Ana Ruiz: no email on the board.",
                 "Bo Lee: no email on the board."],
                dry_run=False, names=["Ana Ruiz", "Bo Lee"])
        self.assertIn("couldn't add 2 to OwnerVille", posts[0])
        self.assertIn("• Ana Ruiz, Bo Lee: no email on the board.", posts[0])
        self.assertEqual(posts[0].count("•"), 1)


class TheHandover(unittest.TestCase):
    def test_campaign_holds_are_left_out(self):
        """They had their own one post at 6am."""
        self.assertTrue(R._is_campaign_hold(
            "Dana Reyes: no Campaign picked on the OBCL — not added to "
            "OwnerVille and no Digi Docs until it says AT&T or Spectrum"))
        self.assertTrue(R._is_campaign_hold(
            "Dana Reyes: Campaign says 'Water' on the OBCL — not added"))
        self.assertFalse(R._is_campaign_hold(
            "Dana Reyes: TimeoutError: Locator.wait_for — not added here"))

    def test_a_handed_over_pass_posts_its_failures(self):
        src = inspect.getsource(R._work)
        branch = src[src.index("if do_add and handed_over:"):
                     src.index("elif do_add:")]
        self.assertIn("slack_post.post_add_failures(", branch)
        self.assertIn("_is_campaign_hold", branch)
        self.assertNotIn("post_add_summary(", branch)


if __name__ == "__main__":
    unittest.main()
