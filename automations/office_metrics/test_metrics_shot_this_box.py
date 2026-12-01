"""Each Lucy shoots pictures only for the offices it runs (lucy-cleanup 3.3/2.4.5).

The shot cache is a folder on the box. Until 2026-12-01 the first office on
every Lucy shot all ~43 owners, and Lucy 1 -- which posts Raf's picture alone --
rendered 42 others nobody there reads (up to the 12-minute budget).

  python -m automations.office_metrics.test_metrics_shot_this_box

3.9-safe (no walrus, no match, no PEP-604 unions evaluated at runtime).
"""
from __future__ import annotations

import datetime as dt
import unittest
from unittest import mock

from automations.day_orchestrator import registry
from automations.office_metrics import metrics_shot as MS
from automations.office_metrics import offices as OFF

DAY = dt.date(2026, 12, 2)


def _on(machine):
    with mock.patch.object(registry, "this_machine", return_value=machine):
        return MS.owners_on_this_box(DAY)


class OwnersOnThisBox(unittest.TestCase):
    def test_lucy1_shoots_only_raf(self):
        self.assertEqual(_on("Lucy 1"), [MS.MAIN_OWNER])

    def test_every_owner_is_on_exactly_the_box_that_runs_them(self):
        cfg = registry.load_config()
        for machine in ("Lucy 1", "Lucy 2", "Lucy 3", "Lucy 4"):
            ids = {r.report_id for r in
                   registry.scheduled_today(cfg, DAY, machine=machine)}
            want = {OFF.OFFICES[k].owner.lower() for k in OFF.ORDER
                    if OFF.OFFICES[k].report_id in ids}
            got = {o.lower() for o in _on(machine)} - {MS.MAIN_OWNER.lower()}
            self.assertEqual(got, want, machine)

    def test_box_with_no_offices_shoots_only_the_caller(self):
        with mock.patch.object(registry, "scheduled_today", return_value=[]):
            self.assertEqual(_on("Lucy 2"), [])
        self.assertEqual(MS.own_first("Cyrus Wade", []), ["Cyrus Wade"])

    def test_schedule_unreadable_falls_back_to_everyone(self):
        with mock.patch.object(registry, "load_config", side_effect=OSError):
            self.assertEqual(_on("Lucy 4"), MS.all_owners())


if __name__ == "__main__":
    unittest.main(verbosity=2)
