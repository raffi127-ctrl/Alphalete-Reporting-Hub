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


class ThePushAndTheBoardTakeTheSameLock(unittest.TestCase):
    """`_board_pass_running` already stopped the push QUITTING a Chrome the
    board reads through. It did not stop it WALKING in -- and `_connect`
    keeps ctx.pages[0] and closes every other tab, so the push closed the
    board's ApplicantStream tab and the board answered

        TargetClosedError: Locator.count: Target page, context or browser
        has been closed

    at `applicantstream._focus_search_box`. That is the traceback Raf's box
    handed back on 2026-12-02, with an Indeed resume tab open beside
    AppStream in the same minute's probe.
    """

    def test_the_walk_takes_it_and_gives_it_back(self):
        import datetime as dt
        import pathlib
        import shutil
        import tempfile
        from automations.icd_onboarding import eco_job as EJ

        d = pathlib.Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, d, True)
        with mock.patch.object(EJ, "_app_dir", return_value=d):
            self.assertFalse(EJ.board_lock_held())
            self.assertTrue(RP._take_chrome_lock())
            self.assertTrue(EJ.board_lock_held())
            RP._drop_chrome_lock()
            self.assertFalse(EJ.board_lock_held())

    def test_an_older_bundle_without_the_board_is_not_blocked(self):
        """The push ships to machines whose agent predates the board, and it
        has to run there exactly as it did.

        THE FAILURE IS INJECTED AT THE CALL, not at the import. The first
        version of this test put None in `sys.modules` and passed only when it
        ran before anything else had imported `eco_job`: `from pkg import
        attr` finds an attribute already on the package object and never
        consults `sys.modules`. It went green in isolation and red in the
        suite, which is the wrong way round for a test about a fallback.
        """
        from automations.icd_onboarding import eco_job as EJ
        with mock.patch.object(EJ, "take_board_lock",
                               side_effect=ImportError("no board here")):
            self.assertFalse(RP._take_chrome_lock())
        with mock.patch.object(EJ, "drop_board_lock",
                               side_effect=ImportError("no board here")):
            RP._drop_chrome_lock()      # must not raise

    def test_the_walk_defers_while_the_board_holds_it(self):
        import inspect
        src = inspect.getsource(RP.push)
        at_defer = src.find("_board_pass_running()")
        at_lock = src.find("LOCK_PATH.write_text")
        self.assertNotEqual(-1, at_defer)
        self.assertLess(at_defer, at_lock,
                        "it has to check BEFORE it claims the push's own lock")

    def test_the_lock_is_given_back_first_in_the_finally(self):
        import inspect
        src = inspect.getsource(RP.push)
        tail = src[src.rindex("finally:"):]
        self.assertLess(tail.find("_drop_chrome_lock"), tail.find("_quit_lucy_chrome"),
                        "a lock left held blocks every board pass until it "
                        "goes stale")
