"""DM Maud when someone is added to or removed from the Org Sales Board.

Maud 2026-12-11: "Can Lucy send me a DM every time someone gets added or removed
from the Org Sales Board spreadsheet".

WHAT COUNTS. The people listed (col B) on the 'Alphalete ORG Sales Board' tab, per
TEAM: the campaign sections (ATT Fiber Team, B2B, BOX...) and every captainship. One
person sits in several boxes of the same team, so boxes are folded into the team and
a person is "on" it while ANY of its boxes lists them. A move between captainships
reads as added to one + removed from the other. Read-only: never writes to the Sheet.

HOW. Once a day (Maud: "just once a day at a time Lucy 4 is not busy") the board is
compared with the list saved in output/org_board_roster_watch/state.json:
  * The first run only saves the starting list; it sends nothing.
  * One DM holds everything that changed since the last check. Someone added and taken
    off again between two checks does not show up.
  * When something changed, the board is read again after RECHECK_S and the two reads
    must match. Adding or removing a person is many separate row edits, and one look
    could land in the middle of that. Still moving after TRIES reads = the run fails and
    the change goes out with the next check.
  * The saved list only moves forward after Slack accepts the DM, so a failed send is
    picked up by the next run instead of being lost.

    python -m automations.org_board_roster_watch.run            # dry-run: prints, saves nothing
    python -m automations.org_board_roster_watch.run --send     # the real thing (Lucy only)
    python -m automations.org_board_roster_watch.run --test     # sample DM to Maud, made-up names (Lucy only)

Schedule: launchd com.alphalete.org-board-roster-watch on Lucy 4, daily 7:35 PM Central.
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import re
import sys
import time
from pathlib import Path

from automations.org_sales_board import roster_remove as rr
from automations.org_sales_board.run import SHEET_ID
from automations.org_sales_board.tabs import BOARD_TAB

MAUD = "U045USN7NCD"
REPORT_ID = "org_board_roster_watch"
REPORT_NAME = "Org Sales Board: added / removed DM"
STATE = Path(__file__).resolve().parents[2] / "output" / "org_board_roster_watch" / "state.json"
RECHECK_S, TRIES = 120, 5        # re-read a changed board until two reads agree
ORG = "ALPHALETE ORG"
CAPTAIN_RE = re.compile(r"^(.+?)(?:['’]s)?\s+captain(?:ship)?(?:\s+team)?$", re.I)

try:
    sys.stdout.reconfigure(encoding="utf-8")
except Exception:
    pass


def team_name(owner: str, table: str) -> str:
    """One name per team. The board spells a captainship differently on each of its
    boxes ("EVELIZ'S CAPTAIN TEAM" / "EVELIZ CAPTAINSHIP")."""
    if owner == ORG:
        return table
    m = CAPTAIN_RE.match(" ".join(owner.split()))
    name = (m.group(1) if m else owner)
    name = " ".join(w.capitalize() for w in name.split())
    return f"{name}'s captainship" if m else name


def roster(grid) -> dict:
    """{'team|person key': [team, name as written]} for everyone on the board."""
    out = {}
    for row in rr.index_rep_rows(grid):
        team = team_name(row["owner"], row["table"])
        out.setdefault(f"{team}|{rr.norm(row['name'])}", [team, " ".join(row["name"].split())])
    return out


def diff(old: dict, new: dict):
    """(added, removed), each {name: {"teams": [...], "whole": bool}}. whole = the person was
    not on the board at all before (added) / is not on it anywhere now (removed)."""
    def people(d):
        return {k.split("|", 1)[1] for k in d}

    def group(src, other):
        got, elsewhere = {}, people(other)
        for k in src:
            if k not in other:
                team, name = src[k]
                key = k.split("|", 1)[1]
                got.setdefault(key, {"name": name, "teams": [], "whole": key not in elsewhere})
                got[key]["teams"].append(team)
        return {v["name"]: {"teams": v["teams"], "whole": v["whole"]} for v in got.values()}
    return group(new, old), group(old, new)


def message(added: dict, removed: dict, link: str) -> str:
    lines = ["*Org Sales Board change*"]
    for title, people, note in (("Added", added, "already on the board elsewhere"),
                                ("Removed", removed, "still on the board elsewhere")):
        if people:
            lines.append(f"\n*{title}:*")
            lines += [f"• {n}: {', '.join(p['teams'])}" + ("" if p["whole"] else f" ({note})")
                      for n, p in sorted(people.items())]
    lines.append(f"\n<{link}|Open the board>")
    return "\n".join(lines)


def settled(now: dict, old: dict, read, sleep=time.sleep) -> dict:
    """The board once two reads in a row agree (no second read when nothing changed)."""
    for _ in range(TRIES):
        if set(now) == set(old):
            return now
        sleep(RECHECK_S)
        again = read()
        if set(again) == set(now):
            return again
        now = again
    raise RuntimeError("the board kept changing while it was being read")


def load() -> dict:
    return json.loads(STATE.read_text(encoding="utf-8")) if STATE.exists() else {}


def save(state: dict) -> None:
    STATE.parent.mkdir(parents=True, exist_ok=True)
    tmp = STATE.with_suffix(".tmp")
    tmp.write_text(json.dumps(state, ensure_ascii=False, indent=1), encoding="utf-8")
    os.replace(tmp, STATE)


def read_board():
    """(roster, link). Columns A:L hold every label and name; the rest is history."""
    from automations.recruiting_report.fill import open_by_key, _retry
    ws = _retry(lambda: open_by_key(SHEET_ID).worksheet(BOARD_TAB))
    grid = _retry(lambda: ws.get(f"A1:L{ws.row_count}"))
    now = roster(grid)
    if not now:
        raise RuntimeError("no people found on the board — headers changed?")
    return now, f"https://docs.google.com/spreadsheets/d/{SHEET_ID}/edit#gid={ws.id}"


def publish(status: str) -> None:
    from automations.day_orchestrator import hub_publish
    hub_publish.publish_done(REPORT_ID, REPORT_NAME, status)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--send", action="store_true", help="DM Maud and save the list (default: dry-run)")
    ap.add_argument("--test", action="store_true", help="DM Maud a sample with made-up names; saves nothing")
    a = ap.parse_args(argv)
    if a.test:
        from automations.icd_alerts import post
        link = f"https://docs.google.com/spreadsheets/d/{SHEET_ID}/edit"
        post._dm(MAUD, "*TEST: made-up names, nothing changed on the board*\n\n" + message(
            {"Jane Sample": {"teams": ["ATT Fiber Team", "Raf's captainship"], "whole": True}},
            {"John Example": {"teams": ["B2B"], "whole": True},
             "Sam Sample": {"teams": ["Chan's captainship"], "whole": False}}, link))
        print("test DM sent to Maud")
        return 0
    try:
        now, link = read_board()
        old = load().get("roster")
        if old:
            now = settled(now, old, lambda: read_board()[0])
        added, removed = diff(old or now, now)
        people = len({k.split("|", 1)[1] for k in now})
        what = "change" if added or removed else "no change" if old else "first run, saving the list"
        print(f"{dt.datetime.now():%Y-%m-%d %H:%M} {people} people, {len(now)} team spots: {what}")
        if added or removed:
            print(message(added, removed, link))
        if not a.send:
            return 0
        if added or removed:
            from automations.icd_alerts import post
            post._dm(MAUD, message(added, removed, link))
        save({"roster": now})
        publish("success")
        return 0
    except (Exception, SystemExit) as e:  # noqa: BLE001 — _dm refuses with SystemExit off Lucy
        print(f"FAILED: {type(e).__name__}: {e}")
        if a.send:
            publish("failed")
        return 1


if __name__ == "__main__":
    sys.exit(main())
