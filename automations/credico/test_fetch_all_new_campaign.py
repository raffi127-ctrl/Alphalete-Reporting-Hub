"""A login whose campaign just started (no Fee Reports yet) must not fail the
Thursday credico_fetch; a real miss on any other login still does."""
import unittest
from unittest import mock

from automations.credico import report as R
from automations.credico import session as S


def _fake_fetch(fail_for):
    def f(week_label, verbose=True, account="carlos", results=None, manifest=True):
        if account in fail_for:
            raise RuntimeError("week 2026-11-14 not listed on Credico. Available: none")
        results[account] = "ok"
        return [account]
    return f


class FetchAllNewCampaign(unittest.TestCase):
    def setUp(self):
        self.manifest = mock.patch.object(R, "_write_fetch_manifest").start()
        self.addCleanup(mock.patch.stopall)

    def test_new_campaign_login_with_no_files_is_not_a_failure(self):
        # Raf's office was the first (2026-11-19); it now comes from Lucy 4's
        # file (test_fetch_from_lucy4), so the rule is checked on a stand-in.
        accts = {"carlos": S.ACCOUNTS["carlos"],
                 "newco": {"label": "Newco's login", "new_campaign": True}}
        with mock.patch.dict(S.ACCOUNTS, accts, clear=True), \
                mock.patch.object(R, "fetch_week", _fake_fetch({"newco"})):
            got = R.fetch_all("11.8.26", verbose=False)
        self.assertNotIn("newco", got)
        results = self.manifest.call_args[0][2]
        self.assertFalse(any("newco" in k.lower() for k in results))

    def test_established_login_with_no_week_still_fails(self):
        with mock.patch.object(R, "from_lucy4", lambda sat, res, verbose=True: []), \
                mock.patch.object(R, "fetch_week", _fake_fetch({"carlos"})):
            with self.assertRaises(RuntimeError):
                R.fetch_all("11.8.26", verbose=False)


if __name__ == "__main__":
    unittest.main()
