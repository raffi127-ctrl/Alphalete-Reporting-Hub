"""The Hub's Google button must open Google's sign-in page itself.

Until 2026-12-24 it threw the saved sign-in away and promised a page that no
report opens any more, which left the office iMac with no sign-in at all.
No network and no browser: the sign-in process and Google are stubbed.
"""
from __future__ import annotations

import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from automations import dashboard
from automations.recruiting_report import sheets_auth

MISSING = ("RuntimeError: No Sheets OAuth token at /Users/x/.config/"
           "recruiting-report/oauth-token.json. Run the one-time authorization")


class Diagnosis(unittest.TestCase):
    def test_missing_and_dead_sign_ins_get_the_button(self):
        for log in (MISSING,
                    "RuntimeError: Sheets OAuth token invalid and can't refresh",
                    "google.auth.exceptions.RefreshError: invalid_grant"):
            with self.subTest(log=log):
                diag = dashboard._diagnose_run_failure(log)
                self.assertTrue(dashboard._is_oauth_failure(diag))
                self.assertIn("Sign in to Google", diag[1])

    def test_other_failures_do_not(self):
        diag = dashboard._diagnose_run_failure("ValueError: bad column")
        self.assertFalse(dashboard._is_oauth_failure(diag))


class SignInFromHub(unittest.TestCase):
    def _run(self, code, err=""):
        done = subprocess.CompletedProcess([], code, "", err)
        with mock.patch("subprocess.run", return_value=done) as run:
            result = sheets_auth.sign_in_from_hub("SHEET")
        self.assertIn("--check-sheet", run.call_args.args[0])
        return result

    def test_messages(self):
        self.assertTrue(self._run(0)[0])
        for err, words in ((sheets_auth.WRONG_ACCOUNT, "can't open"),
                           ("x.WSGITimeoutError: Timed out", "in time"),
                           ("(access_denied) nope", "click Allow"),
                           ("Boom: odd", "Boom: odd")):
            with self.subTest(err=err):
                ok, msg = self._run(1, err)
                self.assertFalse(ok)
                self.assertIn(words, msg)


class Authorize(unittest.TestCase):
    def _authorize(self, open_error=None):
        tmp = Path(tempfile.mkdtemp())
        client, token = tmp / "client.json", tmp / "token.json"
        client.write_text("{}")
        token.write_text("old")
        creds = mock.Mock(scopes=sheets_auth.SHEETS_SCOPES, account="")
        creds.to_json.return_value = "new"
        flow = mock.Mock()
        flow.run_local_server.return_value = creds
        gc = mock.Mock()
        gc.open_by_key.side_effect = open_error
        with mock.patch.object(sheets_auth, "OAUTH_CLIENT_PATH", client), \
                mock.patch.object(sheets_auth, "OAUTH_TOKEN_PATH", token), \
                mock.patch("google_auth_oauthlib.flow.InstalledAppFlow."
                           "from_client_secrets_file", return_value=flow), \
                mock.patch("gspread.authorize", return_value=gc):
            try:
                sheets_auth.authorize(timeout_seconds=5, check_sheet="S")
            except RuntimeError as e:
                return token.read_text(), str(e)
        return token.read_text(), ""

    def test_good_account_replaces_the_token(self):
        self.assertEqual(self._authorize(), ("new", ""))

    def test_wrong_account_leaves_the_old_token_alone(self):
        saved, err = self._authorize(PermissionError())
        self.assertEqual(saved, "old")
        self.assertIn("WRONG_ACCOUNT", err)


class Button(unittest.TestCase):
    """Streamlit is stubbed, never AppTest: that re-runs the whole Hub, and a
    crash in there files a real row on the Bug Reports tab (2026-12-24)."""

    def _render(self, clicked, state):
        st = mock.MagicMock()
        st.session_state = state
        st.button.return_value = clicked
        with mock.patch.object(dashboard, "st", st), \
                mock.patch.object(dashboard, "_google_sign_in",
                                  return_value=(True, "Signed in.")) as go:
            dashboard._google_sign_in_button("t")
        return st, go

    def test_click_signs_in_then_shows_the_result(self):
        state = {}
        st, go = self._render(True, state)
        go.assert_called_once()
        st.rerun.assert_called_once()
        st, go = self._render(False, state)
        go.assert_not_called()
        st.success.assert_called_once_with("Signed in.")


if __name__ == "__main__":
    unittest.main()
