"""The Drops pull releases the view's saved weekending filter before export.

Alice Cao (SCI), 2026-12-16: the saved 'Dropped Weekending' filter held the
DropsTracker export at 12/04 from 12/08 on. These pin that the export goes
through a pre_export hook that asks for (All), and that the hook says what it
saw — including the view's real filters when it couldn't confirm (All)."""
import datetime as dt
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from automations.org_campaign_metrics import pull_box as P


class DropsFilterTest(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.logs = []

    def _run_drops(self, rows):
        seen = {}

        def fake_hooked(page, url, sheet, dest, hook):
            seen["url"], seen["sheet"], seen["hook"] = url, sheet, hook
            return dest

        with mock.patch.object(P, "OUTPUT_DIR", self.tmp), \
             mock.patch.object(P, "_download_hooked", side_effect=fake_hooked), \
             mock.patch.object(P, "_download",
                               side_effect=AssertionError("unhooked export")), \
             mock.patch.object(P, "_read", return_value=rows):
            out = P._drops(None, dt.date(2026, 12, 14), dt.date(2026, 12, 20),
                           self.logs.append)
        return out, seen

    def test_export_goes_through_the_release_hook(self):
        rows = [["Owner & Office", "Dropped Date"],
                ["RYAN MCSPADDEN [Highline]", "12/15/2026"],
                ["Roshan Ahmad", "12/04/2026"]]          # last week: not counted
        out, seen = self._run_drops(rows)
        self.assertIn("DropsTracker", seen["url"])
        self.assertEqual(seen["sheet"], P.DROPS_SHEET)
        self.assertTrue(callable(seen["hook"]))
        self.assertEqual(out, {"Ryan McSpadden": 1, "Roshan Amin": 0})

    def test_hook_asks_for_all_on_the_weekending_filter(self):
        from automations.box_order_log import window
        with mock.patch.object(window, "release_pinned_filters",
                               return_value={"Dropped Date Weekending": "absent",
                                             "Dropped Weekending": "released"}) as rel, \
             mock.patch.object(window, "describe_filters") as desc:
            P._drops_hook(self.logs.append)("page", "viz")
        self.assertEqual(rel.call_args.kwargs["fields"], P.DROPS_WEEK_FILTERS)
        desc.assert_not_called()                 # (All) confirmed: no probe
        self.assertTrue(any("released" in l for l in self.logs))

    def test_hook_lists_the_real_filters_when_nothing_confirms(self):
        from automations.box_order_log import window
        with mock.patch.object(window, "release_pinned_filters",
                               return_value={f: "absent" for f in P.DROPS_WEEK_FILTERS}), \
             mock.patch.object(window, "describe_filters",
                               return_value="--- filter probe ---") as desc:
            P._drops_hook(self.logs.append)("page", "viz")
        desc.assert_called_once()
        self.assertTrue(any("filter probe" in l for l in self.logs))


if __name__ == "__main__":
    unittest.main()
