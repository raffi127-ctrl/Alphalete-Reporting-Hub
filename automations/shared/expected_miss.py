"""An EXPECTED miss is said once, then weekly, not every morning.

"Ran fine. 1 owner could not be reached, and that is expected: Kiarri McBroom"
opened a post on six mornings in December 2026. Nothing was broken and nobody
could act on it that day, so the channel filled with posts that meant nothing.

Now (the two *_expected manifest kinds only):
  * a name that is NEW on the list posts that morning, as before,
  * the same names stay quiet for a week, then post one reminder,
  * any real failure next to them uses the loud kind and never comes here.

The names are still on the Hub card and in the manifest every day; only the
Slack post is weekly. Anything unreadable answers "not quiet": the post goes out.
"""
from __future__ import annotations

import datetime as dt
import json
from pathlib import Path
from typing import Optional, Sequence

KINDS = ("owner_expected", "icd_expected")
REMIND_DAYS = 7
STATE = (Path(__file__).resolve().parents[2] / "output" / "state"
         / "expected_misses.json")


def _load() -> dict:
    try:
        got = json.loads(STATE.read_text(encoding="utf-8"))
        return got if isinstance(got, dict) else {}
    except Exception:  # noqa: BLE001 -- no state yet is normal
        return {}


def quiet_until(report_id: str, names: Sequence[str],
                now: Optional[dt.datetime] = None) -> Optional[str]:
    """The `alert_after` for this run's expected misses: midnight tonight when
    every name was already posted this week, None when one is due a post (and
    then all of them are marked as said today)."""
    now = now or dt.datetime.now()
    today = now.date()
    try:
        state = _load()
        was = state.get(report_id)
        was = was if isinstance(was, dict) else {}
        said = {}
        for n in names:
            try:
                day = dt.date.fromisoformat(str(was.get(n)))
                if 0 <= (today - day).days < REMIND_DAYS:
                    said[n] = day.isoformat()
            except ValueError:
                pass
        quiet = bool(names) and len(said) == len(set(names))
        state[report_id] = (said if quiet
                            else {n: today.isoformat() for n in names})
        STATE.parent.mkdir(parents=True, exist_ok=True)
        STATE.write_text(json.dumps(state, indent=2), encoding="utf-8")
    except Exception:  # noqa: BLE001 -- never the reason a post goes missing
        return None
    if not quiet:
        return None
    return dt.datetime.combine(today + dt.timedelta(days=1),
                               dt.time()).isoformat()
