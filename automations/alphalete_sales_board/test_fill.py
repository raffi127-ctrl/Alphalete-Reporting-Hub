"""The board-write safety rules, against a synthetic tab.

These are the four promises run.py's docstring makes to a job that writes 150
times a day with nobody watching. A regression in any of them is silent damage
to a sheet people are paid off, so they are tested here rather than trusted.

Run: python -m automations.alphalete_sales_board.test_fill
"""
from __future__ import annotations

import datetime as dt

from automations.alphalete_sales_board import fill

# cols:      1     2     3        4      5      6        7      8     9     10    11
HEAD_DAY = ["", "", "", "MON", "", "", "", "", "", "", "", "TUES", "", "", "", "", "", "", "", ""]
HEAD_SUB = ["", "", "Rep", "Apps", "Int", "Int Up", "DTV", "NL", "EN", "Cx", "Roll Call",
            "Apps", "Int", "Int Up", "DTV", "NL", "EN", "Cx", "Roll Call", ""]
MONDAY = dt.date(2026, 8, 24)     # a Monday
TUESDAY = dt.date(2026, 8, 25)


def _grid(rows):
    return [HEAD_DAY, [""] * 20, HEAD_SUB] + rows + [["", "", "TOTALS"] + [""] * 17]


def _row(name, mon=("", "", "", "", ""), tue=("", "", "", "", "")):
    # Apps, Int, Int Up, DTV, NL then EN/Cx/Roll Call
    return (["", "", name] + list(mon) + ["", "", ""]
            + list(tue) + ["", "", ""] + [""])


def test_writes_todays_four_cells():
    grid = _grid([_row("Jane Doe")])
    ups, notes = fill.plan(grid, MONDAY,
                           [{"board_name": "Jane Doe",
                             "metrics": {"Int": 2, "Int Up": 0, "DTV": 1, "NL": 0}}])
    got = {u["range"]: u["values"][0][0] for u in ups}
    # E = Int, G = DTV. Apps (D) and Roll Call (K) are absent from the plan.
    assert got == {"E4": "2", "G4": "1"}, got
    assert not any(r.startswith(("D", "K")) for r in got), got


def test_zero_is_written_as_blank_not_as_a_zero():
    grid = _grid([_row("Jane Doe", mon=("", "1", "", "", ""))])
    ups, _ = fill.plan(grid, MONDAY,
                       [{"board_name": "Jane Doe",
                         "metrics": {"Int": 1, "Int Up": 0, "DTV": 0, "NL": 0}}])
    assert ups == [], ups     # nothing changes; a literal 0 is never written


def test_a_number_is_never_blanked():
    # The board says 2 Int. A short export says nothing. The 2 stays.
    grid = _grid([_row("Jane Doe", mon=("", "2", "", "", ""))])
    ups, notes = fill.plan(grid, MONDAY,
                           [{"board_name": "Jane Doe",
                             "metrics": {"Int": 0, "Int Up": 0, "DTV": 0, "NL": 0}}])
    assert ups == [], ups
    assert any("no se borra" in n or "NO se borra" in n for n in notes), notes


def test_a_letter_other_than_x_is_never_overwritten():
    # T (terminated), RT (road trips are not counted) ... still block a sale.
    for letter in ("T", "RT", "CR"):
        grid = _grid([_row("Jane Doe", mon=("", letter, "", "", ""))])
        ups, notes = fill.plan(grid, MONDAY,
                               [{"board_name": "Jane Doe",
                                 "metrics": {"Int": 3, "Int Up": 0, "DTV": 0, "NL": 0}}])
        assert ups == [], (letter, ups)
        assert any("roll-call status" in n for n in notes), notes


def test_a_sale_overrides_an_x():
    # Raf's Loom 2026-10-05: Safiya Mahmoud, Thu 10/1 -- Int cell 'x', SaraPlus
    # and Tableau both show 1 Int + 1 Video. The source wins: X cleared, sale in.
    grid = _grid([_row("Jane Doe", mon=("", "x", "", "", ""))])
    ups, notes = fill.plan(grid, MONDAY,
                           [{"board_name": "Jane Doe",
                             "metrics": {"Int": 1, "Int Up": 0, "DTV": 1, "NL": 0}}])
    got = {u["range"]: u["values"][0][0] for u in ups}
    assert got == {"E4": "1", "G4": "1"}, got
    assert any("X cleared" in n for n in notes), notes


def test_the_x_is_cleared_even_from_a_cell_that_gets_no_sale():
    # X typed in NL, the sale is an Int: the X goes, so the day reads as worked.
    grid = _grid([_row("Jane Doe", mon=("", "", "", "", "X"))])
    ups, _ = fill.plan(grid, MONDAY,
                       [{"board_name": "Jane Doe",
                         "metrics": {"Int": 2, "Int Up": 0, "DTV": 0, "NL": 0}}])
    got = {u["range"]: u["values"][0][0] for u in ups}
    assert got == {"E4": "2", "H4": ""}, got


def test_an_x_with_no_sale_stays():
    grid = _grid([_row("Jane Doe", mon=("", "X", "", "", ""))])
    ups, notes = fill.plan(grid, MONDAY,
                           [{"board_name": "Jane Doe",
                             "metrics": {"Int": 0, "Int Up": 0, "DTV": 0, "NL": 0}}])
    assert ups == [], ups
    assert any("roll-call status" in n for n in notes), notes


def test_only_the_asked_for_day_is_touched():
    grid = _grid([_row("Jane Doe")])
    ups, _ = fill.plan(grid, TUESDAY,
                       [{"board_name": "Jane Doe",
                         "metrics": {"Int": 1, "Int Up": 0, "DTV": 0, "NL": 0}}])
    got = [u["range"] for u in ups]
    assert got == ["M4"], got      # Tuesday's Int, not Monday's


def test_a_rep_who_is_not_on_the_roster_is_reported():
    grid = _grid([_row("Jane Doe")])
    ups, notes = fill.plan(grid, MONDAY,
                           [{"board_name": "Ghost Rider",
                             "metrics": {"Int": 1, "Int Up": 0, "DTV": 0, "NL": 0}}])
    assert ups == [], ups
    assert any("Ghost Rider" in n for n in notes), notes


def test_names_below_totals_are_not_the_roster():
    grid = _grid([_row("Jane Doe")]) + [_row("Jane Doe")]   # a second Jane below TOTALS
    names = fill.board_names(grid)
    assert names == ["Jane Doe"], names


def test_free_roster_row_finds_the_prebuilt_blank():
    grid = _grid([_row("Jane Doe"), _row(""), _row("Rex Ryan")])
    assert fill.free_roster_row(grid) == 5, fill.free_roster_row(grid)


def test_no_blank_row_and_no_room_to_grow_refuses_rather_than_appending():
    # The TOTALS row is =SUMIF($CG$4:$CG$79,...) — a name below 79 is silently
    # left out of every total, which is why this must never "just append".
    class FakeWS:
        title = "Sales Board WE 8.30"
        id = 7
        def get_all_values(self, **kw):
            return _grid([_row("Jane Doe")])  # one rep: nothing to insert above
        def update_acell(self, *a):
            raise AssertionError("must not write when the roster is full")
    grid = _grid([_row("Jane Doe")])          # no blank rows
    row, note = fill.add_rep(FakeWS(), grid, "New Person")
    assert row is None, row
    assert "INSERTED" in note and "every total" in note, note


def _frow(name, n, typed="1"):
    """A FORMULA-render rep row: # chain in B, name in C, a typed count in D,
    a formula in E."""
    return ["", "=B%d+1" % (n - 1), name, typed, "=SUM(D%d:D%d)" % (n, n)]


def test_full_roster_grows_a_row_inside_the_totals_range():
    # 12/5: WE 12.6 had 110 reps and no blank row; Erron Ferrand sold all day
    # with no row. The new row goes ABOVE the last rep so every 4:<last> range
    # widens, carries the rep above's formulas, and none of his typed values.
    f = [HEAD_DAY, [""] * 20, HEAD_SUB,
         ["", "1", "Ann", "2", "=SUM(D4:D4)"],
         _frow("Bob", 5, "3"), _frow("Cy", 6, "4"),
         ["", "", "TOTALS", "=SUMIF(D4:D6)"]]
    row, reqs, why = fill.plan_grow_row(f, 9)
    assert row == 6 and not why, (row, why)
    ins = reqs[0]["insertDimension"]
    assert (ins["range"]["startIndex"], ins["range"]["endIndex"]) == (5, 6), ins
    assert ins["inheritFromBefore"] is True
    cp = reqs[1]["copyPaste"]
    assert (cp["source"]["startRowIndex"], cp["destination"]["startRowIndex"]) == (4, 5), cp
    cleared = sorted(r["updateCells"]["range"]["startColumnIndex"]
                     for r in reqs if "updateCells" in r
                     and r["updateCells"]["range"]["startRowIndex"] == 5)
    assert cleared == [2, 3], cleared         # name (C) and the typed count (D); not B/E
    chain = [r["updateCells"] for r in reqs if "updateCells" in r
             and r["updateCells"]["range"]["startRowIndex"] == 6]
    assert chain and chain[0]["rows"][0]["values"][0]["userEnteredValue"]["formulaValue"] \
        == "=B6+1", chain


def test_a_row_without_formulas_is_not_copied():
    f = [HEAD_DAY, [""] * 20, HEAD_SUB, ["", "1", "Ann", "2"], ["", "2", "Bob", "3"],
         ["", "", "TOTALS"]]
    row, reqs, why = fill.plan_grow_row(f, 9)
    assert row is None and reqs == [] and "no formulas" in why, (row, why)


def test_a_new_person_is_added_not_second_guessed():
    # 2026-08-27: "Aaron Corona" scored 0.62 against "Milagros Colon" on
    # coincidental letters and was refused, so a real rep sold all day with no
    # row. Refusing wrongly is the expensive mistake; adding wrongly is now
    # undone by a chat reply.
    board = ["Milagros Colon (Wk 2)", "Michael Ortiz"]
    assert fill.near_matches("AARON CORONA", board) == [], \
        fill.near_matches("AARON CORONA", board)
    assert fill.near_matches("PALOMA FUNDERBURK", board) == []
    assert fill.near_matches("MIGUEL ANGEL RIVERA", board) == []


def test_near_matches_blocks_a_probable_duplicate():
    board = ["Michael Ortiz", "Jane Doe"]
    assert fill.near_matches("MIKE ORTIZ", board) == ["Michael Ortiz"], \
        fill.near_matches("MIKE ORTIZ", board)
    assert fill.near_matches("Michal Ortiz", board), "a typo must be caught too"
    # a nickname sharing the surname is still caught
    assert fill.near_matches("MIKEY ORTIZ", board) == ["Michael Ortiz"]


def test_near_matches_allows_a_genuinely_new_person():
    board = ["Michael Ortiz", "Jane Doe"]
    assert fill.near_matches("ANTONIO DAVIS", board) == [], \
        fill.near_matches("ANTONIO DAVIS", board)


def test_tab_title_is_the_weeks_sunday():
    assert fill.tab_title(MONDAY) == "Sales Board WE 8.30"
    assert fill.tab_title(dt.date(2026, 8, 30)) == "Sales Board WE 8.30"


def test_the_sandbox_twin_is_the_tab_name_behind_a_marker():
    """The two fills that write this board have to agree on which tab is the
    twin, or the sandbox ends up with half the day."""
    import re as _re
    from automations.alphalete_production import tk_fill
    assert fill.SANDBOX_PREFIX == tk_fill.SANDBOX_PREFIX, (
        fill.SANDBOX_PREFIX, tk_fill.SANDBOX_PREFIX)
    twin = fill.SANDBOX_PREFIX + fill.tab_title(MONDAY)
    assert twin == "SANDBOX — Sales Board WE 8.30", twin
    # AND IN FRONT. A trailing marker still matches the prefix search every
    # reader on this board uses ('sales board we 8.30…'), so they would go and
    # read the 11-column sandbox instead of the live tab.
    assert not _re.match(r"sales board we\s*\d+\.\d+", twin.lower()), twin


def test_the_twin_is_planned_against_its_own_rows():
    """The tabs are sorted differently, so the live tab's A1 ranges would land
    on the wrong people. Planning against the twin's own grid is what keeps a
    rep's numbers on the rep."""
    live = _grid([_row("Ana Griffin"), _row("Zoria Johnson")])
    twin = _grid([_row("Zoria Johnson"), _row("Ana Griffin")])
    rows = [{"board_name": "Zoria Johnson",
             "metrics": {"Int": 3, "Int Up": 0, "DTV": 0, "NL": 0}}]
    a, _ = fill.plan(live, MONDAY, rows)
    b, _ = fill.plan(twin, MONDAY, rows)
    assert a and b, (a, b)
    assert a[0]["range"] != b[0]["range"], (a[0]["range"], b[0]["range"])
    assert a[0]["values"] == b[0]["values"]


def test_a_typed_leading_zero_is_the_same_week():
    """WE 11.1 was named 'Sales Board WE 11.01' and the sweep stopped dead:
    three failed passes and no sales texts, over one zero."""
    assert fill.same_tab("Sales Board WE 11.01", "Sales Board WE 11.1")
    assert fill.same_tab(" sales board we 11.1 ", "Sales Board WE 11.1")
    assert fill.same_tab("Sales Board WE 09.06", "Sales Board WE 9.6")
    assert not fill.same_tab("Sales Board WE 11.10", "Sales Board WE 11.1")
    assert not fill.same_tab("Sales Board WE 1.1", "Sales Board WE 11.1")
    assert not fill.same_tab("Line Up WE 11.01", "Sales Board WE 11.1")
    assert not fill.same_tab("SANDBOX — Sales Board WE 11.1", "Sales Board WE 11.1")


def main() -> int:
    tests = [v for k, v in sorted(globals().items()) if k.startswith("test_")]
    for t in tests:
        t()
        print("ok  %s" % t.__name__)
    print("%d passed" % len(tests))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
