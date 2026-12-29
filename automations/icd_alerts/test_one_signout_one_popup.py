"""One sign-out, one pop-up (Megan 2026-12-28, Roshan's office): being kicked
out of My Service Cloud must not ask for OwnerVille or AppStream too."""
import unittest
from unittest import mock

from automations.icd_alerts import finish_setup as F, ov_read, run as RUN

QUIET = lambda *a, **k: None  # noqa: E731
STEPS = ("_update", "_boot_job", "_never_sleeps", "_saraplus",
         "_service_cloud", "_ownerville", "_resume_push",
         "_leader_in_calendar", "_onboarding_board")


class OwnerVilleOnlyWhenAPersonIsNeeded(unittest.TestCase):
    def _step(self, held="", person=False, locked=False):
        with mock.patch.object(ov_read, "held_on_lock", lambda: locked), \
             mock.patch.object(ov_read, "ov_hold_message", lambda: held), \
             mock.patch.object(ov_read, "needs_password_box", lambda: person), \
             mock.patch.object(RUN, "cmd_set_ownerville_login",
                               return_value=0) as window:
            return F._ownerville(QUIET), window.called

    def test_one_failed_try_opens_nothing(self):
        said, opened = self._step("will try once more after 11:42")
        self.assertFalse(opened)
        self.assertNotIn("needs", said)     # the summary would say "run again"

    def test_stopped_for_good_still_asks(self):
        self.assertEqual(self._step("stopped trying", True), ("done", True))

    def test_nothing_wrong_opens_nothing(self):
        self.assertFalse(self._step()[1])


class ABoxSignOutIsOnlyABoxSignIn(unittest.TestCase):
    def _run(self, box, saved=True, **kw):
        ran, lines = [], []

        def step(name):
            def fn(log):
                ran.append(name)
                return box if name == "_service_cloud" else "done"
            return fn
        with mock.patch.multiple(F, **{n: step(n) for n in STEPS}), \
             mock.patch.object(F.C, "appstream_creds",
                               lambda: {"username": "x"} if saved else {}):
            rc = F.run(log=lines.append, **kw)
        return ran, rc, "\n".join(lines)

    def test_appstream_is_left_alone(self):
        ran, rc, text = self._run("done")
        self.assertNotIn("_resume_push", ran)
        self.assertNotIn("_leader_in_calendar", ran)
        self.assertEqual(rc, 0)
        self.assertIn("All set", text)

    def test_a_box_sign_in_nobody_finished_still_says_so(self):
        self.assertEqual(self._run("still needs signing in")[1], 1)

    def test_a_first_install_gets_every_step(self):
        self.assertIn("_resume_push", self._run("done", saved=False)[0])

    def test_box_fine_or_not_sold_gets_every_step(self):
        for said in ("already working", "not needed for this office"):
            self.assertIn("_resume_push", self._run(said)[0], said)

    def test_skip_box_gets_every_step(self):
        self.assertIn("_resume_push", self._run("done", skip_box=True)[0])


if __name__ == "__main__":
    unittest.main()
