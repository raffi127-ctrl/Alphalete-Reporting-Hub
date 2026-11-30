"""Fill Raf's 'Spectrum audit' tab every run (Raf 2026-11-28, 2nd Loom).

Raf keeps a by-hand tab in 'Alphalete SALES BOARD 2025' → 'Spectrum audit':
one row per day, and asked the AI to keep it filled — re-checking back a week
or more, because he adds sales to the board late.

  A  the day (a real date, shown 'Monday 11/23/26')
  B  New INT Sales          Sales Board week tab → each Spectrum rep's 'Int'
                            column for that day (NOT 'Apps': Apps has phones)
  C  Submissions            'Spectrum Sales' form tab, rows with that Sale Date
                            (same rep + same account twice counts once)
  D  Tableau New INT Sales  Tableau → Charter D2D Sales Metrics → Order Log →
                            'Order Log Raw' → Sup Category Code = Internet,
                            Owner_Name = Rafael Hidalgo, lines per Sale Date
  E  Sales Missing          =IF(ISNUMBER(D),D-B,"") — Raf's =D-B, but blank
                            until Tableau has the day (Eve 11/30: a blank D
                            showed fake -13s). Rewritten on every day we fill.
  F  Notes                  Raf's — never touched

Red: E < 0 once Tableau has that day (conditional format, added once). Days
Tableau hasn't loaded yet (it runs a few days behind) keep D blank, so they
don't go red for nothing.

Window: the last 14 days through yesterday, never before 11/23 (Raf checked
11/16-11/22 by hand). Days past the tab's last row get a new row at the
bottom, formatted like the same weekday one week up.

Every column is found by its header and every day by its date in column A.

Usage:
  python -m automations.spectrum_form_audit.tab_fill               # DRY RUN
  python -m automations.spectrum_form_audit.tab_fill --write       # writes
  --no-tableau   skip Tableau (D left as is)
  --as-of YYYY-MM-DD
"""
from __future__ import annotations

import argparse
import datetime as dt
import sys
from collections import defaultdict
from typing import Dict, List, Optional, Tuple

try:
    sys.stdout.reconfigure(encoding="utf-8")
except Exception:                                          # noqa: BLE001
    pass

from automations.spectrum_form_audit import audit as A

SHEET_ID = "1MC9pfKryQrRtcMthUBL2hOciDCaa83U059pz0N2CmHc"  # Alphalete SALES BOARD 2025
TAB = "Spectrum audit"
FORM_TAB = "Spectrum Sales"
TAB_START = dt.date(2026, 11, 23)      # Raf did 11/16-11/22 by hand
LOOKBACK_DAYS = 14
OWNER = "rafael hidalgo"
H_BOARD, H_FORMS, H_TAB, H_MISS = ("new int sales", "submissions",
                                   "tableau new int sales", "sales missing")
RED_RULE = '=AND(ISNUMBER($D2),$E2<0)'
EPOCH = dt.date(1899, 12, 30)          # Sheets date serial 0


def window(today: dt.date) -> List[dt.date]:
    last = today - dt.timedelta(days=1)
    first = max(last - dt.timedelta(days=LOOKBACK_DAYS - 1), TAB_START)
    return [first + dt.timedelta(days=i) for i in range((last - first).days + 1)]


def week_ending(d: dt.date) -> dt.date:
    """Board tabs are Mon-Sun, named by the Sunday."""
    return d + dt.timedelta(days=6 - d.weekday())


# ------------------------------------------------------------- the counts

def board_int_by_day(grid: List[List[str]], we: dt.date) -> Dict[dt.date, int]:
    """Sum of the 'Int' column, per day, over Spectrum reps only."""
    board = A.read_board(grid, we)                 # landmarks + Spectrum reps
    width = max(len(r) for r in grid)
    g = [list(r) + [""] * (width - len(r)) for r in grid]
    hdr = next(i for i, r in enumerate(g[:8]) if str(r[1]).strip() == "#")
    totals = next(i for i, r in enumerate(g)
                  if str(r[2]).strip().upper() == "TOTALS")
    reps = [i for i in range(hdr + 1, totals)
            if str(g[i][2]).strip() in board.apps]
    monday = we - dt.timedelta(days=6)
    out: Dict[dt.date, int] = {}
    for k, name in enumerate(A.DAY_NAMES):
        start = next((j for j, c in enumerate(g[0])
                      if str(c).strip().upper() == name), None)
        col = None if start is None else next(
            (j for j in range(start, min(start + 4, width))
             if A._hdr(g[hdr][j]) == "int"), None)
        if col is None:
            raise RuntimeError("no 'Int' column under %s on the WE %s board"
                               % (name, we))
        out[monday + dt.timedelta(days=k)] = sum(A._num(g[i][col]) for i in reps)
    return out


def forms_by_day(rows: List[A.FormRow]) -> Dict[dt.date, int]:
    seen = defaultdict(set)
    for r in rows:
        seen[r.sale_date].add((A.norm(r.rep), A._sale_key(r)))
    return {d: len(v) for d, v in seen.items()}


def tableau_by_day(fields: List[str], rows: List[list]
                   ) -> Tuple[Dict[dt.date, int], Optional[dt.date]]:
    """(Internet lines per Sale Date, last Sale Date Tableau has at all)."""
    at = {f: i for i, f in enumerate(fields)}
    for need in ("Sale Date", "Sup Category Code"):
        if need not in at:
            raise RuntimeError("Order Log Raw lost '%s'; has %s" % (need, fields))
    own = at.get("Owner_Name")
    out: Dict[dt.date, int] = defaultdict(int)
    through = None
    for r in rows:
        d = A.parse_date(r[at["Sale Date"]])
        if not d:
            continue
        if own is not None and str(r[own]).strip() and \
                A.norm(r[own]) != OWNER:
            continue
        through = max(through, d) if through else d
        if str(r[at["Sup Category Code"]]).strip().lower() == "internet":
            out[d] += 1
    return dict(out), through


# ------------------------------------------------------------- the plan

def _serial(d: dt.date) -> int:
    return (d - EPOCH).days


def _as_date(v) -> Optional[dt.date]:
    if isinstance(v, (int, float)) and v > 30000:
        return EPOCH + dt.timedelta(days=int(v))
    s = str(v or "").strip()
    return A.parse_date(s.split(" ")[-1]) if s else None


def plan(tab_grid: List[list], days: List[dt.date],
         board: Dict[dt.date, int], forms: Dict[dt.date, int],
         tableau: Optional[Dict[dt.date, int]], tableau_through: Optional[dt.date]
         ) -> Tuple[List[dict], List[dict], List[str]]:
    """(cell updates, rows to append, lines to print).

    tab_grid = the tab read UNFORMATTED (row 1 headers). A day with no board
    count (week tab missing) keeps its B as is; D is written only for days
    Tableau has loaded.
    """
    head = [A._hdr(c) for c in (tab_grid[0] if tab_grid else [])]

    def col(h):
        if h not in head:
            raise RuntimeError("'%s' tab: no '%s' header in row 1 — the tab "
                               "changed" % (TAB, h))
        return head.index(h)

    cb, cf, ct, cm = col(H_BOARD), col(H_FORMS), col(H_TAB), col(H_MISS)
    letter = lambda j: chr(ord("A") + j)               # noqa: E731

    def miss_formula(r: int) -> str:
        d, b = "%s%d" % (letter(ct), r), "%s%d" % (letter(cb), r)
        return '=IF(ISNUMBER(%s),%s-%s,"")' % (d, d, b)
    rows: Dict[dt.date, int] = {}
    for i, r in enumerate(tab_grid[1:], start=2):
        d = _as_date(r[0] if r else "")
        if d:
            rows[d] = i
    last_row = max([len(tab_grid)] + list(rows.values()))

    updates, appends, log = [], [], []
    for d in days:
        vals = {}
        if d in board:
            vals[cb] = board[d]
        vals[cf] = forms.get(d, 0)
        if tableau is not None and tableau_through and d <= tableau_through:
            vals[ct] = tableau.get(d, 0)
        show = "%s  board %s · forms %s · tableau %s" % (
            d.strftime("%a %m/%d"), vals.get(cb, "(as is)"), vals[cf],
            vals.get(ct, "(not loaded yet)"))
        if d in rows:
            r = rows[d]
            vals[cm] = miss_formula(r)
            for j, v in vals.items():
                updates.append({"range": "'%s'!%s%d" % (TAB, letter(j), r),
                                "values": [[v]]})
            log.append("  row %d  %s" % (r, show))
        else:
            last_row += 1
            r = last_row
            line = [""] * (max(cb, cf, ct, cm) + 1)
            line[0] = _serial(d)
            for j, v in vals.items():
                line[j] = v
            line[cm] = miss_formula(r)
            appends.append({"row": r, "values": line,
                            "format_from": rows.get(d - dt.timedelta(days=7))})
            rows[d] = r
            log.append("  NEW row %d  %s" % (r, show))
    return updates, appends, log


# ------------------------------------------------------------- run

def _red_rule_request(ws_id: int, existing: list) -> Optional[dict]:
    for cf in existing or []:
        vals = (((cf.get("booleanRule") or {}).get("condition") or {})
                .get("values") or [])
        if any(v.get("userEnteredValue") == RED_RULE for v in vals):
            return None
    return {"addConditionalFormatRule": {"index": 0, "rule": {
        "ranges": [{"sheetId": ws_id, "startRowIndex": 1, "endRowIndex": 1000,
                    "startColumnIndex": 4, "endColumnIndex": 5}],
        "booleanRule": {
            "condition": {"type": "CUSTOM_FORMULA",
                          "values": [{"userEnteredValue": RED_RULE}]},
            "format": {"backgroundColor": {"red": 0.957, "green": 0.8,
                                           "blue": 0.8},
                       "textFormat": {"foregroundColor": {"red": 0.8,
                                                          "green": 0,
                                                          "blue": 0},
                                      "bold": True}}}}}}


def run(today: Optional[dt.date] = None, *, write: bool = False,
        use_tableau: bool = True, log=print) -> int:
    from automations.recruiting_report.fill import open_by_key, _retry
    from automations.alphalete_sales_board import tab_names
    today = today or dt.date.today()
    days = window(today)
    log("Spectrum audit tab — %s, days %s → %s"
        % ("WRITE" if write else "DRY RUN", days[0] if days else "-",
           days[-1] if days else "-"))
    if not days:
        return 0

    sh = open_by_key(SHEET_ID)
    wss = _retry(sh.worksheets)
    ws = next((w for w in wss if w.title.strip().lower() == TAB.lower()), None)
    if ws is None:
        log("✗ no '%s' tab" % TAB)
        return 1
    titles = [w.title for w in wss]
    board: Dict[dt.date, int] = {}
    for we in sorted({week_ending(d) for d in days}):
        tab = tab_names.find(titles, "Sales Board WE %d.%d" % (we.month, we.day))
        if not tab:
            log("  no Sales Board tab for WE %s yet — New INT Sales left as is" % we)
            continue
        grid = _retry(sh.values_get, "'%s'!A1:EZ200" % tab).get("values", [])
        board.update(board_int_by_day(grid, we))
    forms = forms_by_day(A.read_form(
        _retry(sh.values_get, "'%s'!A1:H3000" % FORM_TAB).get("values", [])))

    tableau = through = None
    if use_tableau:
        try:
            from automations.spectrum_order_log import run as OL
            fields, rows = OL.pull(today)
            tableau, through = tableau_by_day(fields, rows)
            log("  tableau: %d Internet line(s) in the window, data through %s"
                % (sum(v for d, v in tableau.items() if d in days), through))
        except Exception as e:                             # noqa: BLE001
            log("  ✗ tableau pull failed (%s: %s) — Tableau column left as is"
                % (type(e).__name__, str(e)[:160]))

    grid = _retry(ws.get, "A1:F400", value_render_option="UNFORMATTED_VALUE")
    updates, appends, lines = plan(grid, days, board, forms, tableau, through)
    for ln in lines:
        log(ln)
    if not write:
        log("[dry-run] nothing written (%d cell(s), %d new row(s) planned)"
            % (len(updates), len(appends)))
        return 0

    if updates:
        _retry(sh.values_batch_update, {"valueInputOption": "USER_ENTERED",
                                        "data": updates})
    reqs = []
    for a in appends:
        r = a["row"]
        _retry(ws.update, "A%d" % r, [a["values"]],
               value_input_option="USER_ENTERED")
        src = a["format_from"]
        if src:
            reqs.append({"copyPaste": {
                "source": {"sheetId": ws.id, "startRowIndex": src - 1,
                           "endRowIndex": src, "startColumnIndex": 0,
                           "endColumnIndex": len(a["values"])},
                "destination": {"sheetId": ws.id, "startRowIndex": r - 1,
                                "endRowIndex": r, "startColumnIndex": 0,
                                "endColumnIndex": len(a["values"])},
                "pasteType": "PASTE_FORMAT"}})
    meta = _retry(sh.fetch_sheet_metadata, {
        "fields": "sheets(properties(sheetId),conditionalFormats)"})
    mine = next((s for s in meta["sheets"]
                 if s["properties"]["sheetId"] == ws.id), {})
    rule = _red_rule_request(ws.id, mine.get("conditionalFormats"))
    if rule:
        reqs.append(rule)
    if reqs:
        _retry(sh.batch_update, {"requests": reqs})
    log("✓ wrote %d cell(s), %d new row(s)%s"
        % (len(updates), len(appends), ", added the red rule" if rule else ""))
    return 0


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--write", action="store_true", help="write to the tab")
    ap.add_argument("--no-tableau", action="store_true")
    ap.add_argument("--as-of", help="YYYY-MM-DD: run as if today were this date")
    a = ap.parse_args(argv)
    today = dt.date.fromisoformat(a.as_of) if a.as_of else None
    return run(today, write=a.write, use_tableau=not a.no_tableau)


if __name__ == "__main__":
    sys.exit(main())
