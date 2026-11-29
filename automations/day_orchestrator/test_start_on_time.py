"""Tests for the OPT-IN on-time start (`run._start_on_time`, cadence.start_on_time).

Run:  PYTHONPATH=. .venv/bin/python -m unittest \
          automations.day_orchestrator.test_start_on_time

WHAT THESE GUARD (Carlos 2026-11-29: "If possible are you able to get the
morning reports earlier?"). Lucy 2's pass 1 runs ~04:00 -> ~07:15 and judges
not_before against the PASS START clock, so the NDS chain (nds_churn 06:00 ->
nds_wireless_pull -> nds_metrics), walked past at ~04:05, only started when the
pass ended (06:42-07:23) and held two pages of the Morning Reports PDF. Flagged
reports are now started at the first report boundary after their not_before.

They drive the REAL gate (`run._process_one`) against the REAL shipped config,
so `after` / depends_on / readiness are what decide, exactly as in the loop:
this only changes when a parked report is looked at again.
"""
from __future__ import annotations

import datetime as dt
import unittest
from unittest import mock

from automations.day_orchestrator import registry
from automations.day_orchestrator import run as R
from automations.day_orchestrator import state

MON = dt.date(2026, 11, 30)
CHAIN = ("nds_churn", "nds_wireless_pull", "nds_metrics")


def at(hh, mm):
    return dt.datetime.combine(MON, dt.time(hh, mm))


class _Cache:
    """Readiness stand-in: the NDS extract is fresh or not; everything else is
    ready. Counts probes per report so a test can see who was asked."""

    def __init__(self, nds_fresh=True, explode=False):
        self.nds_fresh = nds_fresh
        self.explode = explode
        self.asked = []

    def report_ready(self, rpt):
        self.asked.append(rpt.report_id)
        if self.explode:
            raise RuntimeError("tableau down")
        ok = self.nds_fresh or "tableau:tracker_nds" not in rpt.data_sources
        rd = type("RD", (), {})()
        rd.ready = ok
        rd.reason = "all sources ready" if ok else "tableau:tracker_nds: not refreshed"
        rd.nothing_to_do = False
        return rd


class StartOnTimeTest(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        cls.cfg = registry.load_config()

    def setUp(self):
        self.launched = []

        def fake_attempt(ds, r, rs, target, *, dry_run, simulate):
            self.launched.append(r.report_id)
            ds.set(r.report_id, state.DONE, reason="test run")
            return "done"

        self._patches = [
            mock.patch.object(R, "_attempt_report", side_effect=fake_attempt),
            mock.patch.object(R, "_guard_chrome", lambda r, **kw: None),
            mock.patch.object(R, "_log", lambda m: None),
            mock.patch.object(R.state, "save", lambda ds: None),
            mock.patch.object(registry, "this_machine", lambda: "Lucy 2"),
            mock.patch("automations.day_orchestrator.notify.post_alert",
                       side_effect=AssertionError("a test must never post")),
        ]
        for p in self._patches:
            p.start()
        self.addCleanup(lambda: [p.stop() for p in self._patches])

        todays = registry.scheduled_today(self.cfg, MON, machine="Lucy 2")
        self.reports = {r.report_id: r for r in todays}
        self.ds = state.DayState(date=MON.isoformat())
        for rid in self.reports:
            self.ds.reports[rid] = state.ReportState(report_id=rid, display_name=rid)
        # What the main loop leaves behind at ~04:05: the chain parked on its clock.
        for rid in CHAIN:
            self.ds.set(rid, state.PENDING, reason="before 06:00",
                        waiting_on="clock < 06:00")

    def visited(self, *ids):
        ids = ids or CHAIN
        return [(self.reports[i], self.ds.reports[i]) for i in ids]

    def tick(self, now, cache, visited=None):
        R._start_on_time(self.cfg, self.ds, visited or self.visited(), cache, MON,
                         dry_run=True, simulate=False, channel="email",
                         email_dry=True, now=now)

    # ---- the shipped config ----

    def test_the_nds_chain_is_flagged_and_ordered(self):
        for rid in CHAIN:
            self.assertTrue(self.reports[rid].start_on_time, rid)
            self.assertEqual(self.reports[rid].not_before, "06:00", rid)
        self.assertEqual(self.reports["nds_churn"].data_sources, ["tableau:tracker_nds"])
        self.assertEqual(set(self.reports["nds_metrics"].after),
                         {"nds_wireless_pull", "nds_churn"})

    def test_nothing_else_on_lucy_2_is_flagged(self):
        flagged = sorted(rid for rid, r in self.reports.items() if r.start_on_time)
        self.assertEqual(flagged, sorted(CHAIN))

    # ---- behaviour ----

    def test_chain_starts_at_the_first_boundary_after_6(self):
        """06:20 = vantura_churn just finished (11/29). Before: waited to 07:14."""
        self.tick(at(6, 20), _Cache(nds_fresh=True))
        self.assertEqual(self.launched, list(CHAIN))

    def test_nothing_starts_before_its_clock(self):
        cache = _Cache(nds_fresh=True)
        self.tick(at(5, 50), cache)
        self.assertEqual(self.launched, [])
        self.assertEqual(cache.asked, [], "no probe before the clock")
        for rid in CHAIN:
            self.assertEqual(self.ds.reports[rid].status, state.PENDING)

    def test_stale_nds_extract_holds_churn_and_metrics_not_the_pull(self):
        self.tick(at(6, 5), _Cache(nds_fresh=False))
        self.assertEqual(self.launched, ["nds_wireless_pull"])
        self.assertEqual(self.ds.reports["nds_churn"].status, state.STILL_TRYING)
        self.assertEqual(self.ds.reports["nds_metrics"].status, state.PENDING)
        self.assertIn("nds_churn", self.ds.reports["nds_metrics"].waiting_on)

    def test_still_trying_is_left_to_the_service_tick(self):
        """Once data-gated it is _service_owed's (throttled probes), not ours."""
        self.tick(at(6, 5), _Cache(nds_fresh=False))
        cache = _Cache(nds_fresh=True)
        self.tick(at(6, 9), cache)
        self.assertNotIn("nds_churn", cache.asked)
        self.assertEqual(self.launched, ["nds_wireless_pull"])

    def test_metrics_follows_as_soon_as_churn_is_done(self):
        self.tick(at(6, 5), _Cache(nds_fresh=False))
        # _service_owed re-probes nds_churn on its clock and runs it...
        self.ds.set("nds_churn", state.DONE, reason="ran via the service tick")
        # ...and the very next on-time check releases nds_metrics.
        self.tick(at(6, 31), _Cache(nds_fresh=True))
        self.assertEqual(self.launched, ["nds_wireless_pull", "nds_metrics"])

    def test_unflagged_reports_keep_end_of_pass_timing(self):
        """nds_customer_email (06:40, after nds_metrics) is not flagged."""
        for rid in CHAIN:
            self.ds.set(rid, state.DONE, reason="done")
        self.ds.set("nds_customer_email", state.PENDING, reason="before 06:40",
                    waiting_on="clock < 06:40")
        self.tick(at(7, 0), _Cache(nds_fresh=True),
                  visited=self.visited(*CHAIN, "nds_customer_email"))
        self.assertEqual(self.launched, [])
        self.assertEqual(self.ds.reports["nds_customer_email"].status, state.PENDING)

    def test_done_reports_are_never_rerun(self):
        for rid in CHAIN:
            self.ds.set(rid, state.DONE, reason="done")
        self.tick(at(6, 45), _Cache(nds_fresh=True))
        self.assertEqual(self.launched, [])

    def test_a_check_that_raises_never_breaks_the_pass(self):
        self.tick(at(6, 20), _Cache(explode=True))   # must not raise
        self.assertEqual(self.launched, [])


if __name__ == "__main__":
    unittest.main()
