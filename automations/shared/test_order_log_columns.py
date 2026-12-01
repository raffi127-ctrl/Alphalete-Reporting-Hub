"""SCI's 12/1/26 Order Log layout reads back under the old column names.

    python -m unittest automations.shared.test_order_log_columns
"""
import csv
import io
import tempfile
import unittest
from pathlib import Path

from automations.shared import order_log_columns as olc

NEW_HEADER = ["Rep", "sp.Order Date (copy)", "Customer Name", "Customer Zip Simple",
              "Device", "Status (DTR, else SaraPlus)", "Install Status (Order Log)",
              "Original Install Date", "Current Install Date",
              "Days to Original Install", "Fiber Available (Wireless)"]
ROWS = [
    ["Ana", "11/30/2026", "Bo", "75034", "iPhone 17", "Posted", "Installed",
     "12/1/2026", "12/3/2026", "1", "Yes"],
    ["Ana", "11/30/2026", "Cy", "75035", "", "Confirmed", "Past Due",
     "12/1/2026", "12/1/2026", "8", "No"],
    ["Ana", "11/30/2026", "Di", "75036", "", "Scheduled", "",
     "", "", "", ""],
    ["Ana", "11/30/2026", "Ed", "75037", "", "Canceled", "Canceled",
     "", "", "", ""],
    ["Ana", "11/30/2026", "Fi", "75038", "Pixel", "Porting Issue", "",
     "", "", "", ""],
]


def _as_dicts(header, rows):
    return [dict(zip(header, r)) for r in rows]


class TranslateRows(unittest.TestCase):
    def test_old_names_come_back_with_new_data(self):
        h, rows, added = olc.translate_rows(NEW_HEADER, ROWS)
        self.assertEqual([x for x in h if x in NEW_HEADER], NEW_HEADER)  # order kept
        # each old name sits right after the column it copies
        self.assertEqual(h[h.index("Device") + 1], "spe.Phone")
        self.assertEqual(h[h.index("Current Install Date") + 1], "spe.Install Date")
        for name in ("spe.Install Date", "Install Date", "Days to Appointment",
                     "DTR Status (enriched)", "DTR Status", "Internet Availability",
                     "spe.Phone", "Customer Zip", "spe.Status"):
            self.assertIn(name, added)
        d = _as_dicts(h, rows)
        self.assertEqual(d[0]["spe.Install Date"], "12/3/2026")   # CURRENT date
        self.assertEqual(d[0]["Days to Appointment"], "1")
        self.assertEqual(d[0]["spe.Phone"], "iPhone 17")
        self.assertEqual(d[0]["Customer Zip"], "75034")
        self.assertEqual(d[0]["DTR Status (enriched)"], "Posted")

    def test_spe_status_rebuilt_in_saraplus_words(self):
        h, rows, _ = olc.translate_rows(NEW_HEADER, ROWS)
        got = [r["spe.Status"] for r in _as_dicts(h, rows)]
        # Posted->Active; Confirmed+Past Due->Scheduled; SaraPlus word kept;
        # Canceled->Cancelled; unknown AT&T word passes through, not invented.
        self.assertEqual(got, ["Active", "Scheduled", "Scheduled", "Cancelled",
                               "Porting Issue"])

    def test_old_layout_is_untouched(self):
        old = ["Rep", "spe.Status", "spe.Install Date", "spe.Phone", "Device"]
        h, rows, added = olc.translate_rows(old, [["a", "Active", "1/1", "x", "y"]])
        self.assertEqual(added, [])
        self.assertEqual(h, old)

    def test_existing_old_column_never_overwritten(self):
        hdr = NEW_HEADER + ["spe.Status"]
        rows = [r + ["Delivered"] for r in ROWS]
        h, out, added = olc.translate_rows(hdr, rows)
        self.assertNotIn("spe.Status", added)
        self.assertEqual(_as_dicts(h, out)[0]["spe.Status"], "Delivered")

    def test_header_match_ignores_spacing_and_punctuation(self):
        hdr = ["Rep", "Status (DTR else SaraPlus)"]
        h, rows, added = olc.translate_rows(hdr, [["a", "Posted"]])
        self.assertIn("DTR Status (enriched)", added)
        self.assertEqual(_as_dicts(h, rows)[0]["spe.Status"], "Active")

    def test_blank_continuation_cell_stays_blank_beside_its_source(self):
        hdr = ["Rep", "Status (DTR, else SaraPlus)", "SPM"]
        h, rows, _ = olc.translate_rows(hdr, [["a", "Posted", "1"], ["", "", "2"]])
        self.assertEqual(rows[1][:5], ["", "", "", "", ""])
        self.assertEqual(rows[1][-1], "2")

    def test_dtr_status_is_att_only_like_before(self):
        # AT&T's own words stay; a SaraPlus-only word means AT&T hadn't picked
        # the order up -> blank, as the old DTR Status was. Enriched keeps all.
        h, rows, _ = olc.translate_rows(NEW_HEADER, ROWS)
        d = _as_dicts(h, rows)
        self.assertEqual([r["DTR Status"] for r in d],
                         ["Posted", "Confirmed", "", "Canceled", ""])
        self.assertEqual([r["DTR Status (enriched)"] for r in d],
                         ["Posted", "Confirmed", "Scheduled", "Canceled", "Porting Issue"])

    def test_real_nds_vocabulary(self):
        self.assertEqual(olc.saraplus_status("Posted BRE"), "Active")
        self.assertEqual(olc.saraplus_status("Pending Valid Payment"),
                         "Pending Valid Payment")
        self.assertEqual(olc.saraplus_status("Confirmed"), "Confirmed")
        self.assertEqual(olc.dtr_only_status("Delivered"), "")
        self.assertEqual(olc.dtr_only_status("Shipped"), "Shipped")
        self.assertEqual(olc.dtr_only_status("Disconnected"), "Disconnected")

    def test_device_alone_is_not_an_order_log(self):
        h, rows, added = olc.translate_rows(["Rep", "Device"], [["a", "x"]])
        self.assertEqual(added, [])


class TranslateFile(unittest.TestCase):
    def _write(self, enc, delim):
        buf = io.StringIO(newline="")
        w = csv.writer(buf, delimiter=delim, lineterminator="\r\n")
        w.writerow(NEW_HEADER)
        w.writerows(ROWS)
        d = Path(tempfile.mkdtemp())
        p = d / "x.csv"
        p.write_bytes(buf.getvalue().encode(enc))
        return p

    def _read(self, p, enc, delim):
        with open(p, encoding=enc, newline="") as fh:
            rows = list(csv.reader(fh, delimiter=delim))
        return rows[0], rows[1:]

    def test_utf16_tab_crosstab(self):
        p = self._write("utf-16", "\t")
        added = olc.translate_file(p)
        self.assertIn("spe.Status", added)
        h, rows = self._read(p, "utf-16", "\t")
        self.assertEqual(_as_dicts(h, rows)[1]["spe.Status"], "Scheduled")
        self.assertEqual(olc.translate_file(p), [])       # idempotent

    def test_utf8_comma_csv(self):
        p = self._write("utf-8", ",")
        olc.translate_file(p)
        h, rows = self._read(p, "utf-8", ",")
        self.assertEqual(_as_dicts(h, rows)[0]["spe.Install Date"], "12/3/2026")

    def test_caption_line_above_header(self):
        # Raf's ORDER LOG custom view: a caption line with no tabs, then the header.
        buf = io.StringIO(newline="")
        buf.write("Last Server Update: 11/30/2026 4:02 AM\r\n")
        w = csv.writer(buf, delimiter="\t", lineterminator="\r\n")
        w.writerow(NEW_HEADER)
        w.writerows(ROWS)
        p = Path(tempfile.mkdtemp()) / "raf.csv"
        p.write_bytes(buf.getvalue().encode("utf-16"))
        self.assertIn("spe.Status", olc.translate_file(p))
        with open(p, encoding="utf-16", newline="") as fh:
            text = fh.read()
        self.assertTrue(text.startswith("Last Server Update: 11/30/2026 4:02 AM\r\n"))
        rows = list(csv.reader(io.StringIO(text.split("\r\n", 1)[1], newline=""),
                               delimiter="\t"))
        self.assertEqual(_as_dicts(rows[0], rows[1:])[0]["spe.Status"], "Active")

    def test_bytes(self):
        raw = ("Rep,Status (DTR, else SaraPlus)\r\nA,Posted\r\n").encode()
        raw = raw.replace(b"Status (DTR, else SaraPlus)",
                          b'"Status (DTR, else SaraPlus)"')
        out, added = olc.translate_bytes(raw)
        self.assertIn("spe.Status", added)
        rows = list(csv.reader(io.StringIO(out.decode())))
        self.assertEqual(dict(zip(rows[0], rows[1]))["spe.Status"], "Active")

    def test_other_views_pass_through_byte_for_byte(self):
        raw = "Owner,Sales,Device\nA,3,x\n".encode("utf-16")
        self.assertEqual(olc.translate_bytes(raw), (raw, []))

    def test_missing_file_never_raises(self):
        self.assertEqual(olc.translate_file("/nonexistent/nope.csv"), [])


if __name__ == "__main__":
    unittest.main()
