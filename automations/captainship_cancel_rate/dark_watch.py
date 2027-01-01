"""Which blank owners are worth a post (Megan 2026-12-31).

"Ran fine, 2 ICDs didn't fill" posted nearly every morning for an owner who had
come off a captainship, or who was blank for one day. Now:

  * off the captainship, or terminated -> expected, never posted (run.py)
  * three or more owners vanish at once -> posted that morning: that is what a
    dropped Tableau filter looks like
  * one or two on their own             -> posted once, on their third day blank

An owner who fills again is forgotten, so a second disappearance counts afresh.
"""
from __future__ import annotations

import datetime as dt
import json
from pathlib import Path

STATE = (Path(__file__).resolve().parents[2] / "output" / "state"
         / "cancel_rate_blank_owners.json")
AT_ONCE = 3
DAYS = 3


def _load() -> dict:
    try:
        got = json.loads(STATE.read_text(encoding="utf-8"))
        return got if isinstance(got, dict) else {}
    except Exception:  # noqa: BLE001 -- no state yet is normal
        return {}


def worth_a_post(dark: dict, today: dt.date, unread: tuple = ()) -> set:
    """{tab: {period: [names]}} -> the (tab, name) pairs to post today.

    `unread` = tabs whose fill failed: we learned nothing about their owners,
    so what we knew is kept. A same-day rerun gives the same answer."""
    day, state = today.isoformat(), _load()
    now = {(tab, n) for tab, per in dark.items() for ns in per.values()
           for n in ns}
    keep = {k: v for k, v in state.items() if k.split("|", 1)[0] in unread}
    for tab, name in now:
        was = state.get(f"{tab}|{name}") or {"days": [], "told": ""}
        was["days"] = sorted(set(was["days"]) | {day})[-DAYS:]
        keep[f"{tab}|{name}"] = was
    fresh = {(t, n) for t, n in now
             if keep[f"{t}|{n}"]["told"] in ("", day)}
    new_today = {(t, n) for t, n in fresh
                 if keep[f"{t}|{n}"]["days"] == [day]}
    post = {(t, n) for t, n in fresh
            if len(keep[f"{t}|{n}"]["days"]) >= DAYS}
    if len({n for _, n in new_today}) >= AT_ONCE:
        post |= new_today
    for t, n in post:
        keep[f"{t}|{n}"]["told"] = day
    STATE.parent.mkdir(parents=True, exist_ok=True)
    STATE.write_text(json.dumps(keep, indent=2), encoding="utf-8")
    return post
