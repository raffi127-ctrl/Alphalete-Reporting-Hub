"""A dead Blue Ink session signs itself back in before anybody is paged.

Nothing here opens a browser or posts: auto_login.login, the saved login and
the refusal mark are all replaced, and alert_dead's incident_thread is too.
"""
from __future__ import annotations

import tempfile
import unittest
from pathlib import Path
from unittest import mock

from automations.blueink_docs import auto_login as AL
from automations.blueink_docs import config
from automations.blueink_docs import session_alert as SA

CREDS = {"email": "someone@example.com", "password": "pw-1"}


class Heal(unittest.TestCase):

    def setUp(self):
        self.mark = Path(tempfile.mkdtemp()) / ".blueink_storage_state.json.refused"
        self._p = [mock.patch.object(SA, "_refused_path", lambda: self.mark),
                   mock.patch.object(SA, "_machine", lambda: "Lucy 2")]
        for p in self._p:
            p.start()

    def tearDown(self):
        for p in self._p:
            p.stop()

    def _heal(self, creds=CREDS, login=None):
        login = login or mock.Mock(return_value=0)
        with mock.patch.object(config, "login_creds", lambda: dict(creds)), \
             mock.patch.object(AL, "login", login):
            return SA.heal(log=lambda *_: None), login

    def test_a_saved_login_that_works_heals_without_a_post(self):
        (ok, why), login = self._heal()
        self.assertTrue(ok)
        self.assertEqual(why, "")
        login.assert_called_once()

    def test_no_saved_password_says_so_and_types_nothing(self):
        (ok, why), login = self._heal(creds={})
        self.assertFalse(ok)
        self.assertIn("no Blue Ink password is saved on Lucy 2", why)
        login.assert_not_called()

    def test_a_refused_password_is_remembered(self):
        refuse = mock.Mock(side_effect=AL.PasswordRefused("no"))
        (ok, why), _ = self._heal(login=refuse)
        self.assertFalse(ok)
        self.assertIn("turned down", why)
        self.assertTrue(self.mark.exists())

    def test_the_same_refused_password_is_never_typed_again(self):
        """The sweep fires every two hours. Retyping a wrong password on that
        clock is how the account locks and everyone's paperwork stops."""
        self._heal(login=mock.Mock(side_effect=AL.PasswordRefused("no")))
        (ok, why), login = self._heal()
        self.assertFalse(ok)
        self.assertIn("not being typed again", why)
        login.assert_not_called()

    def test_a_changed_password_is_tried_and_clears_the_mark(self):
        self._heal(login=mock.Mock(side_effect=AL.PasswordRefused("no")))
        (ok, _), login = self._heal(creds={"email": CREDS["email"],
                                           "password": "pw-2"})
        self.assertTrue(ok)
        login.assert_called_once()
        self.assertFalse(self.mark.exists())

    def test_other_failures_are_not_remembered_as_a_refusal(self):
        """A page that looked wrong typed no password -- trying again next
        sweep risks nothing, so it must not be locked out."""
        (ok, why), _ = self._heal(
            login=mock.Mock(side_effect=AL.NotSignedIn("page looked odd")))
        self.assertFalse(ok)
        self.assertEqual(why, "page looked odd")
        self.assertFalse(self.mark.exists())

    def test_heal_never_raises(self):
        (ok, why), _ = self._heal(login=mock.Mock(side_effect=OSError("x")))
        self.assertFalse(ok)
        self.assertIn("could not run (OSError)", why)

    def test_the_mark_keeps_no_password(self):
        self._heal(login=mock.Mock(side_effect=AL.PasswordRefused("no")))
        text = self.mark.read_text()
        self.assertNotIn(CREDS["password"], text)
        self.assertNotIn(CREDS["email"], text)

    def test_the_mark_is_gitignored_by_name(self):
        """The repo is public; the mark sits beside the session file and
        must fall under the same ignore rule."""
        import subprocess
        self._p[0].stop()
        try:
            real = SA._refused_path()
        finally:
            self._p[0].start()
        ignored = subprocess.run(["git", "check-ignore", "-q", str(real)],
                                 cwd=str(Path(__file__).resolve().parent),
                                 capture_output=True)
        self.assertEqual(ignored.returncode, 0, "%s is not gitignored" % real)


class TheAlertSendsNobodyToTheMachine(unittest.TestCase):

    def _post(self, why):
        from automations.shared import incident_thread
        with mock.patch.object(incident_thread, "open_or_followup") as post, \
             mock.patch.object(SA, "_machine", lambda: "Lucy 2"):
            SA.alert_dead(RuntimeError("session on this machine has expired"),
                          what_failed="Monday's 7:30am send",
                          send_at_risk=True, why_not_healed=why, dry_run=True)
        return post.call_args.kwargs

    def test_it_says_why_lucy_could_not_heal_it(self):
        kw = self._post("Blue Ink turned down the saved password")
        self.assertIn("Blue Ink turned down the saved password",
                      " ".join(kw["details"]))

    def test_it_never_tells_anyone_to_sign_in_at_lucy_2(self):
        """Megan, 2026-12-06: Carlos never does Blue Ink, she does. The old
        post sent whoever was nearest Lucy 2 (his laptop) to a Google
        sign-in."""
        text = " ".join(self._post("x")["details"]).lower()
        self.assertNotIn("at lucy 2, sign in", text)
        self.assertNotIn("blueink_login --machine", text)
        self.assertIn("nobody has to go to lucy 2", text)
        self.assertIn("megan's laptop", text)


if __name__ == "__main__":
    unittest.main()
