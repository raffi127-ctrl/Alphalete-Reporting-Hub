"""One "Tableau is down" post, and nothing lost by it (Megan 2026-12-31)."""
import datetime as dt
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from automations.shared import incident_thread as inc
from automations.shared import tableau_outage as to

T0 = dt.datetime(2026, 12, 15, 3, 30)
CONFIG = {"nds_metrics": {"source_type": "tableau", "display_name": "NDS Metrics"},
          "b2b_metrics": {"source_type": "tableau", "display_name": "B2B Metrics"},
          "nds_churn": {"source_type": "local",
                        "data_sources": ["tableau:tracker_nds"]},
          "ad_sales_board": {"source_type": "appstream"}}


def at(minutes):
    return T0 + dt.timedelta(minutes=minutes)


def pull(minutes, report, view, ok=False):
    return {"ts": at(minutes).isoformat(), "at": at(minutes), "ok": ok,
            "report": report, "view": view, "kind": "crosstab"}


DOWN = [pull(0, "warmup", "v0", ok=True)] + [
    pull(5 + 3 * i, ("org_sales_board", "nds_metrics")[i % 2], "v%d" % (i % 4))
    for i in range(8)]


class LooksDownTests(unittest.TestCase):
    def test_several_reports_failing_with_nothing_good(self):
        self.assertEqual(to.looks_down(DOWN, at(30)), at(5))

    def test_one_broken_report_is_not_an_outage(self):
        p = [pull(3 * i, "org_sales_board", "v%d" % i) for i in range(12)]
        self.assertIsNone(to.looks_down(p, at(34)))

    def test_two_deleted_views_are_not_an_outage(self):
        p = [pull(5 * i, "ab"[i // 3], "v%d" % (i // 3)) for i in range(6)]
        self.assertIsNone(to.looks_down(p, at(26)))

    def test_one_good_pull_in_between_says_no(self):
        p = DOWN + [pull(27, "x", "v9", ok=True), pull(29, "x", "v1")]
        self.assertIsNone(to.looks_down(p, at(30)))

    def test_a_short_bad_patch_is_not_an_outage(self):
        p = [pull(i, "abc"[i % 3], "v%d" % (i % 4)) for i in range(14)]
        self.assertIsNone(to.looks_down(p, at(14)))

    def test_old_failures_say_nothing_about_now(self):
        self.assertIsNone(to.looks_down(DOWN, at(120)))

    def test_replay_finds_one_outage_with_its_end(self):
        p = DOWN + [pull(300, "x", "v1", ok=True), pull(302, "y", "v2", ok=True)]
        self.assertEqual(to.replay(p), [(at(26), at(5), at(302))])


class Base(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.pulls = list(DOWN)
        self.client = mock.Mock()
        self.opened = mock.Mock(return_value={"ts": "1.1", "new": True})
        cfg = mock.Mock(raw={"reports": CONFIG})
        for p in (
                mock.patch.object(to, "STATE", Path(tmp.name) / "s.jsonl"),
                mock.patch.object(to, "_pulls", lambda now, days=2: [
                    r for r in self.pulls if r["at"] <= now]),
                mock.patch.object(to, "_machine", return_value="Lucy 1"),
                mock.patch("automations.day_orchestrator.registry.load_config",
                           return_value=cfg),
                mock.patch("automations.shared.tableau_ledger._caller_report",
                           return_value="day_orchestrator"),
                mock.patch.object(inc, "open_or_followup", self.opened),
                mock.patch.object(inc, "_client", return_value=self.client),
                mock.patch.object(inc, "_post", side_effect=["2.1", "2.2"]),
                mock.patch.object(inc, "find_live",
                                  return_value={"ts": "1.1"})):
            p.start()
            self.addCleanup(p.stop)

    def keys(self):
        return [c.kwargs["key"] for c in self.opened.call_args_list]


class FoldTests(Base):
    def test_a_tableau_failure_is_named_in_the_one_post(self):
        got = to.fold("failure-nds_metrics", now=at(30))
        self.assertTrue(got["paused"])
        self.assertEqual(self.keys(), [to.KEY])
        self.assertIn("(1):* NDS Metrics", inc._post.call_args.args[2])

    def test_the_next_one_edits_that_same_line(self):
        to.fold("failure-nds_metrics", now=at(30))
        to.fold("standalone-b2b_metrics", now=at(31))    # never pulled at all
        self.assertEqual(self.keys(), [to.KEY])
        self.assertEqual(inc._post.call_count, 1)
        self.assertIn("B2B Metrics, NDS Metrics",
                      self.client.chat_update.call_args.kwargs["text"])

    def test_a_local_report_that_waits_on_tableau_counts(self):
        self.assertTrue(to.fold("failure-nds_churn", now=at(30)))

    def test_what_still_alerts_by_itself(self):
        for key, kw in (("failure-ad_sales_board", {}),
                        ("finding-nds_metrics", {}),
                        ("board-autosend-org-2026-12-15", {}),
                        ("drop-tableau-stale-orderlog", {}),
                        ("failure-nds_metrics", {"needs_human": True})):
            self.assertIsNone(to.fold(key, now=at(30), **kw), key)

    def test_a_report_whose_own_pulls_work_still_alerts(self):
        self.pulls += [pull(28, "b2b_metrics", "v1", ok=True),]
        to.fold("failure-nds_metrics", now=at(27))
        self.assertIsNone(to.fold("failure-b2b_metrics", now=at(30)))

    def test_no_outage_no_folding(self):
        self.pulls = [pull(0, "nds_metrics", "v1")]
        self.assertIsNone(to.fold("failure-nds_metrics", now=at(5)))
        self.assertEqual(self.keys(), [])

    def test_slack_trouble_means_the_normal_alert(self):
        self.opened.return_value = None
        self.assertIsNone(to.fold("failure-nds_metrics", now=at(30)))

    def test_thread_already_closed_means_the_normal_alert(self):
        inc.find_live.return_value = None
        self.assertIsNone(to.fold("failure-nds_metrics", now=at(30)))


class BackTests(Base):
    def setUp(self):
        super().setUp()
        for target, name, val in (
                ("automations.shared.incident_thread", "ensure_closed", True),
                ("automations.day_orchestrator.hub_publish", "ran_ok_today",
                 False)):
            p = mock.patch("%s.%s" % (target, name), return_value=val)
            setattr(self, name, p.start())
            self.addCleanup(p.stop)
        to.tick(at(30))
        to.fold("failure-nds_metrics", now=at(31))
        to.fold("failure-b2b_metrics", now=at(32))

    def recover(self):
        self.pulls += [pull(200, "x", "v1", ok=True), pull(201, "y", "v2", ok=True)]

    def test_one_good_pull_does_not_close_it(self):
        self.pulls += [pull(200, "x", "v1", ok=True)]
        self.assertEqual(to.tick(at(202)), "down")
        self.ensure_closed.assert_not_called()

    def test_closes_then_lists_only_what_has_not_run(self):
        self.recover()
        self.ran_ok_today.side_effect = lambda rid, **k: rid == "b2b_metrics"
        to.tick(at(202))
        self.assertEqual(self.ensure_closed.call_count, 1)
        self.assertEqual(self.keys(), [to.KEY])
        for m in (295, 305):
            to.tick(at(m))
        self.assertEqual(self.keys(), [to.KEY, to.LEFT_KEY])
        body = "\n".join(self.opened.call_args.kwargs["body"])
        self.assertIn("lucy rerun nds_metrics", body)
        self.assertNotIn("b2b_metrics", body)

    def test_everything_ran_so_it_says_nothing(self):
        self.recover()
        self.ran_ok_today.return_value = True
        to.tick(at(202))
        to.tick(at(300))
        self.assertEqual(self.keys(), [to.KEY])

    def test_failures_after_it_is_back_alert_normally(self):
        self.recover()
        self.assertIsNone(to.fold("failure-nds_metrics", now=at(205)))

    def test_a_close_slack_refused_is_tried_again(self):
        self.recover()
        self.ensure_closed.return_value = False
        to.tick(at(202))
        self.ensure_closed.return_value = True
        to.tick(at(212))
        self.assertEqual(self.ensure_closed.call_count, 2)


if __name__ == "__main__":
    unittest.main()
