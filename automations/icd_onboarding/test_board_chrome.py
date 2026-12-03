"""The board's browser is ITS OWN, and nothing it does can reach the push's.

Three days of `TargetClosedError` on Raf's box came from one Chrome with two
owners: `resume_push._connect` keeps `ctx.pages[0]` and closes every other
tab, which was right while the push was the only runner. These hold the
separation, because it is the kind of thing a later "tidy up the duplicate
port numbers" quietly undoes.
"""
from __future__ import annotations

import ast
import pathlib
import unittest
from unittest import mock

from automations.icd_alerts import resume_push as RP
from automations.icd_onboarding import board_chrome as BC

SRC = pathlib.Path(__file__).resolve().parent


class ItsOwnBrowser(unittest.TestCase):
    def test_its_own_port(self):
        self.assertNotEqual(BC.PORT, RP.PORT,
                            "the board and the push would share one browser")

    def test_its_own_profile_folder(self):
        self.assertNotEqual(BC.PROFILE_DIR, RP.PROFILE_DIR)
        # NOT A FOLDER INSIDE THE PUSH'S, either: Chrome treats a profile dir
        # as its own tree, and `pgrep -f user-data-dir=<push>` would match a
        # child path as a substring -- which would put the board's processes
        # on the push's kill list.
        self.assertNotIn(str(RP.PROFILE_DIR), str(BC.PROFILE_DIR))
        self.assertNotIn(str(BC.PROFILE_DIR), str(RP.PROFILE_DIR))

    def test_pids_asks_about_the_board_profile(self):
        with mock.patch.object(RP, "_lucy_pids", return_value=[7]) as pg:
            self.assertEqual(BC.pids(), [7])
        pg.assert_called_once_with(BC.PROFILE_DIR)

    def test_quitting_the_board_browser_cannot_reach_the_push(self):
        """`quit_it` kills what `pids()` returns, and `pids()` is profile-scoped.

        The push's own quit path is the mirror of this: it pgreps its own
        profile folder, so neither can reach the other even by mistake.
        """
        killed = []
        with mock.patch.object(BC, "pids", side_effect=[[11, 12], []]), \
                mock.patch("os.kill", side_effect=lambda p, s: killed.append((p, s))), \
                mock.patch("time.sleep"):
            self.assertEqual(BC.quit_it(), 2)
        self.assertEqual([p for p, _ in killed], [11, 12])

    def test_connect_passes_its_own_profile_and_port(self):
        with mock.patch.object(RP, "_connect",
                               return_value=("b", "c", "p")) as con:
            self.assertEqual(BC.connect(object()), ("b", "c", "p"))
        kw = con.call_args.kwargs
        self.assertEqual(kw["profile"], BC.PROFILE_DIR)
        self.assertEqual(kw["port"], BC.PORT)

    def test_connect_is_always_background(self):
        """[[feedback_eco_runs_in_background]]: no flag may put a browser on an
        owner's screen, so `connect` does not offer one."""
        with mock.patch.object(RP, "_connect",
                               return_value=(1, 2, 3)) as con:
            BC.connect(object())
        self.assertIs(con.call_args.kwargs["background"], True)
        fn = ast.parse(pathlib.Path(BC.__file__).read_text())
        names = [n.arg for f in ast.walk(fn)
                 if isinstance(f, ast.FunctionDef) and f.name == "connect"
                 for n in list(f.args.args) + list(f.args.kwonlyargs)]
        self.assertNotIn("background", names)
        self.assertNotIn("headless", names)

    def test_sign_in_signs_in_the_board_profile(self):
        """The marker that says whose account a browser holds lives IN the
        profile, so signing in without naming this one would read the push's
        answer and skip the sign-in this browser needs."""
        with mock.patch.object(RP, "sign_in", return_value=True) as si:
            self.assertTrue(BC.sign_in("page", "ctx"))
        self.assertEqual(si.call_args.kwargs["profile"], BC.PROFILE_DIR)


class TheStepUsesIt(unittest.TestCase):
    def test_appstream_here_attaches_through_board_chrome(self):
        src = (SRC / "eco_steps.py").read_text()
        self.assertIn("BC.connect(", src)
        self.assertNotIn("RP._connect(", src,
                         "the step is back on the push's browser")

    def test_the_step_compares_the_board_browsers_pids(self):
        """`SAME CHROME` / `CHROME WAS RESTARTED` is the measurement that told
        us only our context was taken. Read off the push's pids it would be
        answering about a browser the step never touched."""
        src = (SRC / "eco_steps.py").read_text()
        self.assertIn("sorted(BC.pids())", src)
        self.assertNotIn("RP._lucy_pids()", src)

    def test_the_step_signs_its_own_browser_in(self):
        src = (SRC / "eco_steps.py").read_text()
        self.assertIn("BC.sign_in(page, ctx", src)
        self.assertNotIn("RP.sign_in(", src)


class ThePushIsUnchanged(unittest.TestCase):
    """Every new argument defaults to the push's own browser, so the report
    that works today behaves exactly as it did."""

    def test_defaults_are_the_pushs(self):
        for fn, kw in ((RP._port_alive, "port"), (RP._page_count, "port"),
                       (RP._trim_tabs, "port")):
            import inspect
            sig = inspect.signature(fn)
            self.assertEqual(sig.parameters[kw].default, 0,
                             "%s must fall back to the push's port" % fn.__name__)
        import inspect
        for fn in (RP.launch_chrome, RP._connect, RP.sign_in):
            sig = inspect.signature(fn)
            self.assertIsNone(sig.parameters["profile"].default,
                              "%s must fall back to the push's profile"
                              % fn.__name__)

    def test_a_bare_connect_still_drives_the_pushs_chrome(self):
        seen = {}
        with mock.patch.object(RP, "_port_alive",
                               side_effect=lambda port=0: seen.setdefault("port", port) or True), \
                mock.patch.object(RP, "_page_count", return_value=1), \
                mock.patch.object(RP, "_trim_tabs", return_value=0):
            p = mock.MagicMock()
            p.chromium.connect_over_cdp.return_value.contexts = []
            RP._connect(p, background=False)
        self.assertEqual(seen["port"], RP.PORT)
        p.chromium.connect_over_cdp.assert_called_once_with(
            "http://127.0.0.1:%d" % RP.PORT)


class TheProbeSaysWhichBrowser(unittest.TestCase):
    """For three days every reading of "this box's Chrome" meant whichever of
    the two the reader assumed. A probe that does not name its subject is how
    a measurement gets credited to the wrong browser."""

    def test_chrome_state_reports_both_and_names_each(self):
        from automations.icd_alerts import office_jobs as OJ
        ports = []

        def alive(port=0):
            ports.append(port or RP.PORT)
            return False

        with mock.patch.object(RP, "_port_alive", side_effect=alive):
            res = OJ.work({"kind": "chrome_state", "mode": "dry",
                           "payload": {}}, "raf", log=lambda *a: None)
        self.assertIn("board_browser", res)
        self.assertIn("push_browser", res)
        self.assertEqual(res["board_browser"]["port"], BC.PORT)
        self.assertEqual(res["push_browser"]["port"], RP.PORT)
        self.assertIn(BC.PORT, ports)
        self.assertIn(RP.PORT, ports)

    def test_the_flat_keys_still_describe_the_pushs_browser(self):
        """An older reader of this probe looks for `port`/`alive`/`pages` at
        the top level, and those meant the push's browser before the board had
        one. Moving them would change an old answer's meaning silently."""
        from automations.icd_alerts import office_jobs as OJ
        with mock.patch.object(RP, "_port_alive", return_value=False):
            res = OJ.work({"kind": "chrome_state", "mode": "dry",
                           "payload": {}}, "raf", log=lambda *a: None)
        self.assertEqual(res["port"], RP.PORT)


if __name__ == "__main__":
    unittest.main()


class APassOwnsTheBoardBrowserAlone(unittest.TestCase):
    """Release .10 measured it on Raf's box: the seed attached, and its FIRST
    page read found page, context and browser connection all closed, with
    Chrome's eight pids identical before and after. Nothing crashed and
    nothing was killed -- another client's teardown closed the context this
    pass had joined.

    A lock cannot close that window: it opens after the owner's process is
    gone and its Playwright teardown is still in flight. So a pass starts the
    board's browser fresh and is its only client.
    """

    def test_a_pass_starts_the_board_browser_fresh(self):
        import inspect
        from automations.icd_onboarding import eco_steps as ES
        src = inspect.getsource(ES.appstream_here)
        self.assertIn("BC.quit_it()", src,
                      "the pass joins whatever browser is already open")

    def test_it_does_that_before_connecting(self):
        import inspect
        from automations.icd_onboarding import eco_steps as ES
        src = inspect.getsource(ES.appstream_here)
        self.assertLess(src.index("BC.quit_it()"), src.index("BC.connect("),
                        "quitting after attaching would close our own browser")

    def test_only_once_per_process_not_once_per_step(self):
        """A pass runs several steps; restarting the browser for each would
        undo what `hold_appstream` is for."""
        import inspect
        from automations.icd_onboarding import eco_steps as ES
        src = inspect.getsource(ES.appstream_here)
        self.assertIn("_BOARD_CHROME_FRESH", src)
        self.assertIn("global _BOARD_CHROME_FRESH", src)

    def test_a_browser_that_will_not_close_does_not_fail_the_step(self):
        """`connect` launches one regardless, so this must never be fatal."""
        import inspect
        from automations.icd_onboarding import eco_steps as ES
        src = inspect.getsource(ES.appstream_here)
        head, _, tail = src.partition("BC.quit_it()")
        after, _, _ = tail.partition("with sync_playwright()")
        self.assertIn("except Exception", after,
                      "a browser that will not die takes the step with it")

    def test_quit_it_reaches_only_the_boards_own_processes(self):
        """The push's Chrome must not be reachable from here even by mistake."""
        import inspect
        from automations.icd_onboarding import board_chrome as BC
        src = inspect.getsource(BC.quit_it)
        self.assertIn("pids()", src)
        self.assertNotIn("RP.PORT", src)
        self.assertNotIn("_lucy_pids(None", src)
