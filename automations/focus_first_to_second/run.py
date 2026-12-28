"""'Recruiting 1st to 2nd Data' on each owner's ATT Program - Focus Report tab.

Rafael, #lucy-projects 2026-12-27: the block already on his 'NEW Focus Report',
on every owner "we do interviews for that are also on the att program focus
report", each on their own tab.

SOURCE   ARS Interview Tracker - data -> 'Interviews' (Camila's web), one row
         per interview. NOT the ARS REPORT workbooks: most offices stopped
         being filled there around 12/7/2026. Checked 2026-12-27 against Raf's
         own block: WE 12/13, 12/20 and 12/27 identical, older weeks within a
         few interviews.
WEEK     by 'Date 1st Rd', Mon-Sat, in the column of the Sunday that ends it.
COUNTS   Qualified / Disqualified / Declined = Qualify column 'Qualify' /
         'Disqualify' / 'Disqualify - Declined'. Answered / Not Contacted =
         Answer Call column. Booked = 'Booked to 2nd Rd' column.
RATES    first three / (Qualified + Disqualified + Declined); last three /
         Qualified. Same math as Raf's block.
WHO      a visible owner tab whose office logged a 1st round in the last
         ACTIVE_DAYS days, plus any tab that already has the block. Raf's own
         tab is left out: he has the block in All in One Local Office - Raf.

Rows are only ever inserted (once, under NOTES), never deleted. Rows and weeks
are found by label and date. Dry run unless --live.

    python -m automations.focus_first_to_second.run                       # all, dry
    python -m automations.focus_first_to_second.run --tab "Rashad Reed" --live
    python -m automations.focus_first_to_second.run --all --live
"""
from __future__ import annotations

import argparse
import datetime as dt
import sys
from collections import Counter, defaultdict
from typing import Dict, List, Optional, Tuple

from automations.first_to_second_below_mark import ars_reports, web_roster
from automations.raf_all_in_one_focus.run import (
    ARS_KEY, H_RECRUIT, RECRUIT_ROWS, a1col, last_sunday, norm)
from automations.recruiting_report import fill

ACTIVE_DAYS = 14
FIRST_WEEK = dt.date(2026, 7, 26)   # the tracker starts here; earlier rows are strays
STALE_DAYS = 7                 # newest interview older than this = web not filled
SKIP_TABS = {"raf hidalgo"}
BLOCK = [""] + [H_RECRUIT] + RECRUIT_ROWS      # the blank is the spacer row
RATES = {"Qualified Retention": "Qualified",
         "Disqualified Retention": "Disqualified",
         "Declined Retention": "Declined",
         "Answered Retention": "Answered", "Booked Retention": "Booked",
         "Not Contacted Retention": "Not Contacted"}
Weeks = Dict[dt.date, Dict[str, int]]


# ------------------------------------------------------------------ source
def weekly_counts(interviews: List[List[str]]) -> Dict[str, Weeks]:
    """{office id: {week-ending Sunday: counts}}"""
    head = [h.strip() for h in interviews[0]]
    ix = {c: head.index(c) for c in ("office", "Date 1st Rd", "Qualify",
                                     "Answer Call", "Booked to 2nd Rd")}
    out: Dict[str, Dict[dt.date, Counter]] = defaultdict(dict)
    for row in interviews[1:]:
        def g(c):
            return norm(row[ix[c]]) if ix[c] < len(row) else ""
        day, office = web_roster._date(g("Date 1st Rd")), g("office")
        if not office or day is None or day.weekday() == 6:
            continue
        wk = day + dt.timedelta(days=6 - day.weekday())
        if wk < FIRST_WEEK:
            continue
        c = out[office].setdefault(wk, Counter())
        c["qualified"] += g("Qualify") == "qualify"
        c["disqualified"] += g("Qualify") == "disqualify"
        c["declined"] += g("Qualify") == "disqualify - declined"
        c["answered"] += g("Answer Call") == "answered"
        c["not_contacted"] += g("Answer Call") == "not contacted"
        c["booked"] += g("Booked to 2nd Rd") == "booked"
    return out


def match_tabs(tabs: List[str], offices: List[List[str]]) -> Dict[str, str]:
    """{tab title: office id}. No match is safer than a wrong one."""
    names = web_roster.load_names()
    index = {}
    for r in offices[1:]:
        if len(r) < 2 or not r[0].strip():
            continue
        name = " ".join(r[1].split())
        if "funnel" in name.lower():           # a second account, not the owner's own
            continue
        for n in {name, names.get(name.lower(), name)}:
            index[ars_reports._key(n)] = (r[0].strip().lower(), n)
    out = {}
    for t in tabs:
        if norm(t) in SKIP_TABS or "test" in norm(t).split():
            continue
        hit = ars_reports.find_tab(t, index, {})
        if hit is None:                        # two spellings of ONE office still count
            want = set(ars_reports._tokens(t))
            ids = {oid for oid, n in index.values()
                   if ars_reports._tokens(n)[:1] == ars_reports._tokens(t)[:1]
                   and (want <= set(ars_reports._tokens(n))
                        or set(ars_reports._tokens(n)) <= want)}
            if len(ids) == 1:
                hit = (ids.pop(), "")
        if hit:
            out[t] = hit[0]
    twice = [o for o, n in Counter(out.values()).items() if n > 1]
    if twice:
        raise RuntimeError(f"two tabs match the same office: "
                           f"{[(t, o) for t, o in out.items() if o in twice]}")
    return out


# ------------------------------------------------------------------ sheet
def block_rows(col_b: List[str]) -> Optional[Dict[str, int]]:
    """{label: 1-indexed row} of an existing block, None when there is none.
    Raises if a label is missing: half a block must not be written into."""
    top = next((i for i, v in enumerate(col_b, 1) if norm(v) == norm(H_RECRUIT)), None)
    if top is None:
        return None
    rows = {H_RECRUIT: top}
    for i in range(top + 1, len(col_b) + 1):
        if not norm(col_b[i - 1]):
            break
        for l in RECRUIT_ROWS:
            if norm(l) == norm(col_b[i - 1]):
                rows.setdefault(l, i)
    missing = [l for l in RECRUIT_ROWS if l not in rows]
    if missing:
        raise LookupError(f"block is missing row(s): {', '.join(missing)}")
    return rows


def cells_for(rows: Dict[str, int], cols: Dict[dt.date, int], weeks: Weeks,
              closed: dt.date) -> List[Tuple[int, int, object]]:
    out: List[Tuple[int, int, object]] = []
    for wk in sorted(weeks):
        if wk > closed or wk not in cols:
            continue
        L = a1col(cols[wk])
        for label, key in ARS_KEY.items():
            out.append((rows[label], cols[wk], weeks[wk][key]))
        q, di, de = (f"{L}{rows[x]}" for x in ("Qualified", "Disqualified", "Declined"))
        for label, num in RATES.items():
            den = f"({q}+{di}+{de})" if num in ("Qualified", "Disqualified", "Declined") else q
            out.append((rows[label], cols[wk], f"=IFERROR({L}{rows[num]}/{den},0)"))
    return out


def _rgb(h: str) -> dict:
    return {k: int(h[i:i + 2], 16) / 255 for k, i in (("red", 1), ("green", 3), ("blue", 5))}


def insert_requests(sheet_id: int, after: int, rows: Dict[str, int],
                    cols: Dict[dt.date, int], cells) -> List[dict]:
    """Insert + labels + numbers + look, as ONE batch: all of it lands or none."""
    white, black = _rgb("#ffffff"), _rgb("#000000")
    thin, thick = {"style": "SOLID", "color": black}, {"style": "SOLID_THICK", "color": black}
    last = max(cols.values())
    by_cell = {(r, c): v for r, c, v in cells}
    header = {c: f"={a1col(c)}$1" for c in cols.values()}
    first_of_group, last_of_group = {"Qualified", "Answered"}, {"Declined Retention",
                                                                 "Not Contacted Retention"}
    data = []
    for label in [H_RECRUIT] + RECRUIT_ROWS:
        r, vals = rows[label], []
        for c in range(1, last + 1):
            bg, fg, v = white, black, by_cell.get((r, c))
            if label == H_RECRUIT and c >= 2:
                bg, fg, v = _rgb("#434343"), white, header.get(c)
            elif c == 2:
                bg = _rgb("#f3f3f3" if label in RATES else
                          "#8e7cc3" if label in ("Qualified", "Disqualified", "Declined")
                          else "#e69138")
            if c == 2:
                v = label
            f = {"backgroundColor": bg, "horizontalAlignment": "CENTER",
                 "verticalAlignment": "MIDDLE",
                 "textFormat": {"fontFamily": "Calibri", "fontSize": 12, "bold": True,
                                "foregroundColor": fg}}
            if label == H_RECRUIT and c > 2:
                f["numberFormat"] = {"type": "DATE", "pattern": "m/d/yy"}
            elif c > 2:
                f["numberFormat"] = ({"type": "PERCENT", "pattern": "0%"} if label in RATES
                                     else {"type": "NUMBER", "pattern": "#,##0"})
            if c >= 2:
                f["borders"] = {"left": thin, "right": thin,
                                "top": thick if label == H_RECRUIT or label in first_of_group else thin,
                                "bottom": thick if label in last_of_group else thin}
            cell = {"userEnteredFormat": f}
            if v is not None:
                cell["userEnteredValue"] = (
                    {"numberValue": v} if isinstance(v, int) else
                    {"formulaValue": v} if v.startswith("=") else {"stringValue": v})
            vals.append(cell)
        data.append({"values": vals})
    return [
        {"insertDimension": {"range": {"sheetId": sheet_id, "dimension": "ROWS",
                                       "startIndex": after, "endIndex": after + len(BLOCK)},
                             "inheritFromBefore": False}},
        {"updateDimensionProperties": {
            "range": {"sheetId": sheet_id, "dimension": "ROWS",
                      "startIndex": after, "endIndex": after + len(BLOCK)},
            "properties": {"pixelSize": 21, "hiddenByUser": False},
            "fields": "pixelSize,hiddenByUser"}},
        {"updateCells": {"start": {"sheetId": sheet_id, "rowIndex": rows[H_RECRUIT] - 1,
                                   "columnIndex": 0},
                         "rows": data, "fields": "userEnteredValue,userEnteredFormat"}},
    ]


def fill_tab(ws, weeks: Weeks, closed: dt.date, live: bool) -> str:
    values = fill._retry(ws.get_all_values)
    col_b = [r[1] if len(r) > 1 else "" for r in values]
    cols = fill.find_sunday_columns(values)
    if not cols:
        raise LookupError("no week dates on row 1")
    rows = block_rows(col_b)
    is_new = rows is None
    if is_new:
        notes = next((i for i, v in enumerate(col_b, 1) if norm(v) == "notes"), None)
        if notes is None:
            raise LookupError("no NOTES row in column B")
        rows = {l: notes + 1 + i for i, l in enumerate(BLOCK) if l}
    cells = cells_for(rows, cols, weeks, closed)
    if not cells:
        raise LookupError("no week on the tab matches the interview data")
    done = sorted(w for w in weeks if w <= closed and w in cols)
    if live:
        if is_new:
            fill._retry(ws.spreadsheet.batch_update, {
                "requests": insert_requests(ws.id, notes, rows, cols, cells)})
        else:
            fill._retry(ws.batch_update,
                        [{"range": f"{a1col(c)}{r}", "values": [[v]]} for r, c, v in cells],
                        value_input_option="USER_ENTERED")
    n = weeks[done[-1]]
    return (f"{'adds' if is_new else 'updates'} rows {rows[H_RECRUIT]}-{max(rows.values())}, "
            f"{len(done)} weeks {done[0]:%m/%d}-{done[-1]:%m/%d}; latest: "
            + ", ".join(f"{l} {n[k]}" for l, k in ARS_KEY.items()))


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--tab", action="append", default=[], help="only this owner tab")
    ap.add_argument("--all", action="store_true", help="needed with --live to write every tab")
    ap.add_argument("--live", action="store_true", help="write (default: dry run)")
    ap.add_argument("--dry-run", action="store_true", help="never write, even with --live")
    args = ap.parse_args(argv)
    args.live = args.live and not args.dry_run
    if not args.live:                          # a rehearsal must not turn the Hub card green
        from automations.shared import hub_autopublish
        hub_autopublish.nothing_to_report()
    if args.live and not (args.tab or args.all):
        ap.error("--live needs --tab or --all")
    today = dt.date.today()
    closed = last_sunday(today)

    gc = fill._client()
    gc.set_timeout(180)       # the tracker stalled for minutes on 2026-12-27: fail, don't hang
    got = fill._retry(fill.open_by_key(web_roster.WEB_SHEET_ID, client=gc).values_batch_get,
                      ["'Offices'!A:B", "'Interviews'!A:Q"])["valueRanges"]
    offices, interviews = got[0].get("values", []), got[1].get("values", [])
    newest = web_roster.newest_day(interviews)
    if newest is None or (today - newest).days > STALE_DAYS:
        raise RuntimeError(f"ARS web tracker's newest interview is {newest}: not filling "
                           f"old numbers as if they were current")
    counts = weekly_counts(interviews)
    head = [h.strip() for h in interviews[0]]
    c_off, c_day = head.index("office"), head.index("Date 1st Rd")
    since = today - dt.timedelta(days=ACTIVE_DAYS)
    active = {r[c_off].strip().lower() for r in interviews[1:] if len(r) > c_day
              and (web_roster._date(r[c_day]) or dt.date.min) >= since}

    sh = fill.open_by_key(fill.SPREADSHEET_ID, client=gc)
    sheets = {w.title: w for w in sh.worksheets() if not w._properties.get("hidden")}
    matched = match_tabs(list(sheets), offices)
    idle = [t for t, o in matched.items() if o not in active]
    if idle:                                   # keep a block we already added current
        got = fill._retry(sh.values_batch_get,
                          ["'%s'!B:B" % t.replace("'", "''") for t in idle])["valueRanges"]
        idle = [t for t, v in zip(idle, got)
                if not any(r and norm(r[0]) == norm(H_RECRUIT) for r in v.get("values", []))]
    todo = {t: o for t, o in matched.items() if t not in idle}
    unknown = [t for t in args.tab if t not in todo]
    if unknown:
        raise SystemExit(f"not an owner tab we interview for: {unknown}")
    if args.tab:
        todo = {t: o for t, o in todo.items() if t in args.tab}
    print(f"{'LIVE' if args.live else 'DRY RUN'}: ATT Program - Focus Report, "
          f"{len(todo)} tab(s), weeks through {closed:%m/%d/%Y}")
    if idle:
        print(f"  no interviews in {ACTIVE_DAYS} days, left alone: {', '.join(idle)}")
    failed = 0
    for t, o in todo.items():
        try:
            print(f"  {t} <- {o}: {fill_tab(sheets[t], counts.get(o, {}), closed, args.live)}",
                  flush=True)
        except Exception as e:                 # noqa: BLE001 -- one tab must not stop the rest
            failed += 1
            print(f"  FAILED {t}: {type(e).__name__}: {str(e)[:200]}", flush=True)
    if not todo:
        raise RuntimeError("no owner tab matched the interview tracker")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
