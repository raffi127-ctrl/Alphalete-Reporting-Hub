"""An office with no emails is not a failed pull; an unread page still is.

  python -m unittest automations.sms_audit.test_pull_email_tracking
"""
import contextlib
import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from automations.sms_audit import pull_email_tracking as pe


class EmptyOffice(unittest.TestCase):
    def _run(self, rows=(), notes=None, scrape_error=None):
        page = mock.MagicMock()
        wrote = []

        def scrape(_page, _day):
            if scrape_error:
                raise RuntimeError(scrape_error)
            return {"rows": [dict(r) for r in rows]}

        with tempfile.TemporaryDirectory() as tmp, \
                mock.patch.object(pe, "OUTPUT_DIR", Path(tmp)), \
                mock.patch.object(pe, "appstream_direct_session",
                                  lambda **k: contextlib.nullcontext(page)), \
                mock.patch.object(pe.fo, "_switch_office"), \
                mock.patch.object(pe, "_rqst", return_value="t"), \
                mock.patch.object(pe, "_setup", side_effect=lambda p, iso:
                                  notes or "status=All sent=" + iso), \
                mock.patch.object(pe, "_get_report", return_value="clicked"), \
                mock.patch.object(pe, "_scrape", side_effect=scrape), \
                mock.patch.object(pe, "_next", return_value=False), \
                mock.patch.object(pe, "_write_tab", side_effect=lambda r, m, o:
                                  (wrote.append(len(r)), ("tab", len(r)))[1]):
            rc = pe.main(["--office", "1", "--dates", "12-12-2026,12-14-2026"])
            f = Path(tmp) / "email_tracking_1.json"
            saved = json.loads(f.read_text()) if f.exists() else None
        return rc, wrote, saved

    def test_quiet_office_is_clean_and_clears_last_week(self):
        self.assertEqual(self._run(), (0, [0], []))

    def test_zero_rows_with_the_filter_not_set_still_fails(self):
        self.assertEqual(self._run(notes="nothing set"), (1, [], None))

    def test_zero_rows_with_a_failed_day_still_fails(self):
        self.assertEqual(self._run(scrape_error="no table"), (1, [], None))

    def test_normal_office_writes(self):
        rc, wrote, saved = self._run(rows=[{"email": "x"}])
        self.assertEqual((rc, wrote, len(saved)), (0, [3], 3))


if __name__ == "__main__":
    unittest.main()
