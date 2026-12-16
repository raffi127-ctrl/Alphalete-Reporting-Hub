"""The delivery records added 2026-12-16 for the five reports whose clean runs
could never close their own tickets ("ran clean, but nothing can confirm it
DELIVERED").

Each one now writes today's run-manifest, and delivery_check reads it. These
tests pin both halves: what each report writes, and the verdict that comes
back. Nothing here reaches Slack: the channel calls are replaced and the
manifests go to a temp folder.

    python -m unittest automations.shared.test_delivery_records
"""
from __future__ import annotations

import datetime as dt
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from automations.shared import delivery_check as dc
from automations.shared import run_manifest


class _Base(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        for target, value in (
                ("automations.shared.run_manifest.MANIFEST_DIR",
                 Path(self._tmp.name)),
                ("automations.shared.section_drop_alert.alert", mock.Mock()),
                ("automations.shared.section_drop_alert.resolved", mock.Mock())):
            p = mock.patch(target, value)
            p.start()
            self.addCleanup(p.stop)
        from automations.shared import section_drop_alert as sda
        self.alert, self.resolved = sda.alert, sda.resolved
        self.today = dt.date.today()

    def verdict(self, rid):
        got = dc._from_manifest(rid, self.today)
        return got[0] if got else dc.UNKNOWN


class CaptainshipPenetration(_Base):
    def test_clean_run_delivers_and_closes(self):
        from automations.captainship_penetration import run as R
        R._record(["wayne", "starr"], [], scoped=False)
        self.assertEqual(self.verdict("captainship_penetration"), dc.DELIVERED)
        self.resolved.assert_called_once()
        self.alert.assert_not_called()

    def test_failed_captain_is_not_delivered_and_does_not_ping(self):
        from automations.captainship_penetration import run as R
        R._record(["wayne"], ["starr"], scoped=False)
        self.assertEqual(self.verdict("captainship_penetration"),
                         dc.NOT_DELIVERED)
        m = run_manifest.read_manifest("captainship_penetration")
        self.assertEqual(m["retry_args"], ["--only", "starr"])
        self.alert.assert_not_called()

    def test_scoped_retry_of_the_failed_captain_closes_the_day(self):
        from automations.captainship_penetration import run as R
        R._record(["wayne"], ["starr"], scoped=False)
        R._record(["starr"], [], scoped=True)
        self.assertEqual(self.verdict("captainship_penetration"), dc.DELIVERED)

    def test_scoped_run_of_one_captain_keeps_another_miss_open(self):
        from automations.captainship_penetration import run as R
        R._record([], ["wayne", "starr"], scoped=False)
        R._record(["wayne"], [], scoped=True)
        m = run_manifest.read_manifest("captainship_penetration")
        self.assertEqual(m["failed"], ["starr"])
        self.assertEqual(self.verdict("captainship_penetration"),
                         dc.NOT_DELIVERED)


class BoxDailyCalvin(_Base):
    def test_owner_missing_from_tracker_is_not_a_delivery(self):
        from automations.alphalete_org_report import opt_box_daily as B
        B._record({"week": dt.date(2026, 12, 13), "written": [],
                   "missing": ["Calvin Ribera"], "failed": []})
        self.assertEqual(self.verdict("box_daily_calvin"), dc.NOT_DELIVERED)
        m = run_manifest.read_manifest("box_daily_calvin")
        self.assertIn("not in SCI's BOX tracker", m["failed"][0])
        self.alert.assert_not_called()      # a repeating fact, not a new ping

    def test_written_tab_is_a_delivery(self):
        from automations.alphalete_org_report import opt_box_daily as B
        B._record({"week": dt.date(2026, 12, 13), "written": ["Calvin Ribera"],
                   "missing": [], "failed": []})
        self.assertEqual(self.verdict("box_daily_calvin"), dc.DELIVERED)

    def test_run_that_never_read_the_week_records_nothing(self):
        from automations.alphalete_org_report import opt_box_daily as B
        B._record({"week": None, "written": [], "missing": [], "failed": []})
        self.assertIsNone(run_manifest.read_manifest("box_daily_calvin"))

    def test_run_fills_the_outcome(self):
        from automations.alphalete_org_report import opt_box_daily as B
        week = dt.date(2026, 12, 13)
        with mock.patch.object(B, "_read", return_value=[]), \
                mock.patch.object(B, "parse_sales",
                                  return_value=({"someone else": 5}, week)), \
                mock.patch.object(B, "parse_metrics", return_value=({}, {})), \
                mock.patch.object(B.rfill, "_client", return_value=None):
            out: dict = {}
            rc = B.run(dry_run=True, from_sales="s.csv", from_metrics="m.csv",
                       logfn=lambda *_: None, outcome=out)
        self.assertEqual(rc, 0)
        self.assertEqual(out["week"], week)
        self.assertEqual(out["missing"], ["Calvin Ribera"])
        self.assertEqual(out["written"], [])


class DueDiligenceHarvest(_Base):
    def test_complete_cache_delivers(self):
        from automations.due_diligence import run as R
        R._record_harvest({"complete": True, "gaps": []})
        self.assertEqual(self.verdict("due_diligence_harvest"), dc.DELIVERED)
        self.resolved.assert_called_once()

    def test_incomplete_cache_names_the_gaps(self):
        from automations.due_diligence import run as R
        R._record_harvest({"complete": False, "gaps": ["week 3 crosstab"]})
        self.assertEqual(self.verdict("due_diligence_harvest"),
                         dc.NOT_DELIVERED)
        m = run_manifest.read_manifest("due_diligence_harvest")
        self.assertEqual(m["failed"], ["week 3 crosstab"])
        self.alert.assert_not_called()


class NewStartReminder(_Base):
    POSTED = {"slack": "POSTED to C123 (ts 1.2)", "imessage": "off", "errors": []}

    def test_posted_reminder_delivers_under_both_ids(self):
        from automations.new_start_followup import run as R
        R._record_reminder(dict(self.POSTED))
        for rid in ("new_start_followup", "new_start_daily_reminder"):
            self.assertEqual(self.verdict(rid), dc.DELIVERED, rid)

    def test_failed_post_is_not_delivered(self):
        from automations.new_start_followup import run as R
        R._record_reminder({"slack": None, "imessage": "off",
                            "errors": ["slack: SlackApiError: nope"]})
        self.assertEqual(self.verdict("new_start_followup"), dc.NOT_DELIVERED)
        self.alert.assert_not_called()

    def test_already_sent_run_leaves_the_first_record(self):
        from automations.new_start_followup import run as R
        from automations.new_start_followup import group_reminders as G
        R._record_reminder(dict(self.POSTED))
        args = mock.Mock(mode="daily-reminder", live=True, monday=None,
                         when="auto", funnel="main")
        with mock.patch.object(G, "send_all",
                               return_value={"skipped": "already sent",
                                             "errors": []}), \
                mock.patch.object(G, "daily_message", return_value="x"), \
                mock.patch.object(G, "describe", return_value=""), \
                mock.patch.object(R, "_record_reminder") as rec:
            self.assertEqual(R._run(args), 0)
        rec.assert_not_called()
        self.assertEqual(self.verdict("new_start_followup"), dc.DELIVERED)


if __name__ == "__main__":
    unittest.main()
