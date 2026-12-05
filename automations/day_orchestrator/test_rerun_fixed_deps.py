"""A FAILED dependency that a hand re-run FIXED frees what waits on it.

Run:  PYTHONPATH=. .venv/bin/python -m unittest \
          automations.day_orchestrator.test_rerun_fixed_deps

WHAT THIS GUARDS (mobrium_list 2026-12-04). terminated_reps failed in the
08:12 flow run, was re-run by hand at 08:47 and went green. `lucy rerun`
never writes day_state and terminated_reps has no manifest, so the
orchestrator kept it FAILED all day; mobrium_list (depends_on terminated_reps)
sat "waiting on terminated_reps" until the noon backstop retired it "data
never ready by noon".
"""
from __future__ import annotations

import types
import unittest
from unittest import mock

from automations.day_orchestrator import hub_publish as hp
from automations.day_orchestrator import run as R
from automations.day_orchestrator import state

DAY = "2026-12-04"
FAILED_AT = DAY + "T08:12:29"


def _rep(rid, depends_on=(), verify=None):
    return types.SimpleNamespace(report_id=rid, depends_on=list(depends_on),
                                 verify=verify, display_name=rid)


def _day(rows):
    ds = state.DayState(date=DAY)
    for rid, status in rows.items():
        ds.reports[rid] = state.ReportState(
            report_id=rid, status=status, display_name=rid,
            last_attempt_ts=FAILED_AT if status == state.FAILED else None)
    return ds


class AdoptRerunFixedDepsTest(unittest.TestCase):

    def setUp(self):
        R._rerun_fix_checked.clear()
        self.asked = []

    def _hub(self, answer):
        def fake(rid, name, after):
            self.asked.append((rid, after))
            return answer
        return mock.patch.object(R, "_rerun_succeeded_after", side_effect=fake)

    def test_the_12_04_incident(self):
        ds = _day({"terminated_reps": state.FAILED, "mobrium_list": state.PENDING})
        todays = [_rep("terminated_reps"),
                  _rep("mobrium_list", depends_on=["terminated_reps"])]
        with self._hub(True):
            self.assertTrue(R._adopt_rerun_fixed_deps(ds, todays))
        self.assertEqual(ds.reports["terminated_reps"].status, state.DONE)
        # asked for a run AFTER the failed attempt, not "any run today"
        self.assertEqual(self.asked, [("terminated_reps", FAILED_AT)])
        self.assertFalse(ds.reports["mobrium_list"].is_terminal())

    def test_no_later_success_keeps_it_failed(self):
        ds = _day({"terminated_reps": state.FAILED, "mobrium_list": state.PENDING})
        todays = [_rep("terminated_reps"),
                  _rep("mobrium_list", depends_on=["terminated_reps"])]
        with self._hub(False):
            self.assertFalse(R._adopt_rerun_fixed_deps(ds, todays))
        self.assertEqual(ds.reports["terminated_reps"].status, state.FAILED)

    def test_nobody_waiting_means_no_hub_read(self):
        ds = _day({"terminated_reps": state.FAILED, "mobrium_list": state.DONE})
        todays = [_rep("terminated_reps"),
                  _rep("mobrium_list", depends_on=["terminated_reps"])]
        with self._hub(True):
            self.assertFalse(R._adopt_rerun_fixed_deps(ds, todays))
        self.assertEqual(self.asked, [])

    def test_manifest_reports_stay_with_the_manifest(self):
        ds = _day({"dep": state.FAILED, "kid": state.PENDING})
        todays = [_rep("dep", verify={"type": "manifest"}),
                  _rep("kid", depends_on=["dep"])]
        with self._hub(True):
            self.assertFalse(R._adopt_rerun_fixed_deps(ds, todays))
        self.assertEqual(ds.reports["dep"].status, state.FAILED)

    def test_hub_read_is_throttled_between_passes(self):
        ds = _day({"terminated_reps": state.FAILED, "mobrium_list": state.PENDING})
        todays = [_rep("terminated_reps"),
                  _rep("mobrium_list", depends_on=["terminated_reps"])]
        with self._hub(False):
            R._adopt_rerun_fixed_deps(ds, todays)
            R._adopt_rerun_fixed_deps(ds, todays)
        self.assertEqual(len(self.asked), 1)


class _Ws:
    def __init__(self, rows):
        self._rows = rows

    def get_all_records(self):
        return self._rows


class RanOkTodayAfterTest(unittest.TestCase):

    def _ask(self, rows, after):
        with mock.patch.object(hp, "_ws", return_value=_Ws(rows)), \
                mock.patch.object(hp, "hub_card_id", return_value="terminated-reps"), \
                mock.patch.object(hp, "_card_shared", return_value=False):
            return hp.ran_ok_today("terminated_reps", DAY, after=after)

    def _row(self, at, status):
        return {"Report ID": "terminated-reps", "Report Name": "Terminated Reps",
                "Status": status, "Started At": at}

    def test_rerun_after_the_failure_counts(self):
        rows = [self._row(DAY + "T08:12:29", "failed"),
                self._row(DAY + "T08:47:51", "success")]
        self.assertTrue(self._ask(rows, FAILED_AT))

    def test_green_run_before_the_failure_does_not(self):
        rows = [self._row(DAY + "T03:00:00", "success"),
                self._row(DAY + "T08:12:29", "failed")]
        self.assertFalse(self._ask(rows, FAILED_AT))

    def test_no_after_is_unchanged(self):
        rows = [self._row(DAY + "T03:00:00", "success")]
        self.assertTrue(self._ask(rows, ""))


if __name__ == "__main__":
    unittest.main()
