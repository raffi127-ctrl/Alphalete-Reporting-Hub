"""The Apex window waits out a busy profile, and a crash says what it was.

Jairo's finish window crashed 3 seconds after pnl's hourly check closed its
own browser on the same profile (2026-11-25 13:32), and the alert said only
"finish crashed (Error)".
"""
import os
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

from automations.icd_alerts import apex_2fa_setup as S
from automations.icd_alerts import apex_signin as AS


class _G:
    @staticmethod
    def launch_args():
        return {}


class _Chromium:
    def __init__(self, fails):
        self.fails, self.calls = fails, 0

    def launch_persistent_context(self, *a, **k):
        self.calls += 1
        if self.calls <= self.fails:
            raise RuntimeError("Failed to create a ProcessSingleton")
        return "ctx"


class _P:
    def __init__(self, fails):
        self.chromium = _Chromium(fails)


class LaunchRetry(unittest.TestCase):
    def test_busy_profile_then_free(self):
        p = _P(fails=2)
        freed = []
        ctx = S.launch_window(p, "/x", _G, log=lambda *_: None, wait_s=0,
                              free=lambda d, log: freed.append(d))
        self.assertEqual(ctx, "ctx")
        self.assertEqual(p.chromium.calls, 3)
        self.assertEqual(freed, ["/x"])      # leftover holder ended ONCE

    def test_free_profile_launch_never_frees(self):
        freed = []
        S.launch_window(_P(fails=0), "/x", _G, log=lambda *_: None, wait_s=0,
                        free=lambda d, log: freed.append(d))
        self.assertEqual(freed, [])

    def test_never_frees_raises_the_real_error(self):
        p = _P(fails=99)
        with self.assertRaises(RuntimeError):
            S.launch_window(p, "/x", _G, log=lambda *_: None, wait_s=0,
                            free=lambda d, log: 0)
        self.assertEqual(p.chromium.calls, S.LAUNCH_TRIES)


class BoxesNeverHoldTheWindow(unittest.TestCase):
    """2026-11-25: the 12:27 finish window waited on "Apex wants one more
    click" (OK never pressed), kept the profile, and the next two crashed."""

    class _SlowAsk:
        def __init__(self):
            self.gate = threading.Event()

        def message(self, body, error=False):
            self.gate.wait(5)

    def test_say_returns_at_once(self):
        ask = self._SlowAsk()
        t0 = time.time()
        S.say(ask, "hi")
        self.assertLess(time.time() - t0, 1)
        ask.gate.set()

    def test_backup_photo_waits_for_ok(self):
        ask = self._SlowAsk()
        threading.Timer(0.3, ask.gate.set).start()
        t = S.say(ask, S.SAY_BACKUP, wait_s=3)
        self.assertFalse(t.is_alive())


class LockKnowsItsHolder(unittest.TestCase):
    def setUp(self):
        d = tempfile.mkdtemp()
        self.p = mock.patch.object(AS, "APEX_SIGNIN_LOCK", Path(d) / "l")
        self.p.start()

    def tearDown(self):
        self.p.stop()

    @unittest.skipIf(os.name == "nt", "pid check is Mac/Linux")
    def test_live_holder_is_open_however_old(self):
        AS.APEX_SIGNIN_LOCK.write_text("2026-11-25T12:27:00 %d" % os.getpid())
        self.assertTrue(AS.signin_open())

    @unittest.skipIf(os.name == "nt", "pid check is Mac/Linux")
    def test_dead_holder_is_not_open(self):
        AS.APEX_SIGNIN_LOCK.write_text("2026-11-25T12:27:00 999999")
        self.assertFalse(AS.signin_open())

    def test_old_lock_keeps_ten_minute_rule(self):
        import datetime as dt
        AS.APEX_SIGNIN_LOCK.write_text("2026-11-25T12:27:00")
        self.assertFalse(AS.signin_open(now=dt.datetime(2026, 11, 25, 12, 40)))
        self.assertTrue(AS.signin_open(now=dt.datetime(2026, 11, 25, 12, 30)))

    def test_mark_open_writes_pid(self):
        AS.mark_open()
        self.assertTrue(AS.APEX_SIGNIN_LOCK.read_text().endswith(" %d" % os.getpid()))


class CrashLine(unittest.TestCase):
    def test_summary_carries_the_message(self):
        try:
            raise RuntimeError("Target page, context or browser has been closed\nmore")
        except RuntimeError as e:
            summary, detail = S.crash_line("finish", e)
        self.assertEqual(summary, "finish crashed (RuntimeError: Target page, "
                                  "context or browser has been closed)")
        self.assertIn("Traceback", detail)




class NoBareSleepWithWindowOpen(unittest.TestCase):
    """Jairo 2026-11-30: the guard routes every request; a time.sleep while the
    window waits for his click held the request his click made, the page spun
    forever and we logged 'not pressed'. Waits must pump Playwright."""

    def test_only_the_launch_retry_sleeps(self):
        import inspect
        from automations.icd_alerts import apex_2fa_setup as S
        for fn in (S._run, S._finish, S._payroll_opens):
            self.assertNotIn("time.sleep(", inspect.getsource(fn), fn.__name__)

    def test_payroll_route_never_sleeps(self):
        # 12/01 13:25: same hold on the in-app Payroll link and the period
        # picker -- the pull and the finish check both walk this route.
        import inspect
        from automations.carlos_payroll_pull import run as AP
        from automations.icd_alerts import pnl
        for fn in (AP.goto_payroll_entry, AP._dismiss_modal, AP._collapse_sidebar,
                   AP._open_dropdown, AP.list_periods, AP.export_period,
                   pnl.to_payroll):
            self.assertNotIn("time.sleep(", inspect.getsource(fn), fn.__name__)


class FinishedButBounced(unittest.TestCase):
    """Jairo 2026-12-01 13:25: Verify went through ('Your account is set up
    with multi-factor authentication') but every page still landed on that
    2FA page. Lucy signs in again by herself; his window is never reopened."""

    class _Ctx:
        def __init__(self):
            self.cleared = 0

        def clear_cookies(self):
            self.cleared += 1

    class _Pg:
        def __init__(self, url, body):
            self.url, self.body = url, body
            self.context = FinishedButBounced._Ctx()

        def inner_text(self, sel, timeout=None):
            return self.body

    URL = "https://apex.herbjoyent.com/Identity/Account/Manage/TwoFactorAuthentication"
    ON = "Two-factor authentication (2FA) Your account is set up with multi-factor authentication."
    PICK = "Two-factor authentication (2FA) Select a 2FA option"

    def test_bounced_only_when_2fa_already_on(self):
        from automations.icd_alerts import apex_login as L
        self.assertTrue(L.mfa_on_but_bounced(self._Pg(self.URL, self.ON)))
        self.assertFalse(L.mfa_on_but_bounced(self._Pg(self.URL, self.PICK)))
        self.assertFalse(L.mfa_on_but_bounced(
            self._Pg("https://apex.herbjoyent.com/payrolls", self.ON)))

    def test_sign_in_again_drops_the_old_session(self):
        from automations.icd_alerts import apex_login as L
        pg = self._Pg(self.URL, self.ON)
        with mock.patch.object(L, "sign_in", return_value=(True, "signed in")) as si:
            self.assertEqual(L.sign_in_again(pg, {"username": "u"}, log=lambda *_: None),
                             (True, "signed in"))
        self.assertEqual(pg.context.cleared, 1)
        si.assert_called_once()

    def test_finish_check_signs_in_again_then_opens(self):
        from automations.icd_alerts import apex_2fa_setup as S
        from automations.icd_alerts import apex_login as L
        from automations.icd_alerts import pnl
        pg = self._Pg(self.URL, self.ON)
        tries = []

        def to_payroll(page):
            tries.append(page.context.cleared)
            if not page.context.cleared:
                raise RuntimeError("Payroll Entry did not load")

        with mock.patch.object(pnl, "to_payroll", side_effect=to_payroll), \
                mock.patch.object(L, "sign_in", return_value=(True, "signed in")):
            self.assertTrue(S._payroll_opens(pg, {"username": "u"}, log=lambda *_: None))
        self.assertEqual(tries, [0, 1])

    def test_finish_check_does_not_resign_on_the_pick_page(self):
        from automations.icd_alerts import apex_2fa_setup as S
        from automations.icd_alerts import apex_login as L
        from automations.icd_alerts import pnl
        pg = self._Pg(self.URL, self.PICK)
        with mock.patch.object(pnl, "to_payroll", side_effect=RuntimeError("x")), \
                mock.patch.object(L, "sign_in") as si:
            self.assertFalse(S._payroll_opens(pg, {"username": "u"}, log=lambda *_: None))
        si.assert_not_called()
        self.assertEqual(pg.context.cleared, 0)

    def test_no_window_once_he_finished(self):
        from automations.icd_alerts import pnl
        self.assertIn(pnl.MFA_ON_SIGN, "page /Identity/Account/Manage/TwoFactorAuthentication "
                      "says 'Your account is set up with multi-factor authentic'")
        from automations.icd_alerts import apex_login as L
        self.assertEqual(pnl.MFA_ON_SIGN, L.MFA_ON_SIGN)


class _Loc:
    def __init__(self, texts):
        self.texts = texts

    def all_inner_texts(self):
        return self.texts


class _Page:
    def __init__(self, texts=()):
        self.texts, self.waited = list(texts), []

    def locator(self, sel):
        return _Loc(self.texts)

    def wait_for_timeout(self, ms):
        self.waited.append(ms)


class _Guard:
    def __init__(self, stopped):
        self.stopped = stopped


class VerifyMissTests(unittest.TestCase):
    """Jairo 2026-12-01 09:10: 'Verify not pressed' -- or pressed and refused?
    The alert now says which, from the watch guard's list of POSTs."""
    EP = "POST apex.herbjoyent.com/Identity/Account/Manage/EnableAuthenticator"

    def test_no_post_is_not_pressed(self):
        g = _Guard({"POST apex.herbjoyent.com/Identity/Account/Manage/"
                    "TwoFactorAuthentication": 1})
        self.assertEqual(S._verify_miss(g, _Page()),
                         "Verify not pressed in 5 min")

    def test_post_with_red_text(self):
        got = S._verify_miss(_Guard({self.EP: 2}),
                             _Page(["Verification code is invalid.", ""]))
        self.assertIn("Verify pressed 2 times", got)
        self.assertIn("Verification code is invalid.", got)

    def test_post_without_red_text(self):
        got = S._verify_miss(_Guard({self.EP: 1}), _Page())
        self.assertIn("Verify pressed 1 time but", got)
        self.assertIn("no error text", got)

    def test_waiter_uses_the_page_not_time_sleep(self):
        p = _Page()
        with mock.patch.object(time, "sleep") as sl:
            S._waiter(p)(2.5)
        sl.assert_not_called()
        self.assertEqual(p.waited, [2500])


class _Box:
    def __init__(self, present=True, value=""):
        self.present, self.value, self.filled = present, value, []

    @property
    def first(self):
        return self

    def count(self):
        return 1 if self.present else 0

    def input_value(self):
        return self.value

    def fill(self, v):
        self.filled.append(v)
        self.value = v


class _ConfigurePage(_Page):
    def __init__(self, pw_present=True, pw_value=""):
        super().__init__()
        self.pw = _Box(pw_present, pw_value)
        self.code = _Box()

    def locator(self, sel):
        from automations.icd_alerts import apex_login as L
        return self.pw if sel == L._PASS else self.code


class FillConfigureTests(unittest.TestCase):
    """Jairo 2026-12-01 10:08: Apex's configure page also asks for the
    current password; Verify with only the code said 'Password is required.'"""
    KEY = "JBSWY3DPEHPK3PXP"

    def test_password_and_code_typed(self):
        p = _ConfigurePage()
        S._fill_configure(p, "pw1", self.KEY)
        self.assertEqual(p.pw.filled, ["pw1"])
        self.assertEqual(len(p.code.filled), 1)

    def test_no_password_box_still_types_code(self):
        p = _ConfigurePage(pw_present=False)
        S._fill_configure(p, "pw1", self.KEY)
        self.assertEqual(p.pw.filled, [])
        self.assertEqual(len(p.code.filled), 1)

    def test_password_already_there_left_alone(self):
        p = _ConfigurePage(pw_value="pw1")
        S._fill_configure(p, "pw1", self.KEY)
        self.assertEqual(p.pw.filled, [])


class _ScreenPage(_Page):
    url = "https://apex.herbjoyent.com/Identity/Account/Manage/EnableAuthenticator"

    def evaluate(self, js):
        return {"say": ["Configure authenticator app"], "btn": ["Verify"],
                "box": ["Input.Password", "Input.Code"], "opt": []}


class ScreenInAlertTests(unittest.TestCase):
    """Eve 2026-12-01: every failed ending carries what the screen showed, so
    nobody has to ask the owner for a screenshot."""

    def test_failed_ending_gets_the_screen(self):
        end = ["finish: pressed Use Authenticator (same key), but Verify pressed"]
        S._add_screen(end, _ScreenPage(["Password is required."]))
        self.assertIn("[screen: page /Identity/Account/Manage/EnableAuthenticator", end[0])
        self.assertIn("Password is required.", end[0])
        self.assertIn("Verify", end[0])

    def test_done_is_left_alone(self):
        end = ["DONE (finish, same key) -- payroll opens"]
        S._add_screen(end, _ScreenPage())
        self.assertEqual(end, ["DONE (finish, same key) -- payroll opens"])

    def test_no_page_is_left_alone(self):
        end = ["finish: no saved login on this computer -- needs the setup"]
        S._add_screen(end, None)
        self.assertNotIn("[screen:", end[0])

    def test_throttle_ignores_the_screen_tail(self):
        import datetime as dt
        with tempfile.TemporaryDirectory() as d,                 mock.patch.object(S, "_told_path", lambda: Path(d) / "t.json"):
            now = dt.datetime(2026, 12, 1, 10, 0)
            self.assertTrue(S.worth_telling("x [screen: a]", now=now))
            self.assertFalse(S.worth_telling(
                "x [screen: b]", now=now + dt.timedelta(minutes=60)))


class OwnerGetsTheKeyForHisPhone(unittest.TestCase):
    """Jairo 2026-12-01: once 2FA was on he could not sign in by hand -- the
    key lived only in Lucy's file. The setup now shows it for his phone."""
    KEY = "JBSWY3DPEHPK3PXPJBSWY3DPEHPK3PXP"

    class _Ask:
        def __init__(self):
            self.said = []

        def message(self, body, error=False):
            self.said.append((body, error))

    def test_key_in_groups_of_four(self):
        from automations.icd_alerts import apex_2fa_setup as S
        txt = S.phone_text(self.KEY.lower())
        self.assertIn("JBSW Y3DP EHPK 3PXP JBSW Y3DP EHPK 3PXP", txt)
        self.assertIn("Google Authenticator", txt)

    def test_phone_command_shows_saved_key(self):
        from unittest import mock
        from automations.icd_alerts import apex_2fa_setup as S
        ask = self._Ask()
        with mock.patch.object(S.L, "creds", return_value={
                "username": "u", "password": "p", "totp_key": self.KEY}):
            self.assertEqual(S.show_phone_key(ask=ask, wait_s=3), 0)
        self.assertIn("JBSW", ask.said[0][0])
        self.assertFalse(ask.said[0][1])

    def test_phone_command_without_setup(self):
        from unittest import mock
        from automations.icd_alerts import apex_2fa_setup as S
        ask = self._Ask()
        with mock.patch.object(S.L, "creds", return_value={}):
            self.assertEqual(S.show_phone_key(ask=ask, wait_s=3), 1)
        self.assertTrue(ask.said[0][1])

    def test_both_flows_show_the_phone_step(self):
        import inspect
        from automations.icd_alerts import apex_2fa_setup as S
        for fn in (S._run, S._finish):
            self.assertIn("phone_text(key)", inspect.getsource(fn), fn.__name__)


if __name__ == "__main__":
    unittest.main()


class AlreadySetUpAsksForNothing(unittest.TestCase):
    """Running the setup again on a Mac that has it must not re-enrol.

    `_run` opens with the user name and password boxes, and the step after the
    text-message code is pressing Verify on Apex's "Configure authenticator
    app" page -- which MINTS A NEW KEY and retires the one Lucy signs in with,
    along with the matching entry on the owner's phone.

    Caught one step short on 2026-12-11, part-way through a second run on an
    office machine set up the week before: the owner was asked for a code from
    his phone and said so. A real enrolment needs him stood at that Mac with
    the phone, so a wasted run costs somebody a trip and a finished one costs
    a working login.
    """

    def _creds(self, value):
        return mock.patch.object(S.L, "creds", lambda: value)

    def test_a_machine_already_set_up_is_told_so_and_asked_nothing(self):
        said = []
        with self._creds({"username": "u", "password": "p", "totp_key": "K" * 16}), \
                mock.patch.object(S, "run", lambda *a, **k: self.fail(
                    "run() must not be reached on a machine already set up")), \
                mock.patch.object(S, "already_set_up",
                                  lambda *a, **k: said.append("told") or 0):
            self.assertEqual(0, S.main([]))
        self.assertEqual(["told"], said)

    def test_a_machine_with_no_setup_still_runs(self):
        ran = []
        with self._creds({}), \
                mock.patch.object(S, "run", lambda *a, **k: ran.append("ran") or 0):
            self.assertEqual(0, S.main([]))
        self.assertEqual(["ran"], ran)

    def test_half_finished_setup_falls_through_and_finishes(self):
        """`creds()` answers {} unless all three are saved, so a setup that
        stopped after the password still completes rather than being told it
        is done."""
        ran = []
        with self._creds({}), \
                mock.patch.object(S, "run", lambda *a, **k: ran.append("ran") or 0):
            S.main([])
        self.assertEqual(["ran"], ran)

    def test_again_re_enrols_but_warns_first(self):
        warned, ran = [], []
        with self._creds({"username": "u", "password": "p", "totp_key": "K" * 16}), \
                mock.patch.object(S, "say",
                                  lambda ask, body, **k: warned.append(body)), \
                mock.patch.object(S, "run", lambda *a, **k: ran.append("ran") or 0):
            S.main(["--again"])
        self.assertEqual(["ran"], ran)
        self.assertTrue(warned, "--again must say the existing key stops working")
        self.assertIn("stops working", warned[0])

    def test_phone_still_works_on_a_set_up_machine(self):
        """--phone is the read-only way to see the key again, and is what the
        guard points people at -- so it must not be swallowed by it."""
        shown = []
        with self._creds({"username": "u", "password": "p", "totp_key": "K" * 16}), \
                mock.patch.object(S, "show_phone_key",
                                  lambda *a, **k: shown.append("shown") or 0):
            self.assertEqual(0, S.main(["--phone"]))
        self.assertEqual(["shown"], shown)
