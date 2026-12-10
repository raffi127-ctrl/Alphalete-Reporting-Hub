"""A churn section with no reps and a blank Office Avg is EMPTY: no board posts.

Vincent Dodson's first live day (2026-12-10) posted 7 blank boards ("no reps
with data this period"): every Wireless section and New Internet 30/60/90. With
no rep rows, section_has_data asked Sheets for an upside-down range
(A{hdr+1}:O{hdr}), and Sheets answered with the rep HEADER row ("Rep", "%",
"units"), which read as data. Megan's rule: never post a blank board.
"""
import unittest

from automations.new_internet_churn import render as R


class _FakeWS:
    """batch_get the way Sheets answers it: an upside-down range comes back as
    the rows it spans, so A4:O3 includes row 3 (the rep header)."""

    def __init__(self, rows):
        self.rows = rows            # {row number: [cells]}
        self.asked = []

    def batch_get(self, ranges):
        out = []
        for rng in ranges:
            self.asked.append(rng)
            a, b = rng.split(":")
            r1 = int("".join(ch for ch in a if ch.isdigit()))
            r2 = int("".join(ch for ch in b if ch.isdigit()))
            lo, hi = min(r1, r2), max(r1, r2)
            out.append([self.rows[r] for r in range(lo, hi + 1) if r in self.rows])
        return out


HEADER = ["Rep", "%", "units", "%", "units"]


class EmptySectionTest(unittest.TestCase):
    def test_no_reps_and_blank_avg_is_empty(self):
        ws = _FakeWS({2: ["Office Avg"], 3: HEADER})
        sect = {"office_avg_row": 2, "rep_header_row": 3, "rep_rows": {}}
        self.assertFalse(R.section_has_data(ws, sect))
        # and it never reads past the avg row when there are no reps
        self.assertEqual(len(ws.asked), 1)

    def test_avg_value_with_no_reps_still_has_data(self):
        ws = _FakeWS({2: ["Office Avg", "0.00%", "0/12"], 3: HEADER})
        sect = {"office_avg_row": 2, "rep_header_row": 3, "rep_rows": {}}
        self.assertTrue(R.section_has_data(ws, sect))

    def test_rep_values_count_as_data(self):
        ws = _FakeWS({2: ["Office Avg"], 3: HEADER,
                      4: ["ANDRE LAFOND", "0.00%", "0/1"]})
        sect = {"office_avg_row": 2, "rep_header_row": 3,
                "rep_rows": {"ANDRE LAFOND": 4}}
        self.assertTrue(R.section_has_data(ws, sect))

    def test_rep_names_with_blank_values_are_empty(self):
        ws = _FakeWS({2: ["Office Avg"], 3: HEADER, 4: ["ANDRE LAFOND"]})
        sect = {"office_avg_row": 2, "rep_header_row": 3,
                "rep_rows": {"ANDRE LAFOND": 4}}
        self.assertFalse(R.section_has_data(ws, sect))


if __name__ == "__main__":
    unittest.main()
