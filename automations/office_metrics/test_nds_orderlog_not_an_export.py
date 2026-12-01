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


if __name__ == "__main__":
    unittest.main(verbosity=2)
