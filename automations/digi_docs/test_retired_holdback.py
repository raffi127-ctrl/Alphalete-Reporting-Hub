"""A person RETIRED in OwnerVille must not hold up everyone else's send
(2026-12-14, D2D OBCL 12.14: six retired people re-tried on every tick, about
three minutes each, and the 12:30 group sat unsent past its 11:45 slot).

    python -m unittest automations.digi_docs.test_retired_holdback
"""
from __future__ import annotations

import tempfile
import types
import unittest
from unittest import mock

from automations.digi_docs import roster
from automations.digi_docs import run as R

RETIRED = ("Briah Franklin is RETIRED in OwnerVille, not missing — record ?, "
           "retired ?. They cannot be created again")


def _c(name: str, start: str = "12:00") -> roster.Candidate:
    return roster.Candidate(person=types.SimpleNamespace(name=name, row=3),
                            start_time=start, start_col=3)


class RetiredHoldBack(unittest.TestCase):
    def setUp(self):
        d = tempfile.mkdtemp()
        self.path = f"{d}/logs/.digi-docs-retired"
        p = mock.patch.object(R, "retired_ledger_path", lambda: self.path)
        p.start()
        self.addCleanup(p.stop)

    def test_no_ledger_changes_nothing(self):
        people = [_c("Briah Franklin"), _c("A Person")]
        work, held = R._hold_back_retired(people)
        self.assertEqual([c.name for c in work], ["Briah Franklin", "A Person"])
        self.assertEqual(held, [])

    def test_only_a_retired_refusal_is_recorded(self):
        R._record_retired("Some One", "TimeoutError: Locator.wait_for")
        R._record_retired("Other One", "not in the Add Sales Rep employee list")
        self.assertEqual(R._retired_seen(), {})

    def test_recent_retired_is_held_and_others_go(self):
        R._record_retired("Briah Franklin", RuntimeError(RETIRED))
        people = [_c("Briah Franklin"), _c("A Person"), _c("B Person", "12:30")]
        work, held = R._hold_back_retired(people)
        self.assertEqual([c.name for c in work], ["A Person", "B Person"])
        self.assertEqual([c.name for c in held], ["Briah Franklin"])

    def test_after_the_wait_they_are_tried_again_but_last(self):
        R._record_retired("Briah Franklin", RETIRED)
        at = R._retired_seen()[R._ledger_key("Briah Franklin")]
        later = at + R.RETIRED_RECHECK_MIN * 60 + 1
        people = [_c("Briah Franklin"), _c("A Person"), _c("B Person", "12:30")]
        work, held = R._hold_back_retired(people, now=later)
        self.assertEqual([c.name for c in work],
                         ["A Person", "B Person", "Briah Franklin"])
        self.assertEqual(held, [])

    def test_name_match_ignores_case_and_spacing(self):
        R._record_retired("briah  FRANKLIN", RETIRED)
        work, held = R._hold_back_retired([_c("Briah Franklin")])
        self.assertEqual([c.name for c in held], ["Briah Franklin"])


if __name__ == "__main__":
    unittest.main()
