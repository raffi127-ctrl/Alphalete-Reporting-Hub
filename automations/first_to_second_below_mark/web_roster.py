"""Which offices -- and which interviewers -- the ARS team is working, read from
Camila's ARS web ("ARS Interview Tracker - data" -> tab 'Interviews').

WHY (Eve, 2026-12-04): the office list used to come from ARS Management 2.0 ->
'Interviewers Retention (Interviewer)', a weekly box typed by hand. Its last box
is the week of 10/25; once the team moved to the web nobody added another, and
every report that took its office list from there went blank or stale (Call
List to 2nd Round said "no activity" every day from 11/9 on). The web is filled
daily, one row per candidate, with the office and the 1st-round interviewer.

THE LIST = every office with at least one 1st round on the web between `since`
and `until`, and the interviewers who took them ('Owner' included: the owner
interviewing their own candidates). An office the ARS team stopped working
drops off by itself.

NAMES: the rest of the Hub (owner-office-ids.json, owner-tab-aliases.json, the
time zones) knows each office by the spelling the old tab used. The web spells
a few differently, so `web-office-names.json` turns the web's name into the old
one. Add an entry only when the two are confirmed to be the same office.
"""
from __future__ import annotations

import datetime as dt
import json
from pathlib import Path
from typing import Dict, List, Optional

WEB_SHEET_ID = "1hdsOTlu-HLVjybwOzDPVg07EgvXTHZfQhgsTTu7q8mY"
INTERVIEWS_TAB = "Interviews"
OFFICES_TAB = "Offices"
NAMES_FILE = Path(__file__).with_name("web-office-names.json")

COL_OFFICE = "office"
COL_DATE = "Date 1st Rd"
COL_INTERVIEWER = "1st Round Interviewer"


def load_names() -> Dict[str, str]:
    """{web office name (lowercase): name the Hub uses}."""
    try:
        raw = json.loads(NAMES_FILE.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return {}
    return {k.strip().lower(): v for k, v in raw.items() if not k.startswith("_")}


def _date(raw: str) -> Optional[dt.date]:
    try:
        return dt.date.fromisoformat(str(raw).strip()[:10])
    except ValueError:
        return None


def build(offices: List[List[str]], interviews: List[List[str]], since: dt.date,
          until: dt.date, names: Optional[Dict[str, str]] = None) -> Dict[str, List[str]]:
    """{office name: [interviewers, most 1st rounds first]} -- pure, for tests.

    offices: the 'Offices' tab (id, name). interviews: the 'Interviews' tab,
    header row first (columns found by header text)."""
    names = load_names() if names is None else names
    display = {}
    for r in offices[1:]:
        if len(r) >= 2 and r[0].strip():
            display[r[0].strip()] = " ".join(r[1].split())
    if not interviews:
        return {}
    head = [h.strip() for h in interviews[0]]
    try:
        c_off, c_day, c_int = (head.index(COL_OFFICE), head.index(COL_DATE),
                               head.index(COL_INTERVIEWER))
    except ValueError as exc:
        raise RuntimeError(f"ARS web '{INTERVIEWS_TAB}' tab: column missing ({exc})")
    counts: Dict[str, Dict[str, int]] = {}
    for r in interviews[1:]:
        if len(r) <= max(c_off, c_day, c_int):
            continue
        d = _date(r[c_day])
        oid = r[c_off].strip()
        if not oid or d is None or not (since <= d <= until):
            continue
        name = display.get(oid) or oid.replace("-", " ").title()
        name = names.get(name.lower(), name)
        per = counts.setdefault(name, {})
        who = " ".join(r[c_int].split())
        if who:
            per[who] = per.get(who, 0) + 1
    return {o: sorted(per, key=lambda n: (-per[n], n.lower()))
            for o, per in sorted(counts.items(), key=lambda kv: kv[0].lower())}


def read(since: dt.date, until: dt.date, logfn=print) -> Dict[str, List[str]]:
    """The live list. Raises when the web can't be read or lists nobody: a blank
    office list must stop a report, never turn into a "no activity" post."""
    from automations.recruiting_report import fill
    sh = fill.open_by_key(WEB_SHEET_ID)
    got = sh.values_batch_get([f"'{OFFICES_TAB}'!A:B", f"'{INTERVIEWS_TAB}'!A:Z"])
    vrs = got.get("valueRanges", [])
    offices = vrs[0].get("values", []) if vrs else []
    interviews = vrs[1].get("values", []) if len(vrs) > 1 else []
    roster = build(offices, interviews, since, until)
    logfn(f"  ARS web: {len(roster)} offices with 1st rounds {since:%m/%d}-{until:%m/%d}")
    if not roster:
        raise RuntimeError(f"ARS web lists no office with a 1st round between "
                           f"{since} and {until} -- is the team still logging there?")
    return roster


def newest_day(interviews: List[List[str]]) -> Optional[dt.date]:
    """Latest 'Date 1st Rd' on the web (for the staleness alert)."""
    if not interviews:
        return None
    head = [h.strip() for h in interviews[0]]
    if COL_DATE not in head:
        return None
    c = head.index(COL_DATE)
    days = [_date(r[c]) for r in interviews[1:] if len(r) > c]
    days = [d for d in days if d]
    return max(days) if days else None


def last_goals(old_tab_values: List[List[str]]) -> Dict[str, Optional[float]]:
    """{owner (lowercase): goal} from the newest box of the old tab that has
    one per owner. The web has no goals; the offices kept theirs."""
    from automations.first_to_second_below_mark import source as src
    goals: Dict[str, Optional[float]] = {}
    for wk in src.parse_blocks(old_tab_values):        # newest first
        for o in wk.owners:
            if o.goal is not None:
                goals.setdefault(o.name.strip().lower(), o.goal)
    return goals


def as_weeks(starts: List[dt.date], today: dt.date, labels: List[str],
             old_tab_values: Optional[List[List[str]]] = None, logfn=print):
    """[source.Week] per start (Sunday), each listing the offices with a 1st
    round on the web THAT week, goals borrowed from the old tab. Same shape
    the reports built from 'Interviewers Retention (Interviewer)'."""
    from automations.first_to_second_below_mark import source as src
    goals = last_goals(old_tab_values or [])
    since = min(starts)
    until = max(today, max(starts) + dt.timedelta(days=6))
    from automations.recruiting_report import fill
    sh = fill.open_by_key(WEB_SHEET_ID)
    got = sh.values_batch_get([f"'{OFFICES_TAB}'!A:B", f"'{INTERVIEWS_TAB}'!A:Z"])
    vrs = got.get("valueRanges", [])
    offices = vrs[0].get("values", []) if vrs else []
    interviews = vrs[1].get("values", []) if len(vrs) > 1 else []
    weeks = []
    for s, label in zip(starts, labels):
        r = build(offices, interviews, s, min(s + dt.timedelta(days=6), until))
        weeks.append(src.Week(label=label, header_row=0, owners=[
            src.Owner(name=o, interviewers=ivs, goal=goals.get(o.lower()))
            for o, ivs in r.items()]))
        logfn(f"  ARS web: week {label}: {len(r)} offices")
    if not any(w.owners for w in weeks):
        raise RuntimeError("ARS web lists no office with a 1st round in either week "
                           "-- is the team still logging there?")
    return weeks
