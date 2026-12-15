"""Roadtrip Sales Board -- the visiting offices' sales, from Tableau.

WHAT (Raf, Loom 2026-11-28): Kareem Abdul Sultan's and Oren Shezaf's people
are training in Raf's office for three weeks. Eve made ONE tab for them,
`Roadtrips WE <m>.<d>` in the Alphalete SALES BOARD workbook, laid out like the
normal Sales Board. It stops after 2026-12-20 ("once the 20th hits it can just
stop") -- the Monday 12/21 run still fills Sunday 12/20, then it goes quiet.

EVERY MORNING (Eve 2026-11-30: "que se complete todos los dias ... luego de
nuestra local office sales board y se postee tambien con nuestra sales board"):
  1. ONE tab for all three weeks (Eve 11/30: "sobre la misma tab, no creamos
     una tab nueva"); which week it holds is its C3 header 'WE m/d - m/d';
  2. each day of that week through yesterday: Int / Int Up / DTV / NL in the
     day blocks (the day's Apps is the tab's own formula);
  3. with --post: ONE image of the tab, as a reply in that morning's
     'Alphalete Production' thread in #alphalete-sales (+ its mirror), and a
     ':red_car: Roadtrips Sales Board' line on the thread's parent. It runs
     AFTER alphalete_production (depends_on), so a slow Tableau never holds
     our own post back;
  4. MONDAY, after Sunday is filled and posted: the closed week's totals move
     to LAST WEEK'S TOTALS, last week's to PRIOR WEEK'S TOTALS (knocks and
     Talk-To's too), the day blocks are cleared and C3 + the day numbers move
     to the new week. No reset after the last week (12/14-12/20).
KNOCKS (TK + Talk-To's): they knock on a guest pass in Raf's OwnerVille, so
alphalete_production.tk_fill -- every 15 min, the pull our own board's TK
comes from -- also calls fill_knocks() for this tab (11/30 .. 12/20).

WHO IS ON IT
  * Kareem: ALL his reps (Raf: "All of Kareem's reps"). A Kareem rep who sold
    but has no row is ADDED to the next empty row, Team = 'Kareem Sultan',
    Field Status = 'RT'.
  * Oren: ONLY the 14 names Raf sent (Raf: "I only care about these 14 guys").
    Nobody of Oren's is ever added -- an Oren rep with no row is ignored.
  * A row with NO Team (Michael Madison, 11/30) gets its Team filled when its
    name turns up under one of the two owners.

WHY TABLEAU AND NOT SARAPLUS: they sell under their OWN offices' dealer codes,
so Raf's SaraPlus (what the normal board reads) never sees their sales.
Source: Tableau ATTTRACKER2_1-D2D -> PRODUCTSALESSUMMARY4WK -> crosstab sheet
'Sales By ICD (Weekly View)', pinned per week with 'Sale Date Week Ending
(mon-sun)' -> rows Owner Name / Rep / Product Type (Broken Out), Monday..Sunday.

THE COLUMNS (same reading as the normal board, calc.py):
    NEW INTERNET -> INT    UPGRADE INTERNET -> INT UP
    VIDEO        -> DTV    WIRELESS         -> NL
    Apps = INT + DTV + NL  (upgrades left out, like the board's own formula)

A day cell holding a LETTER (X, T, F, CR, RT ...) is never overwritten -- that is
someone's roll call. Columns are found by their row-1 label + row-3 header, the
name column by its 'WE ...' header, never by letter (CLAUDE.md).

STALE TABLEAU: if the tracker has no sales at all for yesterday, nothing is
written or posted and it exits 3, so the orchestrator retries later.

MUST RUN ON A LUCY (Tableau SSO rides OwnerVille):
    lucy rerun roadtrip_board                          # preview, writes nothing
    lucy rerun roadtrip_board --apply                  # writes the tab
    lucy rerun roadtrip_board --apply --post           # + the image in the thread
    lucy rerun roadtrip_board --apply --only last      # backfill LAST WEEK from Tableau
    lucy rerun roadtrip_board --apply --post --no-reset   # Monday, without the reset
Locally, `--from-dir <folder>` reads ps_<WE>.csv crosstabs instead of Tableau.
"""
from __future__ import annotations

import argparse
import csv
import datetime as dt
import io
import re
import sys
import unicodedata
from pathlib import Path
from typing import Dict, List, Optional, Tuple

try:
    sys.stdout.reconfigure(encoding="utf-8")
except Exception:  # noqa: BLE001 -- Windows console, best effort
    pass

REPO = Path(__file__).resolve().parents[2]
OUT_DIR = REPO / "output" / "roadtrip_board"

SHEET_ID = "1MC9pfKryQrRtcMthUBL2hOciDCaa83U059pz0N2CmHc"
TAB_PREFIX = "Roadtrips WE "
TMP_TAB = "_auto_roadtrip_tmp"
FIRST_DAY = dt.date(2026, 11, 30)   # guest pass in Raf OV starts
LAST_DAY = dt.date(2026, 12, 20)
POST_TITLE = "Roadtrips Sales Board"
POST_REACT = "red_car"
EXIT_STALE = 3

# Tableau owner name -> (Team dropdown value on the tab, add missing reps?)
OWNERS: Dict[str, Tuple[str, bool]] = {
    "Kareem Abdul Sultan": ("Kareem Sultan", True),
    "Oren Shezaf": ("Oren Shezaf", False),
}
NEW_REP_STATUS = "RT"

PRODUCT_TO_COL = {
    "NEW INTERNET": "INT",
    "UPGRADE INTERNET": "INT UP",
    "VIDEO": "DTV",
    "WIRELESS": "NL",
}
METRICS = ("INT", "INT UP", "DTV", "NL")
SECTIONS = {"last": "LAST WEEK'S TOTALS", "prior": "PRIOR WEEK'S TOTALS"}
# row-1 day labels on the tab -> Mon=0 .. Sun=6
DAY_LABELS = {"MON": 0, "TUES": 1, "TUE": 1, "WED": 2, "THU": 3, "THURS": 3,
              "FRI": 4, "SAT": 5, "SUN": 6}
# day-block inputs a new week's tab starts without (the rest are formulas)
DAY_INPUT_HEADERS = ("INT", "INT UP", "DTV", "NL", "TK", "EN", "TOTAL TALK-TO'S",
                     "CX", "ROLL CALL")


# --- dates -------------------------------------------------------------------
def week_ending(day: dt.date) -> dt.date:
    """The Sunday that ends `day`'s Mon-Sun week."""
    return day + dt.timedelta(days=6 - day.weekday())


def tab_name(we: dt.date) -> str:
    return f"{TAB_PREFIX}{we.month}.{we.day}"


def tab_we(title: str, year: int) -> Optional[dt.date]:
    """'Roadtrips WE 12.6' -> 2026-12-06 (year from context; Dec->Jan safe)."""
    m = re.match(r"^\s*Roadtrips WE (\d{1,2})\.(\d{1,2})\s*$", title or "")
    if not m:
        return None
    try:
        return dt.date(year, int(m.group(1)), int(m.group(2)))
    except ValueError:
        return None


def week_header(we: dt.date) -> str:
    """The name column's row-3 header: 'WE 11/30 - 12/6'."""
    mon = we - dt.timedelta(days=6)
    return f"WE {mon.month}/{mon.day} - {we.month}/{we.day}"


# --- names -------------------------------------------------------------------
def norm(name: str) -> str:
    s = unicodedata.normalize("NFKD", name or "")
    s = "".join(c for c in s if not unicodedata.combining(c))
    s = re.sub(r"\(.*?\)", " ", s.lower())
    s = re.sub(r"[^a-z ]+", " ", s.replace("-", " "))
    return " ".join(s.split())


def match(name: str, candidates: List[str]) -> Optional[str]:
    """Board name -> the one Tableau rep it is, or None. Refuses ambiguity:
    crediting the wrong person is worse than a blank (same rule as calc.py)."""
    n = norm(name)
    exact = [c for c in candidates if norm(c) == n]
    if len(exact) == 1:
        return exact[0]
    parts = n.split()
    if not parts:
        return None
    first, last = parts[0], parts[-1]
    # same last name + first name starts the same way ('Nate' / 'Nathan')
    loose = [c for c in candidates
             if norm(c).split() and norm(c).split()[-1] == last
             and (norm(c).split()[0].startswith(first[:3]))]
    if len(loose) == 1:
        return loose[0]
    # a middle name in one of the two spellings
    sub = [c for c in candidates
           if set(n.split()) <= set(norm(c).split())
           or set(norm(c).split()) <= set(n.split())]
    return sub[0] if len(sub) == 1 else None


# --- Tableau -----------------------------------------------------------------
def download_weeks(weeks: List[dt.date], out_dir: Path) -> Dict[dt.date, Path]:
    from automations.recruiting_report import opt_phase as OP
    from automations.shared.tableau_patchright import tableau_session
    out_dir.mkdir(parents=True, exist_ok=True)
    paths = {}
    with tableau_session(verbose=False) as page:
        for we in weeks:
            dest = out_dir / f"ps_{we.isoformat()}.csv"
            OP.download_crosstab(OP._week_url(OP.PRODUCT_SALES_VIEW_URL, we),
                                 OP.PRODUCT_SALES_SHEET, dest,
                                 verbose=False, page=page)
            print(f"  pulled WE {we}: {dest.stat().st_size:,} bytes", flush=True)
            paths[we] = dest
    return paths


def read_crosstab(path: Path) -> List[List[str]]:
    raw = path.read_bytes()
    enc = "utf-16" if raw[:2] in (b"\xff\xfe", b"\xfe\xff") else "utf-8-sig"
    txt = raw.decode(enc)
    delim = "\t" if "\t" in txt.splitlines()[0] else ","
    return [r for r in csv.reader(io.StringIO(txt), delimiter=delim) if r]


def _num(cell: str) -> int:
    cell = (cell or "").replace(",", "").strip()
    return int(cell) if cell.isdigit() else 0


def _day_cols(hdr: List[str]) -> Dict[int, int]:
    """crosstab column index -> weekday (Mon=0), from 'Monday'..'Sunday'."""
    names = ["mon", "tue", "wed", "thu", "fri", "sat", "sun"]
    out = {}
    for i in range(3, len(hdr)):
        h = hdr[i].strip().lower()
        if "total" in h:
            continue
        wd = next((k for k, n in enumerate(names) if h.startswith(n)), None)
        if wd is not None:
            out[i] = wd
    return out


def week_days(rows: List[List[str]]) -> Dict[str, Dict[str, Dict[str, List[int]]]]:
    """{owner: {rep: {INT/INT UP/DTV/NL: [Mon..Sun]}}} for the two owners."""
    days = _day_cols(rows[0])
    owners = {norm(o): o for o in OWNERS}
    out: Dict[str, Dict[str, Dict[str, List[int]]]] = {o: {} for o in OWNERS}
    for r in rows[1:]:
        if len(r) < 4:
            continue
        owner = owners.get(norm(r[0]))
        rep, ptype = (r[1] or "").strip(), (r[2] or "").strip().upper()
        if not owner or not rep or rep.lower() == "total" or ptype not in PRODUCT_TO_COL:
            continue
        rec = out[owner].setdefault(rep, {m: [0] * 7 for m in METRICS})
        for i, wd in days.items():
            rec[PRODUCT_TO_COL[ptype]][wd] += _num(r[i] if i < len(r) else "")
    return out


def totals(days: Dict[str, Dict[str, Dict[str, List[int]]]]) -> Dict[str, Dict[str, Dict[str, int]]]:
    return {o: {rep: {m: sum(v) for m, v in rec.items()} for rep, rec in reps.items()}
            for o, reps in days.items()}


def week_sales(path: Path) -> Dict[str, Dict[str, Dict[str, int]]]:
    """{owner: {rep: {INT, INT UP, DTV, NL}}} -- the week's totals."""
    return totals(week_days(read_crosstab(path)))


def tracker_has_day(rows: List[List[str]], weekday: int) -> bool:
    """Did Tableau load ANY sale on that weekday? Read off the 'Sales Total' row;
    a whole company selling zero on a day means the extract isn't refreshed."""
    days = _day_cols(rows[0])
    col = next((i for i, wd in days.items() if wd == weekday), None)
    if col is None:
        return False
    for r in rows[1:]:
        if r and r[0].strip().lower() == "sales total":
            return _num(r[col] if col < len(r) else "") > 0
    # no grand-total row: fall back to any sale anywhere that day
    return any(_num(r[col]) > 0 for r in rows[1:] if col < len(r))


# --- the tab -------------------------------------------------------------------
def a1(row: int, col: int) -> str:
    from gspread.utils import rowcol_to_a1
    return rowcol_to_a1(row, col)


def layout(top: List[List[str]]) -> dict:
    """Column numbers by label: name, team, status, each total section's metric
    columns, and each day block's columns."""
    r1 = top[0] if top else []
    r3 = top[2] if len(top) > 2 else []
    lay = {"name": None, "team": None, "status": None, "sections": {}, "days": {},
           "day_inputs": [], "running_apps": None, "blocks": {}}
    for i, h in enumerate(r3, 1):
        if str(h).strip().upper().startswith("WE ") and lay["name"] is None:
            lay["name"] = i
    for i, h in enumerate(r1, 1):
        lab = str(h).strip().lower()
        if lab == "team" and not lay["team"]:
            lay["team"] = i
        elif lab == "field status" and not lay["status"]:
            lay["status"] = i
    starts = sorted((i, str(h).strip().upper()) for i, h in enumerate(r1, 1) if str(h).strip())

    def hdr(c):
        return str(r3[c - 1]).strip().upper() if 0 < c <= len(r3) else ""

    for key, label in list(SECTIONS.items()) + [("running", "RUNNING WEEK TOTALS")]:
        at = [i for i, h in starts if h == label]
        if not at:
            continue
        start = at[0]
        nxt = min([i for i, _ in starts if i > start] or [len(r3) + 1])
        cols = {}
        every = {}                          # every header, for the Monday move
        for c in range(start, nxt):
            h = hdr(c)
            if h in ("APPS", "TOTAL APPS") and "Apps" not in cols:
                cols["Apps"] = c
            elif h in METRICS and h not in cols:
                cols[h] = c
            k = "APPS" if h == "TOTAL APPS" else h
            if k and k not in every:
                every[k] = c
        lay["blocks"][key] = every
        if key == "running":
            lay["running_apps"] = cols.get("Apps")
        else:
            lay["sections"][key] = cols

    # a day block runs from its DAY label through its 'Roll Call' header. Row 1
    # has strays inside blocks (BW1 = '4', DD1 = 'Sunday' on the 12/6 tab), so
    # only the row-3 headers say where a block ends.
    day_starts = [(i, DAY_LABELS[h]) for i, h in starts if h in DAY_LABELS]
    nexts = [i for i, _ in day_starts[1:]] + [len(r3) + 1]
    for (start, wd), nxt in zip(day_starts, nexts):
        cols = {}
        for c in range(start, nxt):
            h = hdr(c)
            if c > start and h == "APPS":
                break
            if h == "APPS" and "Apps" not in cols:
                cols["Apps"] = c
            elif h in METRICS and h not in cols:
                cols[h] = c
            if h in DAY_INPUT_HEADERS:
                lay["day_inputs"].append(c)
            if h == "ROLL CALL":
                break
        cols["_start"] = start
        lay["days"][wd] = cols

    missing = [k for k in ("name", "team") if not lay[k]]
    missing += [f"{SECTIONS[k]} {m}" for k in SECTIONS
                for m in ("Apps",) + METRICS if m not in lay["sections"].get(k, {})]
    missing += [f"day {d} {m}" for d in range(7)
                for m in METRICS if m not in lay["days"].get(d, {})]
    if missing:
        raise SystemExit(f"tab layout not recognised, missing: {missing}")
    return lay


def roster(sh, tab: str, lay: dict) -> Tuple[List[Tuple[int, str, str]], List[int]]:
    """[(row, name, team)] for the rep rows, plus the empty rows free to fill.
    Rep rows run from 4 down to the 'TOTALS' line under the name column."""
    t = f"'{tab}'!"
    nc, tc = lay["name"], lay["team"]
    v = sh.values_batch_get([t + f"{a1(4, nc)}:{a1(400, nc)}",
                             t + f"{a1(4, tc)}:{a1(400, tc)}"])["valueRanges"]
    names = [r[0] if r else "" for r in v[0].get("values", [])]
    teams = [r[0] if r else "" for r in v[1].get("values", [])]
    reps, free = [], []
    for i, nm in enumerate(names):
        if nm.strip().upper() == "TOTALS":
            break
        row = 4 + i
        if nm.strip():
            reps.append((row, nm.strip(), teams[i].strip() if i < len(teams) else ""))
        else:
            free.append(row)
    return reps, free


def _is_letter(v) -> bool:
    """A roll-call letter someone typed (X, T, F, CR ...): never overwrite."""
    s = str(v if v is not None else "").strip()
    if not s:
        return False
    try:
        float(s.replace(",", ""))
        return False
    except ValueError:
        return True


def _as_int(v) -> int:
    try:
        return int(float(str(v).replace(",", "").strip()))
    except (TypeError, ValueError):
        return 0


def plan(reps, free, sales_by_week: Dict[str, dict], lay: dict, tab: str,
         days: Optional[Dict[str, dict]] = None, through: int = -1,
         current: Optional[Dict[Tuple[int, int], str]] = None):
    """The cell writes, plus a printable report. Pure: no Sheet calls.

    `sales_by_week` -- {'last'|'prior': week totals} for the total sections.
    `days` + `through` -- the tab's own week per day, filled Mon..`through`.
    `current` -- {(row, col): value} of the day cells now, so letters survive."""
    t = f"'{tab}'!"
    team_of = {v[0]: k for k, v in OWNERS.items()}       # dropdown -> owner
    writes: List[dict] = []
    lines: List[str] = []
    rows = list(reps)
    current = current or {}

    # every rep either owner sold with, across everything we fill
    sellers: Dict[str, set] = {o: set() for o in OWNERS}
    for wk in sales_by_week.values():
        for o in OWNERS:
            sellers[o] |= {r for r, m in wk[o].items() if any(m.values())}
    if days and through >= 0:
        for o in OWNERS:
            sellers[o] |= {r for r, m in days[o].items()
                           if any(sum(v[:through + 1]) for v in m.values())}

    # rows with no Team: fill it when the name is one of the two owners' reps
    for i, (row, name, team) in enumerate(rows):
        if team:
            continue
        hits = [(o, match(name, sorted(sellers[o]))) for o in OWNERS]
        hits = [(o, r) for o, r in hits if r]
        if len(hits) == 1:
            o = hits[0][0]
            rows[i] = (row, name, OWNERS[o][0])
            writes.append({"range": t + a1(row, lay["team"]), "values": [[OWNERS[o][0]]]})
            lines.append(f"  team set: {name} -> {OWNERS[o][0]}")
        else:
            lines.append(f"  NO TEAM and not found under either owner: {name}")

    # Kareem: everyone who sold gets a row
    claimed: Dict[str, set] = {o: set() for o in OWNERS}
    for row, name, team in rows:
        o = team_of.get(team)
        if o:
            hit = match(name, sorted(sellers[o]))
            if hit:
                claimed[o].add(hit)
    for o, (team, add) in OWNERS.items():
        extra = sorted(sellers[o] - claimed[o])
        if not extra:
            continue
        if not add:
            lines.append(f"  {o}: {len(extra)} rep(s) sold but are not on Raf's list (ignored): "
                         + ", ".join(extra))
            continue
        for rep in extra:
            if not free:
                lines.append(f"  NO EMPTY ROW left for {rep} ({o})")
                continue
            row = free.pop(0)
            rows.append((row, rep, team))
            writes.append({"range": t + a1(row, lay["name"]), "values": [[rep]]})
            writes.append({"range": t + a1(row, lay["team"]), "values": [[team]]})
            if lay.get("status"):
                writes.append({"range": t + a1(row, lay["status"]),
                               "values": [[NEW_REP_STATUS]]})
            lines.append(f"  added: {rep} ({team}) on row {row}")

    ordered = sorted(rows, key=lambda x: x[0])

    # the day blocks
    if days and through >= 0:
        names = ["MON", "TUE", "WED", "THU", "FRI", "SAT", "SUN"]
        lines.append(f"\n  DAYS MON..{names[through]}  (Apps = INT+DTV+NL)")
        for row, name, team in ordered:
            o = team_of.get(team)
            if not o:
                continue
            hit = match(name, sorted(days[o]))
            m = days[o].get(hit) if hit else None
            per_day = []
            for wd in range(through + 1):
                cols = lay["days"][wd]
                vals = {k: (m[k][wd] if m else 0) for k in METRICS}
                for k in METRICS:
                    c = cols[k]
                    now = current.get((row, c))
                    if _is_letter(now):
                        continue
                    # only ever RAISE: a half-loaded Tableau must never lower
                    # a number that is already right
                    if _as_int(now) >= vals[k] and str(now or "").strip():
                        continue
                    writes.append({"range": t + a1(row, c), "values": [[vals[k]]]})
                per_day.append(vals["INT"] + vals["DTV"] + vals["NL"])
            lines.append(f"    {name:<24} {team:<14} " + " ".join(f"{n:>2}" for n in per_day))

    # the week totals
    for key, wk in sales_by_week.items():
        cols = lay["sections"][key]
        lines.append(f"\n  {SECTIONS[key]}")
        for row, name, team in ordered:
            o = team_of.get(team)
            if not o:
                continue
            hit = match(name, sorted(wk[o]))
            m = wk[o].get(hit, {}) if hit else {}
            vals = {k: m.get(k, 0) for k in METRICS}
            vals["Apps"] = vals["INT"] + vals["DTV"] + vals["NL"]
            for k, c in cols.items():
                writes.append({"range": t + a1(row, c), "values": [[vals[k]]]})
            lines.append(f"    {name:<24} {team:<14} Apps {vals['Apps']:>3} | INT {vals['INT']:>3}"
                         f"  UP {vals['INT UP']:>3}  DTV {vals['DTV']:>3}  NL {vals['NL']:>3}"
                         + ("" if hit else "   (no sales in Tableau)"))
    return writes, lines


# --- the tab, and the Monday reset ---------------------------------------------
def _formula_free(cells: List[List[str]], r0: int, c: int, rows: range) -> List[Tuple[int, int]]:
    """Runs of consecutive rows in column c whose cell is NOT a formula."""
    runs, start, prev = [], None, None
    for r in rows:
        row = cells[r - r0] if 0 <= r - r0 < len(cells) else []
        v = row[c - 1] if c - 1 < len(row) else ""
        ok = not str(v).startswith("=")
        if ok and start is None:
            start = r
        if not ok and start is not None:
            runs.append((start, prev))
            start = None
        prev = r
    if start is not None:
        runs.append((start, prev))
    return runs


def find_tab(sh) -> str:
    """THE Roadtrips tab. Eve 11/30: one tab for the whole three weeks, reset
    in place every Monday -- never a new tab. Its name keeps the first week's
    date; which week it holds is in C3."""
    tabs = [w.title for w in sh.worksheets() if w.title.startswith(TAB_PREFIX)]
    if not tabs:
        raise SystemExit(f"no '{TAB_PREFIX}...' tab in the Sales Board workbook")
    if len(tabs) > 1:
        raise SystemExit(f"more than one Roadtrips tab {tabs} -- which one is live? "
                         "Delete or rename the extra one.")
    return tabs[0]


def header_week(top: List[List[str]], lay: dict, year: int) -> Optional[dt.date]:
    """The Sunday the tab's C3 header ('WE 11/30 - 12/6') ends on."""
    r3 = top[2] if len(top) > 2 else []
    h = str(r3[lay["name"] - 1]) if lay["name"] - 1 < len(r3) else ""
    nums = re.findall(r"(\d{1,2})\s*/\s*(\d{1,2})", h)
    if len(nums) < 2:
        return None
    m, d = int(nums[1][0]), int(nums[1][1])
    best = None
    for y in (year - 1, year, year + 1):
        try:
            cand = dt.date(y, m, d)
        except ValueError:
            continue
        if best is None or abs((cand - dt.date(year, 12, 1)).days) < abs((best - dt.date(year, 12, 1)).days):
            best = cand
    return best


def reset_plan(lay: dict, tab: str, vals: List[List], last_row: int,
               new_we: dt.date) -> Tuple[List[dict], List[str]]:
    """Monday (Eve 11/30): the closed week -> LAST WEEK'S TOTALS, last week ->
    PRIOR WEEK'S TOTALS, then the header + day numbers for the new week.

    `vals` = the tab's computed values from row 4 down to `last_row` (column A
    first). Every header the two sections share moves, knocks and Talk-To's
    included. Pure: no Sheet calls. The day inputs are cleared separately."""
    t = f"'{tab}'!"
    run_b, last_b, prior_b = (lay["blocks"].get(k, {}) for k in ("running", "last", "prior"))
    writes, lines = [], []

    def col_vals(c):
        return [[(row[c - 1] if c - 1 < len(row) else "")] for row in vals]

    for dest, src, name in ((prior_b, last_b, "LAST -> PRIOR"),
                            (last_b, run_b, "RUNNING -> LAST")):
        moved = [h for h in dest if h in src]
        for h in moved:
            writes.append({"range": t + f"{a1(4, dest[h])}:{a1(last_row, dest[h])}",
                           "values": col_vals(src[h])})
        lines.append(f"  {name}: {', '.join(moved)}")
    writes.append({"range": t + a1(3, lay["name"]), "values": [[week_header(new_we)]]})
    mon = new_we - dt.timedelta(days=6)
    for wd, cols in lay["days"].items():
        writes.append({"range": t + a1(2, cols["_start"]),
                       "values": [[(mon + dt.timedelta(days=wd)).day]]})
    lines.append(f"  header -> {week_header(new_we)!r}, day numbers "
                 f"{mon.day}..{new_we.day}")
    return writes, lines


def reset_week(sh, tab: str, lay: dict, new_we: dt.date) -> None:
    """Do the Monday reset on the live tab. The moves are written as VALUES:
    the closed week's running totals are formulas over the day blocks, and the
    day blocks are about to be cleared."""
    t = f"'{tab}'!"
    reps, _ = roster(sh, tab, lay)
    if not reps:
        print("  reset: no reps on the tab -- nothing to move")
        return
    last_row = max(r for r, _, _ in reps)
    right = max(max(b.values()) for b in lay["blocks"].values() if b)
    rng = t + f"A4:{a1(last_row, right)}"
    vals = sh.values_get(rng, params={"valueRenderOption": "UNFORMATTED_VALUE"}).get("values", [])
    # a Last/Prior column that is a FORMULA on this tab stays a formula
    form = sh.values_get(rng, params={"valueRenderOption": "FORMULA"}).get("values", [])
    for k in ("last", "prior"):
        for h, c in list(lay["blocks"].get(k, {}).items()):
            if any(str(row[c - 1]).startswith("=") for row in form if c - 1 < len(row)):
                del lay["blocks"][k][h]
    writes, lines = reset_plan(lay, tab, vals, last_row, new_we)
    print("\n".join(lines))
    sh.values_batch_update({"valueInputOption": "RAW", "data": writes})

    # the closed week's day inputs (numbers + roll-call letters), never a formula
    cells = sh.values_get(t + f"A4:{a1(last_row, max(lay['day_inputs']))}",
                          params={"valueRenderOption": "FORMULA"}).get("values", [])
    ranges = []
    for c in lay["day_inputs"]:
        for r1, r2 in _formula_free(cells, 4, c, range(4, last_row + 1)):
            ranges.append(t + f"{a1(r1, c)}:{a1(r2, c)}")
    if ranges:
        # gspread's first positional arg is the QUERY PARAMS: a bare list there
        # cleared nothing (12/14: the week rolled but last week's days stayed)
        sh.values_batch_clear(body={"ranges": ranges})
    print(f"  reset: {len(ranges)} day-input range(s) cleared -- {tab!r} now holds "
          f"{week_header(new_we)}")


# --- knocks (called by alphalete_production.tk_fill, every 15 minutes) ---------
# OwnerVille name tags a guest-pass rep may carry ('... GP', '... Road Trip').
_KNOCK_TAGS = ("gp road trip", "gp roadtrip", "gp rt", "road trip", "roadtrip",
               "gp", "rt")


def _strip_tags(name: str) -> str:
    n = " ".join(str(name or "").split())
    low = n.lower()
    for tag in _KNOCK_TAGS:
        if low.endswith(" " + tag) and len(low.split()) - len(tag.split()) >= 2:
            return n[: len(n) - len(tag) - 1].strip()
    return n


def fill_knocks(ss, day: dt.date, knocks: Dict[str, int], talks: Dict[str, int],
                *, apply: bool, retry, logfn=print) -> None:
    """Eve 11/30: Kareem's and Oren's people knock on a guest pass in Raf's
    OwnerVille (TeleMapper), so their TK + Talk-To's come off the SAME pull
    tk_fill already makes for our board -- written into the Roadtrips tab by
    tk_fill's own fill_tab (only raises, never touches a typed letter).
    `knocks`/`talks` must be the pull BEFORE the Carlos guest split: a '... GP'
    name would otherwise be taken as Carlos's and never reach us."""
    if not (FIRST_DAY <= day <= LAST_DAY):
        return
    from automations.alphalete_production import tk_fill as TK
    ws = ss.worksheet(find_tab(ss))
    rows = TK.roster(ws.get_all_values())
    k2: Dict[str, int] = {}
    t2: Dict[str, int] = {}
    for src, dst in ((knocks, k2), (talks, t2)):
        for nm, n in src.items():
            clean = _strip_tags(nm)
            m, _u, _a = TK.match_rows({clean: n}, rows)
            if m:
                dst[clean] = max(dst.get(clean, 0), n)
    logfn(f"roadtrips: {len(k2)} of the tab's {len(rows)} rep(s) knocked in Raf's "
          f"ownerville on {day} ({sum(k2.values())} knocks)")
    if k2 or t2:
        TK.fill_tab(ws, day, k2, t2, apply=apply, retry=retry)


# --- the post ------------------------------------------------------------------
def render_png(sh, tab: str, lay: dict, last_rep_row: int, through: int, out: Path) -> Path:
    """Copy -> show only the useful columns, hide blank rows, sort by this
    week's Apps -> PNG -> delete the copy. The live tab is never touched."""
    from automations.alphalete_production import capture as CAP
    ws = sh.worksheet(tab)
    for w in sh.worksheets():                          # leftover from a crash
        if w.title == TMP_TAB:
            CAP._delete_gid(sh, w.id)
    rep = sh.batch_update({"requests": [{"duplicateSheet": {
        "sourceSheetId": ws.id, "insertSheetIndex": 0, "newSheetName": TMP_TAB}}]})
    gid = rep["replies"][0]["duplicateSheet"]["properties"]["sheetId"]
    try:
        show = {lay["name"] - 1}                       # 0-based for _hide_cols
        if lay.get("running_apps"):
            ra = lay["running_apps"]
            show |= {ra - 1, ra, ra + 1, ra + 2, ra + 3}            # Apps..NL
        for wd in range(through + 1):
            show.add(lay["days"][wd]["Apps"] - 1)
        show |= {c - 1 for c in lay["sections"]["last"].values()}
        show.add(lay["team"] - 1)
        ncols = max(show) + 1
        reqs = CAP._hide_cols(gid, show, ncols)
        reqs.append({"setBasicFilter": {"filter": {
            "range": {"sheetId": gid, "startRowIndex": 2, "endRowIndex": last_rep_row,
                      "startColumnIndex": 0, "endColumnIndex": ncols},
            "filterSpecs": [{"columnIndex": lay["name"] - 1,
                             "filterCriteria": {"hiddenValues": [""]}}],
            "sortSpecs": ([{"dimensionIndex": lay["running_apps"] - 1,
                            "sortOrder": "DESCENDING"}] if lay.get("running_apps") else []),
        }}})
        sh.batch_update({"requests": reqs})
        rng = f"A1:{a1(last_rep_row, ncols)}"
        return CAP._export_png(gid, rng, out, CAP._access_token())
    finally:
        CAP._delete_gid(sh, gid)


PARENT_LINE = f":{POST_REACT}: {POST_TITLE}"


def with_parent_line(text: str) -> Optional[str]:
    """The 🐺 parent's text plus the Roadtrips line, or None if it has it."""
    if POST_TITLE in (text or ""):
        return None
    return (text or "").rstrip() + "\n" + PARENT_LINE


def add_parent_line(client, channel: str, ts: str) -> None:
    """Eve: 'a line in the original post saying Roadtrips Sales board'. The
    parent is Lucy's own message, so Lucy can edit it."""
    try:
        msgs = client.conversations_replies(channel=channel, ts=ts, limit=1).get("messages", [])
        new = with_parent_line(msgs[0].get("text", "") if msgs else "")
        if new is None:
            return
        client.chat_update(channel=channel, ts=ts, text=new)
        try:
            client.reactions_add(channel=channel, timestamp=ts, name=POST_REACT)
        except Exception:                                  # noqa: BLE001
            pass
        print(f"  {channel}: added '{POST_TITLE}' line to the parent")
    except Exception as e:                                 # noqa: BLE001
        print(f"  {channel}: could not edit the parent ({type(e).__name__}: {e})")


def post_png(png: Path, today: dt.date) -> None:
    """Reply into today's 'Alphalete Production' thread, every channel it lives
    in. Never twice: a caption already in the thread is skipped."""
    from automations.alphalete_production import slack_post as SP
    from automations.shared import slack_metrics_post as smp
    client = smp._client()
    caption = SP.reply_caption({"title": POST_TITLE}, today)
    missing = []
    for ch in [SP.CHANNEL] + smp.mirror_channels(SP.CHANNEL):
        ts = SP.find_thread_ts(client, ch, today)
        if not ts:
            missing.append(ch)
            continue
        add_parent_line(client, ch, ts)
        if caption.strip() in SP._posted_captions(client, ch, ts):
            print(f"  {ch}: already in today's thread")
            continue
        SP._upload(client, ch, ts, png, caption)
        print(f"  {ch}: posted into thread {ts}")
    if missing:
        raise SystemExit(f"no 'Alphalete Production' thread today in {missing} -- "
                         "it posts after alphalete_production; rerun once that is up")


# --- main ----------------------------------------------------------------------
def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--apply", action="store_true", help="write the tab (default: preview)")
    ap.add_argument("--post", action="store_true",
                    help="post the tab's image into today's Alphalete Production thread")
    ap.add_argument("--only", choices=("days", "last", "prior"), action="append",
                    help="fill these parts from Tableau (repeatable); default: days. "
                         "last/prior are a hand backfill -- every Monday the tab "
                         "moves its own totals")
    ap.add_argument("--no-reset", action="store_true",
                    help="Monday: fill + post Sunday but do NOT reset the tab")
    ap.add_argument("--today", help="YYYY-MM-DD, for testing")
    ap.add_argument("--tab", help="override the tab name")
    ap.add_argument("--from-dir", help="read ps_<WE>.csv from here instead of Tableau")
    a = ap.parse_args(argv)

    today = dt.date.fromisoformat(a.today) if a.today else dt.date.today()
    day = today - dt.timedelta(days=1)                 # the day being reported
    if day > LAST_DAY:
        print(f"Roadtrip board ended {LAST_DAY} -- nothing to do.")
        return 0
    parts = set(a.only or ("days",))
    we = week_ending(day)
    through = day.weekday()

    from automations.recruiting_report.fill import open_by_key
    sh = open_by_key(SHEET_ID)
    tab = a.tab or find_tab(sh)
    top = sh.values_get(f"'{tab}'!A1:EZ3")["values"]
    lay = layout(top)
    holds = header_week(top, lay, today.year)
    print(f"Roadtrip board -> {tab!r} holds WE {holds}; reporting {day} "
          f"({', '.join(sorted(parts))})")
    if "days" in parts and holds != we:
        if holds == we + dt.timedelta(days=7):
            print(f"  already reset for the week after {we} -- {day} was filled and "
                  "posted before the reset. Nothing to do.")
            return 0
        raise SystemExit(f"the tab's header says WE {holds}, but {day} is in WE {we} "
                         "-- fix C3 (or run with --tab) before filling")

    weeks = {"last": we - dt.timedelta(days=7), "prior": we - dt.timedelta(days=14)}
    need = {k: w for k, w in weeks.items() if k in parts}
    if "days" in parts:
        need["days"] = we
    if a.from_dir:
        paths = {w: Path(a.from_dir) / f"ps_{w.isoformat()}.csv" for w in need.values()}
    else:
        paths = download_weeks(sorted(set(need.values())), OUT_DIR)
    crosstabs = {w: read_crosstab(p) for w, p in paths.items()}

    days = None
    if "days" in parts:
        if not tracker_has_day(crosstabs[we], through):
            print(f"STALE: Tableau has no sales at all on {day} yet -- nothing written.")
            return EXIT_STALE
        days = week_days(crosstabs[we])
    sales = {k: totals(week_days(crosstabs[w])) for k, w in weeks.items() if k in parts}

    reps, free = roster(sh, tab, lay)
    current: Dict[Tuple[int, int], str] = {}
    if days is not None and reps:
        last_row = max(r for r, _, _ in reps)
        hi = max(lay["days"][wd][k] for wd in range(through + 1) for k in METRICS)
        grid = sh.values_get(f"'{tab}'!A4:{a1(last_row, hi)}").get("values", [])
        for i, row in enumerate(grid):
            for j, v in enumerate(row):
                current[(4 + i, j + 1)] = v

    writes, lines = plan(reps, free, sales, lay, tab, days=days,
                         through=through if days is not None else -1, current=current)
    print("\n".join(lines))

    next_we = we + dt.timedelta(days=7)
    resets = ("days" in parts and through == 6 and not a.no_reset
              and next_we - dt.timedelta(days=6) <= LAST_DAY)
    if not a.apply:
        print(f"\nPREVIEW -- {len(writes)} cell(s) would be written."
              + (f" Then (Monday) the tab would reset to {week_header(next_we)}."
                 if resets else "") + " Re-run with --apply.")
        return 0
    if writes:
        sh.values_batch_update({"valueInputOption": "RAW", "data": writes})
    print(f"\nWROTE {len(writes)} cell(s) to {tab!r}.")

    if a.post:
        reps, _ = roster(sh, tab, lay)
        last_row = max(r for r, _, _ in reps)
        png = render_png(sh, tab, lay, last_row, through,
                         OUT_DIR / f"roadtrips_{today.isoformat()}.png")
        print(f"  image: {png}")
        post_png(png, today)

    # Monday, after Sunday is filled AND posted: the same tab starts the new
    # week. Not after the last week (Eve: 'esto tambien se corta el 20').
    if resets:
        print(f"\nMONDAY RESET -> {week_header(next_we)}")
        reset_week(sh, tab, lay, next_we)
    return 0


if __name__ == "__main__":
    sys.exit(main())
