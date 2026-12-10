"""The "ongoing" part of Promo Watch: every metric shown day by day, newest first.

Raf 2026-12-09, after the first picture: "Can we make the cancel and the
churn ongoing, please?" — the same day-by-day look as the 🔄 Ongoing Cancel
and churn boards in the metrics threads (rep rows x the last 7 days).

CANCEL needs no storage: the AllExpanded crosstab already carries one running-
sum column per day for the last 30 days, so the last 7 come straight from it.

CHURN does: Tableau's churn view is a snapshot of today only. So each live run
saves today's per-rep numbers to a "<watch title> - churn history" tab in the
private Promo Watch Sheet (rep names never go in this public repo) and the
picture reads the newest 7 days back from it. The history starts on the day
it was first recorded and fills in one column a day; nothing is backfilled
from another report. Kept 60 days. One row per date x product x period x rep.
"""
from __future__ import annotations

import datetime as dt
from typing import Optional

PERIODS = ("0-30", "30", "60", "90")
PRODUCTS = (("churn", "New Internet"), ("wl", "Wireless"))   # board key, label in the tab
HEADER = ["Date", "Product", "Period", "Rep", "Disconnects", "Activations", "Rate", "Color"]
KEEP_DAYS = 60
N_DAYS = 7


def _norm(name: str) -> str:
    return " ".join((name or "").split()).lower()


def _rate(num, denom, places: int) -> Optional[str]:
    if not denom:
        return None
    return f"{num / denom * 100:.{places}f}%"


def _num(v):
    try:
        return float(str(v).replace(",", "")) if str(v).strip() != "" else None
    except ValueError:
        return None


def tab_title(watch) -> str:
    return f"{watch.title} - churn history"


# ── history rows ────────────────────────────────────────────────────────────

def snapshot_rows(board: dict, day: dt.date) -> list:
    """Today's per-rep churn (from run.build) as history rows."""
    out = []
    for r in board["rows"]:
        for key, product in PRODUCTS:
            for p in PERIODS:
                s = r[key].get(p)
                if not s or not s.get("pct"):
                    continue
                out.append({"date": day, "product": product, "period": p, "rep": r["rep"],
                            "num": s.get("num"), "denom": s.get("denom"),
                            "pct": s["pct"], "color": s.get("color") or ""})
    return out


def parse_rows(values: list) -> list:
    """The history tab's cells -> row dicts. Rows that don't parse are skipped."""
    out = []
    for row in values[1:] if values else []:
        row = list(row) + [""] * (len(HEADER) - len(row))
        try:
            day = dt.date.fromisoformat(str(row[0]).strip())
        except ValueError:
            continue
        if not str(row[3]).strip():
            continue
        out.append({"date": day, "product": str(row[1]).strip(), "period": str(row[2]).strip(),
                    "rep": str(row[3]).strip(), "num": _num(row[4]), "denom": _num(row[5]),
                    "pct": str(row[6]).strip(), "color": str(row[7]).strip()})
    return out


def merge(existing: list, today_rows: list, day: dt.date) -> list:
    """Replace any rows already saved for `day`, drop anything past KEEP_DAYS."""
    cutoff = day - dt.timedelta(days=KEEP_DAYS)
    kept = [h for h in existing if h["date"] != day and h["date"] > cutoff]
    return sorted(kept + list(today_rows),
                  key=lambda h: (h["date"], h["product"], h["period"], _norm(h["rep"])),
                  reverse=True)


def to_cells(rows: list) -> list:
    def n(v):
        return "" if v is None else (int(v) if float(v).is_integer() else v)
    return [HEADER] + [[h["date"].isoformat(), h["product"], h["period"], h["rep"],
                        n(h["num"]), n(h["denom"]), h["pct"], h["color"]] for h in rows]


# ── Sheet I/O (live runs write; dry runs and previews only read) ────────────

def _sheet():
    from automations.recruiting_report import fill
    from automations.promo_watch import watches as W
    return fill.open_by_key(W.REPS_SHEET_ID)


def load(watch) -> list:
    """Saved history for this watch; [] when the tab doesn't exist yet."""
    import gspread
    try:
        ws = _sheet().worksheet(tab_title(watch))
    except gspread.exceptions.WorksheetNotFound:
        return []
    return parse_rows(ws.get_all_values())


def save(watch, rows: list) -> None:
    import gspread
    sh = _sheet()
    cells = to_cells(rows)
    try:
        ws = sh.worksheet(tab_title(watch))
    except gspread.exceptions.WorksheetNotFound:
        ws = sh.add_worksheet(title=tab_title(watch), rows=len(cells) + 50, cols=len(HEADER))
    if ws.row_count < len(cells):
        ws.add_rows(len(cells) - ws.row_count + 50)
    # Write first, then blank whatever is left below — a failed write leaves
    # yesterday's history in place instead of an empty tab.
    ws.update(values=cells, range_name="A1")
    if ws.row_count > len(cells):
        ws.batch_clear([f"A{len(cells) + 1}:H{ws.row_count}"])


# ── the day-by-day views the pictures draw ──────────────────────────────────

def ongoing_cancel(cancel: dict, reps: list, n_days: int = N_DAYS) -> dict:
    """cancel = ongoing_cancel.pull.parse(..., days=n_days + 1), sliced to the owner.
    -> {"days": [date newest first], "rows": [{"rep", "cells": {date: cell}}],
        "team": {date: cell}} — team = summed cancels / summed sales that day."""
    by_rep = {_norm(r["rep"]): r for r in cancel.get("rows") or []}
    counts = cancel.get("counts") or {}
    day_strs = list(cancel.get("days") or [])
    # Tableau loads once a day, so in the morning the newest column is a copy
    # of the day before (12/9: identical for all 9 reps). Drop it when it adds
    # nothing for any watched rep, so no day shows up twice.
    if len(day_strs) > 1:
        mine = [counts.get((r["owner"], r["rep"]), {}) for r in
                (by_rep.get(_norm(x)) for x in reps) if r]
        if mine and all(m.get(day_strs[0]) == m.get(day_strs[1]) for m in mine):
            day_strs = day_strs[1:]
    day_strs = day_strs[:n_days]
    days = [dt.datetime.strptime(d, "%m/%d/%Y").date() for d in day_strs]
    rows, team_num, team_den = [], {}, {}
    for rep in reps:
        r = by_rep.get(_norm(rep))
        cnt = counts.get((r["owner"], r["rep"]), {}) if r else {}
        cells = {}
        for ds, d in zip(day_strs, days):
            val, color = (r["per_day"].get(ds, ("", "")) if r else ("", ""))
            c = cnt.get(ds) or [None, None]
            if not val and c[1]:
                val = _rate(c[0] or 0.0, c[1], 1)
            if val:
                cells[d] = {"pct": val, "color": color or "", "num": c[0], "denom": c[1]}
            if c[1]:
                team_num[d] = team_num.get(d, 0.0) + (c[0] or 0.0)
                team_den[d] = team_den.get(d, 0.0) + c[1]
        rows.append({"rep": rep, "cells": cells})
    team = {d: {"pct": _rate(team_num[d], team_den[d], 1), "color": "",
                "num": team_num[d], "denom": team_den[d]} for d in team_den}
    return {"days": days, "rows": rows, "team": team}


def ongoing_churn(history: list, reps: list, product: str, n_days: int = N_DAYS) -> dict:
    """-> {"days": [date newest first], "first_day": date|None,
           "periods": {p: {"rows": [{"rep", "cells": {date: slot}}], "team": {date: slot}}}}"""
    mine = [h for h in history if h["product"] == product]
    all_days = sorted({h["date"] for h in mine}, reverse=True)
    days = all_days[:n_days]
    want = {_norm(r): r for r in reps}
    index = {}
    for h in mine:
        if h["date"] in days and _norm(h["rep"]) in want:
            index[(h["period"], _norm(h["rep"]), h["date"])] = h
    periods = {}
    for p in PERIODS:
        rows, num, den = [], {}, {}
        for rep in reps:
            cells = {}
            for d in days:
                h = index.get((p, _norm(rep), d))
                if not h:
                    continue
                cells[d] = {"pct": h["pct"], "color": h["color"], "num": h["num"], "denom": h["denom"]}
                if h["denom"]:
                    num[d] = num.get(d, 0.0) + (h["num"] or 0.0)
                    den[d] = den.get(d, 0.0) + h["denom"]
            rows.append({"rep": rep, "cells": cells})
        team = {d: {"pct": _rate(num[d], den[d], 2), "color": "", "num": num[d], "denom": den[d]}
                for d in den}
        periods[p] = {"rows": rows, "team": team}
    return {"days": days, "first_day": all_days[-1] if all_days else None, "periods": periods}
