"""A profile OwnerVille refused waits before the next try (lucy-cleanup 4.1.5).

Refusals were never remembered, so the hourly pass re-walked every campaign
for the same people all day (11/28 noon: "checking 3 profile(s) ... 3
refused") and bg-check-sync ran 20-49 min an hour on Lucy 1.

  python -m automations.bg_check_sync.test_ov_refused_backoff

3.9-safe (no walrus, no match, no PEP-604 unions evaluated at runtime).
"""
from __future__ import annotations

import datetime as dt
import types
import unittest
from unittest import mock

from automations.bg_check_sync import run as R

NOW = dt.datetime(2026, 12, 1, 12, 0, 0)


def _person(first, last):
    return types.SimpleNamespace(key=first.lower(), first=first, last=last,
                                 email="", phone="")


def _targets(state, now=NOW):
    roster = [_person("Ana", "Diaz")]
    ev = types.SimpleNamespace(first="ANA", last="DIAZ LOPEZ")
    out = []
    with mock.patch.object(R.match, "best_event", return_value=ev):
        R.ov_targets_for(roster, {"ana": [ev]}, state, out, now=now)
    return [c.sheet_name for c in out]


class RefusedBackoff(unittest.TestCase):
    def test_never_refused_is_checked(self):
        self.assertEqual(_targets({}), ["Ana Diaz"])

    def test_refused_an_hour_ago_waits(self):
        state = {R.OV_REFUSED_KEY: {"Ana Diaz": {
            "legal": "Ana Diaz Lopez",
            "at": (NOW - dt.timedelta(hours=1)).isoformat()}}}
        self.assertEqual(_targets(state), [])

    def test_refused_long_enough_ago_is_tried_again(self):
        state = {R.OV_REFUSED_KEY: {"Ana Diaz": {
            "legal": "Ana Diaz Lopez",
            "at": (NOW - dt.timedelta(hours=R.REFUSED_RETRY_HOURS, minutes=1)).isoformat()}}}
        self.assertEqual(_targets(state), ["Ana Diaz"])

    def test_a_new_sterling_name_is_a_new_question(self):
        state = {R.OV_REFUSED_KEY: {"Ana Diaz": {
            "legal": "Ana Diaz", "at": NOW.isoformat()}}}
        self.assertEqual(_targets(state), ["Ana Diaz"])

    def test_run_ov_pass_remembers_person_refusals_not_session_ones(self):
        saved = {}

        def fake_sync(targets, **kw):
            a, b, c = targets
            a.action, a.reason = "refused", "no row in any campaign"
            b.action, b.reason = "refused", "no OwnerVille session: expired"
            c.action, c.reason = "match", "OV already says it"
            return [a, b, c]

        people = [R.ov_name_sync.OVCheck(sheet_name=n, legal_first=n, legal_last="X")
                  for n in ("A", "B", "C")]
        state = {R.OV_REFUSED_KEY: {"C": {"legal": "C X", "at": NOW.isoformat()}}}
        with mock.patch.object(R.ov_name_sync, "sync_names", fake_sync), \
             mock.patch.object(R.name_gate, "load_state", return_value=state), \
             mock.patch.object(R.name_gate, "save_state",
                               side_effect=lambda s: saved.update(s)), \
             mock.patch("builtins.print"):
            R.run_ov_pass(people, apply=True, headless=True)
        refused = saved[R.OV_REFUSED_KEY]
        self.assertIn("A", refused)
        self.assertNotIn("B", refused, "a session failure isn't about the person")
        self.assertNotIn("C", refused, "a later match clears the refusal")
        self.assertEqual(saved[R.OV_CHECKED_KEY]["C"], "C X")


if __name__ == "__main__":
    unittest.main(verbosity=2)
