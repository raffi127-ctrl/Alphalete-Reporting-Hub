"""Daily load check: is one Lucy doing far more work than the others? (lucy-cleanup 6.1)

Megan 2026-12-01: "things keep getting added to Lucy 1, and I can see that Lucy
2 and 3 are lighter machines". Nobody noticed for weeks because nothing added it
up. This adds it up: the minutes each Lucy spent running reports on one day,
from the shared Hub Activity tab (every run, batch AND standalone, logs a start
row and an end row there), and says so when the busiest Lucy did at least TWICE
the work of the lightest one that ran at all.

OFF FOR NOW. It only prints. Nothing schedules it and it has no way to post;
wiring it to #claudecorrections-and-requests (and its Hub card) waits for
Megan's yes, like every other switch in this project.

  python -m automations.day_orchestrator.load_check                # yesterday
  python -m automations.day_orchestrator.load_check --date 2026-12-02

3.9-safe (no walrus, no match, no PEP-604 unions evaluated at runtime).
"""
from __future__ import annotations

import argparse
import datetime as dt
import sys
from typing import Dict, Iterable, List, Optional

HUB_ACTIVITY_SHEET_ID = "1eJ3-BeOvbGaWV5XZ8BNgJT9QrgbaToAf9W2PdMABTAw"
HUB_ACTIVITY_TAB = "Hub Activity"
TAIL_ROWS = 4000            # ~2 days of runs; the tab is far too big to read whole
RATIO = 2.0                 # "twice the work of the lightest"
CAP_MIN = 180.0             # one run counts at most 3 h: a hung run is a fault,
                            # not load, and must not decide which box is "busy"


def lucy_of(machine_cell: str) -> Optional[str]:
    """'Lucy N' for a Hub Activity Machine value, or None (Megan's laptop, an
    ECO office machine, anything we can't place). The profile tag wins; then an
    exact hostname match against fleet.HOSTNAMES. Never a guess from 'lucy' in
    the hostname: Lucy 3 is Lucys-Mac-mini.local, Lucy 2 Lucys-MacBook-Neo."""
    from automations.shared.hub_identity import split_machine
    from automations.shared import fleet
    host, tag = split_machine(machine_cell or "")
    if tag:
        return tag if tag in fleet.RUNNERS else None
    low = host.lower()
    for name, hosts in fleet.HOSTNAMES.items():
        if name in fleet.RUNNERS and any(low == h.lower() for h in hosts):
            return name
    return None


def _ts(value) -> Optional[dt.datetime]:
    try:
        t = dt.datetime.fromisoformat(str(value or "").strip())
    except ValueError:
        return None
    return t.replace(tzinfo=None)


def minutes_by_lucy(rows: Iterable[dict], day: dt.date) -> Dict[str, dict]:
    """{'Lucy N': {'minutes': float, 'runs': int}} for runs that STARTED on
    `day`. A run's start and end rows share a RunID; only finished runs count."""
    ended: Dict[str, dict] = {}
    for r in rows:
        started = _ts(r.get("Started At"))
        if started is None or started.date() != day:
            continue
        if not str(r.get("Ended At") or "").strip():
            continue
        run_id = (str(r.get("RunID") or "").strip()
                  or "%s-%s" % (r.get("Report ID"), r.get("Started At")))
        ended[run_id] = r
    out: Dict[str, dict] = {}
    for r in ended.values():
        box = lucy_of(str(r.get("Machine") or ""))
        start, end = _ts(r.get("Started At")), _ts(r.get("Ended At"))
        if box is None or start is None or end is None or end < start:
            continue
        mins = min((end - start).total_seconds() / 60.0, CAP_MIN)
        slot = out.setdefault(box, {"minutes": 0.0, "runs": 0})
        slot["minutes"] += mins
        slot["runs"] += 1
    return out


def verdict(load: Dict[str, dict], ratio: float = RATIO) -> Optional[str]:
    """One plain sentence when the busiest Lucy did >= `ratio` x the lightest
    one that ran, else None. A Lucy with no runs at all is named separately:
    that is a box that was down or idle, not a light one."""
    ran = {k: v for k, v in load.items() if v["minutes"] > 0}
    if len(ran) < 2:
        return None
    heavy = max(ran, key=lambda k: ran[k]["minutes"])
    light = min(ran, key=lambda k: ran[k]["minutes"])
    if ran[heavy]["minutes"] < ratio * ran[light]["minutes"]:
        return None
    return ("%s did %.1fx the work of %s (%d vs %d min of reports). Move "
            "something off %s, or give new work to %s."
            % (heavy, ran[heavy]["minutes"] / ran[light]["minutes"], light,
               round(ran[heavy]["minutes"]), round(ran[light]["minutes"]),
               heavy, light))


def message(load: Dict[str, dict], day: dt.date, runners: Iterable[str]) -> List[str]:
    lines = ["Lucy load for %s:" % day.isoformat()]
    for name in runners:
        v = load.get(name)
        if v:
            lines.append("  %s: %d min across %d run(s)"
                         % (name, round(v["minutes"]), v["runs"]))
        else:
            lines.append("  %s: nothing ran (down or idle?)" % name)
    lines.append("  " + (verdict(load) or "Balanced: no Lucy did twice the work "
                                           "of another."))
    return lines


def _read_tail(n: int = TAIL_ROWS) -> List[dict]:
    from automations.recruiting_report import fill as _fill
    ws = _fill.open_by_key(HUB_ACTIVITY_SHEET_ID).worksheet(HUB_ACTIVITY_TAB)
    header = ws.row_values(1)
    last = len(ws.col_values(1))
    start = max(2, last - n + 1)
    values = ws.get("A%d:%s%d" % (start, chr(ord("A") + len(header) - 1), last))
    return [dict(zip(header, row + [""] * (len(header) - len(row))))
            for row in values]


def main(argv=None) -> int:
    from automations.shared import fleet
    ap = argparse.ArgumentParser(prog="day_orchestrator.load_check")
    ap.add_argument("--date", default=None, help="YYYY-MM-DD (default yesterday)")
    a = ap.parse_args(argv)
    day = (dt.date.fromisoformat(a.date) if a.date
           else dt.date.today() - dt.timedelta(days=1))
    for line in message(minutes_by_lucy(_read_tail(), day), day, fleet.RUNNERS):
        print(line)
    return 0


if __name__ == "__main__":
    sys.exit(main())
