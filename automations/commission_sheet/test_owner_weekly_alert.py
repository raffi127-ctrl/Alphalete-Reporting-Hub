"""The failure alert says, owner by owner, WHAT failed (Megan 2026-12-09)."""
import unittest
from unittest import mock

from automations.commission_sheet import owner_weekly as W


class Explain(unittest.TestCase):
    def test_reasons(self):
        self.assertIn("share the folder", W.explain(PermissionError()))
        self.assertIn("can't save", W.explain(Exception(
            "HttpError 403 ... 'reason': 'insufficientParentPermissions'")))
        self.assertIn("doesn't exist", W.explain(Exception(
            "HttpError 404 ... File not found: abc ... 'reason': 'notFound'")))
        self.assertEqual(W.explain("plain text"), "plain text")
        self.assertIn("ValueError: boom", W.explain(ValueError("boom")))


class Alert(unittest.TestCase):
    def test_groups_owners_by_reason(self):
        title, body = W.alert_lines("sync", 31, {
            "A": "reason 1", "B": "reason 1", "C": "reason 2"})
        self.assertIn("3 of 31", title)
        self.assertIn("A, B", body[0])            # biggest group first
        self.assertIn("C", body[1])

    def test_main_posts_detail_and_exits_1(self):
        def fake_sync(o, email=False):
            if o == "Bad":
                raise PermissionError()
            if o == "Late":
                W._WHY[o] = "Tableau late"
                return False
            return True
        with mock.patch.object(W, "owners", lambda only=None: ["Good", "Bad", "Late"]), \
             mock.patch.object(W, "sync", fake_sync), \
             mock.patch("automations.day_orchestrator.notify.post_alert") as post, \
             mock.patch("automations.day_orchestrator.hub_publish.write_failure_reason") as why:
            rc = W.main(["sync"])
        self.assertEqual(rc, 1)
        title, body = post.call_args[0][:2]
        self.assertIn("2 of 3", title)
        text = "\n".join(body)
        self.assertIn("Bad", text)
        self.assertIn("Tableau late", text)
        self.assertNotIn("Good", text)
        self.assertEqual(post.call_args[1]["incident"], "failure-owner_comm_sheets")
        self.assertIn("2 of 3", why.call_args[0][1])
        self.assertTrue(post.call_args[1]["needs_human"])

    def test_only_tableau_late_is_not_red(self):
        def late(o, email=False):
            W._WHY[o] = W.TABLEAU_LATE + " — the next run tries again"
            return False
        with mock.patch.object(W, "owners", lambda only=None: ["Late"]), \
             mock.patch.object(W, "sync", late), \
             mock.patch("automations.day_orchestrator.notify.post_alert") as post, \
             mock.patch("automations.day_orchestrator.hub_publish.write_failure_reason"):
            W.main(["sync"])
        self.assertFalse(post.call_args[1]["needs_human"])

    def test_clean_run_posts_nothing_and_clears_why(self):
        with mock.patch.object(W, "owners", lambda only=None: ["Good"]), \
             mock.patch.object(W, "sync", lambda o, email=False: True), \
             mock.patch("automations.day_orchestrator.notify.post_alert") as post, \
             mock.patch("automations.day_orchestrator.hub_publish.write_failure_reason") as why:
            self.assertEqual(W.main(["sync"]), 0)
        post.assert_not_called()
        self.assertEqual(why.call_args[0][1], "")


class NoDDLaterSync(unittest.TestCase):
    def test_owner_with_no_dd_is_not_a_failure_on_later_syncs(self):
        with mock.patch.object(W, "this_weeks_sheet", lambda o, s: None), \
             mock.patch.object(W, "_no_dd", lambda o, s, remember=False: True), \
             mock.patch.object(W, "build", side_effect=AssertionError("no build")):
            self.assertTrue(W.sync("Salik Mallick"))


if __name__ == "__main__":
    unittest.main()
