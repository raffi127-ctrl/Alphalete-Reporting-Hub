"""A Monday with no sales yet is "nothing to stamp", and must not cost the week
that just closed (2026-12-28: twelve B2B owners' closed week was dropped).

    python -m unittest automations.org_campaign_metrics.test_monday_empty_week
"""
import datetime as dt
import os
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

from automations.att_order_log import run as R
from automations.org_campaign_metrics import pull_b2b as P
from automations.recruiting_report import opt_phase

URL = P.ORDERLOG_CSV % ("2026-12-28", "2026-12-28")


def _dialog(thumbs):
    return RuntimeError("Couldn't find the 'Order Log' sheet in the Crosstab dialog "
                        "\u2014 saw %d thumb(s): %r. The view may have changed."
                        % (len(thumbs), thumbs))


class EmptyWeek(unittest.TestCase):
    def _error(self, thumbs):
        with mock.patch.object(opt_phase, "drive_crosstab_dialog",
                               side_effect=_dialog(thumbs)), \
             self.assertRaises(RuntimeError) as cm:
            R._fetch_csv(None, URL, log=lambda *_: None)
        return str(cm.exception)

    def test_only_the_link_button_means_no_rows_yet(self):
        self.assertIn("status=200",
                      self._error(["MCOE Order Log Link", "zzz Last Refresh"]))
        self.assertIn("status=200", self._error(["Last Refresh"]))

    def test_another_order_log_sheet_is_still_an_error(self):
        self.assertNotIn("status=200",
                         self._error(["MCOE Order Log Link", "B2B Order Log v2"]))


class Reuse(unittest.TestCase):
    def test_only_a_recent_export_is_shared(self):
        with tempfile.TemporaryDirectory() as d:
            f = Path(d) / "x.csv"
            self.assertFalse(P._reusable(f))
            f.write_bytes(b"x" * 2000)
            self.assertTrue(P._reusable(f))
            old = time.time() - 3 * 3600
            os.utime(f, (old, old))
            self.assertFalse(P._reusable(f))
            f.write_bytes(b"x")
            self.assertFalse(P._reusable(f))


class ClosedWeekSurvives(unittest.TestCase):
    def test_monday_keeps_the_closed_week(self):
        def per_owner(page, monday, upto, wanted, log):
            return None if upto == monday else {"JAMIS": {"Total Apps": 117}}
        with mock.patch.object(P, "_managers", return_value={"Jamis Garay": "JAMIS"}), \
             mock.patch.object(P, "_orderlog_per_owner", side_effect=per_owner):
            values, goals = P.collect_computed(None, dt.date(2026, 12, 28),
                                               log=lambda *_: None)
        self.assertEqual([(v[0], v[1], v[3]) for v in values],
                         [("Jamis Garay", "2026-12-27", 117)])
        self.assertEqual(goals, [])


if __name__ == "__main__":
    unittest.main()
