"""Reps vs office total: a one-sale gap is timing, a real gap still blocks.

Run:  python -m unittest automations.vantura_churn.test_rep_totals
"""
from __future__ import annotations

import unittest
from unittest import mock

from automations.vantura_churn import activation_rates as ar
from automations.vantura_churn import run as vc


def side(a30, s30, a60, s60):
    return {"0-30": {"activated": a30, "sold": s30},
            "31-60": {"activated": a60, "sold": s60}}


OFFICE = side(356, 590, 491, 603)          # EVELIZ, 2026-12-29


class RepTotalsTest(unittest.TestCase):

    def test_one_sale_apart_passes(self):
        self.assertEqual([], ar.reconcile_reps({"a": side(356, 589, 491, 603)}, OFFICE))

    def test_a_missing_seller_still_blocks(self):
        self.assertTrue(ar.reconcile_reps({"a": side(350, 580, 491, 603)}, OFFICE))

    def test_small_office_only_gets_one(self):
        self.assertEqual([], ar.reconcile_reps({"a": side(9, 20, 9, 20)}, side(9, 21, 9, 20)))
        self.assertTrue(ar.reconcile_reps({"a": side(9, 19, 9, 20)}, side(9, 21, 9, 20)))

    def test_exact_can_still_be_asked_for(self):
        self.assertTrue(ar.reconcile_reps({"a": side(356, 589, 491, 603)}, OFFICE, tol=0))


class AlertWordsTest(unittest.TestCase):

    def _note(self, why):
        with mock.patch("automations.shared.run_manifest.write_manifest") as w:
            vc._rate_source_manifest({"eveliz": why}, log=lambda *_: None)
        return w.call_args[1]["note"], str(w.call_args[1]["remediation"])

    def test_a_gap_does_not_blame_the_saved_view(self):
        note, fix = self._note("0-30 sold: reps sum to 580 but the office view says 590")
        self.assertIn("don't add up", note)
        self.assertNotIn("re-created", fix)

    def test_a_missing_download_still_does(self):
        note, fix = self._note("RuntimeError: no worksheet")
        self.assertIn("did not download", note)
        self.assertIn("re-created", fix)


if __name__ == "__main__":
    unittest.main()
