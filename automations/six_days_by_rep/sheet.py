"""'6+ Days by Rep - <Captain> (ATT Fiber)' tabs, redrawn from the log.

Same look as 'Activation by Rep' (one writer: nds_activation_rate.sheet).
Three boxes (Rep / AT&T / all 6+), each with the Captainship Avg, every owner's
office total and their reps folded under the '+'. Percent = of that person's
own New Internet sales; the number in brackets is how many sales that is, so a
100% on one sale does not read like a habit. Nobody types in these tabs.
"""
from __future__ import annotations

import datetime as dt
from collections import defaultdict
from typing import List

from automations.fiber_activation_rate.sheet import _title, short
from automations.nds_activation_rate import sheet as _nds
from automations.six_days_by_rep import run as _run

DAYS_SHOWN = 30
BOXES = (("rep", "REP (AT&T HAD AN EARLIER DAY)"),
         ("att", "AT&T (NO EARLIER DAY)"),
         ("all", "ALL 6+ DAYS OUT"))
PALETTE = {"rep": _nds.PALETTE["30-60"], "att": _nds.PALETTE["10-19"],
           "all": _nds.PALETTE["20-29"]}
# No good/bad limits agreed for this split yet: the numbers stay uncoloured.
CUTOFFS = {k: () for k, _ in BOXES}


def tab_name(team: str) -> str:
    return f"6+ Days by Rep - {short(team)} (ATT Fiber)"


def _add(a, b):
    return [x + y for x, y in zip(a, b)]


def _pct(c, box) -> str:
    """c = [sales, rep, att, nofad]"""
    if not c or not c[0]:
        return ""
    n = {"rep": c[1], "att": c[2], "all": c[1] + c[2] + c[3]}[box]
    return f"{100.0 * n / c[0]:.1f}%"


def render(team: str, grid):
    vals = defaultdict(dict)        # (owner, rep) -> {day: [sales, rep, att, nofad]}
    for r in grid[1:]:
        if len(r) < 8 or r[1] != team:
            continue
        c = [int(x or 0) for x in r[4:8]]
        vals[(r[2], r[3])][r[0]] = c
        if r[3] == _run.TOTAL:
            avg = vals[("", "")]
            avg[r[0]] = _add(avg.get(r[0], [0, 0, 0, 0]), c)
    days = sorted(vals[("", "")], reverse=True)[:DAYS_SHOWN]
    newest = days[0]
    # Today's captainship only: an owner who moved shows under the new captain.
    owners = [o for (o, rep), per in vals.items()
              if rep == _run.TOTAL and newest in per]

    def now(key):
        return vals[key].get(newest) or [0, 0, 0, 0]

    def cells(key, box):
        return [_pct(vals[key].get(d), box) for d in days]

    def rank(key, box):
        p = _pct(now(key), box)
        return (p == "", -float(p.rstrip("%") or 0), -now(key)[0], key[0], key[1])

    d0 = dt.date.fromisoformat(newest)
    start, _ = _run.window(d0)
    missing = now(("", ""))[3]
    rows: List[List[str]] = [
        [f"{short(team).upper()}'S CAPTAINSHIP - 6+ DAYS OUT BY REP"],
        [f"New Internet sales since {start.month}/{start.day}/{start:%y}, canceled left out. "
         f"In brackets: number of sales. {missing} of the 6+ sales have no AT&T date."]]
    kinds: List = [(1, "title", "", -1)]
    for box, label in BOXES:
        rows += [[], [label, "Rep (sales)"] + [_nds._label(d) for d in days]]
        kinds.append((len(rows), "box", box, -1))
        rows.append(["Captainship Avg", f"{now(('', ''))[0]:,} sales"] + cells(("", ""), box))
        kinds.append((len(rows), "avg", box, -1))
        ranked = sorted(((o, _run.TOTAL) for o in owners), key=lambda k: rank(k, box))
        for i, key in enumerate(ranked):
            rows.append([_title(key[0]), f"Office total ({now(key)[0]})"] + cells(key, box))
            kinds.append((len(rows), "owner", box, i))
            reps = [k for k in vals if k[0] == key[0] and k[1] != _run.TOTAL
                    and any(d in vals[k] for d in days)]
            for k in sorted(reps, key=lambda k: rank(k, box)):
                rows.append(["", f"   {_nds.tidy_name(k[1])} ({now(k)[0]})"] + cells(k, box))
                kinds.append((len(rows), "rep", box, i))
    return rows, kinds, len(days)


def draw(book, grid, log_ws=None, *, logfn=print) -> List[str]:
    body = [r for r in grid[1:] if len(r) > 3 and r[0]]
    newest = max(r[0] for r in body)
    done = []
    for team in sorted({r[1] for r in body if r[0] == newest}):
        rows, kinds, n = render(team, grid)
        done.append(_nds.write_tab(book, short(team), rows, kinds, n, logfn=logfn,
                                   title=tab_name(team), palette=PALETTE, cutoffs=CUTOFFS))
    if log_ws is not None:
        sid = log_ws.id
        book.batch_update({"requests": [
            {"updateSheetProperties": {"properties": {
                "sheetId": sid, "gridProperties": {"frozenRowCount": 1}},
                "fields": "gridProperties.frozenRowCount"}},
            {"repeatCell": {
                "range": {"sheetId": sid, "startRowIndex": 0, "endRowIndex": 1},
                "cell": {"userEnteredFormat": {
                    "backgroundColor": _nds._hex("#0B3D91"), "horizontalAlignment": "CENTER",
                    "textFormat": {"bold": True, "foregroundColor": _nds.WHITE}}},
                "fields": "userEnteredFormat(backgroundColor,horizontalAlignment,textFormat)"}},
            {"updateDimensionProperties": {
                "range": {"sheetId": sid, "dimension": "COLUMNS", "startIndex": 1, "endIndex": 4},
                "properties": {"pixelSize": 190}, "fields": "pixelSize"}}]})
    return done
