"""The sales count behind each owner's 0-30 cancel rate, for the captainship mail.

Dylan asked (2026-12-29) for the volume beside each owner's name on the
"New Int 0-30 Day Cancel Rate" picture: most current day only.

SOURCE: the same Metrics crosstab the rate comes from (see pull.py), column
"0-30 day new internet sales": the denominator of the 0-30 cancel rate.

The mail is built on another machine, hours after the fills, so the counts
travel through one small hidden tab in the Cancel Rate workbook: one row per
captainship, replaced every day. The metric tabs themselves are not touched.
The day is stored with the counts and the picture only uses them when it matches
the newest day drawn, so an old volume can never sit beside today's rate.
"""
from __future__ import annotations

import datetime as dt
import json
import re
from typing import Optional

from automations.captainship_cancel_rate import captains as C
from automations.captainship_cancel_rate import pull

TAB = "0-30 Sales (mail data)"
HEADER = ["Team", "Day", "Total sales 0-30 days", "Sales by owner"]


def norm(s: str) -> str:
    return re.sub(r"\s+", " ", (s or "").strip().upper())


def row_for(parsed: dict, team: str, day: dt.date) -> Optional[list]:
    """One captainship's row, or None when the view exported no counts."""
    slice_ = pull.for_team(parsed, team)
    owners = {norm(n): s["sales_030"] for n, s in slice_["reps"].items()
              if s.get("sales_030")}
    if not owners:
        return None
    return [team, day.isoformat(), (slice_.get("avg") or {}).get("sales_030", ""),
            json.dumps(owners, sort_keys=True, ensure_ascii=False)]


def _open(create: bool = False, sandbox: bool = False):
    import gspread
    from automations.recruiting_report.fill import open_by_key
    sh = open_by_key(C.sheet_id(sandbox))
    try:
        return sh.worksheet(TAB)
    except gspread.WorksheetNotFound:
        if not create:
            return None
    ws = sh.add_worksheet(TAB, rows=30, cols=len(HEADER))
    ws.update(values=[HEADER], range_name="A1")
    ws.hide()
    return ws


def write_safe(parsed: dict, teams: list, day: dt.date, *, sandbox=False,
               dry_run=False, logfn=print) -> None:
    """Replace each team's row. Never raises: the rates are already filled and
    the picture simply comes out without the extra column."""
    try:
        rows = [r for r in (row_for(parsed, t, day) for t in teams) if r]
        if dry_run or not rows:
            logfn(f"  30-day sales for the mail: {len(rows)} team(s)"
                  + (" (dry-run)" if dry_run else ", nothing to save"))
            return
        ws = _open(create=True, sandbox=sandbox)
        have = [norm(v) for v in ws.col_values(1)]
        for r in rows:
            at = have.index(norm(r[0])) + 1 if norm(r[0]) in have else None
            if at:
                ws.update(values=[r], range_name=f"A{at}",
                          value_input_option="RAW")
            else:
                ws.append_row(r, value_input_option="RAW",
                              table_range="A1")
                have.append(norm(r[0]))
        logfn(f"  30-day sales for the mail: saved {len(rows)} team(s)")
    except Exception as e:  # noqa: BLE001
        logfn(f"  ⚠ 30-day sales for the mail not saved "
              f"({type(e).__name__}: {str(e)[:120]})")


def pick(grid: list, team: str) -> Optional[dict]:
    """{"day": date, "total": "1234", "owners": {NAME: "56"}} from the tab."""
    for r in grid[1:]:
        if r and norm(r[0]) == norm(team) and len(r) >= 4:
            return {"day": dt.date.fromisoformat(r[1]), "total": r[2],
                    "owners": json.loads(r[3])}
    return None


def read(team: str) -> Optional[dict]:
    ws = _open()
    return pick(ws.get_all_values(), team) if ws is not None else None
