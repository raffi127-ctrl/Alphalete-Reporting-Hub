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
ROSTER = {"raf": (2, True, "Raf")}
CAPS = {"raf": {"total": 4, "captain": 5, "special": 6}}


def sheet(top, special=63343.19):
    return FakeWs([HDR, ["Raf", "YES", top], ["CAPTAIN/SPECIAL", "", ""],
                   ["Raf", "", 86731.69], ["Captain Override", "", 23388.5],
                   ["Special Override", "", special]])


class Sums(unittest.TestCase):
    def test_cell(self):
        self.assertEqual(cell(Sum([27865, 24246.02])), "=27865 + 24246.02")
        self.assertEqual(cell(Sum([10, 0, -2.5])), "=10 - 2.5")
        self.assertEqual(cell(Sum([5, None])), 5.0)
        self.assertEqual(cell(7), 7)
        self.assertEqual(Sum([27865, 24246.02]), 52111.02)

    def test_only_the_bots_own_sums_are_rewritable(self):
        self.assertTrue(is_bot_sum("=27865 + 24246.02"))
        for hand in ("=27865+24246.02", "=27865 + 24246.02+4.14", "=8485.6",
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
        self.assertEqual(cell(F.rekey({"raf": Sum([1, 2])}, None)["raf"]), "=1 + 2")

    def test_assemble(self):
        ws = sheet("", "")
        s1, s2, _ = F.assemble(
            "12.6.26", ROSTER, CAPS, regular={"raf": 14308.22},
            captain={"raf": 23388.5}, special={"raf": Sum([38040, 25303.19])}, ws=ws)
        self.assertEqual(cell(s1[2]), "=14308.22 + 86731.69")
        self.assertEqual(cell(s2[6]), "=38040 + 25303.19")

    def _plan(self, ws):
        return BT.plan_week(
            ws, ws.vals, "12.6.26", ROSTER, CAPS, {"raf": 14308.22},
            fresh={"raf": {"captain": None, "special": Sum([38040, 25303.19])}},
            credico={"raf": 820.71}, forms=ws.forms)[0]

    def test_backtrack_turns_a_flat_total_into_its_sum(self):
        self.assertEqual({r: cell(n) for r, _d, _o, n in self._plan(sheet(101860.62))},
                         {2: "=14308.22 + 86731.69 + 820.71", 6: "=38040 + 25303.19"})

    def test_backtrack_leaves_a_correct_sum_alone(self):
        ws = sheet("=14308.22 + 86731.69 + 820.71", "=38040 + 25303.19")
        self.assertEqual(self._plan(ws), [])

    def _place(self, ws, *kinds):
        with mock.patch("builtins.print"):
            M.apply_placements(ws, [
                {"kind": k, "period": "P1-2026", "col": 2, "row": 9,
                 "amounts": {"raf": a}} for k, a in kinds],
                roster=ROSTER, captains=CAPS, dry_run=False)
        return {u["range"]: u["values"][0][0] for u in ws.sent}

    def test_credico_and_special_on_the_same_cell_both_count(self):
        ws = sheet("=1000 + 23388.5", "")
        got = self._place(ws, (M.CREDICO, 50), (M.SPECIAL, 300))
        self.assertEqual(got, {"C2": "=1000 + 23688.5 + 50", "C6": 300})

    def test_late_credico_on_a_hand_sum_stays_a_hand_sum(self):
        self.assertEqual(self._place(sheet("=1000+23388.5"), (M.CREDICO, 50)),
                         {"C2": "=1000+23388.5+50"})


if __name__ == "__main__":
    unittest.main()
