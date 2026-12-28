"""Lucy 3's country trackers get the first turn of the morning (Megan 2026-12-28).

They need two Tableau readings 10+ min apart per source, so the 04:00 look is
never enough. Two things put them hours late: long reports started in that gap,
and a source was only read once the source before it was ready.

    python -m unittest automations.day_orchestrator.test_trackers_first
"""
import datetime as dt
import unittest
from unittest import mock

from automations.day_orchestrator import readiness, registry

TRACKERS = "tableau_screenshots"
LONG = ("captainship_knocks", "alphalete_org_focus", "nds_program_focus_all")


class TrackersFirst(unittest.TestCase):

    def setUp(self):
        self.cfg = registry.load_config()

    def _look(self, rpt, ready):
        cache = readiness.ReadinessCache(self.cfg, dry_run=True,
                                         target_date=dt.date(2026, 12, 28))
        seen = []

        def probe(sid):
            seen.append(sid)
            return readiness.Readiness(sid in ready, "x")
        with mock.patch.object(readiness, "session_status",
                               return_value=(True, 0, "")), \
                mock.patch.object(cache, "_probe_source", side_effect=probe):
            return cache.report_ready(rpt), seen

    def test_every_tracker_source_is_read_on_the_first_look(self):
        r = self.cfg.reports[TRACKERS]
        rd, seen = self._look(r, ready=set())
        self.assertFalse(rd.ready)
        self.assertEqual(seen, r.data_sources)
        self.assertTrue(rd.reason.startswith(r.data_sources[0]))

    def test_one_late_source_still_blocks(self):
        r = self.cfg.reports[TRACKERS]
        rd, _ = self._look(r, ready=set(r.data_sources[1:]))
        self.assertFalse(rd.ready)
        rd, _ = self._look(r, ready=set(r.data_sources))
        self.assertTrue(rd.ready)

    def test_other_reports_still_stop_at_the_first_late_source(self):
        r = next(x for x in self.cfg.reports.values()
                 if x.source_type == "tableau" and len(x.data_sources) > 1
                 and not x.probe_all_sources)
        _, seen = self._look(r, ready=set())
        self.assertEqual(seen, r.data_sources[:1])

    def test_the_long_reports_wait_until_five(self):
        for rid in LONG:
            r = self.cfg.reports[rid]
            self.assertEqual((r.machine, r.not_before), ("Lucy 3", "05:00"), rid)
        self.assertTrue(self.cfg.reports["captainship_knocks"].start_on_time)


if __name__ == "__main__":
    unittest.main()
