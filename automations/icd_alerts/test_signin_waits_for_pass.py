"""The AppStream form never goes in while the security box is still thinking.

12/9, Raf's and Trang's computers from ~7:40: every sign-in came back to a
fresh login page reading "Please complete the security check" -- the form was
sent on a fixed 60s timer with the box's pass still empty. These pin the fix:
wait for the pass itself, never send it empty, one fresh page, then give up.
"""
from __future__ import annotations

import json
import pathlib
import tempfile
import unittest
from unittest import mock

from automations.shared import ownerville_knocks as K


class FakePage:
    """Hands back one token length per evaluate() call (the last repeats)."""

    def __init__(self, lengths):
        self.lengths = list(lengths)
        self.waited = 0

    def evaluate(self, js, arg=None):
        return self.lengths.pop(0) if len(self.lengths) > 1 else self.lengths[0]

    def wait_for_timeout(self, ms):
        self.waited += ms


class TheBoxIsRead(unittest.TestCase):

    def test_states(self):
        self.assertEqual(K.security_check_state(FakePage([752])), "passed")
        self.assertEqual(K.security_check_state(FakePage([0])), "waiting")
        self.assertEqual(K.security_check_state(FakePage([-1])), "none")

    def test_unreadable_is_none_so_the_old_path_runs(self):
        page = mock.Mock()
        page.evaluate.side_effect = RuntimeError("detached")
        self.assertEqual(K.security_check_state(page), "none")

    def test_waits_until_it_passes(self):
        page = FakePage([0, 0, 0, 752])
        self.assertEqual(K.wait_for_check(page, step_ms=3000), "passed")
        self.assertEqual(page.waited, 9000)

    def test_gives_up_at_the_budget(self):
        page = FakePage([0])
        self.assertEqual(K.wait_for_check(page, budget_ms=9000, step_ms=3000),
                         "waiting")
        self.assertEqual(page.waited, 9000)

    def test_no_box_is_no_wait(self):
        page = FakePage([-1])
        self.assertEqual(K.wait_for_check(page), "none")
        self.assertEqual(page.waited, 0)

    def test_the_fixed_waits_are_not_shortened(self):
        self.assertGreaterEqual(K.CLOUDFLARE_WAIT_MS, 20_000)
        self.assertGreaterEqual(K.PRE_SUBMIT_PAUSE_MS, 20_000)


def _drive(lengths, *, wait_for_pass):
    """Run K.login on a mock page whose box reports `lengths`; return
    whether the final submit was clicked."""
    page = mock.MagicMock()
    page.evaluate.side_effect = lambda js, arg=None: (
        lengths.pop(0) if len(lengths) > 1 else lengths[0])
    clicked = []
    final = mock.Mock()
    final.click.side_effect = lambda **kw: clicked.append(True)

    def by_role(role, name=None):
        m = mock.MagicMock()
        if name is K._FINAL_SUBMIT_NAME:
            m.first = final
        else:
            m.first.is_visible.return_value = False
        return m
    page.get_by_role.side_effect = by_role
    with mock.patch.object(K, "page_says_locked", return_value=False):
        try:
            K.login(page, "u", "p", log=lambda *_: None,
                    wait_for_pass=wait_for_pass)
            raised = None
        except K.SecurityCheckPending as e:
            raised = e
    return bool(clicked), raised


class TheFormIsNeverSentEmpty(unittest.TestCase):

    def test_an_unpassed_box_is_not_submitted(self):
        clicked, raised = _drive([0], wait_for_pass=True)
        self.assertFalse(clicked)
        self.assertIsNotNone(raised)

    def test_a_passed_box_is_submitted(self):
        clicked, raised = _drive([0, 0, 752], wait_for_pass=True)
        self.assertTrue(clicked)
        self.assertIsNone(raised)

    def test_callers_that_did_not_ask_are_unchanged(self):
        # A caller that does not ask: the old timer, then submit, box or no box.
        clicked, raised = _drive([0], wait_for_pass=False)
        self.assertTrue(clicked)
        self.assertIsNone(raised)


class ThePushSignIn(unittest.TestCase):

    def setUp(self):
        from automations.icd_alerts import resume_push as RP
        self.RP = RP
        self.tmp = pathlib.Path(tempfile.mkdtemp())
        self.patches = [
            mock.patch.object(RP.C, "appstream_creds",
                              return_value={"username": "u", "password": "p"}),
            mock.patch.object(RP, "_on_console", return_value=False),
            mock.patch.object(RP, "LOGIN_POLL_SECONDS", 0),
            mock.patch.object(RP, "describe_page", return_value="x"),
            mock.patch.object(RP, "STATE_PATH", self.tmp / "state.json"),
        ]
        for p in self.patches:
            p.start()

    def tearDown(self):
        for p in self.patches:
            p.stop()

    def test_one_fresh_page_then_gives_up(self):
        calls = []

        def login(*a, **kw):
            calls.append(kw.get("wait_for_pass"))
            raise K.SecurityCheckPending("not passed")
        with mock.patch.object(K, "login", side_effect=login):
            ok = self.RP.sign_in(mock.MagicMock(), mock.MagicMock(),
                                 log=lambda *_: None, profile=self.tmp)
        self.assertFalse(ok)
        self.assertEqual(calls, [True, True])

    def test_a_pass_on_the_first_go_is_not_repeated(self):
        with mock.patch.object(K, "login") as login:
            self.RP.sign_in(mock.MagicMock(), mock.MagicMock(),
                            log=lambda *_: None, profile=self.tmp)
        self.assertEqual(login.call_count, 1)

    def test_every_failed_sign_in_is_recorded(self):
        page = mock.MagicMock()
        page.evaluate.return_value = 0          # box there, never passed
        page.title.return_value = "Login"
        with mock.patch.object(self.RP, "PROFILE_DIR", self.tmp), \
                mock.patch.object(K, "login",
                                  side_effect=K.SecurityCheckPending("no")):
            self.RP.sign_in(page, mock.MagicMock(), log=lambda *_: None,
                            profile=self.tmp)
            self.RP.sign_in(page, mock.MagicMock(), log=lambda *_: None,
                            profile=self.tmp)
        st = json.loads((self.tmp / "state.json").read_text())
        last = st["last_signin"]
        self.assertEqual(last["how"], "failed")
        self.assertEqual(last["tries"], ["check never passed"] * 2)
        self.assertEqual(last["check"], "waiting")
        self.assertEqual(last["title"], "Login")
        self.assertEqual(st["signin_today"]["failed"], 2)

    def test_a_good_session_is_recorded_as_kept(self):
        (self.tmp / ".appstream_account").write_text("u")
        with mock.patch.object(self.RP, "PROFILE_DIR", self.tmp), \
                mock.patch.object(self.RP, "_on_console", return_value=True):
            self.assertTrue(self.RP.sign_in(mock.MagicMock(), mock.MagicMock(),
                                            log=lambda *_: None,
                                            profile=self.tmp))
        st = json.loads((self.tmp / "state.json").read_text())
        self.assertEqual(st["last_signin"]["how"], "kept")
        self.assertEqual(st["signin_today"]["kept"], 1)

    def test_the_boards_sign_in_is_not_the_pushs(self):
        board = self.tmp / "board-profile"
        board.mkdir()
        with mock.patch.object(K, "login",
                               side_effect=K.SecurityCheckPending("no")):
            self.RP.sign_in(mock.MagicMock(), mock.MagicMock(),
                            log=lambda *_: None, profile=board)
        self.assertFalse((self.tmp / "state.json").exists())

    def test_the_health_row_carries_it_and_never_a_scrubbed_word(self):
        src = pathlib.Path(self.RP.__file__).read_text()
        self.assertIn('"last_signin": st.get("last_signin")', src)
        self.assertIn('"signin_today":', src)
        # the relay blanks anything after key/token/password + ':' -- none of
        # the new field names or values may be one of those words
        from automations.icd_alerts import relay as R
        for word in ("last_signin", "signin_today", "how", "tries", "check",
                     "title", "kept", "in", "failed", "check never passed"):
            self.assertNotIn(word, R._SECRET_KEYS)

    def test_a_skip_lands_on_the_health_row(self):
        self.RP._note_skip("the onboarding board was reading ApplicantStream")
        st = json.loads((self.tmp / "state.json").read_text())
        self.assertIn("onboarding board", st["last_skip"]["why"])
        src = pathlib.Path(self.RP.__file__).read_text()
        self.assertIn('"last_skip": st.get("last_skip")', src)


class AChromeThatCannotPassIsRestarted(unittest.TestCase):
    """Raf 12/9: the push's Chrome never passed the check, two tries a run,
    while the board's Chrome on the same computer read ApplicantStream."""

    def setUp(self):
        from automations.icd_alerts import resume_push as RP
        self.RP = RP
        self.stuck = {"how": "failed",
                      "tries": ["check never passed", "check never passed"]}

    def test_every_try_unpassed_on_an_old_chrome_restarts(self):
        self.assertTrue(self.RP.check_restart_due(self.stuck, 1300))

    def test_a_fresh_chrome_is_left_alone(self):
        self.assertFalse(self.RP.check_restart_due(self.stuck, 20))
        self.assertFalse(self.RP.check_restart_due(self.stuck, None))

    def test_any_other_failure_is_not_this(self):
        RP = self.RP
        self.assertFalse(RP.check_restart_due(
            {"how": "failed", "tries": ["check never passed", "TimeoutError"]}, 1300))
        self.assertFalse(RP.check_restart_due({"how": "failed", "tries": ["sent"]}, 1300))
        self.assertFalse(RP.check_restart_due({"how": "failed", "tries": []}, 1300))
        self.assertFalse(RP.check_restart_due({"how": "in", "tries": ["sent"]}, 1300))
        self.assertFalse(RP.check_restart_due(None, 1300))

    def test_the_floor_is_an_hour_not_the_indeed_day(self):
        self.assertEqual(self.RP.CHECK_RESTART_MIN_AGE_MIN, 60)
        self.assertGreater(self.RP.RESTART_MIN_AGE_MIN,
                           self.RP.CHECK_RESTART_MIN_AGE_MIN)

    def test_the_push_quits_it_after_the_run_waiting_for_the_board(self):
        src = pathlib.Path(self.RP.__file__).read_text()
        body = src[src.index("        if restart_for_check:"):]
        body = body[:body.index("        if guard:")]
        self.assertIn("_quit_lucy_chrome()", body)        # not force=True
        self.assertNotIn("force=True", body)
        self.assertIn('["restarted"]', body)


if __name__ == "__main__":
    unittest.main()
