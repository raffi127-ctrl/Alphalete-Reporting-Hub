"""python -m unittest automations.shared.test_owner_order_tabs"""
from __future__ import annotations

import datetime as dt
import unittest
from unittest import mock

from automations.shared import owner_order_tabs as O

SAHIL = "Sahil Multani"


class FakeWs:
    def __init__(self, book, title, grid=None):
        self.book, self.title = book, title
        self.grid = [list(r) for r in (grid or [])]
        self.id = 7000 + len(book.tabs)
        self.spreadsheet = book

    # gspread surface the writers use
    def get_all_values(self):
        return [list(r) for r in self.grid]

    def row_values(self, n):
        return list(self.grid[n - 1]) if len(self.grid) >= n else []

    def update(self, values, rng, **_):
        assert rng == "A1"
        self.grid[0:1] = [list(values[0])]

    def insert_rows(self, matrix, row, **_):
        self.grid[row - 1:row - 1] = [list(r) for r in matrix]

    def batch_update(self, cells, **_):
        for c in cells:
            col = ord(c["range"][0]) - 65
            r = int(c["range"][1:]) - 1
            row = self.grid[r]
            row += [""] * (col + 1 - len(row))
            row[col] = c["values"][0][0]


class FakeBook:
    def __init__(self, tabs=None):
        self.tabs = {}
        for t, g in (tabs or {}).items():
            self.tabs[t] = FakeWs(self, t, g)

    def fetch_sheet_metadata(self, params=None):
        return {"sheets": [{"properties": {"sheetId": w.id, "title": t}}
                           for t, w in self.tabs.items()]}

    def add_worksheet(self, title, rows, cols):
        self.tabs[title] = FakeWs(self, title, [[]])
        return self.tabs[title]

    def worksheet(self, title):
        return self.tabs[title]

    def batch_update(self, body):
        for r in body["requests"]:          # only dedup deletes matter here
            if "deleteDimension" in r:
                rng = r["deleteDimension"]["range"]
                ws = next(w for w in self.tabs.values() if w.id == rng["sheetId"])
                del ws.grid[rng["startIndex"]:rng["endIndex"]]


def _patched(books):
    return mock.patch.multiple(
        "automations.recruiting_report.fill",
        open_by_key=lambda key, client=None: books[key],
        _retry=lambda fn, *a, **k: fn(*a, **k))


def cancel(name, spm, status, order="11/01/2026", rep="Amoura Copney"):
    return {"Owner Name": SAHIL, "_owner": SAHIL, "Rep": rep,
            "Customer Name": name, "SPM #": spm, "Order Date": order,
            "Status Date": status, "DTR Status": "Canceled"}


class OrderTabsTest(unittest.TestCase):
    def test_other_offices_are_untouched(self):
        with mock.patch("automations.recruiting_report.fill.open_by_key") as ob:
            self.assertTrue(O.write("cancels", "Rafael Hidalgo", [cancel("A", "1", "12/1/2026")]))
        ob.assert_not_called()

    def test_new_tab_newest_first_and_feedback_survives(self):
        book = FakeBook()
        quiet = dict(logfn=lambda *_: None)
        with _patched({O.SAHIL_SHARED: book}):
            O.write("cancels", SAHIL, [cancel("OLD", "1", "11/20/2026"),
                                       cancel("NEW", "2", "12/10/2026")], **quiet)
            ws = book.tabs[O.OFFICES["sahil multani"].cancels]
            h = ws.grid[0]
            self.assertEqual(h, O.COLUMNS["cancels"])
            name, fb = h.index("Customer Name"), h.index(O.FEEDBACK)
            self.assertEqual([r[name] for r in ws.grid[1:]], ["NEW", "OLD"])
            ws.grid[2][fb] = "moved away"            # Maria types on OLD
            # next day: one new order, the two old ones still in the window
            O.write("cancels", SAHIL, [cancel("OLD", "1", "11/20/2026"),
                                       cancel("NEW", "2", "12/10/2026"),
                                       cancel("NEWER", "3", "12/16/2026")], **quiet)
        self.assertEqual([r[name] for r in ws.grid[1:]], ["NEWER", "NEW", "OLD"])
        self.assertEqual(ws.grid[3][fb], "moved away")

    def test_never_raises(self):
        logs = []
        with mock.patch("automations.recruiting_report.fill.open_by_key",
                        side_effect=RuntimeError("quota")):
            ok = O.write("disconnects", SAHIL, [{}], logfn=logs.append)
        self.assertFalse(ok)
        self.assertTrue(any("⚠" in line for line in logs))

    def test_status_dates_without_a_year(self):
        rows = [cancel("A", "1", "1/3", order="12/30/2026"),
                cancel("B", "2", "12/31", order="12/30/2026")]
        # '1/3' on a 12/30 order is January NEXT year, so it's the newest
        self.assertEqual([r["Customer Name"] for r in O.newest_first(rows)],
                         ["A", "B"])

    def test_chunks_cover_every_day_once(self):
        days = set()
        for a, b in O._chunks(dt.date(2025, 10, 1), dt.date(2026, 12, 16)):
            self.assertLessEqual((b - a).days, 59)
            span = {a + dt.timedelta(n) for n in range((b - a).days + 1)}
            self.assertFalse(days & span)
            days |= span
        self.assertEqual(len(days), (dt.date(2026, 12, 16) - dt.date(2025, 10, 1)).days + 1)

    def test_feedback_carries_over_only_into_blank_cells(self):
        old_h = ["Owner ", "Rep", "Customer Name", "SPM Number ", "Feedback"]
        old = FakeBook({O.OLD_TABS["cancels"]: [old_h,
                        ["", "x", "Jane D", "SPM1", "no longer needed"],
                        ["", "x", "Bob K", "SPM2", "price"]],
                        O.OLD_TABS["disconnects"]: [
                        ["Owner", "Customer Name", "Account BAN", "FEEDBACK"]]})
        h = O.COLUMNS["cancels"]
        fb = h.index(O.FEEDBACK)
        r1 = [""] * len(h); r1[h.index("Customer Name")] = "JANE D"; r1[h.index("SPM #")] = "spm1"
        r2 = [""] * len(h); r2[h.index("Customer Name")] = "Bob K"; r2[h.index("SPM #")] = "SPM2"
        r2[fb] = "Maria: called, moving"
        office = O.OFFICES["sahil multani"]
        new = FakeBook({office.cancels: [h, r1, r2],
                        office.disconnects: [O.COLUMNS["disconnects"]]})
        with _patched({O.RAF_ORDERS_SHEET: old, O.SAHIL_SHARED: new}):
            O.carry_feedback(SAHIL, dry_run=False, logfn=lambda *_: None)
        g = new.tabs[office.cancels].grid
        self.assertEqual(g[1][fb], "no longer needed")
        self.assertEqual(g[2][fb], "Maria: called, moving")   # never overwritten


if __name__ == "__main__":
    unittest.main()
