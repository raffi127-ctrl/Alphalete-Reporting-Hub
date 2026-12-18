import datetime as dt
import unittest

from automations.fiber_zip_penetration import core as C

CSV = "\t".join(["Office Lead Penetration (Fixed)", "Account_Owner_Name__c", "Zip State",
                 "Customer Zip", "Days Since Last Sale", "Lead Count",
                 "Expected Fiber Sales (copy)", "Total Sales", "Sales Needed",
                 "Assigned Fiber Lead Penetration"]) + "\n" + "\n".join("\t".join(r) for r in [
    ["Grand Total", "Total", "Total", "Total", "Total", "5,641,548", "112,831", "67,533", "45,298", "1.20%"],
    ["1.0%", "Rafael Hidalgo", "TN", "75024", "62 Days", "1", "0", "4", "0", "400.00%"],
    ["1.0%", "Rafael Hidalgo", "TX", "75024", "2 Days", "2,440", "49", "4", "45", "0.16%"],
    ["1.0%", "Rafael Hidalgo", "TX", "75001", "23 Days", "1,084", "22", "8", "14", "0.74%"],
    ["2.3%", "Joseph Logan", "MI", "48823", "38 Days", "3,750", "75", "41", "34", "1.09%"],
])

HDR = [""] * 23 + ["Zip Code", "City", "Spanish %", "Used on line up", "Total Leads",
                   "Fiber doors", "CFWO", "Avg Household Income", "Current Penetration Rate ",
                   "Sales needed to be 1%+ Over 17 weeks", "Total Current Sales",
                   "Sales Needed to be at 2% Over 17 wks",
                   "Expected Fiber Sales over 17 wks for 2%", "Days since last Sale", "Notes"]
HDR[8] = "Zip Code"


def row(z, doors="1,031", f=""):
    r = [""] * 38
    r[23], r[28], r[32] = z, doors, f
    return r


class T(unittest.TestCase):
    def test_parse_keeps_bigger_dup_and_skips_total(self):
        d = C.parse_zips(CSV)
        self.assertEqual(set(d), {"Rafael Hidalgo", "Joseph Logan"})
        self.assertEqual(d["Rafael Hidalgo"]["75024"]["pct"], 0.0016)
        self.assertEqual(d["Rafael Hidalgo"]["75001"]["days"], 23)

    def test_decode_every_encoding_and_length(self):
        # 12/18: a UTF-8 export of even length was read as utf-16 garbage.
        import tempfile
        from pathlib import Path
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "x.csv"
            for text in (CSV, CSV + "\n"):          # one is even, one is odd
                for enc in ("utf-8", "utf-8-sig", "utf-16"):
                    p.write_bytes(text.encode(enc))
                    self.assertEqual(set(C.parse_zips(C.decode(p))),
                                     {"Rafael Hidalgo", "Joseph Logan"})

    def test_missing_column_names_what_came(self):
        with self.assertRaisesRegex(KeyError, "Owner New Name"):
            C.parse_zips(CSV.replace("Account_Owner_Name__c", "Owner New Name"))

    def test_columns_renamed_by_tableau_1218(self):
        new = (CSV.replace("Account_Owner_Name__c", "Owner Name")
               .replace("Expected Fiber Sales (copy)", "Expected Fiber Sales")
               .replace("Office Lead Penetration (Fixed)", "Office Lead Penetration"))
        self.assertNotIn("(copy)", new)
        self.assertEqual(C.parse_zips(new), C.parse_zips(CSV))

    def test_layout_picks_zip_left_of_pct(self):
        lay = C.layout([[""], HDR])
        self.assertEqual(lay["zip"], 23)
        self.assertEqual(lay["cols"]["pct"], 31)
        self.assertEqual(lay["need1"], 32)

    def test_plan(self):
        vals = [[""], HDR, row("75001", f="=AC3*1%/17"), row("75999"), row("")]
        lay = C.layout(vals)
        w, s = C.plan(vals, vals, lay, C.parse_zips(CSV)["Rafael Hidalgo"])
        got = {x["range"]: x["values"][0][0] for x in w}
        self.assertEqual(got["AF3"], "0.74%")
        self.assertEqual(got["AH3"], 8)
        self.assertEqual(got["AK3"], 23)
        self.assertNotIn("AG3", got)                     # Raf's formula kept
        self.assertEqual(got["AG4"], "=AC4*1%/17")       # blank -> formula
        self.assertEqual(got["AF4"], "")                 # zip not in Tableau
        self.assertEqual(s["not_on_sheet"], ["75024"])
        self.assertEqual(s["last_row"], 3)

    def test_total_row(self):
        tot = [""] * 38
        tot[23], tot[28], tot[31], tot[32], tot[33] = "Total", "=SUM(AC3:AC4)", "?", "=AC5*1%/17", "?"
        vals = [[""], HDR, row("75001", f="=AC3*1%/17"), row("75024", f="=AC4*1%/17"), tot]
        lay = C.layout(vals)
        w, s = C.plan(vals, vals, lay, C.parse_zips(CSV)["Rafael Hidalgo"])
        got = {x["range"]: x["values"][0][0] for x in w}
        self.assertEqual(s["total_row"], 4)
        self.assertEqual(got["AH5"], "=SUM(AH3:AH4)")
        self.assertEqual(got["AK5"], "=MIN(AK3:AK4)")
        self.assertEqual(got["AF5"], "%.2f%%" % (100 * 12 / (1084 + 2440)))  # sales / leads
        self.assertNotIn("AG5", got)                     # Raf's total formula kept

    def test_raf_06_columns(self):
        # Raf 12/17: his own headers (typos and all); Lucy fills only empty cells.
        hdr = HDR[:32] + ["Current sales - 1.5% or above sales needed",
                          "sales needed for 0.06%", "Current sales minues 0.06%",
                          "Sales needed to be 1.5%+ Over 17 weeks", "Total Current Sales",
                          "Days since last Sale"]
        r3 = row("75001")[:38] + [""]
        r3[33], r3[34] = "=AC3*0.6%", "=AH3-AK3"                   # 0.6% -> the 12/18 goal
        r4 = row("75024")[:38] + [""]
        vals = [[""], hdr, r3, r4]
        lay = C.layout(vals)
        self.assertEqual((lay["need06"], lay["gap06"], lay["need15"]), (33, 34, 35))
        w, _ = C.plan(vals, vals, lay, C.parse_zips(CSV)["Rafael Hidalgo"])
        got = {x["range"]: x["values"][0][0] for x in w}
        self.assertEqual(got["AH3"], "=AC3*0.66%")
        self.assertNotIn("AI3", got)
        self.assertEqual((got["AH2"], got["AI2"]),
                         ("sales needed for 0.66%", "Current sales minues 0.66%"))
        # typed by hand: kept. Already at the goal: nothing to write.
        r3[33], r4[33], r4[34] = "12", "=AC4*0.66%", "=AH4-AK4"
        hdr[33], hdr[34] = "sales needed for 0.66%", "Current sales minus 0.66%"
        lay = C.layout(vals)
        self.assertEqual((lay["need06"], lay["gap06"]), (33, 34))
        w2, _ = C.plan(vals, vals, lay, C.parse_zips(CSV)["Rafael Hidalgo"])
        self.assertFalse({"AH2", "AI2", "AH3", "AH4", "AI4"} & {x["range"] for x in w2})
        self.assertEqual(got["AH4"], "=AC4*0.66%")
        self.assertEqual(got["AI4"], "=AH4-AK4")
        # fixed spelling still matches
        self.assertIsNotNone(C.H_GAP06.match(C.norm("Current sales minus 0.6%")))
        self.assertIsNotNone(C.H_NEED06.match(C.norm("Sales needed for 0.6%")))

    def test_tabs(self):
        t = ["Line up WE 11.29", "Line up WE 11.22", "Line Up WE 11.1", "Sales Board WE 11.29"]
        self.assertEqual(C.target_tabs(t, dt.date(2026, 11, 23)), ["Line up WE 11.29"])
        self.assertEqual(C.target_tabs(t, dt.date(2026, 11, 29)), ["Line up WE 11.29"])
        self.assertEqual(C.target_tabs(t + ["Line Up WE 12.6"], dt.date(2026, 11, 27)),
                         ["Line up WE 11.29", "Line Up WE 12.6"])
        self.assertEqual(C.target_tabs(t, dt.date(2026, 12, 2)), ["Line up WE 11.29"])

    def test_cf_replaces_old_rules(self):
        lay = C.layout([[""], HDR])
        old = [{"ranges": [{"startColumnIndex": 31, "endColumnIndex": 32}]},
               {"ranges": [{"startColumnIndex": 2, "endColumnIndex": 3}]}]
        r = C.cf_requests(7, lay, 74, old)
        self.assertEqual(r[0], {"deleteConditionalFormatRule": {"sheetId": 7, "index": 0}})
        self.assertEqual(len(r), 4)


if __name__ == "__main__":
    unittest.main()
