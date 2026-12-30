"""A sign-in page is never read as "no orders" (lucy-cleanup 2.6.5).

12/01: Lucy 3 read 0 of Jose's NDS orders where Lucy 4 read 154. An expired
Tableau session answers the .csv export with its sign-in page (status 200, well
over 500 bytes), which `pull` saved as the day's export; `load` then found no
Owner column, matched column 0 against nobody and every board said "No new
canceled orders". Now: such a body is retried / discarded, and a file with no
Owner column raises instead of reporting zero.

  python -m automations.office_metrics.test_nds_orderlog_not_an_export

3.9-safe (no walrus, no match, no PEP-604 unions evaluated at runtime).
"""
from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from automations.office_metrics import nds_orderlog as N

HTML = (b"<!DOCTYPE html><html><head><title>Sign In</title></head><body>"
        + b"x" * 2000 + b"</body></html>")
CSV = (b"\xef\xbb\xbfOwner & Office,Rep,Order Date,SPE Status\n"
       b"JOSE VELASQUEZ [legacy shore],Ana,11/30/2026,Posted\n")


class LooksLikeExport(unittest.TestCase):
    def test_sign_in_page_is_not_an_export(self):
        self.assertFalse(N._looks_like_export(HTML))

    def test_real_export_is(self):
        self.assertTrue(N._looks_like_export(CSV))

    def test_utf16_export_is(self):
        self.assertTrue(N._looks_like_export(
            "Owner & Office\tRep\nX\tY\n".encode("utf-16")))

    def test_csv_without_owner_column_is_not(self):
        self.assertFalse(N._looks_like_export(b"Rep,Order Date\nAna,11/30/2026\n" * 40))


class LoadRefusesZeroFromJunk(unittest.TestCase):
    def test_no_owner_column_raises_instead_of_zero(self):
        p = Path(tempfile.mkdtemp()) / "nds_orderlog_x.csv"
        p.write_bytes(HTML)
        with self.assertRaises(N.NotAnExport):
            N.load(p, "Jose Velasquez")


class FreshSkipsTheDayCache(unittest.TestCase):
    """The 15:00 first-sale pass must not re-read the 7:15 file (Eve 2026-12-30)."""

    def test_fresh_pulls_again_and_default_reuses(self):
        import datetime as dt
        from unittest import mock
        tmp = Path(tempfile.mkdtemp())
        cache = tmp / f"nds_orderlog_14d_{dt.date.today().isoformat()}.csv"
        cache.write_bytes(CSV * 10)
        later = CSV * 10 + b"BRAND NEW [x],Ana,11/30/2026,Posted\n"
        page = mock.MagicMock()
        page.context.request.get.return_value.status = 200
        page.context.request.get.return_value.body.return_value = later
        session = mock.MagicMock()
        session.return_value.__enter__.return_value = page
        with mock.patch.object(N.tempfile, "gettempdir", return_value=str(tmp)), \
                mock.patch.object(N, "tableau_session", session):
            self.assertNotIn(b"BRAND NEW", N.pull(days=14).read_bytes())
            session.assert_not_called()
            self.assertIn(b"BRAND NEW", N.pull(days=14, fresh=True).read_bytes())


if __name__ == "__main__":
    unittest.main(verbosity=2)
