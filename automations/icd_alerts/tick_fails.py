"""Is a failed poster tick worth an alert yet?

The poster runs every minute. All eight ticks that failed on the December days
checked (2026-12-31) were a single miss, one dropped connection or one Google
"aborted", and the tick a minute later ran clean. Each one still posted
"ICD Credit-Check Alerts failed".

    python -m automations.icd_alerts.tick_fails output/logs alerts

Exit 10 = stay quiet, a blip. ANY OTHER exit = alert, so if this breaks the
alert still goes out. Alert on:
  * the 3rd failure in a row, or a streak that has lasted 10 minutes (a tick
    can take minutes when the network is down), and every failure after that;
  * every 10th failure of the day, for the kind that fails on and off.
The shell clears a streak with `rm` on a clean tick: no Python on ~850 a day.
"""
from __future__ import annotations

import datetime as dt
import sys
from pathlib import Path

QUIET = 10
IN_A_ROW = 3
LASTED_S = 600
PER_DAY = 10


def streak_path(logs, leg) -> Path:
    return Path(logs) / (".icd-tick-fails-%s" % leg)


def day_path(logs, leg) -> Path:
    return Path(logs) / (".icd-tick-fails-%s-day" % leg)


def _lines(p: Path) -> list:
    try:
        return p.read_text(encoding="utf-8").split()
    except OSError:
        return []


def worth_an_alert(logs, leg, now=None) -> bool:
    now = now or dt.datetime.now()
    stamp = now.isoformat(timespec="seconds")
    streak = _lines(streak_path(logs, leg)) + [stamp]
    # A streak nobody cleared because the box slept is not a streak.
    if len(streak) > 1:
        gap = now - dt.datetime.fromisoformat(streak[-2])
        if gap > dt.timedelta(hours=1):
            streak = [stamp]
    streak_path(logs, leg).write_text("\n".join(streak[-50:]), encoding="utf-8")
    day = [s for s in _lines(day_path(logs, leg)) if s[:10] == stamp[:10]] + [stamp]
    day_path(logs, leg).write_text("\n".join(day), encoding="utf-8")
    lasted = (now - dt.datetime.fromisoformat(streak[0])).total_seconds()
    return (len(streak) >= IN_A_ROW or lasted >= LASTED_S
            or len(day) % PER_DAY == 0)


def main(argv=None) -> int:
    logs, leg = (argv if argv is not None else sys.argv[1:])[:2]
    if worth_an_alert(logs, leg):
        return 0
    print("%s tick failed: a blip so far, no alert" % leg, flush=True)
    return QUIET


if __name__ == "__main__":
    sys.exit(main())
