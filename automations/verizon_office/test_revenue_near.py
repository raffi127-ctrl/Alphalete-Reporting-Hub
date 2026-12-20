"""The whole row lights up one order from the next weekly tier (Carlos
2026-12-20), the NDS board's highlight on the Verizon Revenue Board.

    python -m unittest automations.verizon_office.test_revenue_near
"""
import datetime as dt
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from automations.verizon_office import revenue as RV

TARGET = dt.date(2026, 12, 19)                     # a Saturday: the week is 12/13 - 12/19
SOLD = dt.date(2026, 12, 15)


def _line(rep, order, status="Posted", sold=SOLD):
    return {"rep": rep, "order": order, "line": order + "-1", "sold": sold, "activated": None, "approved": None,
            "ended": None, "status": status, "port_new": True, "byod": False, "autopay": False, "premium": False,
            "protect": False}


def _rows(per_rep):
    """{rep: orders this week} -> the rows handed to the shared renderer."""
    L = [_line(rep, "%s%d" % (rep[:2], i)) for rep, n in per_rep.items() for i in range(n)]
    seen = {}

    def render(rows, office, *a, **k):
        seen["rows"] = {r["rep"]: r for r in rows}
        return Path("x.png")
    with mock.patch.object(RV.C, "lines", return_value=L), \
            mock.patch.object(RV, "_churn_card", return_value=""), \
            mock.patch("automations.vantura_revenue_board.run.render", side_effect=render):
        RV.revenue_board("Owner", Path("sv.xlsx"), TARGET, Path(tempfile.mkdtemp()))
    return seen["rows"]


class NearRow(unittest.TestCase):
    def test_lit_at_3_4_6_and_8_orders_only(self):
        rows = _rows({"Rep %s" % "abcdefghi"[n - 1]: n for n in range(1, 10)})
        lit = sorted(int(r["rep_badge"].split()[0]) for r in rows.values() if r["near"])
        self.assertEqual(lit, [3, 4, 6, 8])

    def test_lit_row_is_the_one_with_the_one_away_cell(self):
        for r in _rows({"Ana One": 3, "Ben Two": 5, "Cal Top": 12}).values():
            self.assertEqual(bool(r["near"]), any(c.get("cls") == "one" for c in r["extra"]), r["rep"])

    def test_disqualified_rep_is_not_lit(self):
        with mock.patch.object(RV.C, "cancel_rate_90", return_value=0.5):
            rows = _rows({"Ana One": 3})
        self.assertFalse(rows["Ana One"]["near"])
        self.assertIn("DNQ", rows["Ana One"]["rep_badge"])


if __name__ == "__main__":
    unittest.main()
