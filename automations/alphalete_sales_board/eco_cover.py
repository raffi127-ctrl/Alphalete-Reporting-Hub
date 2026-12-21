"""Is Raf's own computer dark right now? If so, this sweep speaks for it.

Megan 2026-12-21: his MacBook stopped checking in at 10:59 AM, a restart did
not bring it back, nobody was at it, and "we need to get this fixed from
here". There is no way into an office computer from here -- it calls us, we
never call it -- so a dark machine means no sale or credit-check line in
#alphalete-sales until somebody touches it.

This sweep reads the same SaraPlus office every five minutes anyway and used
to announce those lines itself (config.SLACK_LINES, off since 2026-11-12 so
nothing is said twice). So: while his machine has not handed anything over for
DARK_AFTER_MIN, the sweep announces; the moment his machine is back, it goes
quiet again. Nobody flips anything.

NEVER GUESSES "DARK". Any read it cannot make, any cell it cannot parse, is
"not dark": the cost of a wrong yes is every line posted twice, the cost of a
wrong no is today's behaviour.

When his machine comes back it announces what it has not said yet, so one
catch-up post may repeat lines this sweep already posted. Once, not ongoing.
"""
from __future__ import annotations

import datetime as dt
import json
import time
from pathlib import Path
from typing import Optional

ECO_OFFICE = "raf"                 # his key on the 'ICD Relay' tab
# His machine sweeps every two minutes; twenty with nothing is not a slow read.
DARK_AFTER_MIN = 20
TAIL_ROWS = 250                    # today's rows are always at the bottom


def _last_handover(day: dt.date) -> Optional[dt.datetime]:
    """When his machine last handed over `day`'s row. Raises if unreadable."""
    from automations.icd_alerts import post as P
    ws = P._relay_tab()
    n = ws.row_count
    rows = ws.get("A%d:D%d" % (max(2, n - TAIL_ROWS), n))
    newest = None
    for r in rows:
        r = list(r) + [""] * 4
        if (r[P.COL_OFFICE] or "").strip().lower() != ECO_OFFICE:
            continue
        if P._day_key(r[P.COL_DAY]) != day.isoformat():
            continue
        at = P._parse_received(r[P.COL_RECEIVED])
        if at is None:
            raise ValueError("unreadable Received At %r" % r[P.COL_RECEIVED])
        if newest is None or at > newest:
            newest = at
    return newest


def dark(now: Optional[dt.datetime] = None, log=print) -> bool:
    """True only when we KNOW his machine has gone quiet today."""
    now = now or dt.datetime.now()
    try:
        last = _last_handover(now.date())
    except Exception as e:  # noqa: BLE001 -- unknown is "not dark", see above
        log("eco cover: could not read his machine's last check-in (%s) -- "
            "staying quiet" % type(e).__name__)
        return False
    if last is None:
        # Nothing from it today at all. Dark once the day is properly under
        # way; before that its first hand-over may simply not be due yet.
        is_dark = (now.hour, now.minute) >= (10, 30)
    else:
        is_dark = (now - last) > dt.timedelta(minutes=DARK_AFTER_MIN)
    if is_dark:
        log("eco cover: Raf's own computer last checked in %s -- this sweep "
            "announces for it" % (last.strftime("%H:%M") if last else "never today"))
    return is_dark


# FOR A JOB THAT ASKS EVERY MINUTE (the knocks board stand-in, gap_alerts):
# one sheet read every few minutes instead of one a tick. The sales sweep asks
# dark() directly -- it only asks when it has a line to say.
CACHE = Path.home() / ".config" / "recruiting-report" / "eco_cover_dark.json"
CACHE_TTL_S = 180


def dark_cached(now: Optional[dt.datetime] = None, log=print) -> bool:
    try:
        got = json.loads(CACHE.read_text(encoding="utf-8"))
        if 0 <= time.time() - float(got["at"]) < CACHE_TTL_S:
            return bool(got["dark"])
    except Exception:  # noqa: BLE001 -- no cache yet, or an unreadable one
        pass
    answer = dark(now, log=log)
    try:
        CACHE.parent.mkdir(parents=True, exist_ok=True)
        CACHE.write_text(json.dumps({"at": time.time(), "dark": answer}),
                         encoding="utf-8")
    except Exception:  # noqa: BLE001 -- a cache that cannot be written is a read next time
        pass
    return answer
