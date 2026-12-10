"""WHICH EMPTY CREDIT-CHECK READS ARE WORTH WAKING SOMEBODY FOR.

The sweep-empty fault raised on every read that parsed to 0 reps, so a grid
holding nothing but an office's per-DAY history totals raised it too: 43
offices carried the fault most days through late November and early December
2026, all reporting that the read "came back with 0 reps while the office is
selling" while the grid plainly held that office's own numbers.

saraplus.att_shape_problem already drew the line and this alarm never asked
it. These tests hold the three answers apart.
"""
import unittest

from automations.shared import saraplus as S


def _row(kind, width=30):
    r = [""] * width
    r[S.COL_ROWTYPE] = kind
    return r


class SweepEmptyShapeGate(unittest.TestCase):
    """The gate in sara_read is `if _raw and not shape: no fault`."""

    def _gated(self, raw):
        """True when the read is held quiet -- the gate's own condition."""
        return bool(raw) and not S.att_shape_problem(raw or [])

    def test_a_history_only_grid_is_not_a_fault(self):
        """Raf 2026-12-09: the grid held 12/08=23, 12/07=22, 12/06=2 -- real
        sales, grouped by day, with no rep hierarchy to read reps from."""
        self.assertTrue(self._gated([_row("6_History"), _row("6_History")]))

    def test_a_drawn_grid_missing_its_agent_rows_is_still_a_fault(self):
        """Steve McElwee 2026-10-21, the case the fault was built for: the
        outer levels render and the agent level is gone."""
        raw = [_row("1_Company"), _row("3_Lead Rep"), _row("6_History")]
        self.assertFalse(self._gated(raw))
        self.assertIn("5_Agent", S.att_shape_problem(raw))

    def test_a_grid_that_came_back_with_nothing_is_still_a_fault(self):
        """No rows at all is a page that never loaded, not a quiet office."""
        self.assertFalse(self._gated([]))

    def test_the_classifier_is_what_decides(self):
        """If att_shape_problem starts speaking up about History-only grids,
        this gate must start alarming on them again -- the rule lives there,
        not here."""
        self.assertEqual(S.att_shape_problem([_row("6_History")]), "")


if __name__ == "__main__":
    unittest.main()
