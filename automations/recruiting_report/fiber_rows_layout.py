"""Move the Expected Fiber rows up under Scorecard Ranking + add Raf's new rows.

Raf's Loom 2026-11-27 ("Penetration rate edit on Focus report", his tab
'Example' on the ATT Program - Focus Report). On each ICD tab:

  1. 'Expected Fiber Sales (120 days, 17wks)' and 'Expected Fiber Sales
     Weekly' move from Office Metrics to right under 'Scorecard Ranking'
     (moveDimension: history and every formula pointing at them come along).
  2. 'Expected Fiber Sales Weekly' is renamed '... Weekly 2%'.
  3. Five rows go in under it: Weekly 3% / 1.5% / 1%, 'Total Zip Codes
     owned', 'Zip Codes under 1%'.
  4. The 7 rows take the Scorecard Ranking row's look (values/format only —
     no conditional rules copied).
  5. 'Zip Codes under 1%' turns red whenever it is above 0 (conditional rule
     on the row, so a 0 stays plain).
  6. Past weeks of Weekly 3% / 1.5% / 1% are filled from that week's 'Total
     Leads' (same math as opt_phase). Zip counts have no history: they start
     with the next OPT run.

Rows are found by their column-B label, never by number. A tab that already
has 'Zip Codes under 1%' is left alone. Only empty cells are written.

Run (dry by default — prints the plan, writes nothing):
    python -m automations.recruiting_report.fiber_rows_layout --tab "Marcellus Butler"
    python -m automations.recruiting_report.fiber_rows_layout --tab "Marcellus Butler" --write

3.9-safe (the Lucys run Python 3.9).
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import sys
from typing import Dict, List, Optional

from . import fill
from . import opt_phase as op

ANCHOR = "Scorecard Ranking"
ROW_120 = "Expected Fiber Sales (120 days, 17wks)"
ROW_WEEKLY_OLD = "Expected Fiber Sales Weekly"
ROW_WEEKLY_NEW = "Expected Fiber Sales Weekly 2%"
NEW_ROWS = [l for l, _ in op.FIBER_WEEKLY_EXTRA] + [op.FIBER_ZIPS_OWNED,
                                                     op.FIBER_ZIPS_UNDER]
RED_BG = {"red": 0.918, "green": 0.6, "blue": 0.6}      # Sheets 'light red 1'
RED_TEXT = {"red": 0.6, "green": 0.0, "blue": 0.0}


def _col_b(ws) -> List[str]:
    return [r[0] if r else "" for r in fill._retry(ws.get, "B1:B%d" % ws.row_count)]


def _row(rows: Dict[str, int], *labels: str) -> Optional[int]:
    for l in labels:
        r = rows.get(op._norm(l))
        if r:
            return r
    return None


def _batch(sh, reqs: list) -> None:
    if reqs:
        fill._retry(sh.batch_update, {"requests": reqs})


def plan_for(ws) -> dict:
    rows = op._opt_block_rows(_col_b(ws))
    return {"anchor": _row(rows, ANCHOR),
            "r120": _row(rows, ROW_120),
            "weekly": _row(rows, ROW_WEEKLY_NEW, ROW_WEEKLY_OLD),
            "done": _row(rows, op.FIBER_ZIPS_UNDER),
            "leads": _row(rows, "Total Leads")}


def _move(sh, ws, src: int, dest_after: int) -> None:
    """Move 1-indexed row `src` to sit right under 1-indexed row `dest_after`."""
    if src == dest_after + 1:
        return
    _batch(sh, [{"moveDimension": {
        "source": {"sheetId": ws.id, "dimension": "ROWS",
                   "startIndex": src - 1, "endIndex": src},
        "destinationIndex": dest_after}}])


def _backfill_weekly(ws, leads_row: int, first_new: int, log) -> list:
    """[(a1, value)] for empty Weekly 3/1.5/1% cells, from that week's Total Leads."""
    grid = fill._retry(ws.get_all_values)
    weeks = fill.find_sunday_columns(grid, header_row_idx=0)
    out = []
    for _, col in sorted(weeks.items()):
        leads = grid[leads_row - 1][col - 1] if col - 1 < len(grid[leads_row - 1]) else ""
        if op._leads_num(leads) is None:
            continue
        for k, (_, goal) in enumerate(op.FIBER_WEEKLY_EXTRA):
            r = first_new + k
            cur = grid[r - 1][col - 1] if col - 1 < len(grid[r - 1]) else ""
            if str(cur).strip():
                continue
            out.append((op.gspread.utils.rowcol_to_a1(r, col),
                        op._fiber_weekly(leads, goal)))
    return out


def layout_tab(sh, tab: str, write: bool, log=print) -> bool:
    ws = fill._retry(sh.worksheet, tab)
    p = plan_for(ws)
    if p["done"]:
        log("[SKIP] %s: already has '%s' (row %d)" % (tab, op.FIBER_ZIPS_UNDER, p["done"]))
        return True
    missing = [k for k in ("anchor", "r120", "weekly", "leads") if not p[k]]
    if missing:
        log("[SKIP] %s: rows not found: %s" % (tab, missing))
        return False
    log("%s: Scorecard Ranking row %d, Expected 120d row %d, Weekly row %d, "
        "Total Leads row %d" % (tab, p["anchor"], p["r120"], p["weekly"], p["leads"]))
    log("  -> Expected rows go to %d-%d, new rows %d-%d: %s"
        % (p["anchor"] + 1, p["anchor"] + 2, p["anchor"] + 3,
           p["anchor"] + 2 + len(NEW_ROWS), NEW_ROWS))
    if not write:
        log("  [DRY-RUN] nothing written (add --write)")
        return True

    # Backup of the two rows (values + formulas) before anything moves.
    stamp = dt.datetime.now().strftime("%Y-%m-%d_%H%M%S")
    bak = op.WORKSPACE / "output" / "backups" / (
        "fiber-rows-layout_%s_%s.json" % (tab.replace(" ", "-"), stamp))
    bak.parent.mkdir(parents=True, exist_ok=True)
    keep = {}
    for k in ("r120", "weekly"):
        rng = "A%d:%d" % (p[k], p[k])
        keep[k] = {"row": p[k],
                   "values": fill._retry(ws.get, rng),
                   "formulas": fill._retry(ws.get, rng, value_render_option="FORMULA")}
    bak.write_text(json.dumps({"tab": tab, "sheet_id": ws.id, "rows": keep},
                              indent=1), encoding="utf-8")
    log("  backup -> %s" % bak)

    # 1. Move (120d first, then Weekly under it). Re-read labels after each move.
    _move(sh, ws, p["r120"], p["anchor"])
    p = plan_for(ws)
    _move(sh, ws, p["weekly"], p["r120"])
    p = plan_for(ws)
    assert p["r120"] == p["anchor"] + 1 and p["weekly"] == p["anchor"] + 2, p

    # 2. Insert the new rows under Weekly.
    w = p["weekly"]
    _batch(sh, [{"insertDimension": {
        "range": {"sheetId": ws.id, "dimension": "ROWS",
                  "startIndex": w, "endIndex": w + len(NEW_ROWS)},
        "inheritFromBefore": True}}])

    # 3. Labels.
    fill._retry(ws.update, "B%d:B%d" % (w, w + len(NEW_ROWS)),
                [[ROW_WEEKLY_NEW]] + [[l] for l in NEW_ROWS],
                value_input_option="RAW")

    # 4. Scorecard Ranking's look on the 7 rows (cell formats only).
    meta = fill._retry(sh.fetch_sheet_metadata, {
        "ranges": ["'%s'!%d:%d" % (tab, p["anchor"], p["anchor"])],
        "fields": "sheets(data(rowData(values(userEnteredFormat))))"})
    cells = meta["sheets"][0]["data"][0].get("rowData", [{}])[0].get("values", [])
    fmt_row = {"values": [{"userEnteredFormat": c.get("userEnteredFormat", {})}
                          for c in cells]}
    n_rows = 2 + len(NEW_ROWS)
    _batch(sh, [{"updateCells": {
        "rows": [fmt_row] * n_rows,
        "fields": "userEnteredFormat",
        "start": {"sheetId": ws.id, "rowIndex": p["anchor"], "columnIndex": 0}}},
        # whole numbers with a thousands comma (2,404) in the week columns
        {"repeatCell": {
            "range": {"sheetId": ws.id, "startRowIndex": p["anchor"],
                      "endRowIndex": p["anchor"] + n_rows,
                      "startColumnIndex": 2, "endColumnIndex": ws.col_count},
            "cell": {"userEnteredFormat": {"numberFormat": {
                "type": "NUMBER", "pattern": "#,##0"}}},
            "fields": "userEnteredFormat.numberFormat"}}])

    # 5. Red when > 0 on 'Zip Codes under 1%' (week columns: C onward).
    zr = w + len(NEW_ROWS)          # 1-indexed row of 'Zip Codes under 1%'
    _batch(sh, [{"addConditionalFormatRule": {"index": 0, "rule": {
        "ranges": [{"sheetId": ws.id, "startRowIndex": zr - 1, "endRowIndex": zr,
                    "startColumnIndex": 2, "endColumnIndex": ws.col_count}],
        "booleanRule": {
            "condition": {"type": "CUSTOM_FORMULA",
                          "values": [{"userEnteredValue": "=AND(ISNUMBER(C%d),C%d>0)" % (zr, zr)}]},
            "format": {"backgroundColor": RED_BG,
                       "textFormat": {"bold": True, "foregroundColor": RED_TEXT}}}}}}])

    # 6. Past weeks of 3 / 1.5 / 1% from Total Leads.
    p = plan_for(ws)
    ups = _backfill_weekly(ws, p["leads"], p["weekly"] + 1, log)
    if ups:
        fill._retry(ws.batch_update, [{"range": a, "values": [[v]]} for a, v in ups],
                    value_input_option="USER_ENTERED")
    log("  [OK] moved 2 rows, added %d rows, red rule on row %d, backfilled %d cells"
        % (len(NEW_ROWS), zr, len(ups)))
    return True


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--tab", action="append", required=True,
                    help="ICD tab name (repeat for several)")
    ap.add_argument("--write", action="store_true",
                    help="actually change the tab (default: dry run)")
    a = ap.parse_args(argv)
    sh = fill.open_sheet()
    ok = all([layout_tab(sh, t, a.write) for t in a.tab])
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
