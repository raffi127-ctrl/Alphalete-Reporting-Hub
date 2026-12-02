import datetime as dt
import unittest

from automations.fiber_zip_penetration import core as C, tracker as T

H = ["Current Penetration Rate", "Sales Needed for 1.5%", "Current Sales"]


def tab(dates, data_in=()):
    """Raf's layout: row1 dates, row2 headers, SCI, Office, then zips."""
    r1, r2 = ["", ""], ["", ""]
    for d in dates:
        r1 += [d, "", ""]
        r2 += H
    rows = [r1, r2, ["SCI level", ""], ["Office Level", ""],
            ["Addison, TX", "75001"], ["Plano, TX", "75024"]]
    w = len(r1)
    rows = [r + [""] * (w - len(r)) for r in rows]
    for c in data_in:
        rows[4][c] = "0.50%"
    return rows


SCI = {"75001": {"pct": 0.0074, "sales": 8.0, "leads": 1084.0},
       "75024": {"pct": 0.0016, "sales": 4.0, "leads": 2440.0}}
OFF = {"75001": {"pct": 0.005, "sales": 5.0, "leads": 1000.0}}
LINEUP = [("75001", "Addison, TX", 1000.0), ("75024", "Plano, TX", 2000.0),
          ("76118", "Fort Worth, TX", 2037.0)]


class Tr(unittest.TestCase):
    def test_today_group_reused(self):
        v = tab(["12/01/26", "11/30/26"])
        self.assertEqual(T.pick_group(v, T.layout(v), dt.date(2026, 11, 30)), (5, False))

    def test_new_day_goes_left(self):
        v = tab(["11/30/26"], data_in=(2,))
        self.assertEqual(T.pick_group(v, T.layout(v), dt.date(2026, 12, 1)), (2, True))

    def test_new_day_copies_subheader_text(self):
        v = tab(["11/30/26"], data_in=(2,))
        v.insert(4, ["Zip Code", "", "CPN", "SN", "CS"])
        w, s = T.plan(v, T.layout(v), dt.date(2026, 12, 1), SCI, OFF, LINEUP)
        got = {x["range"]: x["values"][0] for x in w}
        self.assertTrue(s["new"])
        self.assertEqual(got["C5"], ["CPN", "SN", "CS"])
        self.assertEqual(got["C1"], ["12/01/2026"])

    def test_plan(self):
        v = tab(["11/30/26"])
        lay = T.layout(v)
        w, s = T.plan(v, lay, dt.date(2026, 11, 30), SCI, OFF, LINEUP)
        got = {x["range"]: x["values"][0] for x in w}
        self.assertEqual(s["added"], ["76118"])
        self.assertEqual(got["A7"], ["Fort Worth, TX", 76118])
        self.assertEqual(got["C1"], ["11/30/2026"])
        self.assertEqual(got["C5"], ["0.74%", 15.0, 8])
        self.assertEqual(got["C3"], ["%.2f%%" % (1200 / 3524), round(5037 * 0.015, 1), 12])
        self.assertEqual(got["C4"][0], "0.50%")          # office: only 75001 there
        self.assertEqual(got["C7"], ["", 30.6, ""])       # not in Tableau

    def test_lineup_gap_columns(self):
        hdr = ["Zip Code", "Fiber doors", "Current Penetration Rate",
               "Current sales - 1.5% or above sales needed",
               "Sales needed to be 1.5%+ Over 17 weeks", "Total Current Sales"]
        vals = [hdr, ["75001", "1,000", "", "", "=B2*1%/17", ""], ["Total", "1000", "", "", "", ""]]
        lay = C.layout(vals)
        w, _ = C.plan(vals, vals, lay, {"75001": {"pct": 0.01, "sales": 9.0, "leads": 900.0}})
        got = {x["range"]: x["values"][0][0] for x in w}
        self.assertEqual(got["E2"], "=B2*1.5%")           # old /17 formula replaced
        self.assertEqual(got["D2"], "=F2-E2")
        self.assertEqual(got["E3"], "=B3*1.5%")           # Total row too
        r = C.cf_requests(1, lay, 2, [])
        cols = {q["addConditionalFormatRule"]["rule"]["ranges"][0]["startColumnIndex"] for q in r}
        self.assertEqual(cols, {2, 3})                    # gap colored by the row's rate

    def _stretched(self):
        """What Sheets left on 12/2: one rule per color over C:I, anchored on $I."""
        out = []
        for f, red in (("=AND(ISNUMBER($I3),$I3<0.01)", 0.9),
                       ("=AND(ISNUMBER($I3),$I3>=0.01,$I3<0.015)", 0.5),
                       ("=AND(ISNUMBER($I3),$I3>=0.015)", 0.1)):
            out.append({"ranges": [{"sheetId": 1, "startRowIndex": 2, "endRowIndex": 4,
                                    "startColumnIndex": 2, "endColumnIndex": 9},
                                   {"sheetId": 1, "startRowIndex": 5, "endRowIndex": 77,
                                    "startColumnIndex": 2, "endColumnIndex": 9}],
                        "booleanRule": {"condition": {"type": "CUSTOM_FORMULA", "values": [
                            {"userEnteredValue": f}]},
                            "format": {"backgroundColor": {"red": red}}}})
        return out

    def test_cf_rebuilt_only_on_cpn_columns(self):
        lay = T.layout(tab(["12/2/26", "12/1/26", "11/30/26"]))
        old = self._stretched() + [{"ranges": [{"startColumnIndex": 0, "endColumnIndex": 1}]}]
        r = T.cf_requests(1, lay, 2, 76, old)
        dels = [q["deleteConditionalFormatRule"]["index"] for q in r if "deleteConditionalFormatRule" in q]
        self.assertEqual(dels, [2, 1, 0])                 # col-A rule left alone
        adds = [q["addConditionalFormatRule"]["rule"] for q in r if "addConditionalFormatRule" in q]
        self.assertEqual(len(adds), 3)
        for rule in adds:
            self.assertEqual([(g["startColumnIndex"], g["endColumnIndex"]) for g in rule["ranges"]],
                             [(2, 3), (5, 6), (8, 9)])     # C, F, I only -- never SN/CS
        self.assertEqual(adds[0]["booleanRule"]["condition"]["values"][0]["userEnteredValue"],
                         "=AND(ISNUMBER(C3),C3<0.01)")    # relative: each cell its own %
        self.assertEqual([a["booleanRule"]["format"]["backgroundColor"]["red"] for a in adds],
                         [0.9, 0.5, 0.1])                 # Eve's colors kept

    def test_cf_new_day_counts_inserted_columns(self):
        lay = T.layout(tab(["12/1/26", "11/30/26"]))       # before the insert
        r = T.cf_requests(1, lay, 2, 76, [], new=True)
        rule = r[0]["addConditionalFormatRule"]["rule"]
        self.assertEqual([g["startColumnIndex"] for g in rule["ranges"]], [2, 5, 8])
        self.assertEqual(rule["booleanRule"]["format"]["backgroundColor"], C.RED)

    def test_insert_then_copy_look(self):
        r = T.insert_requests(1, 2, 77, [105, 105, 105])
        self.assertEqual(r[0]["insertDimension"]["range"]["startIndex"], 2)
        self.assertEqual(r[1]["copyPaste"]["source"]["startColumnIndex"], 5)
        self.assertEqual(r[1]["copyPaste"]["destination"]["startColumnIndex"], 2)

    def test_sort_zip_rows_by_today_lowest_first(self):
        lay = T.layout(tab(["11/30/26"]))
        r = T.sort_request(1, lay, 2, 6, 5)["sortRange"]
        self.assertEqual((r["range"]["startRowIndex"], r["range"]["endRowIndex"]), (4, 7))
        self.assertEqual(r["sortSpecs"], [{"dimensionIndex": 2, "sortOrder": "ASCENDING"}])

    def test_no_sort_when_rows_have_a_gap(self):
        v = tab(["11/30/26"])
        v.insert(5, ["notes", "", "", "", ""])
        self.assertIsNone(T.sort_request(1, T.layout(v), 2, 6, 5))

    def test_date_with_weekday(self):
        self.assertEqual(T.parse_date("Mon 11/30/26"), dt.date(2026, 11, 30))
        self.assertEqual(T.parse_date("12/01/26"), dt.date(2026, 12, 1))
        v = tab(["Tue 12/1/26", "Mon 11/30/26"])
        self.assertEqual(T.pick_group(v, T.layout(v), dt.date(2026, 12, 1)), (2, False))


if __name__ == "__main__":
    unittest.main()
