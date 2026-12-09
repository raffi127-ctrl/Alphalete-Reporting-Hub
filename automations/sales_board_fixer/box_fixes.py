"""New Starts boxes on our Sales Board: no carried-over strikethrough, and every
Location typed there is an option of its dropdown.

Eve 2026-12-09:
  * "cuando hagas el rolleo ... o agregues data de los new starts ... aparece
    información tachada, esto viene de la semana anterior porque en ese mismo
    lugar un rep fue terminated y se le tacha la info". A box row is struck
    when its person is terminated. The new week's tab is a copy of the old one,
    so the strike stays on the ROW and the next person written there (Monday's
    roll, Wednesday's new_starts_box fill) shows up crossed out. Here: a box
    row whose person is NOT terminated (no T / Terminated in a Roll Call, no
    Reason Lost) gets the strikethrough taken off the whole row. Blank rows
    too: nobody there, nothing to cross out, and it is where the next new
    start lands. A terminated person's row is left as it is.
  * "si en Location ven notitas rojas es porque esas locations no están como
    opción en el desplegable: tenés que agregarlas". A Location that is not on
    its cell's dropdown list is added to that list (same rule, list + value,
    written on every box cell that carried the old list). One that looks like a
    misspelling of an option already there ('Rowlette' vs 'Rowlett') is NOT
    added: Eve decides (line back to the caller, who DMs her).

Runs from the daily fixer (run._main), at the end of Monday's week roll
(week_roll.roll) and after Wednesday's box fill (new_starts_box.run), so a strike
the roll or the fill brought along doesn't sit there until the next 4am.

    python -m automations.sales_board_fixer.box_fixes --tab "Sales Board WE 12.13" [--apply]
"""
from __future__ import annotations

import argparse
import difflib
import json
import sys
from typing import Dict, List, Optional, Tuple

from automations.sales_board_fixer import box_dropdowns as BX
from automations.sales_board_fixer import checks as K

LOCATION = "location"
REASON = "reason lost"
ROLL_CALL = "roll call"
SIDE = "leadership promotions"   # a separate section on the same rows, right of the box
LIKE = 0.85            # difflib ratio: at or above = "looks like a typo of an option"


def _norm(x) -> str:
    return " ".join(str(x or "").split()).lower()


def _terminated(value) -> bool:
    from automations.apex_new_starts.board import _is_terminated
    return _is_terminated(value)


def _header_cols(values, h: int) -> Dict[str, int]:
    out: Dict[str, int] = {}
    for c, x in enumerate(values[h - 1] if h - 1 < len(values) else [], 1):
        out.setdefault(_norm(x), c)
    return out


def _roll_cols(values, h: int, first: int) -> List[int]:
    """Roll Call columns: labelled on the row(s) between the header and the data."""
    cols = []
    for r in range(h + 1, first):
        cols += [c for c, x in enumerate(values[r - 1], 1) if _norm(x) == ROLL_CALL]
    return cols


def box_width(values, h: int) -> int:
    """Last column of the box itself: the section titled 'Leadership Promotions
    from this week' sits on the same rows further right and is not ours."""
    for c, x in enumerate(values[h - 1] if h - 1 < len(values) else [], 1):
        if _norm(x).startswith(SIDE):
            return c - 1
    return max(len(r) for r in values)


def row_gone(values, r: int, roll_cols: List[int], reason_col: Optional[int]) -> bool:
    """The box's person at row r is terminated / lost (their strike stays)."""
    if reason_col and K._g(values, r, reason_col).strip():
        return True
    return any(_terminated(K._g(values, r, c)) for c in roll_cols)


# --- strikethrough ----------------------------------------------------------

def strike_plan(values, strikes) -> List[Tuple[int, str, List[int], int]]:
    """[(row, name, struck cols, box width)] -- box rows to un-strike.
    strikes[r-1][c-1] = the cell is GIVEN strikethrough."""
    out = []
    for h, first, last in BX.boxes(values):
        cols = _header_cols(values, h)
        roll, reason = _roll_cols(values, h, first), cols.get(REASON)
        width = box_width(values, h)
        for r in range(first, last + 1):
            row = strikes[r - 1] if r - 1 < len(strikes) else []
            struck = [c for c, s in enumerate(row[:width], 1) if s]
            if not struck:
                continue
            if _norm(K._g(values, r, 3)).startswith(BX.BOX_TITLE) or _norm(K._g(values, r, 3)) == BX.BOX_HEADER:
                continue
            if row_gone(values, r, roll, reason):
                continue
            out.append((r, K._g(values, r, 3).strip(), struck, width))
    return out


def strike_requests(sheet_id: int, plan) -> List[dict]:
    return [{"repeatCell": {
        "range": {"sheetId": sheet_id, "startRowIndex": r - 1, "endRowIndex": r,
                  "startColumnIndex": 0, "endColumnIndex": width},
        "cell": {"userEnteredFormat": {"textFormat": {"strikethrough": False}}},
        "fields": "userEnteredFormat.textFormat.strikethrough"}} for r, _n, _c, width in plan]


# --- Location dropdown ------------------------------------------------------

def _list(dv) -> Optional[List[str]]:
    cond = (dv or {}).get("condition") or {}
    if cond.get("type") != "ONE_OF_LIST":
        return None
    return [str(v.get("userEnteredValue", "")) for v in cond.get("values", [])]


def location_plan(values, cells: Dict[Tuple[int, int], dict]) -> Tuple[List[dict], List[str]]:
    """(adds, lines for Eve). cells: {(row, col): {"dataValidation": ...}} for
    the box Location cells. One add per distinct list: {rule, rows, col, new}."""
    by_rule: Dict[str, dict] = {}
    for h, first, last in BX.boxes(values):
        col = _header_cols(values, h).get(LOCATION)
        if not col:
            continue
        for r in range(first, last + 1):
            dv = (cells.get((r, col)) or {}).get("dataValidation")
            if not dv:
                continue
            key = json.dumps(dv, sort_keys=True)
            g = by_rule.setdefault(key, {"dv": dv, "col": col, "rows": [], "typed": []})
            g["rows"].append(r)
            v = " ".join(K._g(values, r, col).split())
            if v:
                g["typed"].append((r, v))
    adds, eve = [], []
    for g in by_rule.values():
        opts = _list(g["dv"])
        have = {_norm(o) for o in (opts or [])}
        new: List[str] = []
        for r, v in g["typed"]:
            if _norm(v) in have or v in new:
                continue
            if opts is None:
                eve.append("Location %s %r no está en el desplegable y ese desplegable lee un "
                           "rango, no una lista: no lo toqué" % (K.a1(r, g["col"]), v))
                continue
            near = difflib.get_close_matches(_norm(v), sorted(have), n=1, cutoff=LIKE)
            if near:
                real = next(o for o in opts if _norm(o) == near[0])
                eve.append("Location %s %r no está en el desplegable y se parece a %r, que sí "
                           "está. ¿La agrego como opción nueva o corrijo la celda a %r?"
                           % (K.a1(r, g["col"]), v, real, real))
                continue
            new.append(v)
        if new:
            adds.append({"dv": g["dv"], "col": g["col"], "rows": g["rows"], "new": new})
    return adds, eve


def _runs(rows: List[int]) -> List[Tuple[int, int]]:
    out: List[Tuple[int, int]] = []
    for r in sorted(set(rows)):
        if out and r == out[-1][1] + 1:
            out[-1] = (out[-1][0], r)
        else:
            out.append((r, r))
    return out


def location_requests(sheet_id: int, adds: List[dict]) -> List[dict]:
    reqs = []
    for a in adds:
        dv = json.loads(json.dumps(a["dv"]))
        dv["condition"]["values"] = dv["condition"].get("values", []) + [
            {"userEnteredValue": v} for v in a["new"]]
        for r0, r1 in _runs(a["rows"]):
            reqs.append({"setDataValidation": {
                "range": {"sheetId": sheet_id, "startRowIndex": r0 - 1, "endRowIndex": r1,
                          "startColumnIndex": a["col"] - 1, "endColumnIndex": a["col"]},
                "rule": dv}})
    return reqs


# --- one tab ----------------------------------------------------------------

def _grid(sh, title: str, values, ncols: int):
    """(strikes, location cells) for the rows of every box -- one read."""
    bx = BX.boxes(values)
    if not bx:
        return [], {}
    r0, r1 = bx[0][0], max(b[2] for b in bx)
    m = sh.fetch_sheet_metadata({
        "includeGridData": True,
        "ranges": ["'%s'!A%d:%s%d" % (title, r0, K.col_letter(ncols), r1)],
        "fields": "sheets(data(rowData(values(userEnteredFormat(textFormat(strikethrough)),"
                  "dataValidation))))"})
    rows = m["sheets"][0]["data"][0].get("rowData", [])
    strikes: List[List[bool]] = [[] for _ in range(r0 - 1)]
    cells: Dict[Tuple[int, int], dict] = {}
    for i, rd in enumerate(rows):
        vs = rd.get("values", [])
        strikes.append([bool((((v or {}).get("userEnteredFormat") or {}).get("textFormat") or {})
                             .get("strikethrough")) for v in vs])
        for c, v in enumerate(vs, 1):
            if (v or {}).get("dataValidation"):
                cells[(r0 + i, c)] = v
    return strikes, cells


def do_tab(sh, title: str, apply: bool, label: str = "") -> List[str]:
    """Fix one board tab's boxes. Returns the lines Eve has to decide on."""
    ws = sh.worksheet(title)
    values = ws.get_all_values()
    if not values or not K.is_board(values) or not BX.boxes(values):
        return []
    ncols = ws.col_count
    strikes, cells = _grid(sh, title, values, ncols)
    sp = strike_plan(values, strikes)
    adds, eve = location_plan(values, cells)
    for r, name, _cols, _w in sp:
        print("%s%s: cuadro New Starts fila %d (%s) tachada y no está terminado -- %s"
              % (label, title, r, name or "fila vacía",
                 "saco el tachado" if apply else "sacaría el tachado"))
    for a in adds:
        print("%s%s: Location %s nuevas en el desplegable del cuadro: %s"
              % (label, title, K.col_letter(a["col"]), ", ".join(a["new"])))
    for x in eve:
        print("%s%s: OJO %s" % (label, title, x))
    if not sp and not adds:
        print("%s%s: cuadro New Starts sin tachados de más y Locations en la lista -- OK"
              % (label, title))
    reqs = strike_requests(ws.id, sp) + location_requests(ws.id, adds)
    if apply and reqs:
        sh.batch_update({"requests": reqs})
        print("  cuadro New Starts: %d filas sin tachar, %d Locations agregadas"
              % (len(sp), sum(len(a["new"]) for a in adds)))
    return ["%s: %s" % (title, x) for x in eve]


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--tab", required=True)
    ap.add_argument("--apply", action="store_true")
    a = ap.parse_args(argv)
    from automations.sales_board_fixer.run import SHEET_ID, _book
    for line in do_tab(_book(SHEET_ID), a.tab, a.apply):
        print("Eve decide:", line)
    return 0


if __name__ == "__main__":
    sys.exit(main())
