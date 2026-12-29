"""The OwnerVille window (2026-10-21): the box hands off to it, the sweep offers
it ahead of the password box, finish_setup runs it only on a failed sign-in."""
import unittest
from unittest import mock

from automations.icd_alerts import autoprompt, finish_setup as F, ov_signin


class OvSigninTest(unittest.TestCase):
    def test_rqst_now_reads_url_or_link(self):
        page = mock.Mock(url="https://v2.ownerville.com/index.cfm?p=2&rqst=ABC")
        self.assertTrue(ov_signin._rqst_now(page))
        page = mock.Mock(url="https://ownerville.com/"); page.evaluate.return_value = ""
        self.assertFalse(ov_signin._rqst_now(page))
        page.evaluate.return_value = "index.cfm?rqst=XYZ"
        self.assertTrue(ov_signin._rqst_now(page))

    def test_autoprompt_knows_the_window(self):
        self.assertEqual(autoprompt.SYSTEMS["ownerville"]["module"], "automations.icd_alerts.ov_signin")

    def test_finish_setup_skips_when_nothing_is_held(self):
        with mock.patch("automations.icd_alerts.ov_read.held_on_lock", return_value=False), \
             mock.patch("automations.icd_alerts.ov_read.ov_hold_message", return_value=""), \
             mock.patch("automations.icd_alerts.ov_signin.run") as run:
            self.assertEqual(F._ownerville(lambda *_: None), "nothing to do")
        run.assert_not_called()

    def test_finish_setup_asks_for_the_password_on_a_failed_signin(self):
        with mock.patch("automations.icd_alerts.ov_read.held_on_lock", return_value=False), \
             mock.patch("automations.icd_alerts.ov_read.ov_hold_message", return_value="failed"), \
             mock.patch("automations.icd_alerts.ov_read.needs_password_box", return_value=True), \
             mock.patch("automations.icd_alerts.run.cmd_set_ownerville_login", return_value=0) as run:
            self.assertEqual(F._ownerville(lambda *_: None), "done")
        run.assert_called_once()

    def test_finish_setup_never_opens_the_window_on_a_lock(self):
        with mock.patch("automations.icd_alerts.ov_read.held_on_lock", return_value=True), \
             mock.patch("automations.icd_alerts.ov_signin.run") as run:
            self.assertIn("LOCKED", F._ownerville(lambda *_: None))
        run.assert_not_called()


class TheWindowOpensEvenWhenLucysBrowserIsInTheProfile(unittest.TestCase):
    """Starr, 2026-12-07: the setup page's OwnerVille step died on "Opening in
    existing browser session" and the window never opened. Made-up paths and
    process ids throughout."""

    BUSY = Exception("BrowserType.launch_persistent_context: Opening in existing "
                     "browser session. This usually means that the profile is "
                     "already in use by another instance of Chromium.")

    def _clock(self, step=10):
        t = {"now": 0}
        def clock():
            t["now"] += step
            return t["now"]
        return clock

    def test_it_waits_and_opens_when_the_browser_lets_go_by_itself(self):
        chromium = mock.Mock()
        chromium.launch_persistent_context.side_effect = [self.BUSY, self.BUSY, "ctx"]
        said = []
        with mock.patch.object(ov_signin, "_free_profile") as free:
            got = ov_signin._open_browser(chromium, log=said.append,
                                          sleep=lambda _s: None, clock=self._clock(5))
        self.assertEqual(got, "ctx")
        free.assert_not_called()                       # nothing was closed
        self.assertEqual(sum("Please wait" in m for m in said), 1)   # said once

    def test_it_closes_the_browser_for_the_person_when_it_does_not_let_go(self):
        chromium = mock.Mock()
        calls = {"n": 0}
        def launch(*_a, **_k):
            calls["n"] += 1
            if not free.called:
                raise self.BUSY
            return "ctx"
        chromium.launch_persistent_context.side_effect = launch
        with mock.patch.object(ov_signin, "_free_profile") as free:
            got = ov_signin._open_browser(chromium, log=lambda *_: None,
                                          sleep=lambda _s: None, clock=self._clock(20))
        self.assertEqual(got, "ctx")
        free.assert_called_once()

    def test_it_gives_up_only_after_closing_did_not_help(self):
        chromium = mock.Mock()
        chromium.launch_persistent_context.side_effect = self.BUSY
        with mock.patch.object(ov_signin, "_free_profile") as free:
            with self.assertRaises(Exception):
                ov_signin._open_browser(chromium, log=lambda *_: None,
                                        sleep=lambda _s: None, clock=self._clock(60))
        free.assert_called_once()

    def test_any_other_error_is_not_swallowed(self):
        chromium = mock.Mock()
        chromium.launch_persistent_context.side_effect = RuntimeError("no display")
        with mock.patch.object(ov_signin, "_free_profile") as free:
            with self.assertRaises(RuntimeError):
                ov_signin._open_browser(chromium, log=lambda *_: None, sleep=lambda _s: None)
        free.assert_not_called()

    def test_only_browsers_on_exactly_the_ownerville_profile_are_closed(self):
        from automations.icd_alerts import config as C
        seen = []
        def browsers(profile_dir=None, ps_output=None):
            seen.append(profile_dir)
            return [] if len(seen) > 1 else [999001]
        with mock.patch("automations.icd_alerts.sara_signin._browsers_on_profile", side_effect=browsers), \
             mock.patch("os.kill") as kill:
            ov_signin._free_profile(sleep=lambda _s: None)
        self.assertTrue(all(p == C.OV_PROFILE_DIR for p in seen))
        kill.assert_called_once()
        self.assertEqual(kill.call_args[0][0], 999001)

    def test_run_goes_through_the_waiting_open(self):
        import inspect
        src = inspect.getsource(ov_signin.run)
        self.assertIn("_open_browser(p.chromium", src)
        self.assertNotIn("launch_persistent_context", src)


if __name__ == "__main__":
    unittest.main()
