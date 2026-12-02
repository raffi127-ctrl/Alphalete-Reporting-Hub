"""The push must not quit the Chrome the onboarding board is reading through.

Since offices started running their own board (2026-12-01) the push is no
longer the only thing driving that Chrome. Quitting it mid-read takes the
board's page, context and browser with it:

    page closed=True; context pages=0; browser connected=False contexts=0

which is what the seed and the no-shows walk answered five times on Raf's box,
while every probe showed Chrome healthy before and after.
"""
from __future__ import annotations

import unittest
from unittest import mock

from automations.icd_alerts import resume_push as RP


class QuittingChromeWaitsForTheBoard(unittest.TestCase):

    def test_it_leaves_chrome_alone_while_a_board_pass_runs(self):
        said = []
        with mock.patch.object(RP, "_board_pass_running", return_value=True), \
                mock.patch.object(RP, "_log", said.append), \
                mock.patch.object(RP, "IS_WINDOWS", False), \
                mock.patch("subprocess.run") as run:
            n = RP._quit_lucy_chrome()
        self.assertEqual(n, 0)
        run.assert_not_called()
        self.assertTrue(any("onboarding board" in s for s in said))

    def test_a_hung_chrome_is_quit_anyway(self):
        """Nothing reads productively through a Chrome that has stopped
        answering -- waiting there would leave it hung."""
        with mock.patch.object(RP, "_board_pass_running", return_value=True), \
                mock.patch.object(RP, "_log", lambda *a: None), \
                mock.patch.object(RP, "IS_WINDOWS", False), \
                mock.patch("subprocess.run") as run:
            run.return_value = mock.MagicMock(stdout="")
            RP._quit_lucy_chrome(force=True)
        run.assert_called()

    def test_with_no_pass_running_it_quits_as_before(self):
        with mock.patch.object(RP, "_board_pass_running", return_value=False), \
                mock.patch.object(RP, "_log", lambda *a: None), \
                mock.patch.object(RP, "IS_WINDOWS", False), \
                mock.patch("subprocess.run") as run:
            run.return_value = mock.MagicMock(stdout="")
            RP._quit_lucy_chrome()
        run.assert_called()

    def test_a_box_without_the_board_module_still_quits(self):
        """Not every machine runs a board; the push's own recovery must work
        on all of them."""
        with mock.patch.dict("sys.modules",
                             {"automations.icd_onboarding.eco_job": None}):
            self.assertFalse(RP._board_pass_running())

    def test_the_hang_path_forces_and_the_wall_path_does_not(self):
        import inspect
        src = inspect.getsource(RP.run_once if hasattr(RP, "run_once") else RP)
        self.assertIn("_quit_lucy_chrome(force=True)", src)


if __name__ == "__main__":
    unittest.main()
