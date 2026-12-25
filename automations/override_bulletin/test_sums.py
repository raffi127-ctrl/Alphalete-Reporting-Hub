"""Multi-amount cells are written as visible sums (Eve 2026-12-25)."""
import unittest
from unittest import mock

from automations.override_bulletin import backtrack as BT
from automations.override_bulletin import fill as F
from automations.override_bulletin import markers as M
from automations.override_bulletin.sums import (
    Sum, cell, is_bot_sum, parts_of, replace_part)


class FakeWs:
    title = F.SANDBOX_TAB

    def __init__(self, forms):
        self.forms = forms
        self.vals = [[str(round(sum(parts_of(c, 0)), 2)) if str(c).startswith("=")
                      else str(c) for c in r] for r in forms]
        self.sent = []

    def get_all_values(self):
        return self.vals

    def get_values(self, value_render_option=None):
        return self.forms

    def row_values(self, n):
        return self.vals[n - 1]

    def batch_update(self, ups, value_input_option=None):
        self.sent += ups

    def format(self, *a):
        pass


HDR = ["ALL ORG OVERRIDES", "Active ICD", "12.6.26"]
ROSTER = {"ana": (2, True, "Ana")}
CAPS = {"ana": {"total": 4, "captain": 5, "special": 6}}


def sheet(top, special=350.25):
    return FakeWs([HDR, ["Ana", "YES", top], ["CAPTAIN/SPECIAL", "", ""],
                   ["Ana", "", 430.75], ["Captain Override", "", 80.5],
                   ["Special Override", "", special]])


class Sums(unittest.TestCase):
    def test_cell(self):
        self.assertEqual(cell(Sum([100, 40.02])), "=100 + 40.02")
        self.assertEqual(cell(Sum([10, 0, -2.5])), "=10 - 2.5")
        self.assertEqual(cell(Sum([5, None])), 5.0)
        self.assertEqual(cell(7), 7)
        self.assertEqual(Sum([100, 40.02]), 140.02)

    def test_only_the_bots_own_sums_are_rewritable(self):
        self.assertTrue(is_bot_sum("=100 + 40.02"))
        for hand in ("=100+40.02", "=100 + 40.02+4.14", "=85.6",
                     "=SUM(F2:F9)", "=F2 + F3", 5, ""):
            self.assertFalse(is_bot_sum(hand), hand)
        w, s = BT.drop_formula_cells(
            FakeWs([["=1 + 2", "=1+2", 3]]),
            [(c, 1, "x", 3, 4) for c in range(3)], verbose=False)
        self.assertEqual(([x[0] for x in w], [x[0] for x in s]), ([0, 2], [1]))

    def test_replace_part_keeps_the_total(self):
        self.assertEqual(replace_part([100, 40, 7], 40, 60), [100, 60, 7])
        self.assertEqual(replace_part([140], 40, 60), [100, 60])
        self.assertEqual(replace_part([100], 0, 60), [100, 60])

    def test_rekey_keeps_the_split(self):
        self.assertEqual(cell(F.rekey({"ana": Sum([1, 2])}, None)["ana"]), "=1 + 2")

    def test_assemble(self):
        ws = sheet("", "")
        s1, s2, _ = F.assemble(
            "12.6.26", ROSTER, CAPS, regular={"ana": 600.22},
            captain={"ana": 80.5}, special={"ana": Sum([300, 50.25])}, ws=ws)
        self.assertEqual(cell(s1[2]), "=600.22 + 430.75")
        self.assertEqual(cell(s2[6]), "=300 + 50.25")

    def _plan(self, ws):
        return BT.plan_week(
            ws, ws.vals, "12.6.26", ROSTER, CAPS, {"ana": 600.22},
            fresh={"ana": {"captain": None, "special": Sum([300, 50.25])}},
            credico={"ana": 20.71}, forms=ws.forms)[0]

    def test_backtrack_turns_a_flat_total_into_its_sum(self):
        self.assertEqual({r: cell(n) for r, _d, _o, n in self._plan(sheet(1051.68))},
                         {2: "=600.22 + 20.71 + 430.75", 6: "=300 + 50.25"})

    def test_backtrack_leaves_a_correct_sum_alone(self):
        ws = sheet("=600.22 + 430.75 + 20.71", "=300 + 50.25")
        self.assertEqual(self._plan(ws), [])

    def _place(self, ws, *kinds):
        with mock.patch("builtins.print"):
            M.apply_placements(ws, [
                {"kind": k, "period": "P1-2026", "col": 2, "row": 9,
                 "amounts": {"ana": a}} for k, a in kinds],
                roster=ROSTER, captains=CAPS, dry_run=False)
        return {u["range"]: u["values"][0][0] for u in ws.sent}

    def test_late_special_replaces_the_captain_amount(self):
        got = self._place(sheet("=1000 + 50 + 80.5", ""), (M.SPECIAL, 300))
        self.assertEqual(got, {"C2": "=1000 + 50 + 380.5", "C6": 300})

    def test_late_special_on_a_hand_sum_stays_a_hand_sum(self):
        self.assertEqual(self._place(sheet("=1000+80.5", ""), (M.SPECIAL, 300)),
                         {"C2": "=1000+380.5", "C6": 300})

if __name__ == "__main__":
    unittest.main()
