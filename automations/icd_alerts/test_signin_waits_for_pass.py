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
        # OwnerVille's callers: the old timer, then submit, box or no box.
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

    def test_a_skip_lands_on_the_health_row(self):
        self.RP._note_skip("the onboarding board was reading ApplicantStream")
        st = json.loads((self.tmp / "state.json").read_text())
        self.assertIn("onboarding board", st["last_skip"]["why"])
        src = pathlib.Path(self.RP.__file__).read_text()
        self.assertIn('"last_skip": st.get("last_skip")', src)


if __name__ == "__main__":
    unittest.main()
