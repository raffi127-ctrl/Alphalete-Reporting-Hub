"""Ongoing Cancel for an owner the cancel view doesn't carry (Nigel, Eve 2026-12-14).

The shared AllExpanded view (CancelRatesRunningSumRaf) has no "Aaron's Team" in
it: Nigel Marshall, Aaron Nimako, Lajahnik Valentine and David Pancoast are in
its owner dropdown but have no rows, so Nigel's table went out empty every day
from 2026-11-07. ATT Tracker 2.1 -> Metrics has them, reps included, with the
same three numbers (0-30 day New Internet cancel rate / cancels / sales).

Metrics only shows TODAY's rolling number, so the 7 columns come from the daily
download fiber_activation_rate already keeps on Lucy 4
(output/fiber_activation_rate/metrics_<day>.csv, kept 30 days). The file pulled
on the morning of day D holds sales through D-1, so it fills the D-1 column.

Only used when the cancel view has no rows for the office, so the day Tableau
adds the team the report goes back to the cancel view by itself.
"""
from __future__ import annotations

import datetime as dt
from pathlib import Path
from typing import Optional

from automations.captainship_cancel_rate.pull import (
    COL_CANCEL_030, COL_CANCELS_030, COL_OWNER, COL_REP, COL_SALES_030,
    _read_crosstab)
from automations.fiber_activation_rate import run as _far
from automations.ongoing_cancel.pull import _num

TOTAL = "Total"


def _color(rate: float) -> str:
    """Same look as the cancel view's own cells: green under 6%, yellow to 8%."""
    return "Green" if rate < 6 else "Yellow" if rate < 8 else "Red"


def read_day(path: Path, owner: str) -> dict:
    """{rep: (rate text, cancels, sales)} for one owner from one day's Metrics
    download; 'Total' is the office. Reps with no new internet sale are left out."""
    rows = _read_crosstab(path)
    if not rows:
        return {}
    header = [h.lstrip("\ufeff").strip() for h in rows[0]]
    oi, ri, rate_i, c_i, s_i = (header.index(c) for c in (
        COL_OWNER, COL_REP, COL_CANCEL_030, COL_CANCELS_030, COL_SALES_030))
    out, cur = {}, ""
    for r in rows[1:]:
        r = list(r) + [""] * (len(header) - len(r))
        cur = r[oi].strip() or cur            # Tableau blanks a repeated owner
        if cur.upper() != owner.strip().upper():
            continue
        rep, sales = r[ri].strip(), _num(r[s_i])
        if not rep or not sales:
            continue
        cancels = _num(r[c_i]) or 0.0
        out[rep] = (r[rate_i].strip() or f"{cancels / sales * 100:.1f}%",
                    cancels, sales)
    return out


def day_file(day: dt.date) -> Path:
    return _far.OUT_DIR / f"metrics_{day.isoformat()}.csv"


def _pull_today(day: dt.date) -> None:
    from automations.shared.tableau_patchright import download_crosstab_patchright
    _far.OUT_DIR.mkdir(parents=True, exist_ok=True)
    download_crosstab_patchright(_far.VIEW_URL, _far.WORKSHEET, day_file(day))


def build(owner: str, today: dt.date, days: int = 7) -> Optional[dict]:
    """Same shape as pull.parse(), or None when Metrics has nothing for `owner`.
    A day with no saved download stays a blank column."""
    if not day_file(today).exists():
        try:
            _pull_today(today)
        except Exception as e:  # noqa: BLE001 -- the older days still stand
            print(f"  Metrics download failed: {type(e).__name__}: {str(e)[:160]}")
    cols, per_rep, totals, counts = [], {}, {}, {}
    for back in range(days):
        pulled = today - dt.timedelta(days=back)
        col = (pulled - dt.timedelta(days=1)).strftime("%m/%d/%Y")
        cols.append(col)
        path = day_file(pulled)
        got = read_day(path, owner) if path.exists() else {}
        print(f"  Metrics {pulled}: "
              + (f"{len([r for r in got if r != TOTAL])} rep(s)" if got
                 else "nothing for this owner" if path.exists() else "no saved file"))
        for rep, (rate, cancels, sales) in got.items():
            if rep == TOTAL:
                totals[col] = rate
                counts.setdefault("Grand Total", {})[col] = [cancels, sales]
                continue
            per_rep.setdefault(rep, {})[col] = (rate, _color(cancels / sales * 100))
            counts.setdefault((owner, rep), {})[col] = [cancels, sales]
    if not per_rep:
        return None
    return {"days": cols,
            "rows": [{"owner": owner, "rep": rep, "per_day": per_rep[rep]}
                     for rep in sorted(per_rep, key=str.lower)],
            "grand_total_per_day": totals,
            "counts": counts}
