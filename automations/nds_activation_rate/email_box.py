"""NDS activation rate boxes for the NDS captainship emails (Raf, Slack 2026-12-08:
"For the email that gets sent to NDS captains, can we add activation rate on
there?").

Same look as the fiber emails' activation boxes (captainship_drafts
daily_box_render), but one row per OWNER, not per rep: Captainship Avg on top,
then each owner's own number, last 7 days with the newest on the left.

SOURCE  'NDS Activation Log' in the REAL Captainship Metrics workbook — the
        log nds_activation_rate fills every morning on Lucy 1 (order 19.5, done
        long before the 08:30 drafts build). Rows with Rep = 'Total' are the
        owner's number; Owner = '(Captainship)' is the captainship average.
        Tableau: NDS-SNRES-ATT-OOFWorkbook -> ChurnActivationRateRep (custom
        view NDSActivationbyRep) -> 'Churn % and Activation %', filtered by
        NDS Captain Teams.

WINDOWS NDS's Tableau has 10-19 / 20-29 / 30-60 day New/Port trailing rates —
        there is no 0-30 column in it. Colours = the same Fiber cutoffs the
        captain tabs and the Slack boards use (sheet.CUTOFFS).
"""
from __future__ import annotations

import datetime as dt
from typing import Dict, List, Optional

from automations.nds_activation_rate import sheet

N_DAYS = 7

# One log read per process: the three NDS captains share the same tab.
_GRID: Dict[str, list] = {}


def open_log_ws():
    return sheet.open_book(sandbox=False).worksheet(sheet.LOG_TAB)


def _grid(ws) -> list:
    key = f"{ws.spreadsheet.id}:{ws.id}"
    if key not in _GRID:
        _GRID[key] = sheet._shared._retry(ws.get_all_values)
    return _GRID[key]


def _pct(s: str) -> Optional[float]:
    s = (s or "").strip()
    if not s:
        return None
    try:
        v = float(s.rstrip("%").replace(",", ""))
    except ValueError:
        return None
    return v / 100       # the log always stores '85.23%' (pull._pct)


def _show(s: str) -> str:
    """Log value -> what the image prints ('0.8523' / '85.23%' -> '85.2%')."""
    v = _pct(s)
    return "" if v is None else f"{v * 100:.1f}%"


def _rgb(c: dict) -> tuple:
    return tuple(int(round(c.get(k, 0) * 255)) for k in ("red", "green", "blue"))


def _date_label(iso: str) -> str:
    """'2026-12-08' -> 'Tue 12/8/26' (the shape daily_box_render shortens)."""
    d = dt.date.fromisoformat(iso)
    return f"{d.strftime('%a')} {d.month}/{d.day}/{d.strftime('%y')}"


def boxes_for(grid: list, captain: str, n_days: int = N_DAYS) -> Dict[str, dict]:
    """{window: section dict} for one captain (short name as logged, e.g.
    'Khalil'). Each section carries ready-made rows in "data" — the shape
    daily_box_render._read_box returns — so nothing is read off a tab."""
    days, vals, owners = sheet.history(grid, captain)
    days = days[:n_days]
    if not days:
        return {}
    out: Dict[str, dict] = {}
    for win, _ in sheet.WINDOWS:
        def row(owner: str) -> List[str]:
            by_day = vals.get((owner, "Total"), {})
            return [_show(by_day.get(d, {}).get(win, "")) for d in days]

        reps = [(o, 0, row(o)) for o in owners]
        # Best first by today's number, blanks last (same as the fiber boxes).
        reps.sort(key=lambda r: (1, 0.0) if _pct(r[2][0]) is None
                  else (0, -_pct(r[2][0])))

        def color(v: str, _w=win):
            c = sheet.band_color(_w, _pct(v))
            return _rgb(c) if c else None

        out[win] = {
            "data": {"dates": [_date_label(d) for d in days],
                     "avg": row(sheet.CAPTAINSHIP), "avg_row": 0,
                     "reps": reps, "col_step": 1},
            "color": color,
            "name_header": "Owner",
        }
    return out


def finder(captain: str):
    """BoxSource.find for one captain: worksheet -> {window: section}."""
    return lambda ws: boxes_for(_grid(ws), captain)
