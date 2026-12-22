"""Daily Update auditor — pure logic, no Sheets / AppStream calls.

Compares what the admin typed on the owner's Daily Update for one interview
day against what ApplicantStream says about that day's 2nd rounds (the same
pull Raf's Daily Update uses: raf_daily_update.run.harvest).

What it flags, per person:
  * MISSING   — had a 2nd round in AppStream that day, not on the sheet.
  * NO DATE   — on the sheet, but the row's Date cell is blank.
  * NOT IN APPSTREAM — on the sheet for that day, AppStream has no such
    2nd round (often a typo in the name, or the wrong date typed).
  * STATUS    — the sheet's status contradicts AppStream (e.g. sheet says
    NO SHOW, AppStream says they showed and were BOB'd).
  * BOB DATE  — status BOB with no BOB/start date, or a different one.

What it deliberately does NOT flag (noise, not mistakes):
  * Interviewer names — admins type first names / nicknames.
  * Phone/email formatting.
  * A blank status when AppStream has no call result yet either.

Columns are found by header, never by position. Python 3.9-safe.
"""
from __future__ import annotations

import datetime as dt
import re
from dataclasses import dataclass
from typing import Dict, List, Optional, Tuple

from automations.omar_daily_update import layout as OL
from automations.raf_daily_update import layout as RL

REQUIRED = ("date", "first", "last", "status")

MISSING = "missing"
NO_DATE = "no_date"
EXTRA = "not_in_appstream"
STATUS = "status"
BOB_DATE = "bob_date"

KIND_ORDER = (MISSING, NO_DATE, STATUS, BOB_DATE, EXTRA)


@dataclass(frozen=True)
class Finding:
    kind: str
    name: str
    detail: str
    row: int = 0          # 1-based sheet row (0 = not on the sheet)


def resolve(header_row: List[str]) -> Dict[str, int]:
    """{key: 0-based column} from the header row.

    Unlike the writers' resolve(), a blank header does NOT end the table:
    Drew's sheet leaves column A's header blank even though the dates live
    there. The table ends at the MONTHLY TOTALS block instead."""
    out = {}  # type: Dict[str, int]
    for i, raw in enumerate(header_row):
        h = RL._norm(raw)
        if h.startswith("monthly totals"):
            break
        if not h:
            continue
        k = OL._key_for(h)
        if k and k not in out:
            out[k] = i
    if "date" not in out and header_row and not RL._norm(header_row[0]):
        out["date"] = 0
    missing = [k for k in REQUIRED if k not in out]
    if missing:
        raise ValueError("Daily Update header is missing %s: %s"
                         % (missing, header_row[:12]))
    return out


def sheet_rows(grid: List[List[str]], lay: Dict[str, int],
               day: dt.date) -> List[dict]:
    """The day's rows as typed, keyed like resolve(), plus '_row'."""
    out = []
    for n, raw in enumerate(grid[1:], 2):
        raw = list(raw) + [""] * 30
        if RL.parse_sheet_date(raw[lay["date"]], day.year) != day:
            continue
        r = {k: str(raw[i]).strip() for k, i in lay.items()}
        r["_row"] = n
        if r["first"] or r["last"]:
            out.append(r)
    return out


def rows_near(grid: List[List[str]], lay: Dict[str, int], day: dt.date,
              days: int = 7) -> List[dict]:
    """Rows typed under OTHER dates within `days` of `day`. A person BOB'd
    on the 8th but interviewed on the 7th sits on the 7th (Casey Greco,
    Drew 12/8) — that is right, not missing."""
    out = []
    for n, raw in enumerate(grid[1:], 2):
        raw = list(raw) + [""] * 30
        d = RL.parse_sheet_date(raw[lay["date"]], day.year)
        if not d or d == day or abs((d - day).days) > days:
            continue
        r = {k: str(raw[i]).strip() for k, i in lay.items()}
        r["_row"], r["_day"] = n, d
        if r["first"] or r["last"]:
            out.append(r)
    return out


def rows_undated(grid: List[List[str]], lay: Dict[str, int]) -> List[dict]:
    """People typed with a BLANK Date cell. They belong to no day, so they
    looked missing from the sheet (Vincent 12/18, Eve 2026-12-22)."""
    out = []
    for n, raw in enumerate(grid[1:], 2):
        raw = list(raw) + [""] * 30
        if str(raw[lay["date"]]).strip():
            continue
        r = {k: str(raw[i]).strip() for k, i in lay.items()}
        r["_row"] = n
        if r["first"] and r["last"]:
            out.append(r)
    return out


def _name(r: dict) -> str:
    return " ".join(("%s %s" % (r.get("first", ""), r.get("last", ""))).split())


def _key(r: dict) -> str:
    return RL._norm(_name(r))


def _initial_last(r: dict) -> Tuple[str, str]:
    f = RL._norm(r.get("first", ""))
    return (f[:1], RL._norm(r.get("last", "")))


def match(expected: List[dict], typed: List[dict]
          ) -> Tuple[List[Tuple[dict, dict]], List[dict], List[dict]]:
    """Pair AppStream rows with sheet rows: exact name, then same phone,
    then first initial + last name. Returns (pairs, only_appstream,
    only_sheet)."""
    left, right = list(expected), list(typed)
    pairs = []  # type: List[Tuple[dict, dict]]

    def take(same):
        for e in list(left):
            for t in right:
                if same(e, t):
                    pairs.append((e, t))
                    left.remove(e)
                    right.remove(t)
                    break

    for same in SAME:
        take(same)
    return pairs, left, right


def _same_name(e: dict, t: dict) -> bool:
    return bool(_key(e)) and _key(e) == _key(t)


def _same_phone(e: dict, t: dict) -> bool:
    p = RL.phone(e.get("phone"))
    return len(p) >= 10 and p == RL.phone(t.get("phone"))


def _same_initial_last(e: dict, t: dict) -> bool:
    return bool(_initial_last(e)[1]) and _initial_last(e) == _initial_last(t)


# Strongest first: exact name, then phone, then first initial + last name.
SAME = (_same_name, _same_phone, _same_initial_last)


def _status_label(s: str) -> str:
    return s or "(blank)"


def _md(s: str) -> str:
    """'12/14/26' / '12/14' / ' Monday 12/14' -> '12/14' ('' if none)."""
    m = re.search(r"(\d{1,2})/(\d{1,2})", str(s or ""))
    return "%d/%d" % (int(m.group(1)), int(m.group(2))) if m else ""


def check_pair(e: dict, t: dict) -> List[Finding]:
    """One person on both sides -> what's wrong with the sheet row."""
    out = []
    name, row = _name(t) or _name(e), t.get("_row", 0)
    want = e["status"]                                   # AppStream's
    typed_raw = t.get("status", "")
    typed = RL.ORDER[RL.status_rank(typed_raw)] if typed_raw.strip() \
        else RL.TO_CALL
    if want == RL.TO_CALL:
        # Showed + offered, no call result in AppStream yet: only a status
        # that denies the show/offer is wrong.
        if typed in (RL.NO_SHOW, RL.LEADER_NO):
            out.append(Finding(STATUS, name,
                               "sheet says %s, AppStream says they showed "
                               "and were offered" % typed, row))
    elif typed != want:
        out.append(Finding(STATUS, name, "sheet says %s, AppStream says %s"
                           % (_status_label(typed_raw.strip()), want), row))
    if want == RL.BOB and typed == RL.BOB and "bob_date" in t:
        have, should = _md(t.get("bob_date")), _md(e.get("bob_date"))
        if not have:
            out.append(Finding(BOB_DATE, name, "BOB with no BOB date%s"
                               % (" (AppStream: %s)" % should if should
                                  else ""), row))
        elif should and have != should:
            out.append(Finding(BOB_DATE, name, "BOB date %s, AppStream says %s"
                               % (have, should), row))
    return out


def audit(expected: List[dict], typed: List[dict],
          nearby: Optional[List[dict]] = None,
          logs_no_shows: bool = True,
          undated: Optional[List[dict]] = None) -> List[Finding]:
    """expected = RL.build_rows(harvest(...)); typed = sheet_rows(...);
    nearby = rows_near(...) — rows typed under the days around it.
    logs_no_shows=False: the office only types people who showed.
    undated = rows_undated(...) — rows with no date, matched by full name or
    phone only (they can be from any week)."""
    pairs, only_app, only_sheet = match(expected, typed)
    out = []  # type: List[Finding]
    for e in only_app:
        if e["status"] == RL.NO_SHOW and not logs_no_shows:
            continue
        if any(same(e, t) for t in (nearby or []) for same in SAME):
            continue
        no_date = [t for same in (_same_name, _same_phone)
                   for t in (undated or []) if same(e, t)]
        if no_date:
            out.append(Finding(NO_DATE, _name(e),
                               "on the sheet, but the date is blank",
                               no_date[0]["_row"]))
            continue
        st = e["status"]
        what = ("moved to BOB in AppStream" if st == RL.BOB else
                "%s in AppStream" % st if st else
                "showed and was offered in AppStream, call pending")
        out.append(Finding(MISSING, _name(e), what))
    for e, t in pairs:
        out.extend(check_pair(e, t))
    for t in only_sheet:
        out.append(Finding(EXTRA, _name(t),
                           "on the sheet, but AppStream has no 2nd round for "
                           "them that day (name typo or wrong date?)",
                           t.get("_row", 0)))
    out.sort(key=lambda f: (KIND_ORDER.index(f.kind), f.row, f.name))
    return out


def unmatched_no_shows(findings: List[Finding],
                       typed: List[dict]) -> List[dict]:
    """Sheet rows typed NO SHOW that AppStream has no 2nd round for that day.
    Only these can be a reschedule (see drop_rescheduled)."""
    rows = {f.row for f in findings if f.kind == EXTRA}
    return [t for t in typed if t.get("_row", 0) in rows
            and t.get("status", "").strip()
            and RL.ORDER[RL.status_rank(t["status"])] == RL.NO_SHOW]


def drop_rescheduled(findings: List[Finding], typed: List[dict],
                     later: List[dict]) -> List[Finding]:
    """A no-show who gets rescheduled MOVES to the new day in AppStream, so
    the first day looks empty while the sheet's NO SHOW is right (Serita about
    Darlene Vidal, Vincent: no-show 12/15, again on 12/16). `later` = people
    on the 2nd-round rosters of the days after. Any other status typed on the
    wrong day is still a mistake."""
    ok = {t["_row"] for t in unmatched_no_shows(findings, typed)
          if any(same(e, t) for e in later for same in SAME)}
    return [f for f in findings if not (f.kind == EXTRA and f.row in ok)]


# Eve 2026-12-10: "no entiendo cómo leerlo" -> short, one line per person,
# no AppStream-vs-sheet counts (Drew only types who showed, so 22 vs 12
# looked like 10 missing).
TITLES = {  # (one, many)
    MISSING: ("1 person is missing from the sheet:",
              "%d people are missing from the sheet:"),
    NO_DATE: ("1 person is on the sheet without a date:",
              "%d people are on the sheet without a date:"),
    STATUS: ("1 row has a different status than AppStream:",
             "%d rows have a different status than AppStream:"),
    BOB_DATE: ("1 row has the wrong BOB date:",
               "%d rows have the wrong BOB date:"),
    EXTRA: ("1 person is on the sheet but not in AppStream:",
            "%d people are on the sheet but not in AppStream:"),
}


def report(owner: str, day: dt.date, n_app: int, n_sheet: int,
           findings: List[Finding]) -> str:
    """Plain, short English for the admin (n_app/n_sheet kept for callers)."""
    head = "*%s — Daily Update %s/%s*" % (owner, day.month, day.day)
    if not findings:
        return "%s\n✅ All good — the sheet matches AppStream." % head
    lines = [head]
    for kind in KIND_ORDER:
        group = [f for f in findings if f.kind == kind]
        if not group:
            continue
        one, many = TITLES[kind]
        lines.append(one if len(group) == 1 else many % len(group))
        for f in group:
            where = " (row %d)" % f.row if f.row else ""
            lines.append("• %s%s — %s" % (f.name, where, f.detail))
        lines.append("")
    only_missing = all(f.kind == MISSING for f in findings)
    lines.append("Please %s the Daily Update tab. If AppStream is wrong, "
                 "reply here." % ("add them to" if only_missing
                                  else "fix these on"))
    return "\n".join(lines)
