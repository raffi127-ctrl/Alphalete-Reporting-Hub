"""Org Active Headcount — the DAILY run on the 'Org Active Headcount' tab.

Eve, 2026-09-13: "armá la corrida diaria automática ... mayormente necesitás los
datos de los trackers que posteás en la mañana", and "el roleo de esta tabla se
hace los martes también y se carga ese mismo día la info del lunes nuevo ...
igual que los otros reportes con estructura parecida" (ORG Sales Board, Country
Sales Board, All Campaigns Units).

ONE RUN, EVERY DAY, TWO STEPS — the same shape as those boards:
  1. ROLL, only when the tab's week is behind the reporting week (that first
     happens on TUESDAY: `org_sales_board.week` keeps Monday on the week that
     just closed). Their roll code cannot be pointed here — it looks for labels
     this tab renamed and would overwrite Eve's same-day delta formulas — so the
     same steps are re-done here, found by label:
       snapshot -> ongoing WE columns shift -> daily K/L freeze -> delta box
       'Last week' <- this week -> clear days + new day numbers -> insert the
       new 'WE M.D' history row -> re-point the summary's Last Week / 4 Week AVG.
  2. FILL every completed day of the reporting week whose cells are still empty
     (normally yesterday; on Tuesday, Monday).

WHERE EACH DAY'S NUMBER COMES FROM (a tracker posted on day D shows D-1):
  - Fiber / NDS / B2B / BOX: the Country Tracker PNGs of the NEXT day's thread,
    column Rep Count ('Total Rep Count' on BOX, joined to its owner by
    ELE+Gas = Grand Total). Fiber and B2B are read two ways; they must agree,
    or the one that fits yesterday's number wins, or the day is '-'.
    An ICD missing from an image that WAS read takes its LAST number, like a
    day that could not be read (Eve 2026-11-08: "si ese owner no aparece en el
    tracker o no se puede tomar el numero correcto mas actual, tomar el ultimo
    disponible"). It used to be 0 on every board but BOX.
  - An ICD in DUAL: the sum of its boards ('-' if either is '-'). Carlos
    Hidalgo was B2B + BOX until he switched to NDS (Megan 2026-11-08); he now
    reads off his 'Campaign' cell like everyone else.
  - Rafael Hidalgo sells AT&T and Spectrum: one row, both campaigns, nobody
    counted twice (spectrum_heads, Eve 2026-12-13).
  - Retail NL: SARA Plus, distinct reps Monday..day (the Monday focus report's
    own count, retail_daily). Not in SARA = 0.
  - Retail JE: 'Productive Rep Count' of the reporting week — it only knows
    "through yesterday", so it is written only for yesterday; an older empty
    JE day is '-'.

RULES THAT SHAPE THE WRITE (Eve 2026-09-13):
  - a day that could not be collected CARRIES the ICD's last number (Eve
    2026-09-24: "si no encuentra en el tracker tiene que llenar con el mismo
    último valor disponible") — the day before, or LAST WEEK'S on a Monday.
    '-' is left only when there is no earlier number at all, never a 0 that
    looks real. A source that simply has not posted yet leaves the cell EMPTY
    (a later run fills it) — '-' is only for "tried and could not".
  - only empty cells are written; nothing a person typed is overwritten.
  - the delta box keeps a BLANK (not '-') for a missing last-week day, because
    '-' would move its %.

A BOARD TABLEAU HELD PAST THE MORNING (Eve 2026-10-13, NDS: 12 owners at 0):
  when a catch-up / settle pass of the trackers finally posts it, that run
  queues `rerun org_active_headcount_daily --late` here, so the day fills the
  same morning instead of the next one, and the review link is rebuilt in place.

A SOURCE THAT HAS NOT POSTED BY THE MORNING RUN (Eve 2026-10-13: "como regla
podemos poner que se completen con los numeros del dia anterior"):
  its ICDs take the PREVIOUS DAY'S number instead of an empty cell the boxes read
  as 0 -- on a Monday that is last Sunday's, the 'LAST WEEK'S TOTALS' column (Eve
  chose it over leaving Monday empty, knowing it runs high). Each such cell gets a
  'STAND-IN' note naming the source; when that source posts, the --late re-fill
  replaces the number and drops the note. A cell somebody retyped is left alone.
  Every source, not only the trackers: Mon 10/19 the Retail NL owners (SARA)
  stayed empty and the JE owners went '-' (Eve 2026-10-20: "nunca puede quedar
  vacío"). An owner a source does not list carries the same way, with no note.

    python -m automations.org_active_headcount.daily            # dry run
    python -m automations.org_active_headcount.daily --apply
Python 3.9-safe (Lucy runtime).
"""
from __future__ import annotations

import argparse
import calendar
import datetime as dt
import re
import sys
from pathlib import Path
from typing import Dict, List, Optional, Tuple

try:
    sys.stdout.reconfigure(encoding="utf-8")
    sys.stderr.reconfigure(encoding="utf-8")
except Exception:                                                  # noqa: BLE001
    pass

SHEET_ID = "1IpDs2BGLByiJCMZ7tAAMFanYVn5DEDVxCYqPGz8Wu6E"
# The production tab — built as 'Org Active Headcount Test 2' and renamed
# 'Org Active Headcount' by Eve on 2026-09-13 (the old 'Org Active Headcount
# Board', gid 1937067034, is hidden). Opened by GID so the next rename cannot
# silently point the run at nothing; the name is only the fallback + log label.
# 2026-09-27 (Eve, Rafael approved): the App Avg copy of the tab, built as
# 'Copy of Org Active Headcount TEST', took over as production under this same
# name; the old one (gid 1529537631) was renamed to be deleted.
TAB = "Org Active Headcount"
TAB_GID = 2128728532
# A duplicate of the live tab, for trying a change before it touches the real
# one (Eve 2026-09-20, the J/K/L redesign). Opened BY NAME: it is made by hand
# with 'Duplicate', so its gid is different on every copy. It does not exist
# unless somebody duplicated the tab under exactly this name.
SANDBOX_TAB = "Org Active Headcount SANDBOX"
BACKUP_TAB = "backup_pre_rollover_headcount"


def open_tab(sandbox: bool = False):
    from automations.recruiting_report.fill import open_by_key
    sh = open_by_key(SHEET_ID)
    if sandbox:
        try:
            return next(w for w in sh.worksheets() if w.title.strip() == SANDBOX_TAB)
        except StopIteration:
            raise SystemExit(f"no hay tab {SANDBOX_TAB!r} — duplicá {TAB!r} con ese nombre")
    try:
        return sh.get_worksheet_by_id(TAB_GID)
    except Exception:                                              # noqa: BLE001
        return next(w for w in sh.worksheets() if w.title.strip() == TAB)
APP_AVG = "app avg"
RECORD = "record"
DAYS = ["monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday"]
WE_LONG = re.compile(r"^WE\s+(\d{2})\.(\d{2})$", re.I)
WE_ANY = re.compile(r"^WE\s+(\d{1,2})\.(\d{1,2})$", re.I)

# daily block 'Campaign' value -> source
CAMPAIGN_SOURCE = {"fiber": "att_country", "nds": "nds", "b2b": "b2b_att_country",
                   "box": "b2b_box", "je": "je", "retail nl": "retail",
                   "verizon": "vzw"}
# ICDs that run on TWO campaigns and are ONE row on the daily block. Matched by
# NAME, so it beats the row's 'Campaign' cell — an owner who changes campaign
# must come OUT of here, or he keeps reading boards he is no longer on. Carlos
# Hidalgo was B2B + BOX until he switched to NDS: wk of 11/02 he was on neither
# image, so every day carried a flat 5 while the NDS tracker read 4..14
# (Megan 2026-11-08). Empty now; kept for the next two-campaign owner.
DUAL: Dict[str, Tuple[str, ...]] = {}


# ------------------------------------------------------------------ layout --

def _c(g, r, k) -> str:
    if r < 1 or r > len(g):
        return ""
    row = g[r - 1]
    return str(row[k - 1]).strip() if 0 < k <= len(row) else ""


def _num(s):
    t = str(s).replace(",", "").strip()
    return int(float(t)) if re.fullmatch(r"-?\d+(\.\d+)?", t) else None


def A(k: int) -> str:
    s = ""
    while k > 0:
        k, r = divmod(k - 1, 26)
        s = chr(65 + r) + s
    return s


def _last_number(vals) -> str:
    """The last of these cells that actually holds a number — the week's figure
    when the days after it have not happened (or came in as '-')."""
    for v in reversed(list(vals)):
        if _num(v) is not None:
            return str(v).strip()
    return ""


def carried(g, dl: dict, r: int, day_idx: int) -> Optional[int]:
    """The number an ICD's row carries INTO day `day_idx` (0 = Monday): the last
    earlier day of the week with a number, else last Sunday's (the hidden
    'LAST WEEK'S TOTALS' column), else None.

    Eve 2026-09-24: Brandon Stallkamp read 3 on Monday and '-' on Tuesday, and
    the '-' pulled his week down to nothing. A tracker that misses someone for a
    day is not a headcount of zero or of unknown — he still has his 3.

    MONDAY TAKES LAST SUNDAY'S (Eve 2026-10-20, again): Mon 10/19 the JE owners
    went '-' and the Retail NL owners stayed empty, and the boxes read them as
    0. "Nunca puede quedar vacío ... es la cantidad de gente que tiene
    trabajando." From 10/7 to 10/20 Monday never carried, because Mon 10/5 a
    Fiber TIE had carried last week's (Kash 23 / Rashad 25 vs the tracker's
    10 / 8). A tie now writes the tracker's own number (pick_tracker), so only
    an owner the source really does not have reaches this carry."""
    for k in reversed(dl["days"][:day_idx]):
        v = _num(_c(g, r, k))
        if v is not None:
            return v
    return _num(_c(g, r, dl["lastw"])) if dl.get("lastw") else None


def campaign_by_name(g) -> Dict[str, str]:
    """{icd: campaign} read off the 'Campaign' helper column, WHEREVER it sits.

    It used to be one column right of the daily block's week totals, and
    `find_daily` took it by that position. Eve moved it out to the delta box on
    2026-09-20 while tidying the tab — and every ICD silently lost the tracker
    it reads: `plan_day` went from 33 cells a day to 1, because only Carlos
    Hidalgo is matched by NAME (he is in DUAL). The run still exits 0, so
    nothing would have said the tab had stopped filling.

    Looked up by its own header, one block of names at a time, so moving the
    column again is a non-event."""
    for r in range(1, len(g) + 1):
        for k in range(1, len(g[r - 1]) + 1):
            if _c(g, r, k).lower() != "campaign":
                continue
            out: Dict[str, str] = {}
            rr = r + 1
            while rr <= len(g) and not _c(g, rr, 2):
                rr += 1
            while rr <= len(g) and _c(g, rr, 2):
                if _c(g, rr, k):
                    out.setdefault(_c(g, rr, 2).lower(), _c(g, rr, k).lower())
                rr += 1
            if out:
                return out
    return {}


def find_daily(g) -> dict:
    """The per-day block, found BY SHAPE: the row carrying all seven day names
    whose roster is closed by a col-A 'Totals' row.

    It used to anchor on the 'RUNNING WEEK TOTALS' header. Eve painted that
    column — and LAST WEEK'S / PREVIOUS WEEK'S — black on black on 2026-09-20 so
    the numbers stay in the tab without showing; a cell that reads as empty is a
    cell somebody eventually clears, and that would have taken the whole block
    with it. The col-A title is no anchor either: it has already been renamed
    twice ('All Units' -> 'All Campaigns HC'). The day names and the 'Totals'
    row are the two things that cannot go without the block itself going.

    The three blocks above and below also carry seven day names — the Headcount
    Summary, 'Current vs Prior Weeks' and the delta box — and are rejected
    because none of them is closed by a col-A 'Totals' row."""
    last_err: Optional[Exception] = None
    for hdr in range(1, len(g) + 1):
        cols: Dict[str, int] = {}
        for k in range(1, len(g[hdr - 1]) + 1):
            cols.setdefault(_c(g, hdr, k).lower(), k)
        if not all(d in cols for d in DAYS):
            continue
        try:
            return _daily_block(g, hdr, cols, campaign_by_name(g))
        except ValueError as e:
            last_err = e
    raise ValueError(f"daily block: no day-header row closed by a 'Totals' row "
                     f"({last_err})")


def _daily_block(g, hdr: int, cols: Dict[str, int],
                 camp_map: Optional[Dict[str, str]] = None) -> dict:
    def opt(prefix: str) -> Optional[int]:
        return next((k for l, k in cols.items() if l.startswith(prefix)), None)
    out = {"hdr": hdr, "daynum": hdr + 1,
           "days": [cols[d] for d in DAYS],
           # OPTIONAL: present on the live tab (hidden behind black-on-black
           # text, still read here), None if they are ever really taken off.
           "run": opt("running week"),
           "lastw": opt("last week"),
           "prevw": opt("previous week"),
           "camp": cols.get("campaign")}
    # APP AVG (Rafael 2026-09-27): each day may carry an 'App Avg' column right
    # after it. None per day on a tab without them, so every caller reads both.
    out["avg"] = [k + 1 if _c(g, hdr, k + 1).lower() == APP_AVG else None
                  for k in out["days"]]
    r = hdr + 1
    while r <= len(g) and not _c(g, r, 2):
        r += 1
    rows = []
    while r <= len(g) and _c(g, r, 2) and _c(g, r, 1).lower() != "totals":
        name = _c(g, r, 2)
        camp = _c(g, r, out["camp"]).lower() if out["camp"] else ""
        rows.append((r, name, camp or (camp_map or {}).get(name.lower(), "")))
        r += 1
    if _c(g, r, 1).lower() != "totals":
        raise ValueError(f"daily block: no 'Totals' row after the ICDs (row {r})")
    out["rows"], out["totals"] = rows, r
    return out


def find_stack(g, totals_row: int) -> List[int]:
    out, r = [], totals_row + 1
    while r <= len(g) and WE_ANY.match(_c(g, r, 1)):
        out.append(r)
        r += 1
    return out


def find_delta(g) -> dict:
    """The delta box, by its col-A title plus the 'This week' sub-header under
    it. The col-C cell used to be the anchor ('Total for week'); Eve turned it
    into a live 'by <last day filled>' caption on 2026-09-20, and an exact-match
    anchor on a cell whose whole job is to change its text is a trap — it took
    the Tuesday roll down with a bare StopIteration."""
    dh = next(r for r in range(1, len(g))
              if "ongoing headcount" in _c(g, r, 1).lower()
              and any(_c(g, r + 1, k).lower() == "this week"
                      for k in range(1, len(g[r]) + 1)))
    sub = dh + 1
    this_c, last_c = [], []
    for d in DAYS:
        k = next(k for k in range(1, len(g[dh - 1]) + 1) if _c(g, dh, k).lower() == d)
        if not (_c(g, sub, k).lower() == "this week" and _c(g, sub, k + 1).lower() == "last week"):
            raise ValueError(f"delta box: '{d}' is not This week / Last week")
        this_c.append(k)
        last_c.append(k + 1)
    r, rows = sub + 1, []
    while r <= len(g) and _c(g, r, 2):
        rows.append((r, _c(g, r, 2)))
        r += 1
    # The WEEK triplet is the first 'This week' of the sub-header row. It used
    # to be taken as Monday's column minus 3; the App Avg triplet (Rafael
    # 2026-09-27) now sits between the two.
    week = next(k for k in range(1, this_c[0])
                if _c(g, sub, k).lower() in ("this week", "total this week"))
    avg = next((k for k in range(week + 1, this_c[0])
                if _c(g, dh, k).lower() == APP_AVG and _c(g, sub, k).lower() == "this week"), None)
    # 'Record / Headcount' (Rafael 2026-10-05), between the week triplet and
    # Monday. Optional: a tab without it simply has no record to fill.
    record = next((k for k in range(week + 1, this_c[0])
                   if _c(g, dh, k).lower() == RECORD), None)
    return {"hdr": dh, "sub": sub, "this": this_c, "last": last_c, "rows": rows,
            "totals": r, "week": week, "avg": avg, "record": record}


def find_ongoing(g) -> dict:
    hdr = next(r for r in range(1, len(g) + 1)
               if "ongoing headcount" in _c(g, r, 1).lower() and WE_LONG.match(_c(g, r, 3)))
    wcols, avgs, k = [], [], 3
    while WE_LONG.match(_c(g, hdr, k)):
        wcols.append((k, _c(g, hdr, k)))
        a = k + 1 if _c(g, hdr, k + 1).lower() == APP_AVG else None
        avgs.append(a)
        k += 2 if a else 1
    r = hdr + 1
    while r <= len(g) and not _c(g, r, 2):
        r += 1
    rows = []
    while r <= len(g) and _c(g, r, 2):
        rows.append(r)
        r += 1
    if _c(g, r, 1).lower() != "totals":
        raise ValueError(f"ongoing block: no 'TOTALS' row after the ICDs (row {r})")
    return {"hdr": hdr, "wcols": wcols, "avg": avgs, "rows": rows, "totals": r}


def find_summary(g, below: int) -> dict:
    labels = {" ".join(_c(g, r, 2).lower().split()): r for r in range(1, below)}
    hdr = next(r for k, r in labels.items() if k.startswith("all campaigns"))
    hk = {_c(g, hdr, k).lower(): k for k in range(3, 12)}
    return {"days": [hk[d] for d in DAYS],
            "last": next(r for k, r in labels.items() if k.startswith("hc (last week")),
            "avg": next(r for k, r in labels.items() if k.startswith("hc ( 4 week") or k.startswith("hc (4 week"))}


def board_sunday(g, today: dt.date) -> dt.date:
    og = find_ongoing(g)
    m = WE_LONG.match(og["wcols"][0][1])
    # THE YEAR IS THE ONE THAT PUTS IT NEAREST TODAY. The header has no year,
    # and assuming this one read 'WE 01.03' on 12/29/2026 as January 2026: the
    # tab looked 52 weeks behind and every run rolled it one more week -- seven
    # made-up weeks before anybody looked (2026-12-29).
    mo, da = int(m.group(1)), int(m.group(2))
    return min((dt.date(y, mo, da) for y in (today.year - 1, today.year, today.year + 1)
                if not (mo == 2 and da == 29) or calendar.isleap(y)),
               key=lambda d: abs((d - today).days))


# Rolling clears a week of numbers, so it is never the way to catch up on a
# long gap: past this the header was misread, or a person has to look.
MAX_WEEKS_BEHIND = 5

# While this file exists the live tab is not written and its email not built.
PAUSE_FILE = Path(__file__).with_name("PAUSED")


def paused_reason() -> str:
    """Why the live tab is on hold, or '' when it is not."""
    try:
        return PAUSE_FILE.read_text(encoding="utf-8").strip() or "paused"
    except OSError:
        return ""


# ------------------------------------------------------------------- roll --

def plan_roll(V, F, closed: dt.date, new_sunday: dt.date) -> dict:
    """Everything the Tuesday roll writes, computed from the PRE-roll grid.
    Pure — no I/O. Returns {'values': [(a1, v)], 'clear': [range],
    'stack_top': row, 'stack_values': [...], 'last_col': col, 'summary': {...}}."""
    values: List[Tuple[str, object]] = []
    # 1 ongoing WE columns: shift C..last -> D..last+1 (ICD rows), new header in C
    og = find_ongoing(V)
    wc = og["wcols"]
    # With App Avg columns every week is a PAIR, so the history moves two over.
    pairs = bool(og["avg"]) and all(og["avg"])
    step = 2 if pairs else 1
    values.append((f"{A(wc[0][0])}{og['hdr']}", f"WE {new_sunday.month:02d}.{new_sunday.day:02d}"))
    for i, (col, label) in enumerate(wc):
        values.append((f"{A(col + step)}{og['hdr']}", label))
        if pairs:
            values.append((f"{A(og['avg'][i] + step)}{og['hdr']}", "App Avg"))
    for r in og["rows"]:
        for i in reversed(range(len(wc))):
            values.append((f"{A(wc[i][0] + step)}{r}", _c(V, r, wc[i][0])))
            if pairs:
                values.append((f"{A(og['avg'][i] + step)}{r}", _c(V, r, og["avg"][i])))
    if pairs:
        # the averages' TOTALS are values, not a =SUM: they move with their week
        for i in reversed(range(len(wc))):
            values.append((f"{A(og['avg'][i] + step)}{og['totals']}",
                           _c(V, og["totals"], og["avg"][i])))
    new_last = wc[-1][0] + step
    first, last = og["rows"][0], og["rows"][-1]
    if not _c(F, og["totals"], new_last):
        values.append((f"{A(new_last)}{og['totals']}", f"=SUM({A(new_last)}{first}:{A(new_last)}{last})"))
    # 2 daily K/L freeze: L <- K, K <- J (ICD rows + Totals row). Skipped if the
    # columns are ever taken off the tab — step 1 above is what actually saves
    # the closed week, into the Ongoing block's new WE column.
    dl = find_daily(V)
    if dl["run"] and dl["lastw"] and dl["prevw"]:
        for r in [x[0] for x in dl["rows"]] + [dl["totals"]]:
            values.append((f"{A(dl['prevw'])}{r}", _c(V, r, dl["lastw"])))
            values.append((f"{A(dl['lastw'])}{r}", _c(V, r, dl["run"])))
    # 3 delta box 'Last week' <- this week's daily values. A day that is not a
    # number carries the row's last one (Eve 2026-09-24: Carlos Hidalgo and
    # Brandon Stallkamp had '-' on Tue 9/15, so 'by Tuesday 9/22' showed them
    # with NO last week at all). Blank only when there is no number to carry.
    dx = find_delta(V)
    by_name = {name.lower(): r for r, name, _ in dl["rows"]}
    for r, name in dx["rows"]:
        src = by_name.get(name.lower())
        for i, k in enumerate(dx["last"]):
            v = _num(_c(V, src, dl["days"][i])) if src else None
            if src and v is None:
                v = carried(V, dl, src, i)
            values.append((f"{A(k)}{r}", "" if v is None else v))
    for k in dx["last"]:
        if not _c(F, dx["totals"], k).upper().startswith("=SUM"):
            values.append((f"{A(k)}{dx['totals']}",
                           f"=SUM({A(k)}{dx['rows'][0][0]}:{A(k)}{dx['rows'][-1][0]})"))
    # 4 the closed week's daily totals, read BEFORE the clear. The trailing
    # figure comes out of RUNNING WEEK TOTALS; without that column the history
    # row ends on Sunday, because the week's final is also in the Ongoing
    # block's TOTALS row under that same week (WE 9.13 -> 548 in both).
    # Laid out BY COLUMN from C: each day's total, that day's total App Avg
    # next to it when the tab has one (Eve 2026-09-27: the history keeps the
    # daily total average from now on), then RUNNING WEEK.
    at = {k: _c(V, dl["totals"], k) for k in dl["days"]}
    for a in dl["avg"]:
        if a:
            at[a] = _c(V, dl["totals"], a)
    if dl["run"]:
        at[dl["run"]] = _c(V, dl["totals"], dl["run"])
    stack_values = [at.get(k, "") for k in range(3, max(at) + 1)]
    # 5 clear the days (and their App Avg) + the new week's day numbers
    right = max([dl["days"][-1]] + [a for a in dl["avg"] if a])
    clear = [f"{A(dl['days'][0])}{dl['rows'][0][0]}:{A(right)}{dl['rows'][-1][0]}"]
    monday = new_sunday - dt.timedelta(days=6)
    for i, k in enumerate(dl["days"]):
        values.append((f"{A(k)}{dl['daynum']}", (monday + dt.timedelta(days=i)).day))
        if dl["avg"][i]:
            values.append((f"{A(dl['avg'][i])}{dl['daynum']}", (monday + dt.timedelta(days=i)).day))
    stack = find_stack(V, dl["totals"])
    return {"values": values, "clear": clear,
            "stack_top": stack[0] if stack else dl["totals"] + 1,
            "stack_label": f"WE {closed.month}.{closed.day}",
            "stack_values": stack_values,
            "last_col": dl["run"] or dl["days"][-1],
            "summary": find_summary(V, dl["hdr"]),
            "daily_days": dl["days"],
            # the new last Ongoing pair takes the format of the pair before it
            "og_new": ((og["hdr"], og["totals"], new_last + step - 1, step) if pairs else None),
            "stack_already": bool(stack) and _c(V, stack[0], 1) == f"WE {closed.month}.{closed.day}"}


def apply_roll(ws, V, F, closed, new_sunday, logfn=print) -> None:
    from automations.recruiting_report.fill import _retry
    from automations.org_sales_board.rollover import we_row_format_requests
    p = plan_roll(V, F, closed, new_sunday)
    sh = ws.spreadsheet
    # 0 snapshot — must succeed before any write
    try:
        bws = sh.worksheet(BACKUP_TAB)
    except Exception:                                              # noqa: BLE001
        bws = sh.add_worksheet(title=BACKUP_TAB, rows=len(V) + 5, cols=40)
    width = max(len(r) for r in V)
    bws.resize(rows=len(V) + 5, cols=max(width, 1))
    _retry(bws.update, range_name="A1", values=[r + [""] * (width - len(r)) for r in V],
           value_input_option="RAW")
    logfn(f"  roll 0/5 snapshot -> {BACKUP_TAB!r}")
    # Each owner's closing Mon..Sun, kept for the per-org averages (org_history;
    # Rafael 2026-10-25). Before the clear, which is what erases it. A failure
    # does not stop the roll: the snapshot above still holds the week until
    # next Tuesday, and the log names the one command that recovers it.
    try:
        from automations.org_active_headcount import org_history
        org_history.save_week(sh, V, closed, sandbox=ws.title.strip() == SANDBOX_TAB,
                              logfn=logfn)
    except Exception as e:                                         # noqa: BLE001
        logfn(f"  ⚠ owner history NOT saved for WE {closed:%m/%d} "
              f"({type(e).__name__}: {e}). Recover before next Tuesday: "
              "python -m automations.org_active_headcount.org_history --from-backup --apply")
    _retry(ws.batch_update, [{"range": a, "values": [[v]]} for a, v in p["values"]],
           value_input_option="USER_ENTERED")
    logfn(f"  roll 1-3/5 ongoing WE columns, K/L freeze, delta 'Last week': {len(p['values'])} cell(s)")
    if p.get("og_new"):
        r0, r1, c1, step = p["og_new"]            # c1 = new last column (1-based)
        try:
            _retry(sh.batch_update, {"requests": [{"copyPaste": {
                "source": {"sheetId": ws.id, "startRowIndex": r0 - 1, "endRowIndex": r1,
                           "startColumnIndex": c1 - 2 * step, "endColumnIndex": c1 - step},
                "destination": {"sheetId": ws.id, "startRowIndex": r0 - 1, "endRowIndex": r1,
                                "startColumnIndex": c1 - step, "endColumnIndex": c1},
                "pasteType": "PASTE_FORMAT"}}]})
        except Exception as e:                                     # noqa: BLE001
            logfn(f"  (format of the new Ongoing week skipped: {type(e).__name__})")
    _retry(ws.batch_clear, p["clear"])
    logfn(f"  roll 4/5 cleared {p['clear']} and wrote the new day numbers")
    if p["stack_already"]:
        logfn(f"  roll 5/5 history row {p['stack_label']} already there — not inserted twice")
        return
    top = p["stack_top"]
    _retry(sh.batch_update, {"requests": [{"insertDimension": {
        "range": {"sheetId": ws.id, "dimension": "ROWS", "startIndex": top - 1, "endIndex": top},
        "inheritFromBefore": False}}]})
    row = [p["stack_label"], ""] + p["stack_values"]
    _retry(ws.update, range_name=f"A{top}", values=[row], value_input_option="USER_ENTERED")
    try:
        _retry(sh.batch_update, {"requests": we_row_format_requests(ws.id, top, p["last_col"])})
    except Exception as e:                                         # noqa: BLE001
        logfn(f"  (format of the new history row skipped: {type(e).__name__})")
    s = p["summary"]
    formulas = []
    # summary column i (Mon..Sun) reads the daily block's day i: the same
    # letter only while the days sat side by side, not with App Avg between.
    for k, dk in zip(s["days"], p["daily_days"]):
        formulas.append({"range": f"{A(k)}{s['last']}", "values": [[f"={A(dk)}${top}"]]})
        formulas.append({"range": f"{A(k)}{s['avg']}",
                         "values": [[f"=AVERAGE({A(dk)}${top}:{A(dk)}${top + 3})"]]})
    _retry(ws.batch_update, formulas, value_input_option="USER_ENTERED")
    logfn(f"  roll 5/5 inserted history row {p['stack_label']} at row {top}; "
          f"HC (Last Week) / 4 Week AVG now read rows {top}..{top + 3}")


# ---------------------------------------------------------------- sources --

def _read_bands(png, tid) -> dict:
    """The whole-band reading of a strip-read tracker — the SECOND opinion."""
    import json
    from automations.org_active_headcount import tracker_readings as tr
    cached = png.with_suffix(".json")
    if cached.exists():
        return json.loads(cached.read_text(encoding="utf-8"))
    bands = tr._bands(png)
    data = tr._ask(bands, tr._PROMPT.format(n=len(bands), col=tr.COLUMN.get(tid, "Rep Count")),
                   tr._SCHEMA)
    cached.write_text(json.dumps(data, indent=1), encoding="utf-8")
    return data


def tracker_readings_for(post: dt.date, logfn=print) -> Dict[str, Optional[dict]]:
    """{tid: {'A': rows, 'B': rows|None} | None if that board is not posted}."""
    from automations.org_active_headcount import tracker_readings as tr
    from automations.shared import slack_metrics_post as smp
    from automations.tableau_screenshots.slack_post import ORG_CHANNELS
    from automations.owner_chat_texts.slack_fetch import _download
    client, token = smp._client(), smp._load_token()
    thread, files = tr._latest_files(client, ORG_CHANNELS["alphalete"][0], post)
    out: Dict[str, Optional[dict]] = {}
    for tid in tr.TRACKERS:
        if tid not in files:
            logfn(f"    {tid}: no image in the {post} thread")
            out[tid] = None
            continue
        # Cached PER SLACK FILE, not per day (2026-09-18): the 4:50 B2B Box
        # Tracker went out with the day before's numbers and was re-posted at
        # 8:55 in an UPDATED thread. A per-day cache kept the 08:26 read of the
        # stale picture, so every later run re-read Wednesday as Thursday.
        fid = files[tid]["file"].get("id") or "nofid"
        png = tr.CACHE / post.isoformat() / f"{tid}-{fid}.png"
        if not png.exists():
            _download(files[tid]["file"]["url_private"], token, png)
        a = tr.read_image(png, tid).get("rows") or []
        b = (_read_bands(png, tid).get("rows") or []) if tid in tr.STRIPS else None
        out[tid] = {"A": a, "B": b}
    return out


def pick_tracker(icd: str, tid: str, reading: Optional[dict], prev) -> object:
    """One ICD's number off one tracker: int, '-' (tried, could not), or None
    (board not posted — leave the cell for a later run). Pure."""
    from automations.org_active_headcount import tracker_readings as tr
    if reading is None:
        return None

    def one(rows):
        hits = tr.match(icd, rows)
        if not hits:
            return "-"              # plan_day carries the row's last number
        nums = [h.get("rep_count") for h in hits if isinstance(h.get("rep_count"), int)]
        return nums[0] if nums else "-"
    a = one(reading["A"])
    if reading.get("B") is None:
        return a
    b = one(reading["B"])
    if a == b:
        return a
    cands = [x for x in (a, b) if isinstance(x, int)]
    if isinstance(prev, int):
        fits = sorted({x for x in cands if prev - 3 <= x <= prev + 25})
        if len(fits) == 1:
            return fits[0]
        # BOTH readings fit the window (2026-09-18: Muhammad Haque and Salik
        # Mallick went '-' on Wed/Thu this way). A week's count moves by a few
        # heads a day, so the reading nearer yesterday's wins; an exact tie in
        # distance is still '-'.
        if len(fits) > 1:
            by_gap = sorted(fits, key=lambda x: abs(x - prev))
            if abs(by_gap[0] - prev) < abs(by_gap[1] - prev):
                return by_gap[0]
    # Still tied: the tracker's own number goes in anyway — the strip reading
    # (A), the full-resolution one the strips were built for. The tracker is
    # posted EVERY day, sales or not, so a day always has its number (Eve
    # 2026-10-07). Before this a tie went '-' and the carry wrote another
    # day's figure: Mon 10/5 took last week's (Kash 23 / Rashad 25 vs 10 / 8).
    if isinstance(a, int):
        return a
    if isinstance(b, int):
        return b
    return "-"


def pick_dual(pick, srcs, prev) -> list:
    """One value per source for an ICD on TWO boards (Carlos: B2B + BOX). Pure.

    Yesterday's cell is the SUM, so it cannot break a tie on either board by
    itself — but yesterday's total minus today's reading of the OTHER board is
    that board's yesterday, near enough for pick_tracker's window. 9/13: B2B read
    6 (strips) against its band reading, BOX 14, Saturday 30 -> B2B ~16 -> the 6
    is thrown out. Before this every such tie was '-' (Carlos Thu 9/10, Sun 9/13)."""
    first = [pick(s, None) for s in srcs]
    if not isinstance(prev, int):
        return first
    out = []
    for i, s in enumerate(srcs):
        others = first[:i] + first[i + 1:]
        if first[i] == "-" and all(isinstance(x, int) for x in others):
            out.append(pick(s, prev - sum(others)))
        else:
            out.append(first[i])
    return out


def retail_values(day: dt.date, icds: List[str], logfn=print) -> Dict[str, object]:
    from automations.org_active_headcount import retail_daily as rd
    try:
        got = rd.day_counts(day, logfn=logfn)
    except Exception as e:                                         # noqa: BLE001
        logfn(f"    retail {day}: SARA failed ({type(e).__name__}: {e}) — left empty")
        return {}
    out = {}
    for icd in icds:
        hits = rd.owner_for(icd, list(got))
        out[icd] = sum(got[h] for h in hits) if hits else 0
    return out


def je_values(today: dt.date, icds: List[str], logfn=print) -> Dict[str, object]:
    """Productive Rep Count of the reporting week, per board owner — always a
    FRESH download (a per-week cache would repeat day one's number all week)."""
    from automations.org_sales_board import je_pull
    from automations.org_sales_board.week import reporting_sunday
    from automations.shared.tableau_patchright import download_crosstab_patchright
    from automations.org_active_headcount import pull
    from automations.org_active_headcount import sources as src
    from automations.org_active_headcount.je_scorecard import OUT
    week_end = reporting_sunday(today)
    path = OUT / f"je_productive_WE{week_end:%Y%m%d}_read{dt.datetime.now():%Y%m%d-%H%M}.csv"
    try:
        download_crosstab_patchright(je_pull.CV_URL, pull.JE_WEEKLY_SHEET, path, verbose=False,
                                     pre_export=je_pull._drive_week_selection(
                                         je_pull._week_label(week_end), False))
        rows = pull._read_crosstab(path)
        ni, ci = pull._cols(rows[0], "ICD Name", pull.JE_HEADCOUNT_COL)
    except Exception as e:                                         # noqa: BLE001
        logfn(f"    JE: Weekly Metrics by ICD failed ({type(e).__name__}: {e}) — left empty")
        return {}
    by_norm = {src.norm(r[ni]): _num(r[ci]) for r in rows[1:] if len(r) > max(ni, ci)}
    return {icd: (by_norm.get(src.norm(src.source_name(icd)))
                  if by_norm.get(src.norm(src.source_name(icd))) is not None else "-")
            for icd in icds}


# ------------------------------------------------------------------- fill --

STAND_IN = "STAND-IN"
TRACKER_LABEL = {"att_country": "Fiber", "nds": "NDS", "b2b_att_country": "B2B",
                 "b2b_box": "BOX"}
# Every source that can be late, not only the trackers (Mon 10/19: SARA).
SOURCE_LABEL = dict(TRACKER_LABEL, retail="Retail NL (SARA)", je="JE",
                    vzw="Verizon Wireless scorecard")


def vzw_week_ending(day: dt.date) -> dt.date:
    """The Saturday closing the Credico week this board day reads: its own week,
    except the board's Sunday, which keeps the week through the day before."""
    return day - dt.timedelta(days=1) if day.weekday() == 6 else day + dt.timedelta(days=5 - day.weekday())


def vzw_values(day: dt.date, names: List[str], logfn=print) -> Optional[Dict[str, int]]:
    """Verizon (Eve 2026-10-27, Nicolas Murrugarra): the 'Scoring HC' of
    Credico's emailed Wireless Only scorecard — reps who scored this week, the
    same week-to-date count the Country Trackers print as Rep Count. Like a
    tracker, the edition mailed on D+1 shows D. Credico's week runs Sun-Sat, so
    a Sunday would read Sunday alone; Sunday takes the edition through Saturday
    instead (it can only miss a rep whose first sale was that Sunday). None =
    that edition has not reached the inbox (Carlos forwards it ~9:31am).

    The week is asked for BY ITS DATE: Sunday's edition already opens on the new
    week, so Saturday and Sunday read its page for the week that just closed."""
    from automations.org_sales_board import verizon_pull as vp
    pdf = vp.edition(day if day.weekday() == 6 else day + dt.timedelta(days=1))
    if not pdf:
        logfn(f"  Verizon scorecard for {day} not in the inbox yet")
        return None
    return {n: vp.scoring_hc(pdf, n, week_ending=vzw_week_ending(day)) for n in names}


def stand_in_note(value, trackers: List[str]) -> str:
    return (f"{STAND_IN} {value}: the {' + '.join(trackers)} source had not posted, "
            f"so this is the previous day's number. The real one replaces it when "
            f"it posts.")


def stand_in_value(g, dl: dict, r: int, day_idx: int) -> Optional[int]:
    """The previous day's number for row r: the last earlier day of this week
    with one, and on a Monday last Sunday's (the 'LAST WEEK'S TOTALS' column)."""
    return carried(g, dl, r, day_idx)


def is_stand_in(cell: str, note: str) -> bool:
    """Still the number the stand-in wrote -- a cell somebody retyped is theirs."""
    m = re.match(rf"^{STAND_IN}\s+(-?\d+)\b", note or "")
    return bool(m) and _num(cell) == int(m.group(1))


def read_notes(ws, dl: dict) -> Dict[str, str]:
    """{a1: note} of the daily block's day cells that carry one."""
    c0, c1 = dl["days"][0], dl["days"][-1]
    r0, r1 = dl["rows"][0][0], dl["rows"][-1][0]
    meta = ws.spreadsheet.fetch_sheet_metadata({
        "ranges": [f"'{ws.title}'!{A(c0)}{r0}:{A(c1)}{r1}"],
        "fields": "sheets(data(startRow,startColumn,rowData(values(note))))"})
    out: Dict[str, str] = {}
    for d in meta["sheets"][0].get("data", []):
        sr, sc = d.get("startRow", 0), d.get("startColumn", 0)
        for i, row in enumerate(d.get("rowData", [])):
            for j, v in enumerate(row.get("values", [])):
                if v.get("note"):
                    out[f"{A(sc + j + 1)}{sr + i + 1}"] = v["note"]
    return out


def note_requests(sheet_id: int, notes: Dict[str, str]) -> List[dict]:
    reqs = []
    for a1, text in notes.items():
        m = re.match(r"^([A-Z]+)(\d+)$", a1)
        col = 0
        for ch in m.group(1):
            col = col * 26 + ord(ch) - 64
        row = int(m.group(2))
        reqs.append({"updateCells": {
            "range": {"sheetId": sheet_id, "startRowIndex": row - 1, "endRowIndex": row,
                      "startColumnIndex": col - 1, "endColumnIndex": col},
            "rows": [{"values": [{"note": text}]}], "fields": "note"}})
    return reqs


def plan_day(V, day: dt.date, today: dt.date, logfn=print,
             trackers=None, retail=None, je=None, stand_in: bool = False,
             notes: Optional[Dict[str, str]] = None,
             notes_out: Optional[Dict[str, str]] = None) -> List[Tuple[str, object]]:
    """[(a1, value)] for the EMPTY cells of `day`'s column. Sources are fetched
    only when an empty cell needs them (and can be injected for tests).

    A source that has not posted fills its cells with the previous day's number
    (stand_in_value) instead of leaving them empty -- always (Eve 2026-10-20).
    `stand_in`: the tab's notes were read, so such a cell also gets its
    STAND-IN note. `notes` is the tab's {a1: note}; a cell still holding its
    stand-in is re-asked like an empty one. Note changes (set / cleared) go
    into `notes_out`."""
    notes = notes or {}
    notes_out = notes_out if notes_out is not None else {}
    dl = find_daily(V)
    col = dl["days"][day.weekday()]
    if _num(_c(V, dl["daynum"], col)) != day.day:
        raise ValueError(f"{day}: the day-number cell {A(col)}{dl['daynum']} says "
                         f"{_c(V, dl['daynum'], col)!r} — the tab is not on this week")
    i = day.weekday()
    # a '-' this run (or an older one) already wrote: no source to re-ask, the
    # day just takes the last number the row had.
    out = [(f"{A(col)}{r}", carried(V, dl, r, i)) for r, _, _ in dl["rows"]
           if _c(V, r, col) == "-" and carried(V, dl, r, i) is not None]
    standing = {f"{A(col)}{r}" for r, _, _ in dl["rows"]
                if is_stand_in(_c(V, r, col), notes.get(f"{A(col)}{r}", ""))}
    empty = [(r, name, camp) for r, name, camp in dl["rows"]
             if _c(V, r, col) == "" or f"{A(col)}{r}" in standing]
    if not empty:
        return out
    need = {CAMPAIGN_SOURCE.get(camp) for _, _, camp in empty} | \
           {s for _, name, _ in empty for s in DUAL.get(name.lower(), ())}
    if trackers is None and need & {"att_country", "nds", "b2b_att_country", "b2b_box"}:
        trackers = tracker_readings_for(day + dt.timedelta(days=1), logfn=logfn)
    if retail is None and "retail" in need:
        retail = retail_values(day, [n for _, n, c in empty if CAMPAIGN_SOURCE.get(c) == "retail"], logfn)
    if je is None and "je" in need:
        je = (je_values(today, [n for _, n, c in empty if CAMPAIGN_SOURCE.get(c) == "je"], logfn)
              if day == today - dt.timedelta(days=1) else {})
    vzw = (vzw_values(day, [n for _, n, c in empty if CAMPAIGN_SOURCE.get(c) == "vzw"], logfn)
           if "vzw" in need else None)
    for r, name, camp in empty:
        prev = _num(_c(V, r, dl["days"][day.weekday() - 1])) if day.weekday() else None
        srcs = DUAL.get(name.lower()) or (CAMPAIGN_SOURCE.get(camp),)

        def pick(s, p, name=name):
            if s in ("att_country", "nds", "b2b_att_country", "b2b_box"):
                return pick_tracker(name, s, (trackers or {}).get(s), p)
            if s == "retail":
                return (retail or {}).get(name)
            if s == "je":
                return (je or {}).get(name, "-") if day == today - dt.timedelta(days=1) else "-"
            if s == "vzw":
                return None if vzw is None else (vzw.get(name) if vzw.get(name) is not None else "-")
            return None
        a1 = f"{A(col)}{r}"
        parts = pick_dual(pick, srcs, prev) if len(srcs) > 1 else [pick(srcs[0], prev)]
        if any(p is None for p in parts):
            # a source not there yet (tracker, SARA, JE): the previous day's
            # number meanwhile, never an empty cell; a later run fills the real
            # one. Noted only when the notes were read (stand_in) -- without the
            # note a later run cannot tell it from a real number.
            if a1 in standing:
                continue
            late = [SOURCE_LABEL.get(s, str(s)) for s, p in zip(srcs, parts) if p is None]
            v = stand_in_value(V, dl, r, i)
            if v is not None:
                out.append((a1, v))
                if stand_in:
                    notes_out[a1] = stand_in_note(v, late)
            continue
        v = "-" if any(p == "-" for p in parts) else sum(int(p) for p in parts)
        if v == "-" and carried(V, dl, r, i) is not None:
            v = carried(V, dl, r, i)
        out.append((a1, v))
        if notes.get(a1, "").startswith(STAND_IN):
            notes_out[a1] = ""              # the real number: the stand-in note goes
    return out


# ---------------------------------------------------------------- app avg --
# Rafael 2026-09-27: next to each headcount, the App Avg the trackers print as
# 'Sales Per Rep Avg' -- the week's apps so far divided by that day's heads
# (Rafael Sat 9/26: 225 / 45 = 5.0 on both). The apps come from the 'All
# Campaigns Org Sales Board' tab of this same workbook, which the morning batch
# fills long before this run (order 16 vs 58). Every App Avg cell belongs to
# this job: they are recomputed each run, so a late sale shows up the next day.
ALL_CAMPAIGNS_GID = 546263838
_WE_ANY_C = re.compile(r"^WE\s+\d{1,2}\.\d{1,2}$", re.I)


def _avg(units, heads) -> object:
    """units / heads to one decimal; 0 heads is an average of 0 (Eve 2026-09-27),
    and a day with no headcount number has no average."""
    if heads is None:
        return ""
    return 0 if heads == 0 else round((units or 0) / heads, 1)


def _units_delta(ac) -> Optional[dict]:
    """The All Campaigns tab's delta box: per owner, each day's This week /
    Last week units. Found by its 'Monday' over 'This week' / 'Last week'."""
    for r in range(1, len(ac)):
        ks = [k for k in range(1, len(ac[r - 1]) + 1) if _c(ac, r, k).lower() == "monday"
              and _c(ac, r + 1, k).lower() == "this week" and _c(ac, r + 1, k + 1).lower() == "last week"]
        if not ks:
            continue
        last = []
        for d in DAYS:
            k = next((k for k in range(1, len(ac[r - 1]) + 1) if _c(ac, r, k).lower() == d), None)
            if k is None:
                return None
            last.append(k + 1)
        rows, rr = {}, r + 2
        while rr <= len(ac) and _c(ac, rr, 2):
            rows.setdefault(_c(ac, rr, 2).lower(), rr)
            rr += 1
        return {"last": last, "rows": rows}
    return None


def plan_avgs(V, ac, logfn=print) -> List[Tuple[str, object]]:
    """[(a1, value)] for every App Avg cell whose value should change. Empty on a
    tab without App Avg columns, or when the All Campaigns tab is on another
    week (it rolls on its own schedule; mixing weeks would divide this week's
    heads into last week's apps)."""
    dl = find_daily(V)
    if not any(dl["avg"]):
        return []
    og, dx = find_ongoing(V), find_delta(V)
    ac_we = next((_c(ac, r, 3) for r in range(1, len(ac) + 1) if _WE_ANY_C.match(_c(ac, r, 3))), "")
    if ac_we.replace(" ", "").lower() != og["wcols"][0][1].replace(" ", "").lower():
        logfn(f"  App Avg: All Campaigns is on {ac_we!r}, this tab on {og['wcols'][0][1]!r} "
              "-- not computed this run")
        return []
    ad = find_daily(ac)
    units = {n.lower(): [_num(_c(ac, r, k)) or 0 for k in ad["days"]] for r, n, _ in ad["rows"]}
    out: List[Tuple[str, object]] = []

    def put(r, k, v):
        """Queue the cell only when what it SHOWS differs ('5.0', '-15.25%')."""
        if not k:
            return
        cur = _c(V, r, k)
        if v == "":
            if cur != "":
                out.append((f"{A(k)}{r}", ""))
            return
        try:
            shown = _num_f(cur) / (100 if cur.endswith("%") else 1)
        except ValueError:
            shown = None
        if shown is None or abs(shown - float(v)) > 1e-6:
            out.append((f"{A(k)}{r}", v))

    # the daily block, and its Totals row (all apps / all heads)
    filled = [i for i, k in enumerate(dl["days"]) if _num(_c(V, dl["totals"], k)) is not None]
    latest = {}
    for r, name, _ in dl["rows"]:
        u = units.get(name.lower(), [0] * 7)
        for i, k in enumerate(dl["days"]):
            v = _avg(sum(u[:i + 1]), _num(_c(V, r, k)))
            put(r, dl["avg"][i], v)
            if filled and i == filled[-1]:
                latest[name.lower()] = v
    tot_latest = ""
    for i, k in enumerate(dl["days"]):
        v = _avg(sum(sum(u[:i + 1]) for u in units.values()), _num(_c(V, dl["totals"], k)))
        put(dl["totals"], dl["avg"][i], v)
        if filled and i == filled[-1]:
            tot_latest = v
    if not filled:
        return out
    # the Ongoing block's current week = the latest day's average
    if og["avg"] and og["avg"][0]:
        for r in og["rows"]:
            put(r, og["avg"][0], latest.get(_c(V, r, 2).lower(), ""))
        put(og["totals"], og["avg"][0], tot_latest)
    # the delta box: this week vs the same day last week
    if dx["avg"]:
        ud = _units_delta(ac)
        day = filled[-1]
        lw_col = dx["last"][day]
        tot_u = 0.0
        for r, name in dx["rows"]:
            ar = ud["rows"].get(name.lower()) if ud else None
            u = sum(_num(_c(ac, ar, k)) or 0 for k in ud["last"][:day + 1]) if ar else 0
            tot_u += u
            this, last = latest.get(name.lower(), ""), _avg(u, _num(_c(V, r, lw_col)))
            put(r, dx["avg"], this)
            put(r, dx["avg"] + 1, last)
            put(r, dx["avg"] + 2, round((this - last) / last, 4)
                if isinstance(this, (int, float)) and isinstance(last, (int, float)) and last else 0)
        if ud:
            tot_u = sum(sum(_num(_c(ac, ar, k)) or 0 for k in ud["last"][:day + 1])
                        for ar in ud["rows"].values())
        this, last = tot_latest, _avg(tot_u, _num(_c(V, dx["totals"], lw_col)))
        put(dx["totals"], dx["avg"], this)
        put(dx["totals"], dx["avg"] + 1, last)
        put(dx["totals"], dx["avg"] + 2, round((this - last) / last, 4)
            if isinstance(this, (int, float)) and isinstance(last, (int, float)) and last else 0)
    return out


def plan_record(V) -> List[Tuple[str, object]]:
    """[(a1, value)] for the delta box's Record column: each owner's biggest
    weekly headcount in the Ongoing block (every WE column, this week
    included), matched by name. Rafael 2026-10-05: "can we have a column that
    says 'record headcount'". The totals row gets the biggest TOTALS week.

    A value, not a formula: the Ongoing block grows a pair of columns every
    Tuesday, and a range written today would stop short of next month's weeks.
    Recomputed every run, so a new high shows up the day it happens. Empty on
    a tab without the column."""
    dx = find_delta(V)
    if not dx["record"]:
        return []
    og = find_ongoing(V)

    def best(r):
        xs = [n for n in (_num(_c(V, r, k)) for k, _ in og["wcols"]) if n is not None]
        return max(xs) if xs else ""

    rec = {_c(V, r, 2).lower(): best(r) for r in og["rows"]}
    want = [(r, rec.get(name.lower(), "")) for r, name in dx["rows"]]
    want.append((dx["totals"], best(og["totals"])))
    k = dx["record"]
    return [(f"{A(k)}{r}", v) for r, v in want if _c(V, r, k) != str(v)]


# ------------------------------------------------------- first 20+ heads --

# Rafael 2026-10-24: "Can we have the name of the owner the first time that
# have 20+ active heads on tableau get highlighted please?" — and Megan: only
# THAT week. A conditional-format rule on the Ongoing block's name column, not
# a painted cell, for three reasons:
#   • the names carry Eve's own fill; a rule sits on top of it and nothing has
#     to be restored when the week is over,
#   • it is relative per ROW, so the daily sortRange can move the names under
#     it and each row still asks about its own numbers,
#   • it clears itself: on Monday's roll the milestone week moves from C into
#     the history, which now holds a 20+, so the rule turns false.
# The rule is rewritten every run with the block's current rows, so an owner
# added to the roster is covered the next morning.
MILESTONE_HEADS = 20
MILESTONE_TAG = "first 20+ heads"          # marks OUR rule among Eve's
MILESTONE_FILL = {"red": 1.0, "green": 0.851, "blue": 0.4}     # gold #FFD966


def milestone_formula(og: dict, heads: int = MILESTONE_HEADS) -> str:
    """The rule's formula, written for the block's first name cell.

    True when this week (the first WE column) is `heads`+ AND no earlier WE
    column of the row is. Earlier = every column right of this week whose
    header reads 'WE …' — the App Avg columns between them are left out by
    that header test (Samuel Acay's App Avg reads 21.1). Open-ended to the
    right (`D22:22`) because the block gains a week every Monday.
    `N("…")=0` is a no-op that tags the rule so the next run can find it."""
    this_c = og["wcols"][0][0]
    hist = A(this_c + 1)
    r0, hdr = og["rows"][0], og["hdr"]
    return (f'=AND(N("{MILESTONE_TAG}")=0,'
            f'${A(this_c)}{r0}>={heads},'
            f'COUNTIFS(${hist}${hdr}:${hdr},"WE *",${hist}{r0}:{r0},">={heads}")=0)')


def milestone_requests(sheet_id: int, g, existing: List[dict],
                       heads: int = MILESTONE_HEADS) -> List[dict]:
    """batchUpdate requests that leave exactly one first-20+ rule on the tab,
    over the Ongoing block's names. `existing` = the sheet's conditionalFormats
    in API order. [] when the one rule there is already the right one."""
    og = find_ongoing(g)
    rng = {"sheetId": sheet_id,
           "startRowIndex": og["rows"][0] - 1, "endRowIndex": og["rows"][-1],
           "startColumnIndex": 1, "endColumnIndex": 2}          # col B, the names
    rule = {"ranges": [rng], "booleanRule": {
        "condition": {"type": "CUSTOM_FORMULA",
                      "values": [{"userEnteredValue": milestone_formula(og, heads)}]},
        "format": {"backgroundColor": MILESTONE_FILL,
                   "textFormat": {"bold": True}}}}

    def ours(cf):
        vals = cf.get("booleanRule", {}).get("condition", {}).get("values", [])
        return any(MILESTONE_TAG in str(v.get("userEnteredValue", "")) for v in vals)

    mine = [i for i, cf in enumerate(existing) if ours(cf)]
    if len(mine) == 1:
        cf = existing[mine[0]]
        same_formula = (cf["booleanRule"]["condition"]["values"][0]["userEnteredValue"]
                        == rule["booleanRule"]["condition"]["values"][0]["userEnteredValue"])
        if same_formula and cf.get("ranges") == [rng]:
            return []
    # delete from the bottom up so the indexes above stay valid
    out = [{"deleteConditionalFormatRule": {"sheetId": sheet_id, "index": i}}
           for i in sorted(mine, reverse=True)]
    out.append({"addConditionalFormatRule": {"rule": rule, "index": 0}})
    return out


def first_time_owners(g, heads: int = MILESTONE_HEADS) -> List[str]:
    """Who the rule lights up — the same test in Python, for the run log."""
    og = find_ongoing(g)
    out = []
    for r in og["rows"]:
        nums = [_num(_c(g, r, k)) for k, _ in og["wcols"]]
        if nums and nums[0] is not None and nums[0] >= heads \
                and not any(n is not None and n >= heads for n in nums[1:]):
            out.append(_c(g, r, 2))
    return out


# ------------------------------------------------------------ 25 / 8 weeks --

# Rafael 2026-11-09 (Org Active Headcount mail): "getting an 8 app average with
# 25+ active heads is when you start promoting people". Megan: highlight the
# weeks they hit 25/8 in light green — Rafael: "Sure lets do it!". Every week of
# the Ongoing block, both cells of the pair (WE headcount + its App Avg), for
# every owner. Same mechanics as the gold first-20+ rule above: one tagged
# conditional-format rule, relative per row so the daily sort carries it, and
# rewritten each run so a new week column / new owner is covered next morning.
TARGET_HEADS, TARGET_AVG = 25, 8
TARGET_TAG = "25 heads 8 app avg"
TARGET_FILL = {"red": 0.714, "green": 0.843, "blue": 0.659}     # light green #B6D7A8


def target_formula(og: dict, heads: int = TARGET_HEADS, avg: float = TARGET_AVG) -> str:
    """Written for the block's top-left week cell (C). A cell lights when it is
    a 'WE …' headcount of `heads`+ whose App Avg (right of it) is `avg`+, or an
    App Avg of `avg`+ whose headcount (left of it) is `heads`+. N() turns blanks
    and text into 0, so an empty week never lights."""
    c0 = og["wcols"][0][0]
    L, C, R = A(c0 - 1), A(c0), A(c0 + 1)
    r0, h = og["rows"][0], og["hdr"]
    return (f'=AND(N("{TARGET_TAG}")=0,OR('
            f'AND(LEFT({C}${h},3)="WE ",LOWER({R}${h})="app avg",'
            f'N({C}{r0})>={heads},N({R}{r0})>={avg}),'
            f'AND(LOWER({C}${h})="app avg",LEFT({L}${h},3)="WE ",'
            f'N({L}{r0})>={heads},N({C}{r0})>={avg})))')


def target_requests(sheet_id: int, g, existing: List[dict]) -> List[dict]:
    """Leave exactly one 25/8 rule on the tab, over every week column of the
    Ongoing block. [] when the one there is already right."""
    og = find_ongoing(g)
    last = max([k for k, _ in og["wcols"]] + [a for a in og["avg"] if a])
    rng = {"sheetId": sheet_id,
           "startRowIndex": og["rows"][0] - 1, "endRowIndex": og["rows"][-1],
           "startColumnIndex": og["wcols"][0][0] - 1, "endColumnIndex": last}
    formula = target_formula(og)
    rule = {"ranges": [rng], "booleanRule": {
        "condition": {"type": "CUSTOM_FORMULA", "values": [{"userEnteredValue": formula}]},
        "format": {"backgroundColor": TARGET_FILL}}}

    def ours(cf):
        vals = cf.get("booleanRule", {}).get("condition", {}).get("values", [])
        return any(TARGET_TAG in str(v.get("userEnteredValue", "")) for v in vals)

    mine = [i for i, cf in enumerate(existing) if ours(cf)]
    if len(mine) == 1:
        cf = existing[mine[0]]
        if (cf["booleanRule"]["condition"]["values"][0]["userEnteredValue"] == formula
                and cf.get("ranges") == [rng]):
            return []
    out = [{"deleteConditionalFormatRule": {"sheetId": sheet_id, "index": i}}
           for i in sorted(mine, reverse=True)]
    out.append({"addConditionalFormatRule": {"rule": rule, "index": 0}})
    return out


def target_weeks(g) -> List[Tuple[str, str]]:
    """(owner, 'WE M.D') for every pair the rule lights — for the run log."""
    og = find_ongoing(g)
    out = []
    for r in og["rows"]:
        for (k, we), a in zip(og["wcols"], og["avg"]):
            hc, av = _num(_c(g, r, k)), _num(_c(g, r, a)) if a else None
            if hc is not None and av is not None and hc >= TARGET_HEADS and av >= TARGET_AVG:
                out.append((_c(g, r, 2), we))
    return out


def _num_f(s) -> float:
    return float(str(s).replace(",", "").replace("%", "").strip())


# ------------------------------------------------------------------- sort --

def _block_last_col(g, rows: List[int], floor: int) -> int:
    """The rightmost column any row of the block actually uses. The sort has to
    carry the WHOLE row — a helper column left outside the range stays put while
    the names move under it, which is how the Campaign column would come to
    point at the wrong ICD."""
    last = floor
    for r in rows:
        row = g[r - 1] if r <= len(g) else []
        for k in range(len(row), 0, -1):
            if str(row[k - 1]).strip():
                last = max(last, k)
                break
    return last


def sort_requests(sheet_id: int, g) -> List[dict]:
    """A `sortRange` for each of the three owner blocks: biggest current week
    first, ties by name. Eve 2026-09-20, after re-ordering them by hand:
    "acordate de con cada corrida ordenar de mayor a menor quien tiene numero
    mas grande".

    NEVER a value-write. The Ongoing box's column C is `=SUMIF(...)`, and the
    delta box's This week / Delta are formulas pointing at their own row;
    reading those and writing them back in a new order would store what they
    happen to DISPLAY, freezing every one of them on today's number — and
    nothing would look wrong afterwards, because a frozen value is the correct
    value for the moment it froze. That is how the ORG Sales Board's delta
    boxes sat frozen for a week (`org_sales_board/delta_sort.py` has the
    story). `sortRange` makes the SERVER move the cells and re-point the
    references, which a value-write cannot do.

    COLUMN A STAYS OUT: it is the rank gutter, so 1..N keeps counting down the
    page while the people move underneath it.

    Idempotent — a block already in order sorts to itself."""
    dl, og, dx = find_daily(g), find_ongoing(g), find_delta(g)
    # the daily block ranks on RUNNING WEEK TOTALS; with that column gone, on
    # the last day the Totals row actually has a number for.
    filled = sum(1 for k in dl["days"] if _num(_c(g, dl["totals"], k)) is not None)
    day_key = dl["days"][max(filled, 1) - 1]
    blocks = [
        (og["rows"], og["wcols"][0][0], og["wcols"][-1][0]),
        ([r for r, _, _ in dl["rows"]], dl["run"] or day_key,
         max(dl["days"][-1], dl["prevw"] or 0)),
        # the delta box ranks on its WEEK triplet (This week / Last week /
        # Delta), which is the one sitting immediately left of Monday's — three
        # columns over. Not matched by its caption: Eve renamed that header
        # from 'Total this week' to 'This week' on 2026-09-20.
        ([r for r, _ in dx["rows"]], dx["week"], dx["last"][-1] + 1),
    ]
    out = []
    for rows, key, floor in blocks:
        if not rows:
            continue
        out.append({"sortRange": {
            "range": {"sheetId": sheet_id,
                      "startRowIndex": rows[0] - 1, "endRowIndex": rows[-1],
                      "startColumnIndex": 1,          # col B — col A is the rank
                      "endColumnIndex": _block_last_col(g, rows, floor)},
            "sortSpecs": [{"dimensionIndex": key - 1, "sortOrder": "DESCENDING"},
                          {"dimensionIndex": 1, "sortOrder": "ASCENDING"}]}})
    return out


def run(apply_changes: bool = False, today: Optional[dt.date] = None,
        sandbox: bool = False, late: bool = False, logfn=print) -> int:
    from automations.recruiting_report.fill import open_by_key, _retry
    from automations.org_sales_board.week import reporting_sunday, completed_days
    today = today or dt.date.today()
    if apply_changes and not sandbox and paused_reason():
        # Not 0: a paused run filled nothing, so it must not read as delivered.
        logfn(f"PAUSED, nothing written: {paused_reason()}")
        return 1
    ws = open_tab(sandbox)
    V = ws.get_all_values()
    F = ws.get_all_values(value_render_option="FORMULA")
    target = reporting_sunday(today)
    on = board_sunday(V, today)
    logfn(f"{ws.title}: tab is on WE {on}, reporting week WE {target} (today {today})")
    if on < target:
        closed = on
        if (target - on).days > 7 * MAX_WEEKS_BEHIND:
            raise RuntimeError(
                f"the tab reads WE {on}, {(target - on).days // 7} weeks before {target} "
                "-- not rolling; a roll clears a week, so a person has to look first")
        if (target - on).days > 7:
            logfn(f"  ⚠ the tab is {(target - on).days // 7} weeks behind — rolling ONE week; "
                  "run again to roll the next")
            target = on + dt.timedelta(days=7)
        p = plan_roll(V, F, closed, target)
        logfn(f"  ROLL WE {closed} -> WE {target}: {len(p['values'])} cell(s), clear {p['clear']}, "
              f"history row {p['stack_label']} at {p['stack_top']}"
              + (" (already there)" if p["stack_already"] else ""))
        if not apply_changes:
            logfn("  dry run — not rolling, so the fill below is not planned "
                  "(it needs the rolled tab)")
            return 0
        apply_roll(ws, V, F, closed, target, logfn=logfn)
        V = ws.get_all_values()
    total = 0
    broken = []
    try:
        notes = read_notes(ws, find_daily(V))
    except Exception as e:                                         # noqa: BLE001
        # without the notes a stand-in looks like a real number: the previous
        # day's number still goes in (never blank), but un-noted, so a later
        # run will not replace it
        logfn(f"  cell notes NOT read ({type(e).__name__}: {e}) -- carries go in "
              "WITHOUT their STAND-IN note this run")
        notes = None
    from automations.org_active_headcount import spectrum_heads
    try:
        heads = spectrum_heads.load(board_sunday(V, today))
    except Exception as e:                                         # noqa: BLE001
        logfn(f"  ⚠ Spectrum heads NOT read ({type(e).__name__}: {e}) -- "
              f"{spectrum_heads.OWNER} keeps this week's last Spectrum count")
        heads = None
    for day in completed_days(today):
        if day > today - dt.timedelta(days=1):
            continue
        note_ups: Dict[str, str] = {}
        try:
            ups = spectrum_heads.plan_day(
                V, day, today, heads, logfn=logfn, stand_in=notes is not None,
                notes=notes or {}, notes_out=note_ups)
        except Exception as e:                                     # noqa: BLE001
            logfn(f"  {day}: NOT filled — {type(e).__name__}: {e}")
            broken.append(day)
            continue
        logfn(f"  {day:%a %m/%d}: {len(ups)} cell(s)" + ("" if ups else " (nothing empty)"))
        for a1, v in ups:
            logfn(f"      {a1:>5} <- {v}"
                  + (" (stand-in: source not posted)"
                     if note_ups.get(a1, "").startswith(STAND_IN) else ""))
        if apply_changes and ups:
            _retry(ws.batch_update, [{"range": a, "values": [[v]]} for a, v in ups],
                   value_input_option="USER_ENTERED")
            V = ws.get_all_values()
        if apply_changes and note_ups:
            _retry(ws.spreadsheet.batch_update,
                   {"requests": note_requests(ws.id, note_ups)})
            notes = {**(notes or {}), **note_ups}
        total += len(ups)
    logfn(f"{'wrote' if apply_changes else 'would write'} {total} day cell(s)")

    # App Avg next to every headcount (no-op on a tab without the columns)
    try:
        ac = ws.spreadsheet.get_worksheet_by_id(ALL_CAMPAIGNS_GID).get_all_values()
        avg_ups = plan_avgs(V, ac, logfn=logfn) + spectrum_heads.plan_closed_avgs(V, ac, logfn)
    except Exception as e:                                         # noqa: BLE001
        logfn(f"  App Avg NOT computed -- {type(e).__name__}: {e}")
        avg_ups = []
        broken.append(None)
    logfn(f"{'wrote' if apply_changes else 'would write'} {len(avg_ups)} App Avg cell(s)")
    if apply_changes and avg_ups:
        _retry(ws.batch_update, [{"range": a, "values": [[v]]} for a, v in avg_ups],
               value_input_option="USER_ENTERED")
        V = ws.get_all_values()

    # Record headcount, from the Ongoing weeks the fill just completed
    rec_ups = plan_record(V)
    logfn(f"{'wrote' if apply_changes else 'would write'} {len(rec_ups)} Record cell(s)")
    if apply_changes and rec_ups:
        _retry(ws.batch_update, [{"range": a, "values": [[v]]} for a, v in rec_ups],
               value_input_option="USER_ENTERED")
        V = ws.get_all_values()

    # LAST: the boxes rank on the numbers the fill just wrote.
    reqs = sort_requests(ws.id, V)
    logfn(f"{'sorting' if apply_changes else 'would sort'} {len(reqs)} box(es) "
          "by this week, descending")
    if apply_changes and reqs:
        _retry(ws.spreadsheet.batch_update, {"requests": reqs})

    # First week at 20+ heads -> the owner's name goes gold (that week only)
    try:
        if apply_changes:
            V = ws.get_all_values()
        firsts = first_time_owners(V)
        logfn(f"first time at {MILESTONE_HEADS}+ heads this week: "
              f"{', '.join(firsts) if firsts else 'nobody'}")
        md = ws.spreadsheet.fetch_sheet_metadata(
            {"fields": "sheets(properties(sheetId),conditionalFormats)"})
        existing = next((s.get("conditionalFormats", []) for s in md["sheets"]
                         if s["properties"]["sheetId"] == ws.id), [])
        mreqs = milestone_requests(ws.id, V, existing)
        logfn(f"  highlight rule: {'up to date' if not mreqs else ('rewriting' if apply_changes else 'would rewrite')}")
        if apply_changes and mreqs:
            _retry(ws.spreadsheet.batch_update, {"requests": mreqs})
    except Exception as e:                                         # noqa: BLE001
        # cosmetic: never hold the fill or the email over it, but say so
        logfn(f"  ⚠ first-20+ highlight NOT set -- {type(e).__name__}: {e}")

    # Weeks at 25+ heads AND 8+ app avg -> light green (Rafael 2026-11-09)
    try:
        hits = target_weeks(V)
        this_we = find_ongoing(V)["wcols"][0][1]
        logfn(f"{TARGET_HEADS}+ heads with {TARGET_AVG}+ app avg: {len(hits)} owner-week(s); "
              f"{this_we}: {', '.join(n for n, w in hits if w == this_we) or 'nobody'}")
        # re-read: the gold rule above may have just been rewritten (indexes move)
        md = ws.spreadsheet.fetch_sheet_metadata(
            {"fields": "sheets(properties(sheetId),conditionalFormats)"})
        existing = next((s.get("conditionalFormats", []) for s in md["sheets"]
                         if s["properties"]["sheetId"] == ws.id), [])
        treqs = target_requests(ws.id, V, existing)
        logfn(f"  25/8 rule: {'up to date' if not treqs else ('rewriting' if apply_changes else 'would rewrite')}")
        if apply_changes and treqs:
            _retry(ws.spreadsheet.batch_update, {"requests": treqs})
    except Exception as e:                                         # noqa: BLE001
        logfn(f"  ⚠ 25/8 highlight NOT set -- {type(e).__name__}: {e}")
    # A day that could not be READ is a failure, not a quiet day (2026-09-24:
    # the tracker reader got "credit balance is too low" from the Anthropic API,
    # Wednesday stayed empty, the run exited 0 and nobody was told). Failing
    # here fires the orchestrator's alert AND holds the email, which
    # depends_on this run. A source that simply has not posted yet does not
    # land here — it leaves the cell empty without raising.
    if late and apply_changes and not sandbox and total:
        refresh_review(logfn=logfn)
    if broken:
        logfn(f"FAILED: {', '.join(f'{d:%a %m/%d}' if d else 'App Avg' for d in broken)} "
              "could not be read")
        return 1
    # The delivery record (2026-10-20): this report writes cells and sends
    # nothing, so without a manifest a clean run could never close its own
    # corrections ticket ("ran clean, nothing can confirm it DELIVERED").
    if apply_changes and not sandbox:
        try:
            from automations.shared.run_manifest import write_manifest
            write_manifest("org_active_headcount_daily",
                           succeeded=[f"{total} day cell(s)"],
                           note=f"{total} day cell(s) written")
        except Exception as e:  # noqa: BLE001 — never fail a good run over it
            logfn(f"  (manifest not written: {type(e).__name__})")
    return 0


def refresh_review(logfn=print) -> None:
    """--late: the re-fill a LATE tracker queued (tableau_screenshots
    _queue_headcount_refill) wrote cells after the morning run, so the
    headcount review link may already be out with those ICDs at 0. Same link,
    rebuilt in place (CLAUDE.md: never a second post). No post yet = nothing to
    do: the scheduled email job builds it from the tab as it is now. A day that
    already had its checkmark approved the OLD picture, and this runs unattended,
    so that one is said in #claudecorrections instead of only in a log."""
    from automations.board_emails import boards as B
    from automations.board_emails import review_gate as rg
    board = B.get("headcount")
    run_day = rg.es.today_central()
    post = rg._find_post(board, run_day)
    # Since 2026-11-18 the auto-check sends a clean day with NO link posted
    # (board_emails.auto_send.HEADCOUNT). So "no post" no longer means "not
    # built yet": the images may be captured and waiting for the next check, or
    # already mailed.
    target = rg.A.TARGETS.get("headcount")
    auto_sent = target is not None and rg.A.local_sent(target, run_day)
    if post is None and not auto_sent:
        try:
            rg.es.reviewed_images(board, run_day)
        except Exception:                                          # noqa: BLE001
            logfn("  review link not posted yet — the email job builds it with these numbers")
            return
        # Captured, not sent: re-capture so the next check judges (and mails)
        # the corrected tab, not the morning's picture.
        rg.build_pdf(board, run_day, rg.build_preview(board, run_day))
        logfn("  re-captured — the auto-check sends the corrected tab")
        return
    if post is not None:
        rg.main(["--board", "headcount", "--refresh"])
    who = rg._approver_of(post) if post is not None else None
    if who is None and auto_sent:
        who = ("auto", "the auto-check")
    if who:
        try:
            from automations.day_orchestrator import notify
            notify.post_alert("", [
                "*Org Active Headcount — corrected after it was approved*",
                f"A tracker posted late, so the tab got numbers it was missing "
                f"(they read 0, or the previous day's stand-in, before). {who[1]} had "
                f"already approved today's email; the tab now has the corrected "
                f"numbers. If the email already went out, it went with the old numbers.",
            ], tag="headcount-late-refill", dry_run=False,
                incident="headcount-late-refill")
        except Exception as e:                                     # noqa: BLE001
            logfn(f"  (approved-day alert failed: {type(e).__name__}: {e})")


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--apply", action="store_true", help="write (default: dry run)")
    ap.add_argument("--today", type=dt.date.fromisoformat, help="pretend today is this date")
    ap.add_argument("--sandbox", action="store_true",
                    help=f"write the {SANDBOX_TAB!r} copy instead of the live tab")
    ap.add_argument("--late", action="store_true",
                    help="queued by a tracker that posted late: also refresh the "
                         "headcount review link if it is already out")
    ap.add_argument("--dry-run", action="store_true",
                    help="read and plan only, even beside --apply (the scheduler "
                         "entry always passes --apply, so this is how a queued "
                         "re-run is a test)")
    a = ap.parse_args(argv)
    return run(apply_changes=a.apply and not a.dry_run, today=a.today, sandbox=a.sandbox, late=a.late)


if __name__ == "__main__":
    raise SystemExit(main())
