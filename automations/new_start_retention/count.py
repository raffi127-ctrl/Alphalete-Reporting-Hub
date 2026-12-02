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
    """Words outside the ( ): 'Nick Whitehead (NC)' -> nick, whitehead."""
    return _words(re.sub(r"\([^)]*\)", " ", str(name or "")))


def same_person(a: str, b: str) -> bool:
    """The board re-spells people week to week: 'Nikki Valentine' =
    'Shuminique (Nikki)Valentine', 'Govany Torres' = 'Geovany Torres',
    'Jean Urbina Finol' = 'Jean Carlos Urbina Finol'. Same last word and
    (another shared word, or a first name one typo away)."""
    if base_name(a) == base_name(b):
        return True
    pa, pb = _plain(a), _plain(b)          # last name = outside ( )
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
                       lv in ("", "IN TRAINING"), _date(_g(values, r, sd)) if sd else None))
    return out


def count_week_n(week: int, reps: List[Rep], due: Optional[List[str]]) -> WeekN:
    """due = names around at the end of week-1 last week (None = last week
    unknown: everyone with this Field Status counts, transfers included)."""
    mine = [r for r in reps if r.week == week]
    if due is None:
        counted, transfers, missing = mine, [], []
        scheduled = len(mine)
    else:
        counted = [r for r in mine if any(same_person(r.name, n) for n in due)]
        transfers = [r.name for r in mine if r not in counted]
        missing = [n for n in due if not any(same_person(r.name, n) for r in counted)]
        scheduled = len(due)
    showed = sum(1 for r in counted if not r.term_monday)
    around = [r.name for r in counted if r.around_eow]
    return WeekN(week, scheduled, showed, scheduled - len(around), len(around),
                 around, transfers, missing)


# ------------------------------------------------------- one whole week --

def real_first_week(r: Rep, prev_monday: Optional[dt.date]) -> bool:
    """A '1st Wk' board row that never was in the box is a new start only if
    'In Training' and started that week. WE 11/22: a Spectrum crew (Entry
    Level, 15 days worked, all start 11/16) and Mason Odonnell (start 10/12,
    50 days) sat on the board as 1st Wk -- not new starts (Eve 2026-12-01)."""
    if not r.in_training:
        return False
    if r.start and prev_monday and not (prev_monday - dt.timedelta(days=1)
                                        <= r.start <= prev_monday + dt.timedelta(days=6)):
        return False
    return True


def count_tab(values, last_week_values=None, sunday: Optional[dt.date] = None) -> Dict[str, object]:
    """Every number of one WE column. last_week_values = the tab a week
    earlier (who was due Monday); None = count by Field Status alone."""
    w1 = count_week1(values)
    reps = read_reps(values)
    prev_w1 = count_week1(last_week_values) if last_week_values else None
    prev_reps = read_reps(last_week_values) if last_week_values else None
    out: Dict[str, object] = {"week1": w1}
    for n in (2, 3, 4):
        if prev_reps is None:
            due = None
        elif n == 2:
            # the box's survivors + the '1st Wk' board rows still around:
            # plenty of new starts go straight onto the board, never the box
            # A '1st Wk' row with no real mark all week (added late, never
            # came) counts only if it is on this week's board as 2nd Wk.
            due = list(prev_w1.around) if prev_w1 else []
            wk2_now = [r.name for r in reps if r.week == 2]
            # El Paso's box is Algemar's office (Eve 2026-12-01): its people
            # stay out of Raf's numbers even once they are on the board.
            el_paso = box_names(last_week_values, "EL PASO") + box_names(values, "EL PASO")
            for r in prev_reps:
                if r.week != 1 or not r.around_eow or is_owner(r.name):
                    continue
                if any(same_person(r.name, n0) for n0 in el_paso):
                    continue
                if any(same_person(r.name, n0) for n0 in due):
                    continue
                if not real_first_week(r, sunday - dt.timedelta(days=13) if sunday else None):
                    continue
                if r.came or any(same_person(r.name, n0) for n0 in wk2_now):
                    due.append(r.name)
        else:
            due = [r.name for r in prev_reps if r.week == n - 1 and r.around_eow]
        out["wk%d" % n] = count_week_n(n, reps, due)
    return out
