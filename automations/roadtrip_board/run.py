"""Roadtrip Sales Board -- the visiting offices' sales, from Tableau.

WHAT (Raf, Loom 2026-11-28): Kareem Abdul Sultan's and Oren Shezaf's people
are training in Raf's office for three weeks. Eve made ONE tab for them,
`Roadtrips WE <m>.<d>` in the Alphalete SALES BOARD workbook, laid out like the
normal Sales Board. This fills its LAST WEEK'S and PRIOR WEEK'S TOTALS from
Tableau. It stops on 2026-12-20 ("once the 20th hits it can just stop").

WHO IS ON IT
  * Kareem: ALL his reps (Raf: "All of Kareem's reps"). A Kareem rep who sold
    but has no row is ADDED to the next empty row, Team = 'Kareem Sultan'.
  * Oren: ONLY the 14 names Raf sent (Raf: "I only care about these 14 guys").
    Nobody of Oren's is ever added -- an Oren rep with no row is ignored.
  * A row with NO Team (Michael Madison, 11/30) gets its Team filled when its
    name turns up under one of the two owners.

WHY TABLEAU AND NOT SARAPLUS: they sell under their OWN offices' dealer codes,
so Raf's SaraPlus (what the normal board reads) never sees their sales.
Source: Tableau ATTTRACKER2_1-D2D -> PRODUCTSALESSUMMARY4WK -> crosstab sheet
'Sales By ICD (Weekly View)', pinned per week with 'Sale Date Week Ending
(mon-sun)' -> rows Owner Name / Rep / Product Type (Broken Out), Mon..Sun.

THE COLUMNS (same reading as the normal board, calc.py):
    NEW INTERNET -> INT    UPGRADE INTERNET -> INT UP
    VIDEO        -> DTV    WIRELESS         -> NL
    Apps = INT + DTV + NL  (upgrades left out, like the board's own formula)
Knocks (TK) are NOT filled: before they came here they knocked in their own
offices' OwnerVille, which we can't read.

Columns are found by their row-1 section label + row-3 header, the name column
by its 'WE ...' header, never by letter (CLAUDE.md: no hardcoded columns).

MUST RUN ON A LUCY (Tableau SSO rides OwnerVille):
    lucy rerun roadtrip_board                 # preview, writes nothing
    lucy rerun roadtrip_board --apply         # writes the tab
Locally, `--from-dir <folder>` reads crosstabs already downloaded instead.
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
LAST_DAY = dt.date(2026, 12, 20)

# Tableau owner name -> (Team dropdown value on the tab, add missing reps?)
OWNERS: Dict[str, Tuple[str, bool]] = {
    "Kareem Abdul Sultan": ("Kareem Sultan", True),
    "Oren Shezaf": ("Oren Shezaf", False),
}

PRODUCT_TO_COL = {
    "NEW INTERNET": "INT",
    "UPGRADE INTERNET": "INT UP",
    "VIDEO": "DTV",
    "WIRELESS": "NL",
}
METRICS = ("INT", "INT UP", "DTV", "NL")
SECTIONS = {"last": "LAST WEEK'S TOTALS", "prior": "PRIOR WEEK'S TOTALS"}


# --- dates -------------------------------------------------------------------
def week_ending(day: dt.date) -> dt.date:
    """The Sunday that ends `day`'s Mon-Sun week."""
    return day + dt.timedelta(days=(6 - day.weekday()))


def tab_name(we: dt.date) -> str:
    return f"{TAB_PREFIX}{we.month}.{we.day}"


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


def week_sales(path: Path) -> Dict[str, Dict[str, Dict[str, int]]]:
    """{owner: {rep: {INT, INT UP, DTV, NL}}} for the two visiting owners.
    Sums the weekday columns only -- 'Product Total' already is their sum."""
    rows = read_crosstab(path)
    hdr = [h.strip().lower() for h in rows[0]]
    day_cols = [i for i in range(3, len(hdr)) if "total" not in hdr[i]]
    owners = {norm(o): o for o in OWNERS}
    out: Dict[str, Dict[str, Dict[str, int]]] = {o: {} for o in OWNERS}
    for r in rows[1:]:
        if len(r) < 4:
            continue
        owner = owners.get(norm(r[0]))
        rep, ptype = (r[1] or "").strip(), (r[2] or "").strip().upper()
        if not owner or not rep or rep.lower() == "total" or ptype not in PRODUCT_TO_COL:
            continue
        n = 0
        for i in day_cols:
            cell = (r[i] if i < len(r) else "").replace(",", "").strip()
            if cell.isdigit():
                n += int(cell)
        rec = out[owner].setdefault(rep, {m: 0 for m in METRICS})
        rec[PRODUCT_TO_COL[ptype]] += n
    return out


# --- the tab -------------------------------------------------------------------
def a1(row: int, col: int) -> str:
    from gspread.utils import rowcol_to_a1
    return rowcol_to_a1(row, col)


def layout(top: List[List[str]]) -> dict:
    """Column numbers by label: name, team, and each section's metric columns."""
    r1 = top[0] if top else []
    r3 = top[2] if len(top) > 2 else []
    lay = {"name": None, "team": None, "sections": {}}
    for i, h in enumerate(r3, 1):
        if str(h).strip().upper().startswith("WE ") and lay["name"] is None:
            lay["name"] = i
    for i, h in enumerate(r1, 1):
        if str(h).strip().lower() == "team":
            lay["team"] = i
    starts = sorted((i, str(h).strip().upper()) for i, h in enumerate(r1, 1) if str(h).strip())
    for key, label in SECTIONS.items():
        at = [i for i, h in starts if h == label]
        if not at:
            continue
        start = at[0]
        nxt = min([i for i, _ in starts if i > start] or [len(r3) + 1])
        cols = {}
        for c in range(start, nxt):
            h = str(r3[c - 1]).strip().upper() if c - 1 < len(r3) else ""
            if h == "APPS" and "Apps" not in cols:
                cols["Apps"] = c
            elif h in METRICS and h not in cols:
                cols[h] = c
        lay["sections"][key] = cols
    missing = [k for k in ("name", "team") if not lay[k]]
    missing += [f"{SECTIONS[k]} {m}" for k in SECTIONS
                for m in ("Apps",) + METRICS if m not in lay["sections"].get(k, {})]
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


def plan(reps, free, sales_by_week: Dict[str, dict], lay: dict, tab: str):
    """The cell writes, plus a printable report. Pure: no Sheet calls."""
    t = f"'{tab}'!"
    team_of = {v[0]: k for k, v in OWNERS.items()}       # dropdown -> owner
    writes: List[dict] = []
    lines: List[str] = []
    rows = list(reps)

    # every rep either owner sold with, across the weeks we fill
    sellers: Dict[str, set] = {o: set() for o in OWNERS}
    for wk in sales_by_week.values():
        for o in OWNERS:
            sellers[o] |= {r for r, m in wk[o].items() if any(m.values())}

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
            lines.append(f"  added: {rep} ({team}) on row {row}")

    # the numbers
    for key, wk in sales_by_week.items():
        cols = lay["sections"][key]
        lines.append(f"\n  {SECTIONS[key]}")
        for row, name, team in sorted(rows, key=lambda x: x[0]):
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


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--apply", action="store_true", help="write the tab (default: preview)")
    ap.add_argument("--today", help="YYYY-MM-DD, for testing")
    ap.add_argument("--tab", help="override the tab name")
    ap.add_argument("--from-dir", help="read ps_<WE>.csv from here instead of Tableau")
    a = ap.parse_args(argv)

    today = dt.date.fromisoformat(a.today) if a.today else dt.date.today()
    if today > LAST_DAY:
        print(f"Roadtrip board ended {LAST_DAY} -- nothing to do.")
        return 0
    running = week_ending(today)
    weeks = {"last": running - dt.timedelta(days=7), "prior": running - dt.timedelta(days=14)}
    tab = a.tab or tab_name(running)
    print(f"Roadtrip board -> tab {tab!r}; last WE {weeks['last']}, prior WE {weeks['prior']}")

    if a.from_dir:
        paths = {we: Path(a.from_dir) / f"ps_{we.isoformat()}.csv" for we in weeks.values()}
    else:
        paths = download_weeks(sorted(set(weeks.values())), OUT_DIR)
    sales = {k: week_sales(paths[we]) for k, we in weeks.items()}

    from automations.recruiting_report.fill import open_by_key
    sh = open_by_key(SHEET_ID)
    top = sh.values_get(f"'{tab}'!A1:EZ3")["values"]
    lay = layout(top)
    reps, free = roster(sh, tab, lay)
    writes, lines = plan(reps, free, sales, lay, tab)
    print("\n".join(lines))

    if not a.apply:
        print(f"\nPREVIEW -- {len(writes)} cell(s) would be written. Re-run with --apply.")
        return 0
    sh.values_batch_update({"valueInputOption": "RAW", "data": writes})
    print(f"\nWROTE {len(writes)} cell(s) to {tab!r}.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
