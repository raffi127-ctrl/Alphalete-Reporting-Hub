"""A SALE RESTARTS A REP'S GAP CLOCK (Megan 2026-12-30: "Restart at the sale").

The 15-minute gap lists and Lucy's call-outs counted only from the last KNOCK,
so a rep who had just closed was listed as an hour dark for the time spent
closing. Over nine days 580 of 4,083 text lists named somebody whose own sale
Lucy had announced in the previous 20 minutes.

Now a sale counts like a knock: minutes = the shorter of "since the last knock"
and "since the last sale". A sale can only SHORTEN a gap, never lengthen one.

The time kept is when Lucy SAW the sale, a minute or two after it was made.
ONE FILE PER ROOM, swapped in whole: the sales board sweep and the ICD poster
run side by side on Lucy 1, and one shared file would let either drop the
other's sales. Anything unreadable means no restart: a gap list is never lost
over it.
"""
from __future__ import annotations

import datetime as dt
import json
import os
import re
from pathlib import Path
from typing import Dict, Iterable, List, Optional

GAP_FIELD = "minutesSinceLastKnock"
STORE = Path.home() / ".config" / "recruiting-report" / "gap_sale_times"


def _file(room: str) -> Path:
    return STORE / (re.sub(r"[^a-z0-9-]+", "_", str(room).lower()) + ".json")


def _sold_at(room: str, day: dt.date) -> Dict[str, str]:
    try:
        data = json.loads(_file(room).read_text(encoding="utf-8"))
        reps = data.get("reps") if data.get("day") == day.isoformat() else None
        return reps if isinstance(reps, dict) else {}
    except (OSError, ValueError, AttributeError):
        return {}


def record(room: str, reps: Iterable[str], now: Optional[dt.datetime] = None) -> None:
    """These reps just sold. Today only is kept. Never raises: a sale alert
    must not be lost over the gap clock."""
    now = now or dt.datetime.now()
    names = [str(r) for r in reps or [] if str(r or "").strip()]
    if not names:
        return
    try:
        sold = dict(_sold_at(room, now.date()))
        sold.update({n: now.isoformat(timespec="seconds") for n in names})
        STORE.mkdir(parents=True, exist_ok=True)
        tmp = _file(room).with_suffix(".%d.tmp" % os.getpid())
        tmp.write_text(json.dumps({"day": now.date().isoformat(), "reps": sold}, indent=1),
                       encoding="utf-8")
        os.replace(str(tmp), str(_file(room)))
    except OSError:
        pass


def _parts(name: str) -> List[str]:
    """Name words, lowered, without the ' GP' tag some OwnerVille reps carry."""
    from automations.icd_alerts.post import _rep_key
    words = str(name or "").split()
    if len(words) > 1 and words[-1].lower() == "gp":
        words = words[:-1]
    return _rep_key(" ".join(words)).split() if words else []


def sale_minutes(rooms: Iterable[str], now: Optional[dt.datetime] = None) -> Dict[str, int]:
    """{rep key: minutes since that rep's latest sale today}, over `rooms`.
    `now` is THIS machine's clock, the one the sale times were written on."""
    now = now or dt.datetime.now()
    out: Dict[str, int] = {}
    try:
        for room in rooms:
            for rep, raw in _sold_at(room, now.date()).items():
                at = dt.datetime.fromisoformat(raw)
                key = " ".join(_parts(rep))
                if not key or at > now:
                    continue
                mins = int((now - at).total_seconds() // 60)
                out[key] = min(mins, out.get(key, mins))
    except Exception:  # noqa: BLE001 -- never costs the list
        return {}
    return out


def restarted(name: str, mins: int, sales: Dict[str, int]) -> int:
    """`mins` since the last knock, or since the rep's sale if that is less."""
    if not sales:
        return mins
    from automations.icd_alerts.post import _same_rep
    parts = _parts(name)
    if not parts:
        return mins
    hit = _same_rep(" ".join(parts), sales)
    if not hit and parts[0] == parts[-1]:      # one-word name: 'Isadora GP'
        same = [k for k in sales if k.split()[0] == parts[0]]
        hit = same[0] if len(same) == 1 else ""
    return min(mins, sales[hit]) if hit else mins


def restart_gaps(gaps: List[Dict], sales: Dict[str, int], over: int) -> List[Dict]:
    """The Time Tracker-shaped gap list with each sale counted as a knock,
    keeping only reps still MORE than `over` minutes quiet. Rows no sale
    touches come back untouched."""
    out = []
    for g in gaps or []:
        try:
            was = int(g.get(GAP_FIELD) or 0)
        except (TypeError, ValueError):
            out.append(g)
            continue
        mins = restarted(g.get("name") or "", was, sales)
        if mins == was:
            out.append(g)
        elif mins > over:
            out.append(dict(g, **{GAP_FIELD: mins}))
    return out


def note_totals(room: str, totals: Dict[str, int], before: Optional[Dict[str, int]],
                now: Optional[dt.datetime] = None) -> List[str]:
    """For a report that sees only running totals (Carlos's NDS): stamp a sale
    time for each rep whose total rose since `before`. None = first look today,
    which stamps nothing -- we do not know when those were made."""
    if before is None:
        return []
    rose = sorted(r for r, n in (totals or {}).items() if int(n or 0) > int(before.get(r, 0) or 0))
    record(room, rose, now)
    return rose
