"""How often Lucy may type a login that keeps failing, so that no owner's
account gets locked (Eve 2026-12-29)."""
import datetime as dt
import json
import pathlib
import tempfile
import unittest
from unittest import mock

from automations.icd_alerts import config as C, ov_read as OV, sara_read as SR
from automations.shared import ownerville_knocks as K

quiet = lambda *a, **k: None  # noqa: E731
FORM = "https://www.saraplus.com/e/servicepages/login.aspx"


class _Timeout(Exception):
    pass


_Timeout.__name__ = "TimeoutError"


class _Page:
    url = FORM

    def evaluate(self, js):
        return FORM


class SaraPlus(unittest.TestCase):
    def setUp(self):
        d = pathlib.Path(tempfile.mkdtemp())
        self.pw, self.typed, self.answer = "old", 0, None
        for p in (mock.patch.object(C, "SARA_STOP_PATH", d / "stop.json"),
                  mock.patch.object(C, "CREDS_PATH", d / "creds.json"),
                  mock.patch.object(C, "app_dir", lambda: d),
                  mock.patch.object(SR, "LOGIN_TIMEOUTS_PATH", d / "t.txt"),
                  mock.patch.object(SR, "SESSION_PATH", d / "s.txt"),
                  mock.patch.object(SR, "note_trust", quiet),
                  mock.patch.object(SR, "_remember_session", quiet),
                  mock.patch.object(C, "creds", lambda: {"email": "e",
                                                         "password": self.pw}),
                  mock.patch.object(SR.S, "_login", self._login),
                  mock.patch("automations.icd_alerts.relay.report_fault")):
            p.start()
            self.addCleanup(p.stop)

    def _login(self, *a, **k):
        self.typed += 1
        if self.answer:
            raise self.answer
        return "root"

    def _sweeps(self, n):
        last = None
        for _ in range(n):
            try:
                last = SR._sign_in_raw(_Page(), log=quiet)
            except Exception as e:  # noqa: BLE001
                last = e
        return last

    def _later(self, **kw):
        stop = json.loads(C.SARA_STOP_PATH.read_text())
        stop["until"] = (dt.datetime.fromisoformat(stop["until"])
                         - dt.timedelta(**kw)).isoformat()
        C.SARA_STOP_PATH.write_text(json.dumps(stop))

    def _refuse(self):
        self.answer = SR.S.SaraError(
            "still on the login page; page says: REJECTED")

    def test_three_refusals_then_nothing_is_typed(self):
        self._refuse()
        last = self._sweeps(20)
        self.assertEqual(self.typed, 3)
        # the words cmd_once and post.py open the box and the DM on
        self.assertIn("did not accept that email and password", str(last))

    def test_then_one_try_a_day(self):
        self._refuse()
        self._sweeps(5)
        self._later(hours=25)
        self._sweeps(5)
        self.assertEqual(self.typed, 4)

    def test_a_bounce_without_a_reason_is_not_a_refusal(self):
        self.answer = SR.S.SaraError(
            "still on the login page; page says: nothing")
        self._sweeps(6)
        self.assertEqual(self.typed, 6)

    def test_a_new_password_is_tried_at_once(self):
        self._refuse()
        self._sweeps(5)
        self.pw, self.answer = "today", None
        self.assertEqual(self._sweeps(1), "root")
        self.assertFalse(C.SARA_STOP_PATH.exists())

    def test_typing_the_same_password_again_is_tried_too(self):
        self._refuse()
        self._sweeps(5)
        C.save_creds("e", "old")
        self.answer = None
        self.assertEqual(self._sweeps(1), "root")

    def test_a_hanging_login_slows_to_every_three_hours(self):
        self.answer = _Timeout("Timeout 30000ms exceeded.")
        last = self._sweeps(20)
        self.assertEqual(self.typed, SR.STUCK_BOX_FROM_HANG)
        self.assertTrue(SR.stuck_box_due(last))     # the box still opens
        self._later(hours=4)
        self._sweeps(5)
        self.assertEqual(self.typed, SR.STUCK_BOX_FROM_HANG + 1)


class OwnerVille(unittest.TestCase):
    def setUp(self):
        d = pathlib.Path(tempfile.mkdtemp())
        self.cr = {"username": "u", "password": "typo"}
        for p in (mock.patch.object(C, "OV_HOLD_PATH", d / "hold.json"),
                  mock.patch.object(C, "OV_CREDS_PATH", d / "creds.json"),
                  mock.patch.object(C, "app_dir", lambda: d),
                  mock.patch.object(C, "ownerville_creds", lambda: self.cr)):
            p.start()
            self.addCleanup(p.stop)

    def _session(self, tokens, state="passed"):
        def login(*a, log=print, **k):
            if state == "waiting":
                raise K.SecurityCheckPending("no")
            log("security check: %s" % state)
        with mock.patch.object(K, "capture_rqst", side_effect=tokens), \
                mock.patch.object(K, "login", side_effect=login) as lg:
            try:
                # The login page again: OwnerVille's only way of saying no.
                OV._session(mock.Mock(**{"inner_text.return_value": "Ownerville Login"}),
                            log=quiet)
            except OV.KnocksProblem:
                pass
        return lg.call_count

    def test_a_refused_typed_password_is_never_tried_alone(self):
        self.assertEqual(self._session([None, None]), 1)    # the box's proof
        self.assertTrue(OV.stop_if_refused(log=quiet))
        self.assertEqual(self._session([None]), 0)
        self.assertTrue(OV.needs_password_box())

    def test_not_even_after_a_sign_in_by_hand_ends(self):
        self._session([None, None])
        OV.stop_if_refused(log=quiet)
        OV.clear_ov_hold()                                  # ov_signin did it
        self.assertEqual(self._session(["live"]), 0)
        self.assertEqual(self._session([None]), 0)
        self.assertTrue(OV.needs_password_box())

    def test_typing_again_is_tried(self):
        self._session([None, None])
        OV.stop_if_refused(log=quiet)
        C.save_ownerville_creds("u", "typo")
        self.assertEqual(self._session([None, "tok"]), 1)

    def test_a_check_that_did_not_pass_does_not_stop_it(self):
        self._session([None, None], state="waiting")   # asked again after
        self.assertFalse(OV.stop_if_refused(log=quiet))
        self.assertFalse(C.ov_refused_path().exists())


if __name__ == "__main__":
    unittest.main()
