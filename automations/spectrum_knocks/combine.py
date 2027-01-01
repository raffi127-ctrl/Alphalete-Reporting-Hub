"""Spectrum reps on the office's AT&T knocks board (Raf 2027-01-01, #lucy-projects:
"Combining ATT and spectrum knocks on the knocking report").

Turns each Spectrum rep's doors (Charter OpenDoor) into a row in the AT&T
board's own columns and adds them to the AT&T rows, so teams, totals, per-rep
averages and the ranking all count both campaigns:

    Total Leads Knocked   different addresses        Come Back        Follow Up
    Total Knocks          doors                      Sale             Sold + Mobile Sold
    No answer             Not Home                   Inaccessible     anything else
    Talk To - Not Int     Not Interested             Do Not Knock     0 (no such result)
    Pres - Not Int        Presentation - No Sale     Gaps             15+ min between doors
    Total Talk to         pull.TALK_TO (JD 12/1)

A rep with doors in both is ONE row. Raf's office only (OFFICE_KEYS).

NEVER HALF-COMBINED IN SILENCE. load() returns None when Spectrum couldn't be
read, and the caller then draws the AT&T-only board under its AT&T-only title.
"""
from __future__ import annotations

import csv
import datetime as dt
import re
import threading
import time
from pathlib import Path
from typing import Dict, List, Optional, Tuple

from automations.spectrum_knocks import pull
from automations.total_knocks import pull as TP

OFFICE_KEYS = ("raf",)
TITLE = "AT&T + Spectrum"
GAP_MINUTES = 15          # what OwnerVille's Time Tracker counts as a gap
FRESH_MINUTES = 10        # reuse the Spectrum board's own pull if this recent
PULL_LIMIT_SEC = 90       # a slow Charter site must not hold up the board

COUNTS = (TP.COL_TOTAL_LEADS_KNOCKED, TP.COL_TOTAL_KNOCKS, TP.COL_TOTAL_TALK_TO,
          TP.COL_NO_ANSWER, TP.COL_TALK_TO_NI, TP.COL_PRES_NI, TP.COL_COME_BACK,
          TP.COL_SALE, TP.COL_INACCESSIBLE, TP.COL_DO_NOT_KNOCK)
_CATEGORY_COL = {
    "Not Home": TP.COL_NO_ANSWER, "Not Interested": TP.COL_TALK_TO_NI,
    "Presentation (No Sale)": TP.COL_PRES_NI, "Follow Up": TP.COL_COME_BACK,
    "Sold": TP.COL_SALE, "Mobile Sold": TP.COL_SALE, "Other": TP.COL_INACCESSIBLE,
}


def wanted(office_key: str) -> bool:
    return (office_key or "").strip().lower() in OFFICE_KEYS


def _clock(t: dt.datetime) -> str:
    return "%d:%02d %s" % (t.hour % 12 or 12, t.minute, "AM" if t.hour < 12 else "PM")


def _minutes(v) -> Optional[int]:
    m = re.match(r"\s*(\d+):(\d\d)\s*([AP])M", str(v or ""), re.I)
    if not m:
        return None
    return int(m[1]) % 12 * 60 + int(m[2]) + (720 if m[3].upper() == "P" else 0)


def _int(v) -> int:
    try:
        return int(float(str(v).replace(",", "") or 0))
    except ValueError:
        return 0


def display_name(charter: str) -> str:
    """'Childs, Brandon' -> 'Brandon Childs'."""
    last, comma, first = (charter or "").partition(",")
    return ("%s %s" % (first.strip(), last.strip())).strip() if comma else last.strip()


def _flipped(charter: str) -> str:
    """Charter has a few people entered backwards ('Milagros, Colon')."""
    return " ".join((charter or "").replace(",", " ").split())


def to_rows(doors: List[dict]) -> List[dict]:
    """One AT&T-shaped row per Spectrum rep who knocked. Keeps the Charter
    spelling under '_charter' for name matching."""
    by_rep: Dict[str, List[dict]] = {}
    for d in doors:
        by_rep.setdefault(d["rep"], []).append(d)
    out = []
    for rep, mine in by_rep.items():
        row = {TP.COL_REP: display_name(rep), "_charter": rep}
        row.update({c: 0 for c in COUNTS})
        for d in mine:
            cat = pull.CATEGORY.get(d["result"], "Other")
            row[_CATEGORY_COL[cat]] += 1
            row[TP.COL_TOTAL_TALK_TO] += cat in pull.TALK_TO
        row[TP.COL_TOTAL_KNOCKS] = len(mine)
        row[TP.COL_TOTAL_LEADS_KNOCKED] = len(
            {(d.get("address"), d.get("city")) for d in mine})
        times = sorted(pull._t(d["time"]) for d in mine)
        gaps = [g for g in (int((b - a).total_seconds() // 60)
                            for a, b in zip(times, times[1:])) if g >= GAP_MINUTES]
        row[TP.COL_FIRST_KNOCK], row[TP.COL_LAST_KNOCK] = _clock(times[0]), _clock(times[-1])
        row[TP.COL_GAPS], row[TP.COL_TOTAL_GAPS] = len(gaps), sum(gaps)
        out.append(row)
    return out


def _merge(att: dict, sp: dict) -> dict:
    """One rep, both campaigns the same day."""
    out = dict(att)
    for c in COUNTS:
        out[c] = _int(att.get(c)) + _int(sp.get(c))
    a0, a1 = _minutes(att.get(TP.COL_FIRST_KNOCK)), _minutes(att.get(TP.COL_LAST_KNOCK))
    s0, s1 = _minutes(sp[TP.COL_FIRST_KNOCK]), _minutes(sp[TP.COL_LAST_KNOCK])
    if a0 is None or a1 is None:
        for c in (TP.COL_FIRST_KNOCK, TP.COL_LAST_KNOCK, TP.COL_GAPS, TP.COL_TOTAL_GAPS):
            out[c] = sp[c]
        if "_as_of" in sp:
            out["_as_of"] = sp["_as_of"]
        return out
    out[TP.COL_FIRST_KNOCK] = (att if a0 <= s0 else sp)[TP.COL_FIRST_KNOCK]
    out[TP.COL_LAST_KNOCK] = (att if a1 >= s1 else sp)[TP.COL_LAST_KNOCK]
    if s1 > a1 and "_as_of" in sp:
        out["_as_of"] = sp["_as_of"]
    ga = (_int(att.get(TP.COL_TOTAL_GAPS)), _int(att.get(TP.COL_GAPS)))
    gs = (_int(sp.get(TP.COL_TOTAL_GAPS)), _int(sp.get(TP.COL_GAPS)))
    between = max(s0 - a1, a0 - s1)
    if between >= 0:                 # one campaign, then the other
        extra = between >= GAP_MINUTES
        mins, n = ga[0] + gs[0] + between * extra, ga[1] + gs[1] + extra
    else:                            # back and forth: quiet on one app is not a
        mins, n = min(ga, gs)        # gap if they were knocking on the other
    out[TP.COL_TOTAL_GAPS], out[TP.COL_GAPS] = mins, n
    return out


def combine(att: List[dict], spectrum: List[dict], teams=None) -> Tuple[List[dict], List[str]]:
    """(all rows, names of the Spectrum-only reps). Never changes `att`."""
    from automations.icd_alerts import post as P
    out = [dict(r) for r in att]
    at = {}
    for i, r in enumerate(out):
        at.setdefault(P._rep_key(str(r.get(TP.COL_REP) or "")), i)
    at.pop("", None)
    only = []
    for sp in spectrum:
        sp = dict(sp)
        flipped = _flipped(sp.pop("_charter", ""))
        hit = next((h for h in (P._same_rep(P._rep_key(n), at)
                                for n in (sp[TP.COL_REP], flipped) if n) if h), "")
        if hit:
            out[at[hit]] = _merge(out[at[hit]], sp)
            continue
        if (teams and flipped and not teams.team_for(sp[TP.COL_REP])
                and teams.team_for(flipped)):
            sp[TP.COL_REP] = flipped
        out.append(sp)
        only.append(sp[TP.COL_REP])
    return out, only


def _saved(day: dt.date, max_age_min: Optional[float]) -> Optional[List[dict]]:
    """The doors pull.run last wrote for `day`. The by-rep file is written
    after the doors file, so its time says the doors file is finished."""
    stem = "spectrum_knocks_%s_" % day.isoformat()
    doors, by_rep = (pull.OUTPUT_DIR / (stem + n) for n in ("doors.csv", "by_rep.csv"))
    if not by_rep.exists():
        return None
    if max_age_min is not None and time.time() - by_rep.stat().st_mtime > max_age_min * 60:
        return None
    if not doors.exists():
        return []
    if doors.stat().st_mtime > by_rep.stat().st_mtime:
        return None                  # being rewritten right now
    with Path(doors).open(newline="", encoding="utf-8") as f:
        return list(csv.DictReader(f))


def load(day: dt.date, log=print) -> Optional[List[dict]]:
    """Spectrum's rows for `day`, or None when they couldn't be read."""
    try:
        doors = _saved(day, FRESH_MINUTES)
        if doors is None:
            got: Dict = {}

            def work():
                try:
                    pull.run(day)
                    got["ok"] = True
                except Exception as e:  # noqa: BLE001
                    got["err"] = "%s: %s" % (type(e).__name__, str(e)[:160])
            t = threading.Thread(target=work, daemon=True)
            t.start()
            t.join(PULL_LIMIT_SEC)
            if not got.get("ok"):
                log("spectrum knocks not added -- %s"
                    % got.get("err", "no answer in %d seconds" % PULL_LIMIT_SEC))
                return None
            doors = _saved(day, None)
        if doors is None:
            return None
        rows = to_rows(doors)
        read_at = dt.datetime.fromtimestamp(
            (pull.OUTPUT_DIR / ("spectrum_knocks_%s_by_rep.csv" % day.isoformat())
             ).stat().st_mtime)
        for r in rows:
            r["_read_at"] = read_at
        return rows
    except Exception as e:  # noqa: BLE001 -- Spectrum never costs the AT&T board
        log("spectrum knocks not added -- %s: %s" % (type(e).__name__, str(e)[:160]))
        return None
