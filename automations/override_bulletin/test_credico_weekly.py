"""Credico by exact week from the ORG OVERRIDE SUMMARY (Eve 2026-12-25)."""
import unittest
from unittest import mock

from automations.override_bulletin import credico_weekly as CW
from automations.override_bulletin import fill as F
from automations.override_bulletin import markers as M
from automations.override_bulletin.sums import Sum, cell

ROWS = [
    ["", "", "", "Period / cl.Processed Week", "", "", "", ""],
    ["", "", "", "", "Nov", "", "", "Oct"],
    ["ICD Owner Name", "Campaign Name", "", "Total general", "12/13/2026",
     "12/06/2026", "11/22/2026", "11/15/2026"],
    ["Total general", "", "", "9.999", "351.50", "313.25", "122.00", "111.00"],
    ["CORA PAZ [sapphire]", "RTL", "", "1", "20.50", "21.00", "22.00", "23.00"],
    ["BETO DIAZ [asc]", "RES", "", "1", "100.25", "110.50", "90.10", "80.00"],
    ["", "RTL", "", "1", "30.75", "31.50", "9.90", "8.00"],
    ["ANA LOPEZ [am]", "RES", "", "1", "200.00", "150.25", "", ""],
    ["", "RTL", "", "1", "", "0.01", "", ""],
]


class Parse(unittest.TestCase):
    def test_exact_weeks_and_one_amount_per_campaign(self):
        got = CW.parse(ROWS)
        self.assertEqual(cell(got["11.22.26"]["beto diaz"]), "=90.1 + 9.9")
        self.assertEqual(got["12.13.26"]["ana lopez"], 200.0)
        self.assertNotIn("ana lopez", got["11.22.26"])

    def test_total_mismatch_is_refused(self):
        bad = [list(r) for r in ROWS]
        bad[4][4] = "2.50"
        with self.assertRaises(ValueError):
            CW.parse(bad)

    def test_the_regular_table_is_never_taken_for_credico(self):
        bad = [["", "", "", "Period 2026-12"]] + ROWS
        with self.assertRaises(ValueError):
            CW.parse(bad)


class Cut(unittest.TestCase):
    def test_weeks(self):
        self.assertFalse(M.credico_is_weekly("11.15.26"))
        self.assertTrue(M.credico_is_weekly("11.22.26"))
        self.assertTrue(M.credico_is_weekly("1.3.27"))
        with mock.patch.object(CW, "by_week", side_effect=AssertionError):
            self.assertEqual(CW.for_week("11.15.26"), {})

    def test_the_ledger_never_places_credico(self):
        led = [["o", "e", "a"],
               ["Ana Lopez", "November 2026 Standard Overrides - Credico", "350.25"]]
        red = [{"kind": M.CREDICO, "period": "P11-2026", "pending": True,
                "week": "12.20.26", "col": 1, "row": 5}]
        ws = mock.Mock(get_all_values=lambda: [["x", "12.20.26"]])
        with mock.patch.object(M, "read_markers", return_value=red):
            self.assertEqual(
                M.plan_placements(ws, led, owner_col="o", expl_col="e", amt_col="a"),
                ([], [], [], []))


class FakeWs:
    title, id = F.SANDBOX_TAB, 1

    def __init__(self):
        self.vals = [
            ["ALL ORG OVERRIDES", "Active ICD", "", "12.20.26", "12.13.26", "11.15.26"],
            ["Ana Lopez", "YES", "", "1", "1", "1"],
            ["Beto Diaz", "YES", "", "1", "1", "1"],
            ["CAPTAIN/SPECIAL OVERRIDES ONLY", "", "", "12.20.26", "12.13.26", "11.15.26"],
            ["Ana Lopez", "", "", "5", "5", "5"],
            ["Captain Override", "", "", "5", "5", "5"],
            [""],
            ["CREDICO OVERRIDES ONLY", "", "Total", "12.20.26", "12.13.26", "11.15.26"],
            ["Ana Lopez", "", "", "", "", ""],
            ["Beto Diaz", "", "", "", "", "500.5"],
            ["Total", "", "", "", "", ""]]
        self.sent = []

    def get_all_values(self):
        return self.vals

    def get_values(self, value_render_option=None):
        return self.vals

    def batch_update(self, ups, value_input_option=None):
        self.sent += ups


class Table(unittest.TestCase):
    def test_other_readers_do_not_see_it(self):
        ws = FakeWs()
        self.assertEqual(set(F.read_roster(ws)), {"ana lopez", "beto diaz"})
        self.assertEqual(set(F.read_captains(ws)), {"ana lopez"})
        from automations.override_bulletin import compare
        _w, rows = compare.read_tab(ws, {})
        self.assertEqual(rows[("cap", "ana lopez")]["row"], 5)
        self.assertNotIn(("cap", "beto diaz"), rows)

    def test_resolve_falls_back_to_the_table(self):
        ws = FakeWs()
        with mock.patch.object(CW, "by_week", return_value=CW.parse(ROWS)):
            got = CW.resolve(ws.vals, ["12.20.26", "12.13.26", "11.15.26"])
        self.assertEqual(got["12.20.26"], {})                      # not published
        self.assertEqual(got["12.13.26"]["beto diaz"], 131.0)
        self.assertEqual(got["11.15.26"], {"beto diaz": 500.5})  # the lump
        with mock.patch.object(CW, "by_week", side_effect=RuntimeError("down")):
            self.assertEqual(CW.resolve(ws.vals, ["11.15.26"]),
                             {"11.15.26": {"beto diaz": 500.5}})
            self.assertIsNone(CW.resolve([["x"]], ["12.13.26"])["12.13.26"])

    def test_write_table(self):
        ws = FakeWs()
        wk = {"12.20.26": {}, "12.13.26": {"ana lopez": Sum([200.0]),
                                           "beto diaz": Sum([100.25, 30.75])}}
        CW.write_table(ws, wk, write=True)
        self.assertEqual({u["range"]: u["values"][0][0] for u in ws.sent},
                         {"E9": 200.0, "E10": "=100.25 + 30.75"})

if __name__ == "__main__":
    unittest.main()
