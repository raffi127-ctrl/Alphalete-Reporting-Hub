"""Payroll Transfers -> the NDS Sales Board -- fakes only, no network.

    python -m unittest automations.vantura_nds_sara.test_transfers -v

Carlos 2026-11-28: one row on the 'Payroll Transfers' tab should fix this
board too. The week of WE 11.29 as it really happened: Maria Ruiz De
Hernandez (Wed 11/25, 5 lines on the order log, 4 on the board) and Felix
Antonio Rodriguez Betances (Fri 11/27, 4) were Yahir's under Stefany's login;
Jeems Natesha Denise (Fri 11/27, 4) was Eduardo's under Esmeralda's -- whose
login counts for Jacob since 11/16 (icd_alerts.rep_names.SOLD_UNDER_FROM).
"""
from __future__ import annotations

import contextlib
import datetime as dt
import io
import unittest
from types import SimpleNamespace
from unittest import mock

from automations.vantura_nds_sara import run
from automations.vantura_nds_sara import transfers as T
from automations.vantura_slack_sales import run as R

WEEK = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"]
SAT = dt.date(2026, 11, 28)                 # the sweep's clock: Mon..Fri are closed
FRI = dt.date(2026, 11, 27)
WED_COL, FRI_COL = 7, 9                     # G, I

TAB_HDR = ["Customer", "Sale Date", "From Rep", "To Rep", "Note", "Added", "Last applied", "Sales Board"]


def tab(*rows):
    return [TAB_HDR] + [list(r) + [""] * (8 - len(r)) for r in rows]


TAB = tab(
    ["", "11/11/2026", "Sebastian Avellaneda", "Jacob Isaiah Ortega"],             # row 2: older week, date-keyed
    ["", "", "Nicholas Paul Smedra", "Nicholas Smedra", "Rate fix"],              # row 3: spelling fix, skipped
    ["Jarrod Ponce", "", "Esmeralda Gonzalez", "Jacob Isaiah Ortega"],            # row 4: week of 11/16
    ["Maria Ruiz De Hernandez", "", "Stefany Zaldivar", "Yahir Uriel Lopez"],      # row 5
    ["Felix Antonio Rodriguez Betances", "", "Stefany Zaldivar", "Yahir Uriel Lopez"],  # row 6
    ["Jeems Natesha Denise", "", "Esmeralda Gonzalez", "Eduardo Alvarez"],         # row 7
)

OL_HDR = ["Week Ending", "Order Date", "Rep", "Line", "Customer", "Device", "Type", "Plan"]
STEF = "Stefany Michelle Zaldivar Justiniano"


def ol_rows():
    out = [OL_HDR]
    out += [["11/29/2026", "11/25/2026", STEF, str(i), "Maria Ruiz De Hernandez", "BYOD", "Port", "AT&T Extra 2.0"]
            for i in range(1, 6)]
    out += [["11/29/2026", "11/27/2026", STEF, str(i), "Felix Antonio Rodriguez Betances",
             "Galaxy S26+ - 256GB - Sky Blue", "Port", "AT&T Extra 2.0"] for i in range(1, 5)]
    out += [["11/29/2026", "11/27/2026", STEF, str(i), "Daniela Lozano", "iPhone 17 Pro - 256GB", "Port",
             "AT&T Premium 2.0"] for i in range(1, 5)]
    out += [["11/29/2026", "11/27/2026", "Esmeralda Gonzalez", str(i), "Jeems Natesha Denise",
             "Galaxy S26 FE - 128GB", "Port", "AT&T Premium 2.0"] for i in range(1, 5)]
    out += [["11/22/2026", "11/18/2026", "Esmeralda Gonzalez", "1", "Jarrod Ponce", "BYOD", "Port", "AT&T Extra 2.0"]]
    return out


def board(cells, we="11.29"):
    """{REP: {weekday: value}} -> the NDS board grid (header row 4, reps from
    row 5, the subtotal label ending the block)."""
    g = [[""] * 16 for _ in range(4 + len(cells) + 1)]
    g[1][1] = we
    g[3][1], g[3][11] = "REP", "Campaign"
    for i, d in enumerate(WEEK):
        g[3][4 + i] = d
    for i, (name, days) in enumerate(cells.items()):
        r = 4 + i
        g[r][1], g[r][11] = name, "NDS"
        for d, v in days.items():
            g[r][4 + WEEK.index(d)] = v
    g[4 + len(cells)][1] = R.TOTALS_TOP
    return g


def week_board(**over):
    cells = {
        "Stefany Zaldivar": {"Monday": "X", "Tuesday": "0", "Wednesday": "4", "Friday": "8"},
        "Jacob Ortega": {"Wednesday": "4", "Friday": "4"},
        "Yahir Uriel Lopez": {"Monday": "5", "Wednesday": "", "Thursday": "X", "Friday": ""},
        "Eduardo Alvarez": {"Friday": ""},
        "Esmeralda Gonzalez": {d: "x" for d in WEEK[:5]},
    }
    for name, days in over.items():
        cells[name.replace("_", " ")].update(days)
    return board(cells)


ROW = {"Stefany Zaldivar": 5, "Jacob Ortega": 6, "Yahir Uriel Lopez": 7, "Eduardo Alvarez": 8}


def plan(tab_vals=None, g=None, target=SAT, formulas=None, lines=None):
    rules, _ = T.board_rules(tab_vals or TAB)
    lines = T.order_lines(lines or ol_rows())
    g = g or week_board()
    rows = R.campaign_rows(g, "B2B")
    return T.plan_sweep(rules, T.assign(rules, lines), g, rows, target, run.board_key,
                        formulas=formulas)


class ReadTest(unittest.TestCase):
    def test_order_lines_by_header(self):
        lines = T.order_lines(ol_rows())
        self.assertEqual(len(lines), 18)
        self.assertEqual(lines[0]["day"], dt.date(2026, 11, 25))
        self.assertEqual(lines[0]["rep"], STEF)
        self.assertEqual(T.order_lines([OL_HDR, ["", "bad date", STEF, "1", "X", "", "Port", ""]]), [])

    def test_what_counts(self):
        port = {"type": "Port", "device": "iPhone 17 Pro", "plan": "AT&T Extra 2.0"}
        self.assertTrue(T.counts(port))
        self.assertTrue(T.counts(dict(port, device="BYOD")))
        self.assertTrue(T.counts(dict(port, type="New")))
        self.assertFalse(T.counts(dict(port, type="Upgrade")))
        self.assertFalse(T.counts(dict(port, device="Watch SE 3 GPS + Cellular 44mm")))
        self.assertFalse(T.counts(dict(port, device="Galaxy Tab A11+ 5G - 128GB")))

    def test_rules_skip_the_spelling_fix_and_read_the_column(self):
        rules, il = T.board_rules(TAB)
        self.assertEqual(il, 7)
        self.assertEqual([r["row"] for r in rules], [2, 4, 5, 6, 7])
        self.assertEqual(rules[0]["ledger"], "")

    def test_no_column_is_reported(self):
        rules, il = T.board_rules([TAB_HDR[:7]] + [r[:7] for r in TAB[1:]])
        self.assertIsNone(il)

    def test_first_matching_row_wins(self):
        rules, _ = T.board_rules(tab(
            ["Felix Antonio Rodriguez Betances", "", "Stefany Zaldivar", "Yahir Uriel Lopez"],
            ["", "11/27/2026", "Stefany Zaldivar", "Jacob Isaiah Ortega"]))
        by = T.assign(rules, T.order_lines(ol_rows()))
        self.assertEqual({ln["customer"] for ln in by[2]}, {"Felix Antonio Rodriguez Betances"})
        self.assertEqual({ln["customer"] for ln in by[3]}, {"Daniela Lozano"})


class SweepPlanTest(unittest.TestCase):
    def test_the_week_of_11_29(self):
        cells, ledger, _ = plan()
        S, J, Y, E = (ROW[k] for k in ("Stefany Zaldivar", "Jacob Ortega", "Yahir Uriel Lopez", "Eduardo Alvarez"))
        self.assertEqual(cells, {
            (S, WED_COL): 0, (Y, WED_COL): 4,          # Maria: Stefany had 4 of the order log's 5
            (S, FRI_COL): 4, (Y, FRI_COL): 4,          # Felix: Daniela's 4 stay Stefany's
            (J, FRI_COL): 0, (E, FRI_COL): 4})         # Jeems: off Jacob's row (Esmeralda's login)
        self.assertEqual(ledger[5], "Wed 11/25: moved 4 Stefany Zaldivar -> Yahir Uriel Lopez "
                                    "(the order log has 5; Stefany Zaldivar had 4)")
        self.assertEqual(ledger[6], "Fri 11/27: moved 4 Stefany Zaldivar -> Yahir Uriel Lopez")
        self.assertEqual(ledger[7], "Fri 11/27: moved 4 Jacob Ortega -> Eduardo Alvarez")
        self.assertEqual(ledger[4], "Wed 11/18: not on this week's board -- not changed")
        self.assertNotIn(2, ledger)                     # no lines on the order log: looked at again later

    def test_a_recorded_day_is_never_moved_again(self):
        vals = [list(r) for r in TAB]
        vals[5][7] = "Fri 11/27: moved 4 Stefany Zaldivar -> Yahir Uriel Lopez (by hand 11/28)"
        cells, ledger, _ = plan(tab_vals=vals)
        self.assertNotIn((ROW["Stefany Zaldivar"], FRI_COL), cells)
        self.assertNotIn(6, ledger)
        self.assertIn((ROW["Eduardo Alvarez"], FRI_COL), cells)        # Jeems still moves

    def test_the_open_day_is_left_to_the_fill(self):
        cells, ledger, notes = plan(target=FRI)
        self.assertEqual(set(cells), {(ROW["Stefany Zaldivar"], WED_COL), (ROW["Yahir Uriel Lopez"], WED_COL)})
        self.assertNotIn(6, ledger)
        self.assertNotIn(7, ledger)
        self.assertTrue(any("still open" in n for n in notes))

    def test_a_marker_is_replaced_on_the_to_row_never_taken_from(self):
        cells, ledger, _ = plan(g=week_board(Yahir_Uriel_Lopez={"Friday": "X"},
                                             Stefany_Zaldivar={"Wednesday": "X"}))
        self.assertEqual(cells[(ROW["Yahir Uriel Lopez"], FRI_COL)], 4)
        self.assertNotIn((ROW["Stefany Zaldivar"], WED_COL), cells)
        self.assertEqual(ledger[5], "Wed 11/25: not moved -- Stefany Zaldivar shows X that day")

    def test_a_formula_cell_is_not_written(self):
        g = week_board()
        f = [list(r) for r in g]
        f[ROW["Jacob Ortega"] - 1][FRI_COL - 1] = "=IFERROR(INDEX(WeekData!$E$2:$E$5000,1))"
        cells, ledger, _ = plan(g=g, formulas=f)
        self.assertNotIn((ROW["Eduardo Alvarez"], FRI_COL), cells)
        self.assertNotIn((ROW["Jacob Ortega"], FRI_COL), cells)
        self.assertEqual(ledger[7], "Fri 11/27: not moved -- a Friday cell there is a formula")
        # a To cell whose formula SHOWS a number is not written over either
        g2 = week_board(Eduardo_Alvarez={"Friday": "3"})
        f2 = [list(r) for r in g2]
        f2[ROW["Eduardo Alvarez"] - 1][FRI_COL - 1] = "=IFERROR(INDEX(WeekData!$E$2:$E$5000,1))"
        cells2, ledger2, _ = plan(g=g2, formulas=f2)
        self.assertNotIn((ROW["Eduardo Alvarez"], FRI_COL), cells2)
        self.assertEqual(ledger2[7], "Fri 11/27: not moved -- a Friday cell there is a formula")

    def test_a_saturday_to_cell_still_on_its_formula_takes_the_sale(self):
        # Carlos 11/28: Amira Salas, rung Saturday under Rocco's login, is Fernando's. The fill
        # wrote Rocco's Saturday 1 over its WeekData formula; Fernando's still shows nothing.
        sun = dt.date(2026, 11, 29)
        g = board({"Rocco Dichiara": {"Saturday": "1"}, "Fernando Salazar": {"Saturday": ""}})
        f = [list(r) for r in g]
        f[5][9] = "=IFERROR(INDEX(WeekData!$G$2:$G$5000,MATCH($B6,WeekData!$B$2:$B$5000,0)))"
        vals = tab(["Amira Salas", "", "Rocco Dichiara", "Fernando Salazar"])
        lines = [OL_HDR, ["11/29/2026", "11/28/2026", "Rocco Casen Dichiara", "1", "Amira Salas",
                          "iPhone 17 Pro - 256GB - Deep Blue", "Port", "AT&T Premium 2.0"]]
        cells, ledger, _ = plan(tab_vals=vals, g=g, target=sun, formulas=f, lines=lines)
        self.assertEqual(cells, {(5, 10): 0, (6, 10): 1})
        self.assertEqual(ledger[2], "Sat 11/28: moved 1 Rocco Dichiara -> Fernando Salazar")

    def test_no_row_for_the_to_rep_waits_without_rewriting_the_tab(self):
        vals = [list(r) for r in TAB]
        vals[6][3] = "Somebody New"
        cells, ledger, _ = plan(tab_vals=vals)
        self.assertNotIn((ROW["Eduardo Alvarez"], FRI_COL), cells)
        self.assertEqual(ledger[7], "not moved: Somebody New has no row on the NDS Sales Board")
        vals[6][7] = ledger[7]
        _, ledger2, _ = plan(tab_vals=vals)
        self.assertNotIn(7, ledger2)                     # same text: not written every pass

    def test_a_login_that_already_counts_for_the_to_rep_moves_nothing(self):
        vals = tab(["Ana Cliente", "", "Esmeralda Gonzalez", "Jacob Isaiah Ortega"])
        lines = [OL_HDR, ["11/29/2026", "11/24/2026", "Esmeralda Gonzalez", "1", "Ana Cliente", "BYOD", "Port", "x"]]
        cells, ledger, _ = plan(tab_vals=vals, lines=lines)
        self.assertEqual(cells, {})
        self.assertEqual(ledger[2], "Tue 11/24: nothing to move -- already on Jacob Ortega's row")

    def test_two_moves_off_one_cell_add_up(self):
        vals = [list(r) for r in TAB] + [["Daniela Lozano", "", "Stefany Zaldivar", "Eduardo Alvarez"] + [""] * 4]
        cells, _, _ = plan(tab_vals=vals)
        self.assertEqual(cells[(ROW["Stefany Zaldivar"], FRI_COL)], 0)      # 8 - 4 (Felix) - 4 (Daniela)
        self.assertEqual(cells[(ROW["Eduardo Alvarez"], FRI_COL)], 8)       # Jeems 4 + Daniela 4

    def test_only_lines_that_count_move(self):
        lines = ol_rows()
        lines[6][6] = "Upgrade"                          # one of Felix's four
        cells, ledger, _ = plan(lines=lines)
        self.assertEqual(cells[(ROW["Yahir Uriel Lopez"], FRI_COL)], 3)
        self.assertEqual(cells[(ROW["Stefany Zaldivar"], FRI_COL)], 5)

    def test_wrong_week_on_the_board_moves_nothing(self):
        cells, ledger, notes = plan(g=board({"Stefany Zaldivar": {}}, we="10.25"))
        self.assertEqual((cells, ledger), ({}, {}))
        self.assertIn("nothing moved", notes[0])


class LedgerTest(unittest.TestCase):
    def test_merge_keeps_records_and_replaces_open_problems(self):
        old = "Wed 11/25: moved 4 A -> B; not moved: C has no row on the NDS Sales Board"
        self.assertEqual(T.merge_ledger(old, ["Fri 11/27: moved 2 A -> B"], []),
                         "Wed 11/25: moved 4 A -> B; Fri 11/27: moved 2 A -> B")
        self.assertEqual(T.recorded("Wed 11/25: x; Fri 11/27: y"), {(11, 25), (11, 27)})


class FillMovesTest(unittest.TestCase):
    def per_rep(self, stef=8, esme=4):
        return {STEF.upper(): {"Int": 0, "NL": stef, "Int Up": 0, "Air": 0, "DTV": 0, "units": stef},
                "ESMERALDA GONZALEZ": {"Int": 0, "NL": esme, "Int Up": 0, "Air": 0, "DTV": 0, "units": esme}}

    def ctx(self, tab_vals=None):
        rules, il = T.board_rules(tab_vals or TAB)
        lines = T.order_lines(ol_rows())
        return SimpleNamespace(rules=rules, il=il, by_rule=T.assign(rules, lines),
                               rule_by_row={r["row"]: r for r in rules}, tws=None)

    def test_the_day_being_filled_carries_its_moves(self):
        g = week_board()
        rows = R.campaign_rows(g, "B2B")
        pr = self.per_rep()
        rec = T.fill_moves(self.ctx(), pr, FRI, g, rows, log=lambda _m: None)
        self.assertEqual(pr[STEF.upper()]["units"], 4)
        self.assertEqual(pr["Yahir Uriel Lopez"]["units"], 4)
        self.assertEqual(pr["ESMERALDA GONZALEZ"]["units"], 0)
        self.assertEqual(pr["Eduardo Alvarez"]["units"], 4)
        self.assertEqual(rec, {6: "Fri 11/27: moved 4 Stefany Zaldivar -> Yahir Uriel Lopez",
                               7: "Fri 11/27: moved 4 Jacob Ortega -> Eduardo Alvarez"})
        # ...and the fill's own plan puts them on the right rows.
        plan_rows, _ = run.plan(g, FRI_COL, rows, pr, day=FRI)
        got = {name: new for name, _a1, _cur, new, _note in plan_rows}
        self.assertEqual(got["Stefany Zaldivar"], "4")
        self.assertEqual(got["Yahir Uriel Lopez"], "4")
        self.assertEqual(got["Eduardo Alvarez"], "4")
        self.assertEqual(got["Jacob Ortega"], "(blank)")        # Esmeralda's login had only Jeems

    def test_never_more_than_the_login_holds_and_a_recorded_day_is_not_rewritten(self):
        vals = [list(r) for r in TAB]
        vals[5][7] = "Fri 11/27: moved 4 Stefany Zaldivar -> Yahir Uriel Lopez (by hand 11/28)"
        g = week_board()
        pr = self.per_rep(stef=3)
        rec = T.fill_moves(self.ctx(vals), pr, FRI, g, R.campaign_rows(g, "B2B"), log=lambda _m: None)
        self.assertEqual(pr[STEF.upper()]["units"], 0)
        self.assertEqual(pr["Yahir Uriel Lopez"]["units"], 3)   # still made inside the numbers
        self.assertNotIn(6, rec)                                # already on the record

    def test_a_login_missing_from_saraplus_moves_nothing(self):
        g = week_board()
        pr = {"SOMEONE ELSE": {"Int": 0, "NL": 2, "Int Up": 0, "Air": 0, "DTV": 0, "units": 2}}
        rec = T.fill_moves(self.ctx(), pr, FRI, g, R.campaign_rows(g, "B2B"), log=lambda _m: None)
        self.assertEqual(rec, {})
        self.assertEqual(set(pr), {"SOMEONE ELSE"})


class _Ws:
    def __init__(self, calls, name, grid=None, fail=False):
        self.calls, self.name, self.grid, self.fail = calls, name, grid, fail

    def batch_update(self, data):
        if self.fail:
            raise RuntimeError("quota")
        self.calls.append((self.name, [(d["range"], d["values"][0][0]) for d in data]))

    def get(self, rng, value_render_option=None):
        return self.grid


class SweepWriteTest(unittest.TestCase):
    def _sweep(self, write=True, board_fail=False):
        calls = []
        g = week_board()
        rules, il = T.board_rules(TAB)
        lines = T.order_lines(ol_rows())
        ctx = SimpleNamespace(tws=_Ws(calls, "tab"), il=il, rules=rules, by_rule=T.assign(rules, lines),
                              rule_by_row={r["row"]: r for r in rules})
        bws = _Ws(calls, "board", grid=[list(r) for r in g], fail=board_fail)
        out = io.StringIO()
        with mock.patch.object(run, "load_board", return_value=(bws, g)), contextlib.redirect_stdout(out):
            n = T.sweep(ctx, write=write, log=print,
                        now=dt.datetime(2026, 11, 28, 16, 0, tzinfo=run.TZ))
        return n, calls, out.getvalue(), ctx

    def test_record_first_then_board(self):
        n, calls, _, ctx = self._sweep()
        self.assertEqual(n, 6)
        self.assertEqual([c[0] for c in calls], ["tab", "board"])
        self.assertIn(("H6", "Fri 11/27: moved 4 Stefany Zaldivar -> Yahir Uriel Lopez"), calls[0][1])
        self.assertIn(("I8", 4), calls[1][1])
        self.assertEqual(ctx.rule_by_row[6]["ledger"], "Fri 11/27: moved 4 Stefany Zaldivar -> Yahir Uriel Lopez")

    def test_dry_writes_nothing(self):
        n, calls, out, _ = self._sweep(write=False)
        self.assertEqual((n, calls), (0, []))
        self.assertIn("DRY -- 6 board cell(s) and 4 tab row(s) would change", out)

    def test_a_failed_board_write_puts_the_record_back(self):
        n, calls, out, _ = self._sweep(board_fail=True)
        self.assertEqual(n, 0)
        self.assertEqual([c[0] for c in calls], ["tab", "tab"])
        self.assertIn(("H6", ""), calls[1][1])
        self.assertIn("board write FAILED", out)

    def test_nothing_new_reads_no_board(self):
        rules, il = T.board_rules(TAB)
        ctx = SimpleNamespace(tws=None, il=il, rules=rules, by_rule={}, rule_by_row={})
        with mock.patch.object(run, "load_board") as lb:
            self.assertEqual(T.sweep(ctx, write=True, log=lambda _m: None), 0)
        lb.assert_not_called()


class MainWiringTest(unittest.TestCase):
    def test_transfers_only_never_reads_saraplus(self):
        out = io.StringIO()
        with mock.patch.object(T, "load", return_value="CTX") as ld, \
             mock.patch.object(T, "sweep", return_value=0) as sw, \
             mock.patch.object(run, "relay_rows") as rr, \
             mock.patch.object(run, "read_sara") as rs, \
             contextlib.redirect_stdout(out):
            rc = run.main(["--transfers", "--fill", "--yes"])
        self.assertEqual(rc, 0)
        ld.assert_called_once()
        self.assertEqual(sw.call_args.kwargs["write"], True)
        rr.assert_not_called()
        rs.assert_not_called()

    def test_transfers_dry(self):
        with mock.patch.object(T, "load", return_value="CTX"), \
             mock.patch.object(T, "sweep", return_value=0) as sw, \
             contextlib.redirect_stdout(io.StringIO()):
            run.main(["--transfers", "--fill", "--yes", "--dry"])
        self.assertEqual(sw.call_args.kwargs["write"], False)


if __name__ == "__main__":
    unittest.main()
