"""apps_mix (READ-ONLY --apps-mix check): the NDS apps split by product type,
and the order log's lines by kind.

    python -m unittest automations.weekly_knock_dispositions.test_apps_mix
"""
from __future__ import annotations

import datetime as dt
import tempfile
import unittest
from pathlib import Path

from automations.weekly_knock_dispositions import apps_mix as M
from automations.weekly_knock_dispositions.test_nds_apps import WE, _write_nds


class PssByType(unittest.TestCase):
    def test_splits_the_board_count_by_product_type(self):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "nds.csv"
            _write_nds(p)
            got = M.pss_by_type(p, "Dana Iverson", WE, {})
        # Same Mon–Sat cells the board sums (6 + 3 = 9 for Dana).
        self.assertEqual(got, {"WIRELESS": 5, "AIR": 4})


class OrderlogKinds(unittest.TestCase):
    def test_lines_in_the_week_by_kind(self):
        from automations.nds_metrics.run import Cols
        cols = Cols(["Owner & Office", "Rep", "sp.Order Date",
                     "Product Type (Broken Out)", "spe.TN Type",
                     "spe.Wireless Type", "Device Description", "Package"])
        rows = [
            ["DANA IVERSON [third coast events inc (tx)]", "Bo", "12/8/2026",
             "WIRELESS", "Port", "Phone", "iPhone 16", "Premium"],
            ["DANA IVERSON [third coast events inc (tx)]", "Bo", "12/9/2026",
             "WIRELESS", "New", "Tablet", "iPad", ""],
            ["DANA IVERSON [third coast events inc (tx)]", "Bo", "12/9/2026",
             "WIRELESS", "Upgrade", "Phone", "iPhone 16", "Premium"],
            ["DANA IVERSON [third coast events inc (tx)]", "Bo", "12/13/2026",
             "WIRELESS", "Port", "Phone", "iPhone 16", "Premium"],   # Sunday: out
            ["KHALIL MANSOUR [hab]", "K", "12/8/2026", "WIRELESS", "Port",
             "Phone", "iPhone 16", ""],
        ]
        got = M.orderlog_kinds(cols, rows, 0, "Dana Iverson",
                               dt.date(2026, 12, 7), dt.date(2026, 12, 12))
        self.assertEqual(got.get("device"), 1)
        self.assertEqual(got.get("upgrade"), 1)
        self.assertEqual(sum(got.values()), 3)
        self.assertIsNone(M.orderlog_kinds(cols, rows, 0, "Nobody Here",
                                           dt.date(2026, 12, 7),
                                           dt.date(2026, 12, 12)))


class RepGaps(unittest.TestCase):
    def test_only_reps_whose_counts_differ_tablets_and_upgrades_left_out(self):
        pss = {"Bo Wireless": {"total": 2}, "Ana Fiber": {"total": 1},
               "Only Board": {"total": 1}}
        log = {"bo wireless": [{"kind": "new phone"}, {"kind": "device"},
                               {"kind": "upgrade"}, {"kind": "byod"}],
               "Ana  Fiber": [{"kind": "air"}, {"kind": "new phone"}],
               "Only Log": [{"kind": "new phone"}]}
        self.assertEqual(M.rep_gaps(pss, log),
                         [("Ana Fiber", 1, 2), ("Only Board", 1, 0),
                          ("Only Log", 0, 1)])

    def test_board_by_rep_and_day(self):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "nds.csv"
            _write_nds(p)
            got = M.pss_by_rep(p, "Dana Iverson", WE, {})
        self.assertEqual(got["Bo Wireless"]["total"], 6)
        self.assertEqual(dict(got["Bo Wireless"]["days"]),
                         {"Monday": 5, "Saturday": 1})


class OrderlogByRep(unittest.TestCase):
    def test_lines_carry_their_status_and_kind(self):
        from automations.nds_metrics.run import Cols
        cols = Cols(["Owner & Office", "Rep", "sp.Order Date",
                     "Product Type (Broken Out)", "spe.TN Type",
                     "spe.Wireless Type", "dtr Status"])
        rows = [["DANA IVERSON [x]", "Bo", "12/8/2026", "WIRELESS", "Port",
                 "Phone", "Canceled"],
                ["DANA IVERSON [x]", "Bo", "12/14/2026", "WIRELESS", "Port",
                 "Phone", "Pending"]]
        got = M.orderlog_by_rep(cols, rows, 0, "Dana Iverson",
                                dt.date(2026, 12, 7), dt.date(2026, 12, 12))
        self.assertEqual(len(got["Bo"]), 1)
        self.assertEqual(got["Bo"][0]["dtr status"], "Canceled")
        self.assertEqual(got["Bo"][0]["order date"], "2026-12-08")


if __name__ == "__main__":
    unittest.main()
