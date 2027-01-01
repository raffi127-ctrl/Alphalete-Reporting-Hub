"""A failed or locked OwnerVille sign-in stops the agent from trying again
every sweep (Jenny/Figspire 2026-10-12: account locked, and the locked page
kept popping up on her screen every few minutes)."""
import datetime as dt
import json
import pathlib
import tempfile
import unittest
from unittest import mock

from automations.icd_alerts import config as C
from automations.icd_alerts import ov_read as OV
from automations.shared import ownerville_knocks as K

CREDS = {"username": "J*Figueroa28", "password": "pw1"}
quiet = lambda *a, **k: None  # noqa: E731


class _Page:
    def __init__(self, text):
        self.text = text

    def inner_text(self, sel, timeout=0):
        return self.text


class OvLoginHoldTest(unittest.TestCase):
    def setUp(self):
        d = pathlib.Path(tempfile.mkdtemp())
        self.patches = [
            mock.patch.object(C, "OV_HOLD_PATH", d / "hold.json"),
            mock.patch.object(C, "OV_CREDS_PATH", d / "creds.json"),
            mock.patch.object(C, "app_dir", lambda: d),
            mock.patch.dict("os.environ", {}, clear=False),
        ]
        for p in self.patches:
            p.start()
        import os
        os.environ.pop("OWNERVILLE_USERNAME", None)
        os.environ.pop("OWNERVILLE_PASSWORD", None)
        C.save_ownerville_creds(CREDS["username"], CREDS["password"])

    def tearDown(self):
        for p in self.patches:
            p.stop()

    def _session(self, login_exc=None, rqst=None, check="passed",
                 unsent=False, page=None):
        def login(*a, log=print, **k):
            if not unsent and not isinstance(login_exc, K.SecurityCheckPending):
                log("security check: %s" % check)
            if login_exc:
                raise login_exc
        with mock.patch.object(K, "capture_rqst", return_value=rqst), \
                mock.patch.object(K, "login", side_effect=login) as lg:
            try:
                OV._session(page or _Page("Ownerville Login"), log=quiet)
                return lg.call_count, None
            except OV.KnocksProblem as e:
                return lg.call_count, str(e)

    def test_the_lock_screen_text_is_recognised(self):
        self.assertTrue(K.page_says_locked(_Page(
            "Account Permanently Locked\nYour account has been locked due to "
            "excessive failed login attempts.\nAdmin unlock required.")))
        self.assertTrue(K.page_says_locked(_Page("LOCKED - CONTACT SUPPORT")))
        self.assertFalse(K.page_says_locked(_Page("Password  Sign In")))

    # --- is it the saved password? (Eve 2026-12-29) ---
    def test_three_refusals_with_the_check_passed_ask_for_the_password(self):
        for _ in range(2):      # Atef, Cyrus 12/28: two, then in by itself
            self._session()
            self.assertFalse(OV.needs_password_box())
            self._expire_hold()
        self._session()
        self.assertTrue(OV.needs_password_box())
        self.assertIn("box asking", OV.ov_hold_message())

    def test_bounces_that_prove_nothing_do_not_ask(self):
        for _ in range(3):
            self._session(check="none")
            self._expire_hold()
        self._session(login_exc=K.SecurityCheckPending("no"))
        self.assertFalse(OV.needs_password_box())

    def test_let_in_then_dropped_is_no_strike_and_tries_again_soon(self):
        """Raf 12/29 20:17: his own menu on screen, then the login page."""
        _n, msg = self._session(page=_Page("Rafael Hidalgo - Owner Logout / Welcome"))
        self.assertIn("dropped the session", msg)
        hold = json.loads(C.OV_HOLD_PATH.read_text())
        self.assertEqual((hold["fails"], hold["refused"]), (0, 0))
        wait = dt.datetime.fromisoformat(hold["until"]) - dt.datetime.now()
        self.assertLessEqual(wait, dt.timedelta(minutes=OV.OV_DROPPED_RETRY_MINUTES))

    def test_a_blank_page_says_nothing_about_the_password(self):
        for _ in range(3):
            self._session(page=_Page(""))
            self._expire_hold()
        self.assertFalse(OV.needs_password_box())

    def test_a_slow_sign_in_is_waited_for_not_cut_off(self):
        page = mock.Mock()
        page.inner_text.side_effect = ["", "", "Owner Logout / Welcome"]
        self.assertIn("Logout", OV._wait_to_land(page))
        self.assertEqual(page.wait_for_timeout.call_count, 2)
        page.inner_text.side_effect = None
        page.inner_text.return_value = ""
        page.wait_for_timeout.reset_mock()
        OV._wait_to_land(page)
        self.assertLessEqual(page.wait_for_timeout.call_count * 2, OV.LANDING_WAIT_S)

    def test_no_internet_is_not_a_strike(self):
        for _ in range(6):
            self._session(login_exc=RuntimeError("net"), unsent=True)
            self._expire_hold()
        hold = json.loads(C.OV_HOLD_PATH.read_text())
        self.assertEqual((hold["fails"], hold["refused"]), (0, 0))
        self.assertFalse(OV.needs_password_box())

    def test_told_so_asks_the_first_time(self):
        self._session(page=_Page("Invalid username or password"))
        self.assertTrue(OV.needs_password_box())
        self._expire_hold()
        hold = json.loads(C.OV_HOLD_PATH.read_text())
        self.assertEqual(hold["refused"], OV.OV_REFUSED_BEFORE_BOX)

    def test_getting_in_starts_the_count_again(self):
        for _ in range(2):
            self._session()
            self._expire_hold()
        self._session(rqst="tok")
        self._session()
        self.assertFalse(OV.needs_password_box())

    def test_an_hour_waiting_on_the_check_keeps_the_refusal_count(self):
        for _ in range(2):
            self._session()
            self._expire_hold()
        self._session(login_exc=K.SecurityCheckPending("no"))
        self._expire_hold()
        self._session()
        self.assertTrue(OV.needs_password_box())

    def test_a_stop_from_the_release_before_still_asks(self):
        """Omar 12/29: stopped at four, with no refusal count in the file."""
        C.OV_HOLD_PATH.write_text(json.dumps(
            {"fp": OV._creds_fp(CREDS), "reason": "bad_login", "fails": 4,
             "until": ""}))
        self.assertTrue(OV.needs_password_box())

    def test_locked_stops_trying_and_says_who_to_email(self):
        n, msg = self._session(login_exc=K.AccountLocked("locked"))
        self.assertEqual(n, 1)
        self.assertIn("onboarding@ownerville.com", msg)
        n, msg = self._session(login_exc=K.AccountLocked("locked"))
        self.assertEqual(n, 0, "a held login must not be attempted again")
        self.assertIn("LOCKED", msg)
        self.assertIn("onboarding@ownerville.com", msg)

    def test_one_failure_waits_an_hour_then_tries_once_more(self):
        n, _ = self._session(login_exc=RuntimeError("x"))
        self.assertEqual(n, 1)
        n, _ = self._session(login_exc=RuntimeError("x"))
        self.assertEqual(n, 0)
        hold = json.loads(C.OV_HOLD_PATH.read_text())
        hold["until"] = (dt.datetime.now() - dt.timedelta(minutes=1)
                         ).isoformat(timespec="seconds")
        C.OV_HOLD_PATH.write_text(json.dumps(hold))
        n, _ = self._session(login_exc=RuntimeError("x"))
        self.assertEqual(n, 1)

    def _expire_hold(self):
        hold = json.loads(C.OV_HOLD_PATH.read_text())
        hold["until"] = "2000-01-01T00:00:00"
        C.OV_HOLD_PATH.write_text(json.dumps(hold))

    def _hours_held(self):
        until = json.loads(C.OV_HOLD_PATH.read_text())["until"]
        return (dt.datetime.fromisoformat(until)
                - dt.datetime.now()).total_seconds() / 3600

    def test_the_sign_in_waits_for_the_security_check(self):
        with mock.patch.object(K, "capture_rqst", side_effect=[None, "tok"]), \
                mock.patch.object(K, "login") as lg:
            self.assertEqual(OV._session(object(), log=quiet), "tok")
        self.assertTrue(lg.call_args.kwargs["wait_for_pass"])
        self.assertFalse(C.OV_HOLD_PATH.exists())

    def test_an_unsent_form_waits_an_hour_and_is_not_a_strike(self):
        for _ in range(3):
            self._session(login_exc=RuntimeError("x"))
            self._expire_hold()
        for _ in range(3):
            n, msg = self._session(login_exc=K.SecurityCheckPending("no"))
            self.assertEqual(n, 1)
            self.assertIn("security check did not finish", msg)
            self.assertAlmostEqual(self._hours_held(), 1, delta=0.1)
            self.assertFalse(OV.needs_password_box())
            n, _ = self._session(login_exc=RuntimeError("x"))
            self.assertEqual(n, 0, "held during the hour")
            self._expire_hold()
        hold = json.loads(C.OV_HOLD_PATH.read_text())
        self.assertEqual((hold["reason"], hold["fails"]), ("check", 3))
        self._session(login_exc=RuntimeError("x"))
        self.assertIn("stopped trying", OV.ov_hold_message(),
                      "the real strikes before it still count")

    def test_a_run_cut_off_mid_sign_in_holds_too(self):
        from automations.icd_alerts.watchdog import SweepTimeout
        with self.assertRaises(SweepTimeout):
            self._session(login_exc=SweepTimeout("late"))
        self.assertAlmostEqual(self._hours_held(), 1, delta=0.1)
        self.assertEqual(json.loads(C.OV_HOLD_PATH.read_text())["fails"], 0)

    def test_a_bounce_says_whether_the_check_had_passed(self):
        def login(*a, log=print, **k):
            log("security check: passed")
        with mock.patch.object(K, "capture_rqst", return_value=None), \
                mock.patch.object(K, "login", side_effect=login):
            with self.assertRaises(OV.KnocksProblem) as got:
                OV._session(mock.MagicMock(), log=quiet)
        self.assertIn("security check: passed", got.exception.seen)

    def test_second_failure_waits_three_hours_not_forever(self):
        """Starr 2026-11-30: both tries fell inside an OwnerVille outage and
        her board stopped for the day; Natalia's stopped for eleven."""
        self._session()
        self._expire_hold()
        self._session()
        self.assertAlmostEqual(self._hours_held(), 3, delta=0.1)
        n, msg = self._session()
        self.assertEqual(n, 0, "held during the wait")
        self.assertIn("2 times in a row", msg)
        self.assertIn("tries once more after", msg)
        self._expire_hold()
        n, _ = self._session(rqst=None, )
        self.assertEqual(n, 1, "the wait ends in one more try")

    def test_third_failure_waits_a_day_and_says_tomorrow(self):
        for _ in range(3):
            self._session(login_exc=RuntimeError("x"))
            if _ < 2:
                self._expire_hold()
        self.assertAlmostEqual(self._hours_held(), 24, delta=0.1)
        msg = OV.ov_hold_message()
        self.assertIn("3 times in a row", msg)
        self.assertIn("tomorrow at", msg)

    def test_fourth_failure_stops_until_reentered(self):
        for i in range(4):
            self._session(login_exc=RuntimeError("x"))
            if i < 3:
                self._expire_hold()
        hold = json.loads(C.OV_HOLD_PATH.read_text())
        self.assertEqual((hold["reason"], hold["until"]), ("bad_login", ""))
        n, msg = self._session(login_exc=RuntimeError("x"))
        self.assertEqual(n, 0)
        self.assertIn("stopped trying", msg)
        self.assertIn("box asking for your OwnerVille password", msg)
        C.save_ownerville_creds(CREDS["username"], CREDS["password"])
        n, _ = self._session(login_exc=RuntimeError("x"))
        self.assertEqual(n, 1, "re-entering the password starts again")

    def test_a_stop_left_by_the_old_rule_gets_one_more_try(self):
        """The old rule stopped for good at two failures and wrote no time
        (Natalia, since 11/19). That hold must not stay stuck forever."""
        OV._write_hold({"fp": OV._creds_fp(CREDS), "reason": "bad_login",
                        "fails": 2, "until": ""})
        self.assertEqual(OV.ov_hold_message(), "")
        n, _ = self._session(login_exc=RuntimeError("x"))
        self.assertEqual(n, 1)
        self.assertAlmostEqual(self._hours_held(), 24, delta=0.1)

    def test_reentering_the_same_password_clears_the_hold(self):
        self._session(login_exc=K.AccountLocked("locked"))
        C.save_ownerville_creds(CREDS["username"], CREDS["password"])
        self.assertEqual(OV.ov_hold_message(), "")

    def test_a_live_session_clears_the_hold(self):
        self._session(login_exc=RuntimeError("x"))
        n, msg = self._session(rqst="abc")
        self.assertIsNone(msg)
        self.assertFalse(C.OV_HOLD_PATH.exists())



class OvPasswordBoxTest(unittest.TestCase):
    """The fix comes to the owner: no "open Lucy Reports" (there is no such
    thing to open), a password box on their Mac instead (Megan 2026-10-12)."""

    def test_no_message_points_at_lucy_reports(self):
        import inspect
        src = inspect.getsource(OV)
        for line in src.splitlines():
            if line.strip().startswith('"') or line.strip().startswith('('):
                self.assertNotIn("open Lucy Reports", line)

    def test_the_box_exists_and_runs_the_ownerville_login(self):
        from automations.icd_alerts import autoprompt as AP
        spec = AP.SYSTEMS["ownerville_password"]
        self.assertEqual(spec["args"], ["--set-ownerville-login"])

    def test_the_knocks_failure_offers_the_box(self):
        import inspect
        from automations.icd_alerts import run as R
        src = inspect.getsource(R.cmd_knocks)
        self.assertIn('"ownerville_password"', src)
        self.assertNotIn('offer("ownerville"', src)     # the window saves nothing

    def _box(self, logged):
        from automations.icd_alerts import dialogs as ask, run as R
        asked, said, saved = [], [], []

        def read(day, log=print):
            log(logged)
        with mock.patch.object(ask, "text", side_effect=AssertionError), \
                mock.patch.object(ask, "password",
                                  lambda q: asked.append(q) or "today"), \
                mock.patch.object(ask, "message", lambda m, **k: said.append(m)), \
                mock.patch.object(C, "save_ownerville_creds",
                                  lambda *a: saved.append(a)), \
                mock.patch.object(C, "ownerville_creds", lambda: dict(CREDS)), \
                mock.patch.object(C, "OV_SIGNIN_LOCK",
                                  pathlib.Path(tempfile.mkdtemp()) / "lock"), \
                mock.patch.object(OV, "read_knocks", read):
            self.assertEqual(R.cmd_set_ownerville_login(), 0)
        self.assertEqual(saved, [(CREDS["username"], "today")])
        self.assertEqual(len(asked), 1)
        self.assertIn("TODAY", asked[0])
        return said[0]

    def test_one_question_saved_and_tried(self):
        self.assertIn("That worked", self._box(
            "OwnerVille session has lapsed — signing in"))

    def test_a_live_session_does_not_claim_the_password_worked(self):
        self.assertIn("Saved.", self._box("OwnerVille session still good"))

    def test_the_box_only_comes_once_trying_has_stopped(self):
        d = pathlib.Path(tempfile.mkdtemp())
        with mock.patch.object(C, "OV_HOLD_PATH", d / "h.json"), \
                mock.patch.object(C, "ownerville_creds", return_value=CREDS):
            self.assertFalse(OV.needs_password_box())
            OV._note_failure(CREDS, locked=False, log=quiet, refused=1)
            self.assertFalse(OV.needs_password_box(), "one failure just waits")
            OV._note_failure(CREDS, locked=False, log=quiet, refused=1)
            self.assertFalse(OV.needs_password_box(), "so do two")
            OV._note_failure(CREDS, locked=False, log=quiet, refused=1)
            self.assertTrue(OV.needs_password_box())
            C.OV_HOLD_PATH.unlink()
            OV._note_failure(CREDS, locked=True, log=quiet)
            self.assertFalse(OV.needs_password_box(),
                             "a password cannot fix a lock (Jenny 10/13)")

    def test_locked_twice_rechecks_once_a_day(self):
        d = pathlib.Path(tempfile.mkdtemp())
        with mock.patch.object(C, "OV_HOLD_PATH", d / "h.json"):
            OV._note_failure(CREDS, locked=True, log=quiet)
            first = json.loads(C.OV_HOLD_PATH.read_text())["until"]
            OV._note_failure(CREDS, locked=True, log=quiet)
            second = json.loads(C.OV_HOLD_PATH.read_text())["until"]
        hrs = (dt.datetime.fromisoformat(second)
               - dt.datetime.fromisoformat(first)).total_seconds() / 3600
        self.assertGreater(hrs, 20)

    def test_the_mini_still_recognises_the_lock(self):
        from automations.icd_alerts import post as P
        self.assertIn("locked page", (OV._LOCKED_MSG % "x").lower())
        self.assertEqual(P._signin_system({"stage": "knocks", "summary":
                               "KnocksProblem: " + OV._LOCKED_MSG % "x"}),
                         "ownerville_locked")

    def test_the_box_stops_at_a_lock(self):
        import inspect
        from automations.icd_alerts import run as R
        src = inspect.getsource(R.cmd_set_ownerville_login)
        # the lock check comes BEFORE the hand-off to the sign-in window
        # (2026-10-21: the retype loop became the window)
        self.assertLess(src.index('held_on_lock()'), src.index("ov_signin"))


if __name__ == "__main__":
    unittest.main()


class PasswordBoxStopsOnALockTest(unittest.TestCase):
    """Jenny (Figspire) 2026-10-13: the box asked for her password twice and
    ended on "that did not work either" -- the account was locked, so the
    password was never the problem. A lock ends the box at once and says
    who unlocks it."""

    def test_lock_ends_the_box_after_one_try_and_names_the_unlock(self):
        from automations.icd_alerts import dialogs as ask, run as R
        said, typed = [], []

        def _password(*a, **k):
            typed.append(1)
            return "pw"

        def _read(*a, **k):
            raise OV.KnocksProblem("locked")

        with mock.patch.object(ask, "text", side_effect=AssertionError(
                    "asked for a username it already has")), \
                mock.patch.object(ask, "password", _password), \
                mock.patch.object(ask, "message",
                                  lambda m, **k: said.append(m)), \
                mock.patch.object(ask, "choose",
                                  side_effect=AssertionError("asked again")), \
                mock.patch.object(C, "save_ownerville_creds", quiet), \
                mock.patch.object(C, "ownerville_creds",
                                  lambda: dict(CREDS)), \
                mock.patch.object(C, "OV_SIGNIN_LOCK",
                                  pathlib.Path(tempfile.mkdtemp()) / "lock"), \
                mock.patch.object(OV, "read_knocks", _read), \
                mock.patch.object(OV, "held_on_lock", lambda: True):
            self.assertEqual(R.cmd_set_ownerville_login(), 1)
        self.assertEqual(len(typed), 1)
        self.assertEqual(len(said), 1)
        self.assertIn("LOCKED", said[0])
        self.assertIn("onboarding@ownerville.com", said[0])
        self.assertIn(CREDS["username"], said[0])
        self.assertNotIn("did not work either", said[0])

    def test_held_on_lock_reads_the_hold(self):
        d = pathlib.Path(tempfile.mkdtemp())
        with mock.patch.object(C, "OV_HOLD_PATH", d / "hold.json"):
            self.assertFalse(OV.held_on_lock())
            OV._write_hold({"reason": "locked"})
            self.assertTrue(OV.held_on_lock())
            OV._write_hold({"reason": "bad_login"})
            self.assertFalse(OV.held_on_lock())
