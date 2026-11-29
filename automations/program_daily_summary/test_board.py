"""python -m unittest automations.program_daily_summary.test_board"""
import datetime as dt
import unittest

from automations.program_daily_summary import board as B
from automations.program_daily_summary import layout as L

D = dt.date


class Week(unittest.TestCase):
    def test_monday_still_fills_the_closing_week(self):
        self.assertEqual(B.target_monday(D(2026, 11, 23)), D(2026, 11, 16))
        self.assertEqual(B.target_monday(D(2026, 11, 24)), D(2026, 11, 23))

    def test_c3_serial_to_date(self):
        self.assertEqual(B.parse_we(46348), D(2026, 11, 22))
        self.assertIsNone(B.parse_we(""))


class Cells(unittest.TestCase):
    def test_unreported_and_future_days_blank_not_zero(self):
        data = {"Fios": {D(2026, 11, 16): 522, D(2026, 11, 18): 541,
                         D(2026, 11, 20): 0}}
        got = B.day_cells(D(2026, 11, 16), data, today=D(2026, 11, 20))
        self.assertEqual(got, {"Fios": [522, "", 541, "", "", "", ""]})

    def test_history_rows_all_first_then_each_campaign(self):
        cells = {c: [1, 2, 3, 4, 5, 6, 7] for c in L.CAMPAIGNS}
        rows = B.history_rows(D(2026, 11, 16), cells)
        self.assertEqual([r[1] for r in rows], [L.ALL] + L.CAMPAIGNS)
        self.assertEqual(rows[0][0], "11/22/2026")
        self.assertEqual(rows[0][2:9], [5, 10, 15, 20, 25, 30, 35])
        self.assertEqual(rows[0][9], 140)
        self.assertEqual(rows[1][9], 28)

    def test_no_all_row_when_a_campaign_is_missing(self):
        cells = {"Fios": [1] * 7}
        rows = B.history_rows(D(2026, 11, 16), cells)
        self.assertNotIn(L.ALL, [r[1] for r in rows])
        self.assertEqual([r[1] for r in rows], ["Fios"])
        self.assertEqual(rows[0][9], 7)


class _FakeData:
    def __init__(self, grid):
        self.grid, self.inserted = grid, []

    def get(self, *_a, **_k):
        return self.grid

    def insert_rows(self, rows, row, **_k):
        self.inserted.append((row, rows))


class Backfill(unittest.TestCase):
    MON = D(2026, 11, 9)

    def _data(self, camps):
        return {c: {self.MON + dt.timedelta(days=k): 10 for k in range(7)}
                for c in camps}

    def test_adds_only_missing_campaigns_and_the_all_row(self):
        we = 46341                                   # 11/15/2026 serial
        stored = [[we, c] + [10] * 7 + [70] for c in ("Frontier", "Fios")]
        fake = _FakeData(stored)
        B.backfill_week(self.MON, self._data(L.CAMPAIGNS), data_ws=fake,
                        logfn=lambda *_: None)
        (row, rows), = fake.inserted
        names = [r[2] for r in rows]                 # col A pad, then WE, camp
        self.assertEqual(names, [L.ALL, "ATT Fiber", "ATT NDS", "B2B"])
        self.assertEqual(rows[0][-1], 350)           # 5 campaigns x 70

    def test_partial_week_gets_no_all_row(self):
        fake = _FakeData([])
        B.backfill_week(self.MON, self._data(["ATT Fiber"]), data_ws=fake,
                        logfn=lambda *_: None)
        (_, rows), = fake.inserted
        self.assertEqual([r[2] for r in rows], ["ATT Fiber"])

    def test_nothing_new_inserts_nothing(self):
        fake = _FakeData([[46341, "ATT Fiber"] + [10] * 7 + [70]])
        B.backfill_week(self.MON, self._data(["ATT Fiber"]), data_ws=fake,
                        logfn=lambda *_: None)
        self.assertEqual(fake.inserted, [])


class History(unittest.TestCase):
    def test_span_reaches_oldest_week(self):
        shown = D(2026, 11, 22)
        self.assertEqual(B.history_span([D(2026, 11, 15)], shown), 1)
        self.assertEqual(B.history_span([D(2026, 11, 15), D(2026, 9, 27), None],
                                        shown), 8)
        self.assertEqual(B.history_span([], shown), 0)

    def test_column_letters_past_z(self):
        self.assertEqual([L._col(i) for i in (2, 9, 10, 25, 26, 27)],
                         ["C", "J", "K", "Z", "AA", "AB"])

    def test_formulas_step_back_a_week_per_column(self):
        f = L.history_formulas(9)                        # J = 8th week back
        self.assertEqual(f[f"J{L.R_HIST_HDR}"], "=$C$3-56")
        f = L.history_formulas(11)                       # L = 9th (K = reps)
        self.assertEqual(f[f"L{L.R_HIST_HDR}"], "=$C$3-63")
        self.assertIn(f"L${L.R_HIST_HDR}", f[f"L{L.R_HIST_FIRST}"])
        with self.assertRaises(ValueError):
            L.history_formulas(10)                       # K is Active Reps

    def test_history_skips_the_reps_column(self):
        self.assertEqual([L.hist_col(k) for k in (0, 7, 8, 9)], [2, 9, 11, 12])
        self.assertEqual([L.hist_k(c) for c in (2, 9, 10, 11)], [0, 7, None, 8])
        hdr = ["", "Campaign"] + [f"WE {i}" for i in range(8)] + ["", "WE x"]
        self.assertEqual(L.history_weeks(hdr), 9)
        self.assertEqual(L.history_weeks(hdr[:10]), 8)


class FiberDash(unittest.TestCase):
    MON = D(2026, 11, 23)
    FIB = {D(2026, 11, 23) + dt.timedelta(days=k): n
           for k, n in enumerate([914, 925, 808, 27, 970, 856, 49])}

    def test_each_numbered_day_gets_its_fiber_count(self):
        row = [1493, 1517, 1364, 65, 1702, 1446, ""]
        pats = B.fiber_patterns(self.MON, row, self.FIB)
        self.assertEqual(pats[0], '#,##0" - 914"')
        self.assertEqual(pats[6], L.PLAIN)               # Sunday not on board
        self.assertEqual(pats[7], '#,##0" - 4,500"')     # Mon..Sat only

    def test_partial_fiber_week_leaves_grand_total_plain(self):
        fib = {d: n for d, n in self.FIB.items() if d.day != 25}
        pats = B.fiber_patterns(self.MON, [1, 2, 3, "", "", "", ""], fib)
        self.assertEqual(pats[2], L.PLAIN)
        self.assertEqual(pats[7], L.PLAIN)

    def test_empty_row_all_plain(self):
        self.assertEqual(B.fiber_patterns(self.MON, [""] * 7, self.FIB),
                         [L.PLAIN] * 8)


class _FakeWs:
    def __init__(self, row=None):
        self.row, self.writes, self.reqs, self.id = row or [], [], [], 7
        self.spreadsheet = self

    def batch_update(self, x, **_k):
        (self.reqs if isinstance(x, dict) else self.writes).append(x)

    def get(self, *_a, **_k):
        return [self.row]


class Extras(unittest.TestCase):
    MON = D(2026, 11, 23)
    ROWS = {"campaigns": {c: 6 + i for i, c in enumerate(L.CAMPAIGNS)}}

    def test_reps_only_for_the_board_week(self):
        ws = _FakeWs()
        B.write_extras(ws, self.ROWS, self.MON, reps={
            "ATT Fiber": {self.MON: 1130},
            "Fios": {D(2026, 11, 16): 613},             # last week: not written
            "Frontier": {self.MON: 483, D(2026, 11, 30): 1}},
            logfn=lambda *_: None)
        w, = ws.writes
        self.assertEqual(sorted((u["range"], u["values"][0][0]) for u in w),
                         [("K6", 1130), ("K9", 483)])

    def test_no_fiber_data_leaves_formats_alone(self):
        ws = _FakeWs([1493])
        B.write_extras(ws, self.ROWS, self.MON, fiber={}, logfn=lambda *_: None)
        self.assertEqual(ws.reqs, [])


class Locate(unittest.TestCase):
    def test_rows_by_label(self):
        col = ["", "COUNTRY", L.WE_LABEL, L.PS_BAR, "Product Type",
               *L.CAMPAIGNS, "Grand Total", "", "x", "All Campaigns: Mon-Sun",
               "Sales - This Week"]
        r = B.locate(col)
        self.assertEqual((r["we"], r["bar"]), (3, 4))
        self.assertEqual(r["campaigns"]["ATT Fiber"], 6)
        self.assertEqual(r["total"], 11)

    def test_missing_label_is_loud(self):
        with self.assertRaises(RuntimeError):
            B.locate([L.PS_BAR, "ATT Fiber"])


if __name__ == "__main__":
    unittest.main()
