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
    def setUp(self):                          # never write a real delivery record
        p = mock.patch.object(W, "_record_delivery")
        p.start()
        self.addCleanup(p.stop)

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

    def _net(self, downs):
        n = {"Gone": 0}

        class ServerNotFoundError(Exception):
            pass

        def fake_build(o):
            if o == "Gone":
                n["Gone"] += 1
                if n["Gone"] <= downs:
                    raise ServerNotFoundError("Unable to find the server")
            return True
        with mock.patch.object(W, "owners", lambda only=None: ["Good", "Gone"]), \
             mock.patch.object(W, "build", fake_build), \
             mock.patch.object(W.time, "sleep") as slept, \
             mock.patch("automations.day_orchestrator.notify.post_alert") as post, \
             mock.patch("automations.day_orchestrator.hub_publish.write_failure_reason"):
            rc = W.main(["build"])
        return rc, n["Gone"], slept.call_count, post.called

    def test_internet_blip_is_done_again_and_not_alerted(self):
        self.assertEqual(self._net(1), (0, 2, 1, False))

    def test_internet_still_down_alerts(self):
        self.assertEqual(self._net(99), (1, 3, 2, True))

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


class DeliveryRecord(unittest.TestCase):
    """A clean, fully emailed sync closes its own alert (2026-12-30)."""

    def record(self, mode="sync", why=None, sent=("A", "B"), no_dd=(), **kw):
        sunday = W.last_sunday()
        state = {f"{o}|{sunday.isoformat()}": "x" for o in sent}
        with mock.patch("automations.commission_sheet.owner_email._sent", lambda: state), \
             mock.patch.object(W, "_no_dd", lambda o, s, remember=False: o in no_dd), \
             mock.patch("automations.shared.run_manifest.write_manifest") as wm:
            W._record_delivery(mode, ["A", "B"], why or {}, **kw)
        return wm

    def test_all_synced_and_emailed_is_delivered(self):
        k = self.record().call_args[1]
        self.assertEqual(k["failed"], [])
        self.assertTrue(k["alert"])           # this is what closes the ticket

    def test_unsent_email_is_not_delivered_and_does_not_page(self):
        k = self.record(sent=("A",)).call_args[1]
        self.assertEqual(k["failed"], ["B (email not sent yet)"])
        self.assertEqual(k["succeeded"], ["A"])
        self.assertFalse(k["alert"])

    def test_no_dd_owner_is_not_owed_an_email(self):
        self.assertEqual(self.record(sent=("A",), no_dd=("B",)).call_args[1]["failed"], [])

    def test_failed_owner_replaces_an_earlier_clean_record(self):
        k = self.record(why={"B": "boom"}).call_args[1]
        self.assertEqual(k["failed"], ["B"])
        self.assertFalse(k["alert"])

    def test_failed_build_is_recorded(self):
        self.assertEqual(self.record("build", why={"B": "late"}).call_args[1]["failed"], ["B"])

    def test_clean_build_and_one_owner_run_record_nothing(self):
        self.record("build").assert_not_called()
        self.record(one_owner=True).assert_not_called()

    def test_a_broken_record_never_sinks_the_run(self):
        with mock.patch.object(W, "not_emailed", side_effect=OSError("x")):
            W._record_delivery("sync", ["A"], {})


class NoDDLaterSync(unittest.TestCase):
    def test_owner_with_no_dd_is_not_a_failure_on_later_syncs(self):
        with mock.patch.object(W, "this_weeks_sheet", lambda o, s: None), \
             mock.patch.object(W, "_no_dd", lambda o, s, remember=False: True), \
             mock.patch.object(W, "build", side_effect=AssertionError("no build")):
            self.assertTrue(W.sync("Salik Mallick"))


if __name__ == "__main__":
    unittest.main()
