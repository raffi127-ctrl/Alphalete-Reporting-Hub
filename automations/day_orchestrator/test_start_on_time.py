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
# The morning file's 1pm redo (Carlos 2026-12-30: "redo the morning file everyday at 1pm"),
# on the clock the same way: 13:00, not whenever an afternoon pass reaches it.
REDO = ("nds_churn_redo", "nds_metrics_redo")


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
        self.assertEqual(flagged, sorted(CHAIN + REDO))

    def test_the_1pm_redo_waits_for_its_clock_and_its_churn_refresh(self):
        self.assertEqual(self.reports["nds_metrics_redo"].not_before, "13:00")
        self.assertEqual(set(self.reports["nds_metrics_redo"].after), {"nds_churn_redo"})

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


class _SweepCache(_Cache):
    """_Cache plus per-report blocks, for an unflagged data-gated report."""

    def __init__(self, **kw):
        super().__init__(**kw)
        self.blocked = set()

    def report_ready(self, rpt):
        rd = super().report_ready(rpt)
        if rpt.report_id in self.blocked:
            rd.ready = False
            rd.reason = "tableau:order_log: not refreshed"
        return rd


class StartOnTimeOutsideTheLoopTest(unittest.TestCase):
    """The on-time turn in the END-OF-PASS SWEEP and between FLAKED RETRIES.

    2026-11-30, the first morning of the earlier PDF: Lucy 2's main loop ended
    at 05:41 and the rest of pass 1 (vantura_churn 05:41-06:16, b2b_metrics,
    valeria, luke, carlos_security_ledger, two retries -- to 07:36) ran inside
    _recheck_gated, which never gave the NDS chain its turn. It had walked past
    the chain (run order 3-5) at 05:41, before 06:00, so the 7:30 PDF went
    without NDS Customer Churn and the Revenue Board. These replay that on the
    REAL config with a simulated clock: each fake run moves the clock on."""

    @classmethod
    def setUpClass(cls):
        cls.cfg = registry.load_config()

    def setUp(self):
        self.clock = [at(5, 41)]
        self.launched = []
        self.runtime = {}     # report_id -> minutes, or a list popped per run
        self.flaky = set()    # report_ids whose NEXT run flakes
        self.after_run = {}   # report_id -> callable, after its run
        self.cache = _SweepCache(nds_fresh=True)

        def fake_attempt(ds, r, rs, target, *, dry_run, simulate):
            rid = r.report_id
            self.launched.append(rid)
            mins = self.runtime.get(rid, 5)
            if isinstance(mins, list):
                mins = mins.pop(0)
            self.clock[0] += dt.timedelta(minutes=mins)
            if rid in self.after_run:
                self.after_run[rid]()
            if rid in self.flaky:
                self.flaky.discard(rid)
                ds.set(rid, state.STILL_TRYING, reason="run failed",
                       waiting_on=R.FLAKE_WAITING_ON, bump_attempt=True)
                return "flaked"
            ds.set(rid, state.DONE, reason="test run")
            return "done"

        self._patches = [
            mock.patch.object(R, "_attempt_report", side_effect=fake_attempt),
            mock.patch.object(R, "_guard_chrome", lambda r, **kw: None),
            mock.patch.object(R, "_log", lambda m: None),
            mock.patch.object(R.state, "save", lambda ds: None),
            mock.patch.object(R, "_now", lambda: self.clock[0]),
            mock.patch.object(R.state, "_now", lambda: self.clock[0].isoformat()),
            mock.patch.object(registry, "this_machine", lambda: "Lucy 2"),
            mock.patch("automations.day_orchestrator.notify.post_alert",
                       side_effect=AssertionError("a test must never post")),
        ]
        for p in self._patches:
            p.start()
        self.addCleanup(lambda: [p.stop() for p in self._patches])

        self.todays = registry.scheduled_today(self.cfg, MON, machine="Lucy 2")
        self.ds = state.DayState(date=MON.isoformat())
        for r in self.todays:     # everything else already ran
            self.ds.reports[r.report_id] = state.ReportState(
                report_id=r.report_id, display_name=r.report_id)
            self.ds.set(r.report_id, state.DONE, reason="ran earlier")

    def park(self, *ids):
        """What the main loop leaves behind at ~04:05: parked on the clock."""
        for rid in ids:
            self.ds.set(rid, state.PENDING, reason="before 06:00",
                        waiting_on="clock < 06:00")

    def gated(self, *ids):
        """Data-gated earlier in the pass (STILL_TRYING); the sweep re-checks."""
        for rid in ids:
            self.ds.set(rid, state.STILL_TRYING, reason="not refreshed",
                        waiting_on="not refreshed")

    def sweep(self):
        R._recheck_gated(self.cfg, self.ds, self.todays, self.cache, MON,
                         dry_run=True, simulate=False, channel="email",
                         email_dry=True)

    def test_the_11_30_layout(self):
        """The order this replays: the chain BEFORE the reports the sweep ran."""
        order = [r.report_id for r in registry.run_order(self.todays, MON)]
        for rid in CHAIN:
            self.assertLess(order.index(rid), order.index("vantura_churn"), rid)
        self.assertLess(order.index("vantura_churn"), order.index("b2b_metrics"))
        self.assertLess(order.index("b2b_metrics"), order.index("valeria_metrics"))
        self.assertLess(order.index("jamis_metrics"), order.index("nds_churn"))

    def test_sweep_starts_the_chain_after_the_report_that_crossed_6(self):
        """11/30: vantura_churn ran 05:41-06:16 in the sweep. Before: b2b_metrics
        went next and the chain waited for the sweep's next round."""
        self.park(*CHAIN)
        self.gated("vantura_churn", "b2b_metrics")
        self.runtime.update(vantura_churn=35, b2b_metrics=18)
        self.sweep()
        self.assertEqual(self.launched, ["vantura_churn", *CHAIN, "b2b_metrics"])

    def test_nothing_starts_in_the_sweep_before_6(self):
        self.park(*CHAIN)
        self.gated("vantura_churn")
        self.runtime["vantura_churn"] = 10            # 05:41 -> 05:51
        self.sweep()
        self.assertEqual(self.launched, ["vantura_churn"])
        for rid in CHAIN:
            self.assertEqual(self.ds.reports[rid].status, state.PENDING, rid)

    def test_sweep_reprobes_nds_churn_once_the_extract_lands(self):
        """Stale at 06:16: the pull goes, churn waits. The extract lands while
        b2b_metrics runs, so churn -> metrics go before valeria, not next round."""
        self.park(*CHAIN)
        self.gated("vantura_churn", "b2b_metrics", "valeria_metrics")
        self.cache.nds_fresh = False
        self.runtime.update(vantura_churn=35, b2b_metrics=18, valeria_metrics=10)
        self.after_run["b2b_metrics"] = lambda: setattr(self.cache, "nds_fresh", True)
        self.sweep()
        self.assertEqual(self.launched,
                         ["vantura_churn", "nds_wireless_pull", "b2b_metrics",
                          "nds_churn", "nds_metrics", "valeria_metrics"])

    def test_the_turn_never_services_unflagged_reports(self):
        """jamis_metrics (data-gated, before the sweep's position) whose data
        lands mid-sweep still waits for the sweep's next round, as before."""
        self.park(*CHAIN)
        self.gated("jamis_metrics", "vantura_churn", "b2b_metrics")
        self.cache.blocked.add("jamis_metrics")
        self.runtime.update(vantura_churn=35, b2b_metrics=18)
        self.after_run["vantura_churn"] = lambda: self.cache.blocked.discard("jamis_metrics")
        self.sweep()
        self.assertEqual(self.launched,
                         ["vantura_churn", *CHAIN, "b2b_metrics", "jamis_metrics"])

    def test_flaked_retries_give_the_chain_its_turn(self):
        """A retry that runs past 06:00 doesn't hold the chain behind the next
        retry (11/30: carlos_security_ledger's retry ran 07:16 -> 07:36)."""
        self.clock[0] = at(5, 45)
        self.park(*CHAIN)
        self.gated("b2b_metrics", "carlos_security_ledger")
        self.flaky.update({"b2b_metrics", "carlos_security_ledger"})
        self.runtime.update(b2b_metrics=[2, 20], carlos_security_ledger=[3, 3])
        self.sweep()
        self.assertEqual(self.launched,
                         ["b2b_metrics", "carlos_security_ledger",      # flake
                          "b2b_metrics", *CHAIN,                        # 06:10
                          "carlos_security_ledger"])

    def test_a_turn_that_errors_never_breaks_the_sweep(self):
        self.park(*CHAIN)
        self.gated("vantura_churn")
        self.runtime["vantura_churn"] = 35
        with mock.patch.object(R, "_service_owed", side_effect=RuntimeError("boom")):
            self.sweep()                               # must not raise
        self.assertEqual(self.launched, ["vantura_churn", *CHAIN])


class StartOnTimeAheadOfTheLoopTest(unittest.TestCase):
    """A flagged report the main loop has NOT reached yet (2026-12-07).

    new_owner_contacts is order 62.5 on Lucy 1 (not_before 07:15). The 04:00
    pass only got to it at 09:42, so the on-time turn -- scoped to `visited` --
    never saw it: 09:03 / 09:20 / 09:42 and the 08:30 watchdog fired. Replays
    Lucy 1's main loop on the REAL config, each fake run = 10 min."""

    @classmethod
    def setUpClass(cls):
        cls.cfg = registry.load_config()

    def setUp(self):
        self.clock = [at(4, 0)]
        self.launched = []    # (report_id, start clock)

        def fake_attempt(ds, r, rs, target, *, dry_run, simulate):
            self.launched.append((r.report_id, self.clock[0]))
            self.clock[0] += dt.timedelta(minutes=10)
            ds.set(r.report_id, state.DONE, reason="test run")
            return "done"

        class _Ready:
            def report_ready(self, rpt):
                rd = type("RD", (), {})()
                rd.ready, rd.reason, rd.nothing_to_do = True, "ok", False
                return rd

        self.cache = _Ready()
        patches = [
            mock.patch.object(R, "_attempt_report", side_effect=fake_attempt),
            mock.patch.object(R, "_guard_chrome", lambda r, **kw: None),
            mock.patch.object(R, "_log", lambda m: None),
            mock.patch.object(R, "_alert_new_failures", lambda *a, **k: None),
            mock.patch.object(R, "_recheck_gated", lambda *a, **k: None),
            mock.patch.object(R.state, "save", lambda ds: None),
            mock.patch.object(R, "_now", lambda: self.clock[0]),
            mock.patch.object(R.state, "_now", lambda: self.clock[0].isoformat()),
            mock.patch.object(registry, "this_machine", lambda: "Lucy 1"),
            mock.patch("automations.day_orchestrator.control.poll_email_controls",
                       lambda *a, **k: []),
            mock.patch("automations.day_orchestrator.control.apply_control",
                       lambda *a, **k: []),
            mock.patch("automations.day_orchestrator.notify.post_alert",
                       side_effect=AssertionError("a test must never post")),
        ]
        for p in patches:
            p.start()
        self.addCleanup(lambda: [p.stop() for p in patches])
        self.todays = registry.scheduled_today(self.cfg, MON, machine="Lucy 1")
        self.ds = state.DayState(date=MON.isoformat())
        for r in self.todays:
            self.ds.reports[r.report_id] = state.ReportState(
                report_id=r.report_id, display_name=r.report_id)

    def test_new_owner_contacts_starts_at_the_first_boundary_after_7_15(self):
        ids = [r.report_id for r in self.todays]
        self.assertIn("new_owner_contacts", ids)
        R._run_pass(self.cfg, self.ds, self.todays, self.cache, MON,
                    dry_run=True, simulate=False, stale_after=None,
                    channel="email", email_dry=True)
        started = dict(self.launched)
        self.assertIn("new_owner_contacts", started)
        self.assertGreaterEqual(started["new_owner_contacts"], at(7, 15))
        self.assertLess(started["new_owner_contacts"], at(7, 26),
                        "must go at the first boundary after 07:15")
        # Ran once: the loop skips it when it gets there (already DONE).
        self.assertEqual([i for i, _ in self.launched].count("new_owner_contacts"), 1)


if __name__ == "__main__":
    unittest.main()
