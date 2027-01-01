"""Late Tableau waits until 6 AM before it alerts, and still always alerts."""
import datetime as dt
import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from automations.shared import tableau_freshness as tf
from automations.shared import tableau_recheck as tr

DAY = dt.date(2026, 12, 30)
URL = "https://x/#/site/sci/views/ATTTRACKER2_1-D2D/ORDERLOG"
LABEL = tf._view_label(URL, "Order Log")


class Late(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.posts = []
        self.hour = 4
        for p in (
            mock.patch.object(tf, "STATE_DIR", self.tmp),
            mock.patch.object(tf, "_ct_now", lambda: dt.datetime(
                2026, 12, 30, self.hour, 2)),
            mock.patch("automations.shared.section_drop_alert.alert",
                       lambda **kw: self.posts.append(kw) or True),
            mock.patch("automations.shared.incident_thread.resolve_report",
                       lambda *a, **kw: False),
        ):
            p.start()
            self.addCleanup(p.stop)

    def pull(self, newest, report="daily_metrics"):
        f = self.tmp / "x.csv"
        f.write_text("Rep\tSale Date\nA\t%s\n" % newest, encoding="utf-16")
        return tf.check_export(f, view_url=URL, sheet="Order Log",
                               report=report, today=DAY)

    def state(self):
        return tf._load_state(LABEL, DAY)

    def test_late_at_4_is_held_and_the_email_gates_still_see_it(self):
        self.assertEqual(self.pull("12/28/2026")["verdict"], "stale")
        self.assertEqual(self.posts, [])
        self.assertTrue(self.state()["alerted"])
        self.assertEqual(tf.held_alerts(DAY)[0]["pull"],
                         {"url": URL, "sheet": "Order Log"})

    def test_caught_up_at_5_says_nothing(self):
        self.pull("12/28/2026")
        self.hour = 5
        self.pull("12/29/2026")
        self.hour = 6
        self.assertEqual(tf.post_held(DAY), 0)
        self.assertEqual(self.posts, [])

    def old_notes(self):
        """Run the 'used old numbers' step; the incidents it opened/closed."""
        with mock.patch("automations.shared.incident_thread.open_or_followup",
                        lambda **kw: self.notes.append(kw) or {"ts": "1"}):
            return tf.post_used_old(DAY)

    def recheck_pull(self, newest):
        with mock.patch.dict(tf.os.environ, {tf.RECHECK_ENV: "1"}):
            self.pull(newest)

    def as_report(self, name):
        p = mock.patch.dict(tf.os.environ, {"ALPHALETE_REPORT_ID": name})
        p.start()
        self.addCleanup(p.stop)

    def test_caught_up_but_a_report_used_old_numbers_is_named_once(self):
        self.notes = []
        self.pull("12/28/2026", "org_sales_board")
        self.hour = 5
        self.recheck_pull("12/29/2026")
        self.assertEqual(self.old_notes(), 0)        # not before 6
        self.hour = 6
        self.assertEqual(self.old_notes(), 1)
        self.assertEqual(self.old_notes(), 0)
        self.assertIn("org_sales_board", self.notes[0]["title"])
        self.assertIn("lucy rerun org_sales_board",
                      "\n".join(self.notes[0]["body"]))
        self.assertEqual(self.posts, [])

    def test_a_report_that_ran_again_on_current_numbers_is_not_named(self):
        self.notes = []
        self.pull("12/28/2026", "org_sales_board")
        self.hour = 5
        self.as_report("org_sales_board")
        self.pull("12/29/2026", "org_sales_board")
        self.hour = 6
        self.assertEqual(self.old_notes(), 0)

    def test_rerunning_it_closes_its_post(self):
        self.notes = []
        self.pull("12/28/2026", "org_sales_board")
        self.hour = 5
        self.recheck_pull("12/29/2026")
        self.hour = 6
        self.old_notes()
        self.as_report("org_sales_board")
        with mock.patch("automations.shared.incident_thread.resolve_if_open") as r:
            self.pull("12/29/2026", "org_sales_board")
        self.assertEqual(r.call_args[0][0], "old-tableau-numbers-org-sales-board")

    def test_held_posts_and_readiness_probes_are_not_named(self):
        self.notes = []
        self.pull("12/28/2026", "box_order_log")
        self.pull("12/28/2026", "day_orchestrator")
        tf.record_held("box_order_log", DAY)
        self.recheck_pull("12/29/2026")
        self.hour = 6
        self.assertEqual(self.old_notes(), 0)

    def test_one_that_updates_itself_gets_until_7(self):
        self.notes = []
        self.pull("12/28/2026", "fiber_zip_penetration")
        self.recheck_pull("12/29/2026")
        self.hour = 6
        self.assertEqual(self.old_notes(), 0)
        self.hour = 7
        self.assertEqual(tr.due(dt.datetime(2026, 12, 30, 7, 5), ""),
                         "2026-12-30 07")
        self.assertEqual(self.old_notes(), 1)

    def test_still_late_at_6_posts_once_naming_every_report(self):
        self.pull("12/28/2026")
        self.pull("12/28/2026", "churn")
        self.hour = 5
        self.assertEqual(tf.post_held(DAY), 0)
        self.hour = 6
        self.assertEqual(tf.post_held(DAY), 1)
        self.assertEqual(tf.post_held(DAY), 0)
        self.assertEqual(len(self.posts), 1)
        self.assertIn("churn", self.posts[0]["failed"][0])
        self.assertIn("daily_metrics", self.posts[0]["failed"][0])

    def test_a_late_pull_at_6_posts_right_away(self):
        self.pull("12/28/2026")
        self.hour = 6
        self.pull("12/28/2026")
        self.assertEqual(len(self.posts), 1)
        self.assertEqual(tf.held_alerts(DAY), [])

    def test_first_found_late_after_6_posts_right_away(self):
        self.hour = 9
        self.pull("12/28/2026")
        self.assertEqual(len(self.posts), 1)

    def test_a_failed_post_stays_owed(self):
        self.pull("12/28/2026")
        self.hour = 6
        with mock.patch("automations.shared.section_drop_alert.alert",
                        side_effect=RuntimeError("slack down")):
            self.assertEqual(tf.post_held(DAY), 0)
        self.assertEqual(tf.post_held(DAY), 1)

    def test_frozen_feed_waits_too_then_posts(self):
        tf.alert_frozen("B/x", "B/x", 3, DAY, "org_sales_board")
        self.assertEqual(self.posts, [])
        self.hour = 6
        self.assertEqual(tf.post_held(DAY), 1)
        self.assertEqual(len(self.posts), 1)

    def test_self_judged_source_is_held_and_released(self):
        a = ("B/x [org board days]", "B/x", dt.date(2026, 12, 27))
        tf.record_stale(*a, dt.date(2026, 12, 28), DAY, "org_sales_board",
                        section="BOX")
        self.assertEqual((self.posts, len(tf.held_alerts(DAY))), ([], 1))
        tf.record_caught_up(a[0], a[1], dt.date(2026, 12, 29), DAY)
        self.assertEqual(tf.held_alerts(DAY), [])

    def test_due_hourly_from_5_and_only_while_something_is_owed(self):
        at = lambda h: dt.datetime(2026, 12, 30, h, 3)
        self.assertEqual(tr.due(at(5), ""), "")
        self.pull("12/28/2026")
        self.assertEqual(tr.due(at(4), ""), "")
        self.assertEqual(tr.due(at(5), ""), "2026-12-30 05")
        self.assertEqual(tr.due(at(5), "2026-12-30 05"), "")
        self.assertEqual(tr.due(at(6), "2026-12-30 05"), "2026-12-30 06")

    def test_the_alert_posts_even_if_the_second_pull_hangs(self):
        self.pull("12/28/2026")
        self.hour = 6
        with mock.patch.object(tr.subprocess, "run", side_effect=
                               tr.subprocess.TimeoutExpired("x", 1)):
            self.assertEqual(tr.main([]), 0)
        self.assertEqual(len(self.posts), 1)


if __name__ == "__main__":
    unittest.main()
