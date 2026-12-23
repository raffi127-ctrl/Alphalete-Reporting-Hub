"""Give every rep row of a metrics box the borders its neighbours already have.

An owner added to a captainship lands on a freshly inserted row with no
borders, and the daily "copy yesterday's format" then repeats that gap in every
new column (Eve 2026-12-23: Pat's last four owners read as if they were outside
the box). This only ADDS missing edges: an edge that is already drawn, any
fill, font or value is left exactly as it is.

A box = the rows under a 'Rep' cell in column A, down to the first blank name.
Each missing edge takes the style most of its own column already uses.
"""
from __future__ import annotations

from collections import Counter

SIDES = ("top", "bottom", "left", "right")
OPPOSITE = {"top": ("bottom", -1, 0), "bottom": ("top", 1, 0),
            "left": ("right", 0, -1), "right": ("left", 0, 1)}
FIELDS = ("sheets(properties(sheetId,title),data(rowData(values("
          "formattedValue,effectiveFormat(borders)))))")


def _val(rows, r, c) -> str:
    try:
        return (rows[r]["values"][c].get("formattedValue") or "").strip()
    except (IndexError, KeyError):
        return ""


def _edge(rows, r, c, side):
    """The style drawn on one side of a cell. Sheets may store it on either of
    the two cells that share the edge, so look at both."""
    if r < 0 or c < 0:
        return None
    opp, dr, dc = OPPOSITE[side]
    for rr, cc, s in ((r, c, side), (r + dr, c + dc, opp)):
        if rr < 0 or cc < 0:
            continue
        try:
            b = rows[rr]["values"][cc]["effectiveFormat"]["borders"][s]
        except (IndexError, KeyError):
            continue
        if b.get("style") and b["style"] != "NONE":
            return b["style"]
    return None


def boxes(rows) -> list:
    """[(first rep row, last rep row, last column)], 0-indexed inclusive."""
    out = []
    r = 0
    while r < len(rows):
        if _val(rows, r, 0).upper() != "REP":
            r += 1
            continue
        first = last = r + 1
        while _val(rows, last, 0):
            last += 1
        last -= 1
        if last >= first:
            width = max((c for rr in range(r, last + 1)
                         for c in range(len(rows[rr].get("values", [])))
                         if _val(rows, rr, c)), default=0)
            out.append((first, last, width))
        r = max(last, r) + 1
    return out


def missing(rows) -> list:
    """[(side, style, row0, row1, col)] vertical runs of edges to draw."""
    out = []
    for first, last, width in boxes(rows):
        for c in range(width + 1):
            for side in SIDES:
                have = [_edge(rows, r, c, side) for r in range(first, last + 1)]
                seen = Counter(x for x in have if x)
                # No row of this column has the edge: the tab is drawn that way.
                if not seen or None not in have:
                    continue
                style = seen.most_common(1)[0][0]
                start = None
                for i, x in enumerate(have + ["end"]):
                    if x is None and start is None:
                        start = i
                    elif x is not None and start is not None:
                        out.append((side, style, first + start, first + i - 1, c))
                        start = None
    return out


def requests(sheet_id: int, gaps) -> list:
    """Neighbouring columns with the same gap share one request."""
    merged: list = []
    for side, style, r0, r1, c in sorted(gaps, key=lambda g: (g[0], g[1], g[2], g[3], g[4])):
        # left/right edges are per column: a merged range would draw only its
        # outer edge, so only top/bottom may be widened.
        m = merged[-1] if merged else None
        if side in ("top", "bottom") and m and m[:4] == [side, style, r0, r1] and m[5] == c - 1:
            m[5] = c
        else:
            merged.append([side, style, r0, r1, c, c])
    out = []
    for side, style, r0, r1, c0, c1 in merged:
        line = {"style": style, "color": {"red": 0, "green": 0, "blue": 0}}
        b = {side: line}
        if side in ("top", "bottom") and r1 > r0:
            b["innerHorizontal"] = line
        out.append({"updateBorders": {"range": {
            "sheetId": sheet_id, "startRowIndex": r0, "endRowIndex": r1 + 1,
            "startColumnIndex": c0, "endColumnIndex": c1 + 1}, **b}})
    return out


def fetch(ws, max_row: int = 400) -> list:
    meta = ws.spreadsheet.fetch_sheet_metadata({
        "includeGridData": True, "fields": FIELDS,
        "ranges": [f"'{ws.title}'!1:{min(ws.row_count, max_row)}"]})
    return meta["sheets"][0]["data"][0].get("rowData", [])


def tidy(ws, *, dry_run: bool = False, logfn=print) -> int:
    """Draw what is missing on one tab. Returns how many requests it took."""
    reqs = requests(ws.id, missing(fetch(ws)))
    if reqs and not dry_run:
        for i in range(0, len(reqs), 500):
            ws.spreadsheet.batch_update({"requests": reqs[i:i + 500]})
    if reqs:
        logfn(f"  borders: {'would complete' if dry_run else 'completed'} "
              f"{len(reqs)} gap(s) on '{ws.title}'")
    return len(reqs)


def tidy_safe(ws, *, logfn=print) -> int:
    """tidy() for a daily fill: looks never fail a report whose numbers are in."""
    try:
        return tidy(ws, logfn=logfn)
    except Exception as e:  # noqa: BLE001
        logfn(f"  borders: skipped on '{ws.title}' ({type(e).__name__}: {e})")
        return 0
