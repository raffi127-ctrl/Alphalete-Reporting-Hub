"""Leftover formatting in the empty part of a tab: a strip of boxed or painted
cells with nothing on either side. Eve 2026-12-10: "que Lucy Fixer revise toda
la hoja, tiene que detectar cosas estéticas también" -- Salik '12/7' had column
BR boxed ~90 rows under the board, Kash '12.13' a pasted row (CK12:CY12) to the
right of it. The other checks stop at the last rep row and the last column.

What is NOT a leftover, and is never touched:
  - text: somebody wrote it
  - a cell touching a table (its neighbour across the strip has something)
  - one-sided borders: the frame around every Line Up / Stations
Only the look is cleared. A typed number stays and is reported; a formula that
shows nothing but 0 or blank goes with its strip, if no formula reads it."""
import re
from typing import List

from automations.sales_board_fixer import checks as K

SIDES = ("top", "bottom", "left", "right")
WHITE = {"red": 1, "green": 1, "blue": 1}
MIN_RUN = 5            # Ryan's 'Stations/Roles' N19:N21 is the end of a table column, not a leftover
NUMBER = re.compile(r"^[\d.,$%()\s-]+$")
ZERO = re.compile(r"^[\s$0.,%-]*$")
EMPTY = {"v": "", "fx": "", "fill": False, "sides": frozenset()}
FIELDS = ("sheets(merges,data(rowMetadata(hiddenByUser,hiddenByFilter),columnMetadata(hiddenByUser),"
          "rowData(values(formattedValue,userEnteredValue,userEnteredFormat(backgroundColor,borders)))))")


def cells_of(sheet: dict):
    """(grid of cells, hidden rows, hidden columns), 0-based, merges filled in."""
    data = sheet["data"][0]
    grid = []
    for rd in data.get("rowData", []):
        row = []
        for v in rd.get("values", []):
            uf = v.get("userEnteredFormat") or {}
            # black comes back as {} -- a color, not "no color"
            bg = uf.get("backgroundColor")
            row.append({
                "v": str(v.get("formattedValue", "")).strip(),
                "fx": (v.get("userEnteredValue") or {}).get("formulaValue", ""),
                "fill": bg is not None and {k: x for k, x in bg.items() if k != "alpha"} != WHITE,
                "sides": frozenset(s for s in SIDES if ((uf.get("borders") or {}).get(s) or {})
                                   .get("style") not in (None, "NONE")),
                "raw": {k: v[k] for k in ("userEnteredValue", "userEnteredFormat") if v.get(k)}})
        grid.append(row)
    for m in sheet.get("merges", []):
        r1, r2 = m.get("startRowIndex", 0), m["endRowIndex"]
        c1, c2 = m.get("startColumnIndex", 0), m["endColumnIndex"]
        while len(grid) < r2:
            grid.append([])
        for r in range(r1, r2):
            while len(grid[r]) < c2:
                grid[r].append(dict(EMPTY))
        for r in range(r1, r2):
            for c in range(c1, c2):
                grid[r][c] = dict(grid[r1][c1], v=grid[r1][c1]["v"] or "(merged)")
    hidden = [{i for i, m in enumerate(data.get(k, [])) if m.get("hiddenByUser") or m.get("hiddenByFilter")}
              for k in ("rowMetadata", "columnMetadata")]
    return grid, hidden[0], hidden[1]


def strips(grid, hidden_rows=(), hidden_cols=()) -> List[list]:
    """The leftover strips, each a list of 1-based (row, col). Both neighbours
    have to be empty: the one a person sees next to it AND the one hidden in
    between (Drew's 'Stations' row 32 is the visible edge of a hidden table)."""
    rows = [r for r in range(len(grid)) if r not in hidden_rows]
    cols = [c for c in range(max(map(len, grid), default=0)) if c not in hidden_cols]

    def at(i, j):
        if not (0 <= i < len(rows) and 0 <= j < len(cols)):
            return EMPTY
        row = grid[rows[i]]
        return row[cols[j]] if cols[j] < len(row) else EMPTY

    def bare(x):
        return not x["v"] and not x["fill"] and not x["sides"]

    def alone(i, j, di, dj):
        r, c = rows[i] + di, cols[j] + dj       # right there on the sheet, hidden or not
        near = grid[r][c] if 0 <= r < len(grid) and 0 <= c < len(grid[r]) else EMPTY
        return bare(at(i + di, j + dj)) and bare(near)

    def left_over(x):
        if x["v"]:
            return bool(NUMBER.match(x["v"])) and bool(x["fill"] or x["sides"])
        return x["fill"] or len(x["sides"]) > 1
    out = []
    for n, m, cell, a, b in (
            (len(cols), len(rows), lambda i, j: (j, i), (0, -1), (0, 1)),      # down a column
            (len(rows), len(cols), lambda i, j: (i, j), (-1, 0), (1, 0))):     # along a row
        for i in range(n):
            run = []
            for j in range(m + 1):
                r, c = cell(i, j)
                if (j < m and left_over(at(r, c)) and alone(r, c, *a) and alone(r, c, *b)):
                    run.append((rows[r] + 1, cols[c] + 1))
                    continue
                if len(run) >= MIN_RUN:
                    out.append(run)
                run = []
    return out


def _read_elsewhere(strip, grid) -> bool:
    """Some formula outside the strip names one of its cells, or a range over it."""
    mine = set(strip)
    ref = re.compile(r"\$?([A-Z]{1,3})\$?(\d+)(?::\$?([A-Z]{1,3})\$?(\d*))?")
    for i, row in enumerate(grid, 1):
        for j, x in enumerate(row, 1):
            if not x["fx"] or (i, j) in mine:
                continue
            for a, r1, b, r2 in ref.findall(x["fx"]):
                c1, c2 = K.col_index(a), K.col_index(b) if b else K.col_index(a)
                top, end = int(r1), int(r2) if r2 else (10 ** 6 if b else int(r1))
                if any(top <= r <= end and c1 <= c <= c2 for r, c in strip):
                    return True
    return False


def check(tab: str, sheet_id: int, grid, hidden_rows=(), hidden_cols=()) -> List[K.Finding]:
    out = []
    for strip in strips(grid, hidden_rows, hidden_cols):
        (r1, c1), (r2, c2) = strip[0], strip[-1]
        where = "%s:%s" % (K.a1(r1, c1), K.a1(r2, c2))
        cells = [grid[r - 1][c - 1] for r, c in strip]
        typed = [x for x in cells if x["v"] and not x["fx"]]
        dead = [x for x in cells if x["fx"]]
        wipe = bool(dead) and not typed and all(ZERO.match(x["v"]) for x in dead) \
            and not _read_elsewhere(strip, grid)
        look = "userEnteredFormat.borders,userEnteredFormat.backgroundColor"
        # one request per cell block actually seen: a hidden row in between is not ours
        reqs, block = [], [strip[0]]
        for prev, cur in zip(strip, strip[1:] + [None]):
            if cur and (cur[0] - prev[0], cur[1] - prev[1]) in ((1, 0), (0, 1)):
                block.append(cur)
                continue
            (a, b), (c, d) = block[0], block[-1]
            reqs.append({"sheetId": sheet_id, "startRowIndex": a - 1, "endRowIndex": c,
                         "startColumnIndex": b - 1, "endColumnIndex": d})
            block = [cur]
        what = []
        if any(x["sides"] for x in cells):
            what.append("bordes")
        if any(x["fill"] for x in cells):
            what.append("color")
        if dead or typed:
            what.append("números")
        for i, rg in enumerate(reqs):
            name = where if len(reqs) == 1 else "%s:%s" % (
                K.a1(rg["startRowIndex"] + 1, rg["startColumnIndex"] + 1),
                K.a1(rg["endRowIndex"], rg["endColumnIndex"]))
            out.append(K.Finding(
                "stray_format", tab, name,
                "%s (%s)" % (K.KIND_LABEL["stray_format"], " + ".join(what)),
                before=" + ".join(what), after="vacío" if not (dead or typed) or wipe else "sin formato",
                extra={"was": [[(grid[y][x] if x < len(grid[y]) else EMPTY).get("raw", {})
                                for x in range(rg["startColumnIndex"], rg["endColumnIndex"])]
                               for y in range(rg["startRowIndex"], rg["endRowIndex"])]},
                request={"updateCells": {
                    "range": rg,
                    "rows": [{"values": [{} for _ in range(rg["endColumnIndex"] - rg["startColumnIndex"])]}
                             for _ in range(rg["endRowIndex"] - rg["startRowIndex"])],
                    "fields": look + (",userEnteredValue" if wipe else "")}}
                if not typed and (wipe or not dead) else None))
    return out


def read(sh, title: str):
    sheet = sh.fetch_sheet_metadata({"includeGridData": True, "ranges": ["'%s'" % title],
                                     "fields": FIELDS})["sheets"][0]
    return cells_of(sheet)
