"""New start retention, weeks 1-4 (Raf's Loom 2026-11-29): the counting.

Pure functions over the values of one 'Sales Board WE m.dd' tab of the
Alphalete SALES BOARD 2025 (plus last week's tab, to know who was due).

Week 1 = the 'New Starts/Raf' box under the board: one Roll Call column per
day, Monday..Saturday. A rep 'showed' a day while that cell is not
'Terminated' (Off still counts: still employed). 'Terminated <day>' = the reps
whose cell turns Terminated that day (Alisson marks it the day AFTER the last
day they came).

Weeks 2-4 = the board rows whose Field Status says 2nd / 3rd / 4th Wk. Each
day has an Apps cell (a number, X, or T) and a Roll Call cell (Here, Late,
Off, O-NA, T...).

Who counts (Raf's doc "Tracking New starts Day 1 - Week 5 on Focus report"):
  * Scheduled for Monday, week N = the reps still around at the end of week
    N-1 last week (week 2: the box's Saturday survivors). Following the same
    people week to week is what keeps transfers from other offices out
    (Raf: "12 vs 9"). A transfer = on the board as week N without having
    been ours last week: listed, never counted.
  * Showed up Monday = scheduled, on this week's board, not terminated on
    Monday. Terminated on Monday also covers "X / Off on Monday and Tuesday,
    Terminated Wednesday": their last day was last Saturday.
  * Terminated by EOW = scheduled - around at EOW (someone dropped off the
    board before Monday counts here too, like Raf's hand numbers).
  * Around EOW = not terminated by the last day of the tab.
"""
from __future__ import annotations

import datetime as dt
import difflib
import re
from dataclasses import dataclass, field
from typing import Dict, List, Optional, Tuple

DAYS = ["MONDAY", "TUESDAY", "WEDNESDAY", "THURSDAY", "FRIDAY", "SATURDAY"]
BOX_TITLE = "NEW STARTS"
TERMINATED = "TERMINATED"
ABSENT_MARKS = {"X", "OFF", "O-NA", "ONA", "NOSHOW", "NO SHOW"}
WEEK_N = re.compile(r"^\s*([1-5])(?:st|nd|rd|th)\s+wk\+?\s*$", re.I)
WK_TAG = re.compile(r"\s*\(\s*Wk\s*\d\s*\)\s*$", re.I)


def norm(s) -> str:
    return " ".join(str(s or "").split()).upper()


def base_name(name: str) -> str:
    """'Ana Griffin (Wk 2)' -> 'ANA GRIFFIN': the key to follow a rep."""
    return norm(WK_TAG.sub("", str(name or "")))


def _words(name: str) -> List[str]:
    """Every word of the name, nicknames in ( ) included, letters only."""
    return re.findall(r"[a-z]+", WK_TAG.sub("", str(name or "")).lower().replace("'", ""))


TAGS = {"nc", "bo", "wk"}                  # '(NC)' / '(BO)' tags, never a name


def _plain(name: str) -> List[str]:
    """Words outside the ( ), no 'WK1' tag: 'Keitydrick (KB) Branch WK1' ->
    keitydrick, branch."""
    return [w for w in _words(re.sub(r"\([^)]*\)", " ", str(name or ""))) if w != "wk"]


def same_person(a: str, b: str) -> bool:
    """The board re-spells people week to week: 'Nikki Valentine' =
    'Shuminique (Nikki)Valentine', 'Govany Torres' = 'Geovany Torres',
    'Jean Urbina Finol' = 'Jean Carlos Urbina Finol'. Same last word and
    (another shared word, or a first name one typo away)."""
    if base_name(a) == base_name(b):
        return True
    pa, pb = _plain(a), _plain(b)          # last name = outside ( )
    if pa and "".join(pa) == "".join(pb):  # 'Lezly Delarosa' = 'Lezly De La Rosa'
        return True
    if len(pa) < 2 or len(pb) < 2 or pa[-1] != pb[-1]:
        return False
    if (set(_words(a)) - {pa[-1]}) & (set(_words(b)) - {pb[-1]}) - TAGS:
        return True
    return difflib.SequenceMatcher(None, pa[0], pb[0]).ratio() >= 0.8


def _g(values, r: int, c: int) -> str:
    """1-based cell, '' outside the grid."""
    if 0 < r <= len(values) and 0 < c <= len(values[r - 1]):
        return str(values[r - 1][c - 1])
    return ""


OWNERS = {"rafael hidalgo"}               # Raf sits on his own board


def is_owner(name: str) -> bool:
    return " ".join(_plain(name)) in OWNERS


def _num(s) -> float:
    try:
        return float(str(s).replace(",", ""))
    except ValueError:
        return 0.0


def is_term(cell) -> bool:
    return norm(cell) in ("T", TERMINATED)


# ---------------------------------------------------------------- week 1 --

@dataclass
class Week1:
    names: List[str]                       # every rep in the box
    showed: Dict[str, int]                 # day -> showed
    terminated: Dict[str, int]             # day -> terminated that day
    around: List[str] = field(default_factory=list)   # not terminated Saturday


def _box_titles(values) -> List[Tuple[int, str]]:
    """[(row, title)] of every 'New Starts...' box: 'New Starts/Raf',
    'New Starts - El Paso' (Algemar's office, 2026-11)..."""
    out = []
    for r in range(1, len(values) + 1):
        hit = next((norm(x) for x in values[r - 1][:6] if norm(x).startswith(BOX_TITLE)), "")
        if hit:
            out.append((r, hit))
    return out


def box_layout(values, which: str = "RAF") -> Optional[Tuple[int, int, int, Dict[str, int]]]:
    """(header row, first rep row, last rep row, {day: column}) of the box
    whose title mentions `which` (default Raf's own; the El Paso box below it
    is Algemar's office and stays out unless asked). A box ends where the
    next box starts."""
    titles = _box_titles(values)
    pick = [i for i, (_, t) in enumerate(titles) if which in t]
    if not pick and which == "RAF":       # older tabs: one untitled-owner box
        pick = [i for i, (_, t) in enumerate(titles) if "EL PASO" not in t][:1]
    if not pick:
        return None
    i = pick[0]
    title = titles[i][0]
    end = titles[i + 1][0] - 1 if i + 1 < len(titles) else len(values)
    for r in range(title + 1, min(title + 4, end) + 1):
        cols = {norm(x): k + 1 for k, x in enumerate(values[r - 1]) if norm(x) in DAYS}
        if len(cols) >= 5:
            first = r + 1
            while first <= end and "ROLL CALL" in {norm(x) for x in values[first - 1]}:
                first += 1
            return r, first, end, cols
    return None


def box_name_col(values, header: int) -> int:
    return next((i + 1 for i, x in enumerate(values[header - 1]) if norm(x) == "CLASSROOM"), 3)


def box_names(values, which: str) -> List[str]:
    lay = box_layout(values, which)
    if not lay:
        return []
    nc = box_name_col(values, lay[0])
    return [_g(values, r, nc) for r in range(lay[1], lay[2] + 1)
            if _g(values, r, nc).strip() and norm(_g(values, r, nc)) != "CLASSROOM"]


def count_week1(values) -> Optional[Week1]:
    lay = box_layout(values)
    if not lay:
        return None
    header, first, end, cols = lay
    nc = box_name_col(values, header)
    rows = [r for r in range(first, end + 1) if _g(values, r, nc).strip()
            and norm(_g(values, r, nc)) != "CLASSROOM"]
    days = [d for d in DAYS if d in cols]
    showed = {d: 0 for d in days}
    terminated = {d: 0 for d in days}
    for r in rows:
        prev = False
        for d in days:
            t = is_term(_g(values, r, cols[d]))
            if t and not prev:
                terminated[d] += 1
            if not t:
                showed[d] += 1
            prev = prev or t
    around = [_g(values, r, nc) for r in rows if not is_term(_g(values, r, cols[days[-1]]))]
    return Week1([_g(values, r, nc) for r in rows], showed, terminated, around)


# ------------------------------------------------------------ weeks 2-4 --

@dataclass
class Rep:
    name: str
    week: int                 # 2..5 from Field Status
    term_monday: bool         # never really came this week
    around_eow: bool
    came: bool = True         # at least one day with a real mark (not blank / X / Off)
    in_training: bool = True  # Leadership Status 'In Training' (blank = unknown = yes)
    start: Optional[dt.date] = None
    marks: List[str] = field(default_factory=list)  # per day: T / A / P


@dataclass
class WeekN:
    week: int
    scheduled: int
    showed_monday: int
    terminated_eow: int
    around_eow: int
    around_names: List[str]
    transfers: List[str]      # on the board as week N, not ours last week
    missing: List[str]        # due Monday, not on this week's board


def board_layout(values):
    """(name col, field status col, first row, last row, [(apps, roll call)] Mon..Sat)."""
    from automations.sales_board_fixer import checks as K
    lay = K.layout(values)
    blocks = K.day_blocks(values)
    words = {"MONDAY": "Monday", "TUESDAY": "Tuesday", "WEDNESDAY": "Wednesday",
             "THURSDAY": "Thursday", "FRIDAY": "Friday", "SATURDAY": "Saturday"}
    days = []
    for d in DAYS:
        b = blocks.get(words[d]) or {}
        if "apps" in b:
            days.append((b["apps"], b.get("roll call", 0)))
    return lay.name_col, _banner_col(values, lay.sub_row, "FIELD STATUS"),         lay.sub_row + 1, lay.last, days


def _banner_col(values, upto: int, label: str) -> int:
    for r in range(1, upto + 1):
        c = next((i + 1 for i, x in enumerate(values[r - 1]) if norm(x) == label), 0)
        if c:
            return c
    return 0


def _date(s) -> Optional[dt.date]:
    for f in ("%m/%d/%Y", "%m/%d/%y"):
        try:
            return dt.datetime.strptime(str(s).strip(), f).date()
        except ValueError:
            pass
    return None


def read_reps(values) -> List[Rep]:
    nc, fs, first, last, days = board_layout(values)
    if not fs or not days:
        return []
    from automations.sales_board_fixer import checks as K
    sub = K.layout(values).sub_row
    lead = _banner_col(values, sub, "LEADERSHIP STATUS")
    sd = _banner_col(values, sub, "START DATE")
    out = []
    for r in range(first, last + 1):
        m = WEEK_N.match(_g(values, r, fs))
        name = _g(values, r, nc).strip()
        if not m or not name:
            continue
        marks = []        # per day: 'T', 'A' (absent), 'P' (there / unknown)
        came = False
        for apps, rc in days:
            a, c = norm(_g(values, r, apps)), norm(_g(values, r, rc)) if rc else ""
            if is_term(a) or is_term(c):
                marks.append("T")
            elif a in ABSENT_MARKS or c in ABSENT_MARKS:
                marks.append("A")
            else:
                marks.append("P")
                came = came or bool(c) or _num(a) > 0
        first_t = marks.index("T") if "T" in marks else None
        # T on Monday, or only absences before the first T = gone since Monday
        term_monday = first_t is not None and all(x == "A" for x in marks[:first_t])
        lv = norm(_g(values, r, lead)) if lead else ""
        out.append(Rep(name, int(m.group(1)), term_monday, first_t is None, came,
                       lv in ("", "IN TRAINING"), _date(_g(values, r, sd)) if sd else None, marks))
    return out


def count_week_n(week: int, reps: List[Rep], due: Optional[List[str]]) -> WeekN:
    """due = names around at the end of week-1 last week (None = last week
    unknown: everyone with this Field Status counts, transfers included)."""
    mine = [r for r in reps if r.week == week]
    if due is None:
        counted, transfers, missing = mine, [], []
        scheduled = len(mine)
    else:
        counted = []
        for n0 in due:
            hit = (next((r for r in mine if same_person(r.name, n0)), None)
                   or next((r for r in reps if same_person(r.name, n0)), None))
            if hit and hit not in counted:      # Field Status off by a week: same person
                counted.append(hit)
        # Nicknames: the box says 'Nikki Valentine', the board 'Shuminique
        # Valentine' (WE 8/30). Same last name and nobody else with it on
        # either side = same person.
        def last(n):
            w = _plain(n)
            return w[-1] if len(w) >= 2 else ""
        for n0 in due:
            if any(same_person(r.name, n0) for r in counted) or not last(n0):
                continue
            pool = [r for r in mine if r not in counted and last(r.name) == last(n0)]
            if len(pool) == 1 and sum(1 for x in due if last(x) == last(n0)) == 1:
                counted.append(pool[0])
        transfers = [r.name for r in mine if r not in counted and not is_owner(r.name)]
        missing = [n0 for n0 in due if not any(same_person(r.name, n0) for r in counted)
                   and not any(last(r.name) == last(n0) and last(n0) for r in counted)]
        scheduled = len(due)
    showed = sum(1 for r in counted if not r.term_monday)
    around = [r.name for r in counted if r.around_eow]
    return WeekN(week, scheduled, showed, scheduled - len(around), len(around),
                 around, transfers, missing)


# ------------------------------------------------------- one whole week --

# New starts that were never in the box but count as one (Eve 2026-12-07):
# WE Sunday -> board names. They join week 1 of that WE from their board row
# and are then followed like everyone else.
#   Cole Bollman: LinkedIn hire, started 10/26, never in the box.
#   Raf 2026-12-07 ("jay and any rehires can count as wk1"):
#     Jay Turnage's Spectrum group (came over from Tony's side, WE 11/22);
#     rehires Thomas Childress (OBCL class 9/2025) and Mustafa Al Zaidy
#     (class 4/2026). Masterminds / leaders stay out (Zoria Johnson, Travis
#     Smith, Basil Elhassan): not new starts.
EXTRA_WEEK1: Dict[dt.date, List[str]] = {
    dt.date(2026, 6, 14): ["Thomas Childress"],
    dt.date(2026, 11, 1): ["Cole Bollman"],
    dt.date(2026, 11, 8): ["Mustafa Al Zaidy"],
    dt.date(2026, 11, 22): ["Jay Turnage", "Amarea Johnson", "Aric Dale",
                            "Kaniyah Moore", "Khalil Lofton", "Nick Whitehead"],
}


def add_extras(w1: Optional[Week1], reps: List[Rep], names: List[str]) -> Optional[Week1]:
    """Add board rows to the week-1 numbers as if they sat in the box."""
    if not names:
        return w1
    if w1 is None:
        w1 = Week1([], {d: 0 for d in DAYS}, {d: 0 for d in DAYS}, [])
    days = [d for d in DAYS if d in w1.showed]
    for n0 in names:
        r = next((x for x in reps if same_person(x.name, n0)), None)
        if not r or any(same_person(r.name, x) for x in w1.names):
            continue
        prev = False
        for d, m in zip(days, r.marks):
            t = m == "T"
            if t and not prev:
                w1.terminated[d] += 1
            if not t:
                w1.showed[d] += 1
            prev = prev or t
        w1.names.append(r.name)
        if not prev:
            w1.around.append(r.name)
    return w1


def count_tab(values, last: Optional[Dict[str, object]] = None,
              extras: Optional[List[str]] = None) -> Dict[str, object]:
    """Every number of one WE column. last = count_tab() of the week before
    (None = no tab a week before: count by Field Status alone).

    Raf 12/07: every new start goes through the New Starts box ("I want all
    new people on the New Start Sales Board"). So the cohort is the box,
    followed person by person: week 2 = last week's box survivors, week 3 =
    last week's week-2 survivors, week 4 = last week's week-3 survivors.
    Someone on the board as 2nd/3rd/4th Wk who never came through the box is
    not counted: listed (transfers) so Raf can see the examples. El Paso's
    box (Algemar) is never followed: not Raf's numbers."""
    reps = read_reps(values)
    w1 = add_extras(count_week1(values), reps, extras or [])
    out: Dict[str, object] = {"week1": w1}
    for n in (2, 3, 4):
        if last is None:
            due = None
        elif n == 2:
            prev_w1 = last["week1"]
            due = list(prev_w1.around) if prev_w1 else []
        else:
            due = list(last["wk%d" % (n - 1)].around_names)
        out["wk%d" % n] = count_week_n(n, reps, due)
    return out


def count_weeks(tabs: Dict[dt.date, list]) -> Dict[dt.date, Dict[str, object]]:
    """count_tab() for every WE Sunday, oldest first, each one chained to the
    week before so the same people are followed from the box to week 4."""
    out: Dict[dt.date, Dict[str, object]] = {}
    for s in sorted(tabs):
        out[s] = count_tab(tabs[s], out.get(s - dt.timedelta(days=7)), EXTRA_WEEK1.get(s))
    return out
