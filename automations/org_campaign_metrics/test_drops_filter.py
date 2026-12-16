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
             mock.patch.object(window, "describe_filters") as desc, \
             mock.patch.object(P, "_back_to_toolbar") as back:
            P._drops_hook(self.logs.append)("page", "viz")
        back.assert_called_once()
        self.assertEqual(rel.call_args.kwargs["fields"], P.DROPS_WEEK_FILTERS)
        desc.assert_not_called()                 # (All) confirmed: no probe
        self.assertTrue(any("released" in l for l in self.logs))

    def test_hook_lists_the_real_filters_when_nothing_confirms(self):
        from automations.box_order_log import window
        with mock.patch.object(window, "release_pinned_filters",
                               return_value={f: "absent" for f in P.DROPS_WEEK_FILTERS}), \
             mock.patch.object(window, "describe_filters",
                               return_value="--- filter probe ---") as desc, \
             mock.patch.object(P, "_back_to_toolbar"):
            P._drops_hook(self.logs.append)("page", "viz")
        desc.assert_called_once()
        self.assertTrue(any("filter probe" in l for l in self.logs))


class BackToToolbarTest(unittest.TestCase):
    """After the release, wait for Download; say what's there if it never comes."""

    def _fakes(self, visible):
        page, viz = mock.MagicMock(), mock.MagicMock()
        btn = viz.locator.return_value.first
        if not visible:
            btn.wait_for.side_effect = TimeoutError("gone")
        viz.locator.return_value.count.return_value = 0
        return page, viz

    def test_button_back_settles_and_says_so(self):
        logs = []
        page, viz = self._fakes(visible=True)
        self.assertTrue(P._back_to_toolbar(page, viz, logs.append, wait_s=1))
        page.keyboard.press.assert_called_with("Escape")
        self.assertTrue(any("back after" in l for l in logs))
        page.screenshot.assert_not_called()

    def test_button_missing_logs_the_page_and_keeps_a_screenshot(self):
        logs = []
        page, viz = self._fakes(visible=False)
        with mock.patch.object(P, "OUTPUT_DIR", Path(tempfile.mkdtemp())):
            self.assertFalse(P._back_to_toolbar(page, viz, logs.append, wait_s=1))
        self.assertTrue(any("still missing" in l and "toolbar buttons" in l
                            for l in logs))
        page.screenshot.assert_called_once()


if __name__ == "__main__":
    unittest.main()
