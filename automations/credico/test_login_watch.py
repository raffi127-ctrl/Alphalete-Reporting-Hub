"""The day-before Credico login warning covers EVERY saved login.

2026-12-17: Raf Hidalgo's login ran out at 15:16 UTC; the Thursday
credico_fetch hit it 30 minutes later and his office went missing. The
morning watch had only ever read Carlos's state file, so nobody was warned.

    python -m unittest automations.credico.test_login_watch
"""
from __future__ import annotations

import unittest
from datetime import datetime, timedelta, timezone
from unittest import mock

from automations.credico import login_watch as W
from automations.credico import session as S
from automations.shared import incident_thread as inc


def _fake_expiry(per_account):
    """session_expiry stand-in: {account: hours_left or None}."""
    now = datetime.now(timezone.utc)

    def f(path=None, account=S.DEFAULT_ACCOUNT):
        hours = per_account.get(account)
        if hours is None:
            return None, None
        return now + timedelta(hours=hours), hours / 24.0
    return f


class EveryLoginIsWatched(unittest.TestCase):

    def setUp(self):
        self.opened = mock.patch.object(inc, "open_or_followup").start()
        self.closed = mock.patch.object(inc, "resolve_if_open").start()
        self.addCleanup(mock.patch.stopall)

    def _run(self, per_account, dry_run=False):
        with mock.patch.object(S, "session_expiry", _fake_expiry(per_account)):
            return W.check(dry_run=dry_run)

    def test_murrugarra_running_out_tomorrow_is_warned(self):
        """The 12/17 miss, on a login that IS signed in by hand: Carlos fine,
        Nicolas Murrugarra's login dies within 48h."""
        rc = self._run({"carlos": 24 * 10, "murrugarra": 30})
        self.assertEqual(rc, 0)
        keys = [c.kwargs["key"] for c in self.opened.call_args_list]
        self.assertEqual(keys, ["credico-login-expiring-murrugarra"])
        call = self.opened.call_args.kwargs
        self.assertIn("Nicolas Murrugarra", call["title"])
        body = "\n".join(call["body"])
        self.assertIn("--login --account murrugarra", body)
        self.assertIn("set_credico_state --account murrugarra", body)
        self.assertIn(".credico_storage_state.json.murrugarra", body)

    def test_every_hand_signed_login_is_checked(self):
        self._run({k: 24 * 10 for k in S.ACCOUNTS})
        keys = {c.args[0] for c in self.closed.call_args_list}
        want = {W.incident_key(k) for k, a in S.ACCOUNTS.items()
                if not a.get("from_lucy4")}
        self.assertEqual(keys, want)
        self.opened.assert_not_called()

    def test_rafs_office_login_is_never_asked_for(self):
        """Lucy 4 signs in to it with the password: a sign-in warning for it
        would ask for something nobody can do (Megan 2026-12-17)."""
        self.assertTrue(S.ACCOUNTS["raf"].get("from_lucy4"))
        self._run({"carlos": 24 * 10, "murrugarra": 24 * 10, "raf": -1})
        self.opened.assert_not_called()
        self.assertNotIn(W.incident_key("raf"),
                         {c.args[0] for c in self.closed.call_args_list})

    def test_a_missing_state_file_is_warned_for_that_login(self):
        self._run({"carlos": 24 * 10, "murrugarra": None})
        self.assertEqual([c.kwargs["key"] for c in self.opened.call_args_list],
                         ["credico-login-expiring-murrugarra"])

    def test_dry_run_posts_and_closes_nothing(self):
        self._run({"carlos": 1, "murrugarra": -1}, dry_run=True)
        self.opened.assert_not_called()
        self.closed.assert_not_called()

    def test_one_login_blowing_up_still_checks_the_rest_and_fails(self):
        real = _fake_expiry({"carlos": 5})

        def flaky(path=None, account=S.DEFAULT_ACCOUNT):
            if account == "murrugarra":
                raise OSError("unreadable")
            return real(path, account)
        with mock.patch.object(S, "session_expiry", flaky):
            rc = W.check()
        self.assertEqual(rc, 1)
        self.assertEqual([c.kwargs["key"] for c in self.opened.call_args_list],
                         ["credico-login-expiring"])


class CarlosUnchanged(unittest.TestCase):
    """A post already open for Carlos must still close on his next login."""

    def test_carlos_keeps_the_original_key(self):
        self.assertEqual(W.incident_key("carlos"), "credico-login-expiring")

    def test_carlos_copy_has_no_account_flag(self):
        exp = datetime.now(timezone.utc) + timedelta(hours=20)
        lines = W.lines_for(exp, 20 / 24.0)
        self.assertTrue(lines[0].startswith("*Credico login* — runs out"))
        body = "\n".join(lines)
        self.assertNotIn("--account", body)
        self.assertIn("Carlos's Credico account", body)
        self.assertIn("`automations/shared/.credico_storage_state.json`", body)


if __name__ == "__main__":
    unittest.main()
