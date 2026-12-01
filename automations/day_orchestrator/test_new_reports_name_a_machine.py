"""A new scheduled report has to say which Lucy runs it (lucy-cleanup 4.3).

An entry with no `machine` lands on Lucy 1 (registry.DEFAULT_MACHINE). That is
how Lucy 1 ended up with ~445 runs a day against Lucy 3's ~100 (week of
11/24): nobody picked a box, so the default did. Megan 2026-12-01: "things
keep getting added to Lucy 1".

The 166 entries that already had no machine on 2026-12-01 are frozen in
unpinned_reports_legacy.json. That list only ever shrinks. Anything else that is
on the scheduler must name its machine. Pick the lightest Lucy that has the
logins it needs (automations/shared/fleet.py), not Lucy 1 by habit.

  python -m automations.day_orchestrator.test_new_reports_name_a_machine

3.9-safe (no walrus, no match, no PEP-604 unions evaluated at runtime).
"""
from __future__ import annotations

import json
import unittest
from pathlib import Path

from automations.shared import fleet

HERE = Path(__file__).resolve().parent
CONFIG = HERE / "schedule_config.json"
LEGACY = HERE / "unpinned_reports_legacy.json"


def _reports():
    return json.loads(CONFIG.read_text(encoding="utf-8"))["reports"]


def _legacy():
    return set(json.loads(LEGACY.read_text(encoding="utf-8"))["report_ids"])


class NewReportsNameAMachine(unittest.TestCase):
    def test_every_new_scheduled_report_names_a_machine(self):
        legacy = _legacy()
        missing = sorted(rid for rid, r in _reports().items()
                         if r.get("on_scheduler")
                         and not (r.get("machine") or "").strip()
                         and rid not in legacy)
        self.assertEqual(
            missing, [],
            "these scheduled reports name no machine, so they'd land on Lucy 1 "
            "by default. Add \"machine\": \"Lucy N\" (the lightest box with the "
            "logins it needs, automations/shared/fleet.py): %s" % missing)

    def test_named_machines_are_real(self):
        known = set(fleet.RUNNERS)
        bad = sorted("%s=%r" % (rid, r["machine"]) for rid, r in _reports().items()
                     if (r.get("machine") or "").strip()
                     and r["machine"] not in known)
        self.assertEqual(bad, [], "unknown machine names: %s" % bad)

    def test_legacy_list_only_holds_unpinned_reports(self):
        # Once a legacy report gets a home, it comes off the list, so the
        # list can't quietly re-admit it later.
        reps = _reports()
        stale = sorted(rid for rid in _legacy()
                       if rid not in reps
                       or (reps[rid].get("machine") or "").strip()
                       or not reps[rid].get("on_scheduler"))
        self.assertEqual(stale, [],
                         "remove these from unpinned_reports_legacy.json: %s" % stale)


if __name__ == "__main__":
    unittest.main(verbosity=2)
