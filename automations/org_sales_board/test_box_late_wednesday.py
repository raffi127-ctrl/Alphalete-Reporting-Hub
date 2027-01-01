"""Wed 2026-12-16: BOX's week was still empty in Tableau and the board read it
as a changed view, closed INCOMPLETE and held its email.

python -m unittest automations.org_sales_board.test_box_late_wednesday"""
import datetime as dt
import unittest
from pathlib import Path
from unittest import mock

from automations.org_sales_board import orchestrate as O
from automations.org_sales_board import section_pull as sp

TUE, WED, THU = (dt.date(2026, 12, d) for d in (15, 16, 17))
MORNING = dt.datetime(2026, 12, 16, 5, 33)
AFTERNOON = dt.datetime(2026, 12, 16, 14, 30)
REAL = RuntimeError(
    "Couldn't find the 'Daily Tracker Sales' sheet in the Crosstab dialog — "
    "saw 3 thumb(s): ['Current vs Prior Weeks', 'Latest Update', "
    "'Previous Week Metrics']. The view may have changed.")


class BoxLateWednesday(unittest.TestCase):
    def _pull(self, today, err=REAL, late=True):
        ctx = O.AdapterContext(today=today, out_dir=Path("."), from_csv=None,
                               page=None, logfn=lambda *a: None)
        with mock.patch.object(sp, "pull_section_byday", side_effect=err), \
                mock.patch.object(sp, "empty_week_expected",
                                  return_value=False), \
                mock.patch("automations.shared.tableau_freshness.record_stale"
                           ) as stale:
            if late is not None:
                with mock.patch.object(sp, "empty_week_late",
                                       return_value=late):
                    return O._make_section_adapter("box")(ctx), stale
            return O._make_section_adapter("box")(ctx), stale

    def test_only_wednesday_morning_and_only_a_day_behind_source(self):
        self.assertTrue(sp.empty_week_late(sp.BOX_SPEC, WED, MORNING))
        self.assertFalse(sp.empty_week_late(sp.BOX_SPEC, WED, AFTERNOON))
        self.assertFalse(sp.empty_week_late(sp.BOX_SPEC, TUE, MORNING))
        self.assertFalse(sp.empty_week_late(sp.BOX_SPEC, THU, MORNING))
        self.assertFalse(sp.empty_week_late(sp.B2B_SPEC, WED, MORNING))

    def test_it_is_reported_as_late_tableau_for_the_email_to_wait_on(self):
        got, stale = self._pull(WED)
        self.assertEqual(got, {})
        stale.assert_called_once()
        self.assertEqual(stale.call_args.args[3], dt.date(2026, 12, 14))
        self.assertEqual(stale.call_args.args[5], "org_sales_board")
        self.assertEqual(stale.call_args.kwargs["section"], "BOX")

    def test_anything_else_still_drops_the_section(self):
        with self.assertRaises(RuntimeError):
            self._pull(THU, late=False)
        with self.assertRaises(RuntimeError):
            self._pull(WED, err=RuntimeError("Target page closed"))


if __name__ == "__main__":
    unittest.main()
