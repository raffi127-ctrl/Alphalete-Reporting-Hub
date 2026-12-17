"""Raf's office comes from the file Lucy 4 already pulled, not a sign-in.

2026-12-17: the office's 14-day saved Credico sign-in ran out at 9:16 CT and
the Thursday fetch dropped the office; nobody had that login to renew it. Lucy
4 holds the office's password and had pulled the same
"2026-12-19~Alphalete Marketing~Commissions.xlsx" the day before.

    python -m unittest automations.credico.test_fetch_from_lucy4
"""
import base64
import datetime as dt
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from automations.commission_sheet import credico_pull as CP
from automations.credico import report as R

XLSX = b"PK\x03\x04 fake workbook bytes"


def _env(saturday="2026-12-19"):
    return {"pulled": "2026-12-16T16:30:30", "saturday": saturday,
            "filename": "%s~Alphalete Marketing~Commissions.xlsx" % saturday,
            "xlsx": base64.b64encode(XLSX).decode()}


class FromLucy4(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        mock.patch.object(R, "OUT", self.tmp).start()
        self.manifest = mock.patch.object(R, "_write_fetch_manifest").start()
        self.browser = mock.patch.object(
            R, "fetch_week",
            lambda week_label, verbose=True, account="carlos", results=None,
            manifest=True: (results.__setitem__(account, "ok") or [account])).start()
        self.addCleanup(mock.patch.stopall)

    def test_this_saturdays_file_lands_like_a_download(self):
        with mock.patch.object(CP, "fetch", lambda log=None: _env()):
            got = R.fetch_all("12.13.26", verbose=False)
        files = list(self.tmp.glob("2026-12-19_*.xlsx"))
        self.assertEqual(len(files), 1)                 # what pull() globs for
        self.assertEqual(files[0].read_bytes(), XLSX)
        self.assertIn(files[0], got)
        results = self.manifest.call_args[0][2]
        self.assertEqual(results.get("Alphalete Marketing"), "ok")
        self.assertFalse(any(k.startswith("(") for k in results))

    def test_rafs_office_never_opens_a_browser(self):
        seen = []
        self.browser.side_effect = None
        with mock.patch.object(R, "fetch_week",
                               lambda week_label, verbose=True, account="carlos",
                               results=None, manifest=True: seen.append(account) or []), \
                mock.patch.object(CP, "fetch", lambda log=None: _env()):
            R.fetch_all("12.13.26", verbose=False)
        self.assertNotIn("raf", seen)
        self.assertIn("carlos", seen)

    def test_last_weeks_file_is_a_miss_not_a_pass(self):
        with mock.patch.object(CP, "fetch", lambda log=None: _env("2026-12-12")):
            with self.assertRaises(RuntimeError) as ctx:
                R.fetch_all("12.13.26", verbose=False)
        self.assertIn("Lucy 4", str(ctx.exception))
        self.assertEqual(list(self.tmp.glob("*.xlsx")), [])
        results = self.manifest.call_args[0][2]
        self.assertIn("(Raf Hidalgo's login)", results)
        self.assertEqual(results.get("carlos"), "ok")   # the rest still came home

    def test_nothing_handed_over_is_a_miss(self):
        with mock.patch.object(CP, "fetch", lambda log=None: None):
            with self.assertRaises(RuntimeError):
                R.fetch_all("12.13.26", verbose=False)


if __name__ == "__main__":
    unittest.main()
