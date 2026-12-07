"""python -m unittest automations.owner_sale_transfers.test_run"""
import datetime as dt
import unittest

from automations.alphalete_sales_board import sale_transfers as ST
from automations.owner_sale_transfers import run as R

WED = dt.date(2026, 12, 2)
HEADER = ["Timestamp", "Your Name ﻿﻿(That's getting the sale transferred to)",
          "Name that the Sale is under", "Date of Sale",
          "Is this sales transfer of splitting of commission with new Start or leader training? ",
          "Type of Product Sold", "Quantity for each Product  ", "Customers Name",
          "Cx's Number", "SPM#", "Activation Date you Scheduled on Sara+", "Notes",
          "Type of Product Sold"]


def grid():
    # Fiber template shape: names in col B, '#' in A, running totals C..,
    # then day blocks with a 'TUE' banner (not 'TUES').
    r1 = ["x", "x", "RUNNING WEEK TOTALS", "", "", "", "", "",
          "TUE", "", "", "", "", "WED", "", "", "", ""]
    r2 = [""] * 18
    r3 = ["#", "WE 11/30 - 12/6", "APPS", "INT", "INT UP", "DTV", "NL", "Cx",
          "Apps", "Int", "Int Up", "DTV", "NL", "Apps", "Int", "Int Up", "DTV", "NL"]
    rows = [["1", "Joshua Rice"] + [""] * 11 + ["", "3", "", "", "2"],
            ["2", "Mike Newman (NC)"] + [""] * 11 + ["", "", "", "", ""],
            ["3", "Olivia Mataele"] + [""] * 11 + ["", "X", "", "", ""],
            ["", "TOTALS"] + [""] * 16]
    return [r1, r2, r3] + rows


def form(*rows):
    return [HEADER] + [list(r) for r in rows]


def resp(to, frm, product, qty="", stamp="12/2/2026 20:00:00"):
    return [stamp, to, frm, "12/2/2026", "Sales transfer", product, qty,
            "Cx", "555", "SPM1", "12/9/2026", "", ""]


class OwnerTransfers(unittest.TestCase):
    def plan(self, *rows):
        todo, notes, _late = ST.select(ST.read_form(form(*rows)), WED, {})
        return ST.plan(R.view(grid(), 2), WED, todo, {"MICHAEL NEWMAN": "Mike Newman (NC)"})

    def test_moves_from_login_to_rep_on_name_col_b(self):
        upd, moved, notes = self.plan(resp("Mike Newman", "Joshua Rice", "New Internet", "New Int - 2"))
        self.assertEqual(len(moved), 1, notes)
        cells = {u["range"]: u["values"][0][0] for u in upd}
        self.assertEqual(cells, {"O4": "1", "O5": "2"})   # Wed Int: 3-2, 0+2

    def test_never_writes_the_name_columns(self):
        upd, _m, _n = self.plan(resp("Mike Newman", "Joshua Rice", "New Line", "NL - 1"))
        self.assertTrue(upd)
        self.assertFalse(any(u["range"][0] in "ABC" and u["range"][1].isdigit() for u in upd))

    def test_login_without_the_sale_is_not_moved(self):
        upd, moved, notes = self.plan(resp("Mike Newman", "Joshua Rice", "DTV"))
        self.assertEqual((upd, moved), ([], []))
        self.assertTrue(any("NOT moved" in n for n in notes))

    def test_x_on_the_reps_day_is_written_over(self):
        upd, moved, _n = self.plan(resp("Olivia Mataele", "Joshua Rice", "New Internet"))
        self.assertEqual(len(moved), 1)
        cells = {u["range"]: u["values"][0][0] for u in upd}
        self.assertEqual(cells.get("O6"), "1")

    def test_unknown_name_is_left_for_a_person(self):
        _u, moved, notes = self.plan(resp("Nobody Here", "Joshua Rice", "New Internet"))
        self.assertEqual(moved, [])
        self.assertTrue(any("TO not on the board" in n for n in notes))

    def test_cy_product_options(self):
        for product, want in [("ATT - New Internet 300", {"Int": 1}),
                              ("ATT - New Internet 5000", {"Int": 1}),
                              ("ATT - Internet Air", {"Int Up": 1}),
                              ("ATT - DTV Entertainment", {"DTV": 1}),
                              ("ATT - DTV Choice", {"DTV": 1}),
                              ("ATT - New Line(s)", {"NL": 1}),
                              ("ATT - New Internet 1000, ATT - New Line(s)", {"Int": 1, "NL": 1})]:
            t = R.read_form(form(resp("A B", "C D", product)))[0]
            self.assertEqual(ST.form_metrics(t), (want, ""), product)

    def test_speed_in_quantity_is_not_a_count(self):
        for product, qty, want in [
                ("ATT - New Internet 1000, ATT - New Line(s)",
                 "Internet 1000 - 1 | New Line - 3", {"Int": 1, "NL": 3}),
                ("ATT - New Internet 300", "New Internet 300 - 2", {"Int": 2}),
                ("ATT - New Internet 500", "2", {"Int": 2}),
                ("ATT - Internet Air, ATT - New Internet 300", "Air - 2 | Internet 300 - 1",
                 {"Int Up": 2, "Int": 1})]:
            t = R.read_form(form(resp("A B", "C D", product, qty)))[0]
            self.assertEqual(ST.form_metrics(t), (want, ""), qty)

    def test_week_tab_found_by_sunday(self):
        self.assertEqual(R.week_tab_title(["Sales Board WE 12.6", "Line Up "], WED),
                         "Sales Board WE 12.6")

    def test_state_file_is_per_owner(self):
        self.assertNotEqual(R.state_path("Cyrus Wade"), ST.STATE_PATH)
        self.assertIn("cyrus_wade", R.state_path("Cyrus Wade").name)


if __name__ == "__main__":
    unittest.main()


class ClosedWeekSync(unittest.TestCase):
    """12/7: Tyler Holt's 12/5 transfer landed after Monday's roll. The new
    tab's 'last week' is re-read instead of a channel alert (Eve)."""

    def test_sync_ok_means_no_alert(self):
        from automations.alphalete_sales_board import week_roll as W
        calls, real = [], W.sync_closed_week
        W.sync_closed_week = lambda book, today, apply: calls.append(apply) or (0, [])
        try:
            self.assertTrue(R.sync_closed_week(object(), True))
        finally:
            W.sync_closed_week = real
        self.assertEqual(calls, [True])

    def test_sync_failure_asks_a_person(self):
        from automations.alphalete_sales_board import week_roll as W
        real = W.sync_closed_week

        def boom(book, today, apply):
            raise RuntimeError("quota")
        W.sync_closed_week = boom
        try:
            self.assertFalse(R.sync_closed_week(object(), True))
        finally:
            W.sync_closed_week = real

