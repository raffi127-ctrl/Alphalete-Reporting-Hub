"""A 100% Operating % week shows on the bulletin but stays out of every average
(Eve 2026-12-31)."""
import datetime as dt
import unittest

from automations.financial_bulletin import run as R

W1, W2 = dt.date(2026, 12, 13), dt.date(2026, 12, 20)


def _owner(p1, p2):
    pct = {d: x for d, x in ((W1, p1), (W2, p2)) if x is not None}
    return {"Total Funds Available": {W1: 100.0, W2: 100.0}, "Operating %": pct}


OWNERS = {"Ann": _owner(100.0, 50.0), "Bob": _owner(60.0, 40.0),
          "Cal": _owner(100.0, None)}


class FullPctWeeks(unittest.TestCase):
    def block(self, **kw):
        rows, _m, _f = R.build_grid(OWNERS, [W1, W2], **kw)
        at = next(i for i, r in enumerate(rows) if r and str(r[0]).startswith("OPERATING %"))
        return rows, {r[0]: r[1:] for r in rows[at + 2:rows.index([], at)]}

    def test_week_shows_but_is_not_averaged(self):
        rows, b = self.block()
        self.assertEqual(b["Ann"], [100.0, 50.0, 50.0])
        self.assertEqual(b["Cal"], [100.0, "", ""])
        self.assertEqual(b["AVERAGE PER OWNER"], [60.0, 45.0, 50.0])
        summary = next(r for r in rows if r and r[0] == "ALL OWNERS AVERAGE")
        self.assertEqual(summary[4], 50.0)

    def test_org_average_leaves_it_out(self):
        _r, b = self.block(groups={o: "X" for o in OWNERS}, order=["X"])
        self.assertEqual(b["X average"], [60.0, 45.0, 50.0])

    def test_a_100_dollar_week_still_counts(self):
        rows, _m, _f = R.build_grid(OWNERS, [W1, W2])
        self.assertEqual(next(r for r in rows if r and r[0] == "ALL OWNERS AVERAGE")[1], 100.0)


if __name__ == "__main__":
    unittest.main()
