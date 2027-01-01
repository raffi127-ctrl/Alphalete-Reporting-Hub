"""Offices AppStream has taken off our login: say so ONCE, then stay quiet.

AppStream answers a switch to such an office with a page that only says "This
Office is not assigned to you!" and leaves the session on the office before it
(Jackie LeRoy 2026-12-29, Alexander Badawi 12-31, Adrian Sarabia 12-24). An
office we lost is an owner who left, not a to-do (Megan, 2026-12-02), so the
reports that share this file alert the day it happens and skip it after that.

  * still asked for on every pass, so an office that comes back is pulled again
    and a later loss alerts again (David Pisikian was back within a day);
  * only the page's own words count. A timeout or a wrong name still fails;
  * many offices refused at once is OUR login, and that always alerts.
"""
from __future__ import annotations

import datetime as dt
import json
from pathlib import Path

STATE_PATH = (Path(__file__).resolve().parents[2]
              / "output" / "appstream_access_lost.json")
REFUSED_TEXT = "not assigned to you"


def refused(text) -> bool:
    return REFUSED_TEXT in " ".join(str(text or "").lower().split())


def _load():
    try:
        d = json.loads(STATE_PATH.read_text(encoding="utf-8"))
        return d if isinstance(d, dict) else {}
    except (OSError, ValueError):
        return {}


def _save(d):
    try:
        STATE_PATH.parent.mkdir(parents=True, exist_ok=True)
        tmp = STATE_PATH.with_suffix(".tmp")
        tmp.write_text(json.dumps(d, indent=1, sort_keys=True), encoding="utf-8")
        tmp.replace(STATE_PATH)
    except OSError as e:                # never sink a pull over the note
        print("[appstream_access] could not save: %s" % e, flush=True)


def lost(office_id, *, today=None, dry_run=False):
    """Note a refusal. Returns the date it was first seen ('' = new today)."""
    today = (today or dt.date.today()).isoformat()
    d = _load()
    first = d.get(str(office_id))
    if not first:
        if not dry_run:
            d[str(office_id)] = today
            _save(d)
        return ""
    return first if first < today else ""


def opened(office_id, *, dry_run=False):
    """The office opened: forget any earlier refusal."""
    d = _load()
    if str(office_id) in d and not dry_run:
        d.pop(str(office_id))
        _save(d)


def too_many(n_refused, n_offices) -> bool:
    """A quarter of the list (and 3+) refused at once is our login, not them."""
    return n_refused >= 3 and n_refused * 4 >= n_offices
