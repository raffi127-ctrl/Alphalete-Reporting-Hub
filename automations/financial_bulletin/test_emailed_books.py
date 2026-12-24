"""python -m unittest automations.financial_bulletin.test_emailed_books"""
import datetime as dt
import unittest

import openpyxl

from automations.financial_bulletin import emailed_books as K


def book(rows, title="Dec 2026"):
    wb = openpyxl.Workbook()
    wb.active.title = title
    for r in rows:
        wb.active.append(r)
    return wb


ROWS = [
    ["Owner Name:", "Ann Lee"],
    ["WEEK ENDING", dt.datetime(2026, 12, 5), dt.datetime(2026, 12, 12)],
    ["GROSS MARGIN %", 0.4, 0],
    ["OWNER PAYROLL", 1000, 0],
    ["OWNER'S DRAW/ATM", 80, 0],
    ["DISTRIBUTIONS", 50000, 0],
    ["ADS", 3000, 0],
    ["CURRENT BANK BALANCE", 100, 100],
    ["HEAD OFFICE BALANCE", 850, 0],
    ["CREDIT CARD(S)", -50, 0],
    ["NET CASH POSITION", 900, 100],
]
WK = dt.date(2026, 12, 13)


class Books(unittest.TestCase):
    def test_last_closed_week(self):
        self.assertEqual(K.last_closed(dt.date(2026, 12, 8)), dt.date(2026, 12, 5))    # Tue
        self.assertEqual(K.last_closed(dt.date(2026, 11, 25)), dt.date(2026, 11, 21))  # Wed
        self.assertEqual(K.last_closed(dt.date(2026, 12, 5)), dt.date(2026, 11, 28))   # Sat

    def test_reads_closed_weeks_only(self):
        owner, s = K.read_book(book(ROWS), dt.date(2026, 12, 5))
        self.assertEqual(owner, "Ann Lee")
        self.assertEqual(s, {
            "Total Funds Available": {WK: 900.0}, "Owners Payroll": {WK: 1000.0},
            "Operating %": {WK: 40.0}, "Indeed": {WK: 3000.0},
            "Owners Withdrawal": {WK: 50080.0}})

    def test_template_sheet_is_ignored(self):
        self.assertEqual(K.read_book(book(ROWS, "MONTH TEMPLATE"), dt.date(2026, 12, 5)),
                         ("", {}))


if __name__ == "__main__":
    unittest.main()
