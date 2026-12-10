"""Next week's sales board tab on an owner's board, made by Lucy (Raf 2026-10-25,
Omar: "automatically give him a new one every Monday at 1 am").

Owners in owners.json with "new_week_tab": true keep one tab per week named by
its SUNDAY ('10/25' = 10/19-10/25, "week_end"). Every Monday this copies the
newest week tab, names the copy by the new Sunday ('11/01') and puts it LEFT of
the old one -- where Omar's people put '11/01' by hand on 10/25. On the copy:

  * the typed day cells (Int, Int Up, DTV, NL, Cx, Roll Call) go blank --
    Apps and the week totals are formulas and stay;
  * LAST WEEK'S TOTALS = the old tab's RUNNING WEEK TOTALS, PRIOR WEEK'S TOTALS
    = its LAST WEEK'S (they are typed numbers, nobody else fills them);
  * Field Status one week further ('1st Wk' -> '2nd Wk' ... '4th Wk' ->
    '5th Wk+'; Eve 2026-10-25), anything else ('RT') as it was;
  * the Monday date under MON and the 'WE m/d-m/d' label move to the new week;
  * the week that just closed goes on top of the WEEKLY HISTORY table under
    the board's stats (made the first time; --seed-history for a board whose
    current tab was made by hand).

Names, trainers, statuses, formats and formulas come over as they are. The
Lanes / Line Up formulas still read the old tab: the owners' fixer moves them
(sales_board_fixer --owners, "lanes_roll").

OTHER OWNERS (Eve 2026-12-10, Maud for Cy: "can it be done before 8am?" ->
"sí" for the 5 boards that already keep one tab per week). Each board names its
week its own way, so owners.json says how, per owner:

  * "tab_name": the name with {m}/{d} (no zero) or {mm}/{dd} (zero) in it --
    'Sales Board W.E {m}.{d}' (Rashad), 'WE {m}.{dd}' (Atef), '{m}.{d}' (Kash),
    'WE {m}/{d}' (Aya), '{m}/{d}' (Salik). Default '{mm}/{dd}' (Omar).
  * "tab_day": "monday" when the name carries the week's MONDAY (Aya '12/7' =
    12/7-12/13, Salik); default the Sunday.
  * "status_cap": the last Field Status week the board has (Atef stops at
    '4th Wk', no '5th Wk+').
  * "repoint_tabs": tabs whose formulas read the week tab ('Line Up' pulls the
    names with ={'12/7'!B4:B138}); on the new tab's Monday they read the new one.
  * "history": the WEEKLY HISTORY table (Omar asked for it; nobody else did).

What a fresh week looks like was read off each board's own Saturday/Sunday
columns (2026-12-10): every typed cell under a day is blank, Apps stays a
formula. So the day cells that go blank are the headers of the board's own
MONDAY block (Atef's are B2B NL / INT / AIR / VOIP), never a fixed list; the
columns after Sunday (trainer, status) are not day cells and stay.
LAST <- RUNNING and PRIOR <- LAST, column by column under the same sub-header
(TOTALS_GROUPS lists each board's banner words); a board with no prior block
(Atef) only gets LAST.
Every typed day number under MON..SUN moves (Atef types all seven).

WHEN (Eve 2026-12-10): NOT before Sunday's sales are in. Owners' people type
Sunday on Monday morning; with the new tab already leftmost at 1am they type it
into the NEW week, and LAST WEEK'S TOTALS are copied without Sunday. So each
owner rolls at "roll_at" on their own clock (default 07:30 -- before Maud's 8am,
after the morning fill) and at "resync_at" (default 12:00) a tab Lucy made that
morning takes last week's totals again, matched by rep name, for a Sunday
typed late. The agent fires every 30 minutes on Monday morning and each run
does only what is due. Omar keeps "roll_at": "00:00" (his "1 am" ask).

Writes only with --apply. Real schedule = com.alphalete.owner-week-tab on
LUCY 4, Monday 00:00 CT = 1 AM in Dearborn. Safe to run again: the tab of this
week already there = nothing to do.

    python -m automations.sales_board_fixer.week_tab                  # preview
    python -m automations.sales_board_fixer.week_tab --apply
    python -m automations.sales_board_fixer.week_tab --sheet <sandbox id> --today 2026-11-02 --apply
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import re
import sys
from typing import Dict, List, Optional, Tuple

try:
    sys.stdout.reconfigure(encoding="utf-8")
except Exception:  # noqa: BLE001 -- Windows console, best effort
    pass

from automations.sales_board_fixer import checks as K
from automations.sales_board_fixer import run as R

TYPED_DAY_COLS = {"int", "int up", "dtv", "nl", "cx", "roll call"}
DAY_ABBR = {"MON": 0, "TUE": 1, "WED": 2, "THU": 3, "FRI": 4, "SAT": 5, "SUN": 6}
# the day number sits under 'MON' (Omar, Rashad) or under 'Monday' (Atef)
DAY_ABBR.update({w: i for i, w in enumerate(
    ("MONDAY", "TUESDAY", "WEDNESDAY", "THURSDAY", "FRIDAY", "SATURDAY", "SUNDAY"))})
DEFAULT_NAME = "{mm}/{dd}"          # Omar's '11/01'
RUNNING, LAST, PRIOR = "RUNNING WEEK TOTALS", "LAST WEEK'S TOTALS", "PRIOR WEEK'S TOTALS"
# the banners each board puts over its three totals blocks (Eve 2026-12-10:
# Atef says 'WEEK TOTALS' + "Last Week's Totals" over Apps, Kash adds "Prev.
# Week's Totals"; Atef has no prior block, Rashad does)
TOTALS_GROUPS = {
    RUNNING: {"RUNNING WEEK TOTALS", "WEEK TOTALS", "CURRENT WEEK TOTALS"},
    LAST: {"LAST WEEK'S TOTALS", "LAST WEEK TOTALS", "LAST WEEKS TOTALS"},
    PRIOR: {"PRIOR WEEK'S TOTALS", "PREVIOUS WEEK'S TOTALS", "PREV. WEEK'S TOTALS",
            "PRIOR WEEK TOTALS", "PREVIOUS WEEK TOTALS"},
}
WE_LABEL = re.compile(r"^\s*WE\s*\d", re.I)
FIELD_STATUS = "FIELD STATUS"
WEEK_N = re.compile(r"^\s*([1-4])(?:st|nd|rd|th)\s+(w(?:ee)?k)\s*$", re.I)
ORDINAL = {2: "2nd", 3: "3rd", 4: "4th", 5: "5th"}


def next_week_status(s: str, cap: int = 5) -> Optional[str]:
    """'1st Wk' -> '2nd Wk', '4th Wk' -> '5th Wk+' (the board's last bucket);
    None = not a week count, or already the board's last week (`cap`)."""
    m = WEEK_N.match(s)
    if not m or int(m.group(1)) >= cap:
        return None
    n = int(m.group(1)) + 1
    return "%s %s%s" % (ORDINAL[n], m.group(2), "+" if n == 5 else "")


class Naming:
    """How one owner names a week tab (owners.json "tab_name" / "tab_day").
    Dates in and out are always the week's SUNDAY."""

    def __init__(self, fmt: str = DEFAULT_NAME, day: str = "sunday"):
        self.fmt, self.monday = fmt, day.lower().startswith("mon")
        rx = ""
        for part in re.split(r"(\{(?:m|mm|d|dd)\})", fmt):
            if part in ("{m}", "{mm}"):
                rx += r"(?P<mon>\d{1,2})"
            elif part in ("{d}", "{dd}"):
                rx += r"(?P<day>\d{1,2})"
            else:                      # spaces are loose: 'WE 12.13' / 'WE12.13'
                rx += r"\s*".join(re.escape(w) for w in part.split(" "))
        self.rx = re.compile(r"^\s*" + rx + r"\s*$", re.I)

    def date(self, title: str, today: dt.date) -> Optional[dt.date]:
        m = self.rx.match(title)
        if not m:
            return None
        # the name must fall on its weekday (Sunday, or Monday for "tab_day":
        # "monday"): last December's 'WE 12.14' and '12.21' are still on
        # Atef's and Kash's boards and are Sundays only in 2025. Past this
        # week's Sunday is last year's too (a December tab read in January).
        want_wd = 0 if self.monday else 6
        end = today + dt.timedelta(days=6 - today.weekday())
        for year in (today.year, today.year - 1):
            try:
                d = dt.date(year, int(m.group("mon")), int(m.group("day")))
            except ValueError:
                continue
            if d.weekday() != want_wd:
                continue
            d += dt.timedelta(days=6) if self.monday else dt.timedelta(0)
            if d <= end:
                return d
        return None

    def name(self, sunday: dt.date) -> str:
        d = sunday - dt.timedelta(days=6) if self.monday else sunday
        return self.fmt.format(m=d.month, d=d.day, mm="%02d" % d.month, dd="%02d" % d.day)


def naming(o: dict) -> Naming:
    return Naming(o.get("tab_name", DEFAULT_NAME), o.get("tab_day", "sunday"))


def tab_date(title: str, today: dt.date, nm: Optional[Naming] = None) -> Optional[dt.date]:
    """'11/01' -> the Sunday it names; a December tab read in January is last year's."""
    return (nm or Naming()).date(title, today)


def tab_name(sunday: dt.date, nm: Optional[Naming] = None) -> str:
    return (nm or Naming()).name(sunday)


def newest_week(sheets, today: dt.date, nm: Optional[Naming] = None) -> Optional[Tuple[dt.date, dict]]:
    """(Sunday, sheet properties) of the newest visible dated week tab."""
    best = None
    for s in sheets:
        p = s["properties"]
        d = None if p.get("hidden") else tab_date(p["title"], today, nm)
        if d and (best is None or d > best[0]):
            best = (d, p)
    return best


def _label_cols(row, label: str) -> List[int]:
    """1-based columns under a banner like LAST WEEK'S TOTALS: from it up to
    the next filled cell of the banner row."""
    start = next((i + 1 for i, x in enumerate(row) if " ".join(str(x).split()).upper() == label), 0)
    if not start:
        return []
    end = next((i for i in range(start, len(row)) if str(row[i]).strip()), len(row))
    return list(range(start, end + 1))


def totals_cols(values) -> Dict[str, Dict[str, int]]:
    """{RUNNING/LAST/PRIOR: {sub-header (lower): column}}. A block runs from
    its banner to the next filled banner cell that is not its own; a blank
    sub-header (Atef) or 'Total' (Salik) is the block's Apps."""
    lay = K.layout(values)
    banner = values[lay.day_row - 1] if lay.day_row - 1 < len(values) else []
    group_of = {b: g for g, bs in TOTALS_GROUPS.items() for b in bs}
    out: Dict[str, Dict[str, int]] = {}
    cur = None
    for c in range(1, len(banner) + 1):
        b = " ".join(str(_cell(values, lay.day_row, c)).split()).upper().replace("\u2019", "'")
        if b:
            cur = group_of.get(b)
        if not cur:
            continue
        h = " ".join(str(_cell(values, lay.sub_row, c)).split()).lower()
        if h in ("", "total", "units"):        # Atef's blank, Salik's 'Total' = Apps
            h = "apps"
        out.setdefault(cur, {}).setdefault(h, c)
    return out


def carry_pairs(cols: Dict[str, Dict[str, int]]):
    """(from block, to block, header, from col, to col): LAST <- RUNNING and,
    where the board has a prior block, PRIOR <- LAST; matched by sub-header."""
    for src, dst in ((RUNNING, LAST), (LAST, PRIOR)):
        for h, d in cols.get(dst, {}).items():
            if h in cols.get(src, {}):
                yield src, dst, h, cols[src][h], d


def _cell(grid, r: int, c: int):
    return grid[r - 1][c - 1] if r - 1 < len(grid) and c - 1 < len(grid[r - 1]) else ""


def _typed(formulas, r: int, c: int) -> bool:
    return not str(_cell(formulas, r, c)).startswith("=")


def plan(values, formulas, raw, monday: dt.date, status_cap: int = 5) -> Dict[str, object]:
    """{A1: new value} for the copy of last week's tab. values/formulas/raw =
    the old tab (formatted / FORMULA / UNFORMATTED_VALUE)."""
    lay = K.layout(values)
    first, last = K.block_rows(values)
    out: Dict[str, object] = {}

    # the typed day cells start blank: the board's own Monday columns, minus
    # Apps (a formula that stays); columns past Sunday are not day cells
    blocks = K.day_blocks(values)
    day_cols = (set(blocks.get("Monday", {})) - {"apps", "units"}) or TYPED_DAY_COLS
    for day, cols in blocks.items():
        for h, c in cols.items():
            if h not in day_cols:
                continue
            for r in range(first, last + 1):
                if _typed(formulas, r, c) and str(_cell(formulas, r, c)).strip():
                    out[K.col_letter(c) + str(r)] = ""

    # last week's totals <- running, prior <- last (rep rows + TOTALS row)
    banner = values[lay.day_row - 1] if lay.day_row - 1 < len(values) else []
    for _, _, _, s, d in carry_pairs(totals_cols(values)):
        for r in range(first, last + 2):
            v = _cell(raw, r, s)
            v = 0 if v in ("", None) else v
            if _typed(formulas, r, d) and v != _cell(raw, r, d):
                out[K.col_letter(d) + str(r)] = v

    # the day numbers under MON..SUN that are typed (Omar: only Monday, the
    # rest are =U2+1; Atef: all seven), and the 'WE 9/7-9/13' label. A week
    # that runs into the next month gets all seven typed: '=AB2+1' after the
    # 31st says 32 (on Omar's WE 12/6 a person typed Tuesday's 1 by hand)
    date_r = lay.day_row + 1
    new_month = monday.month != (monday + dt.timedelta(days=6)).month
    for c in range(1, len(banner) + 1):
        off = DAY_ABBR.get(str(_cell(values, lay.day_row, c)).strip().upper())
        if off is None or date_r >= lay.sub_row:
            continue
        f = str(_cell(formulas, date_r, c)).strip()
        typed_day = _typed(formulas, date_r, c) and re.fullmatch(r"\d{1,2}(\.0)?", str(_cell(raw, date_r, c)).strip())
        plus_one = re.fullmatch(r"=\$?[A-Z]{1,3}\$?\d+\s*\+\s*1", f, re.I)
        if typed_day or (new_month and plus_one):
            out[K.col_letter(c) + str(date_r)] = (monday + dt.timedelta(days=off)).day
    # Field Status: everybody is one week further in ('1st Wk' -> '2nd Wk' ...
    # '4th Wk' -> '5th Wk+'); anything else ('RT', '5th Wk+') stays
    fs_c = next((i + 1 for i, x in enumerate(banner)
                 if " ".join(str(x).split()).upper() == FIELD_STATUS), 0)
    for r in range(first, last + 1) if fs_c else ():
        if _typed(formulas, r, fs_c):
            nxt = next_week_status(str(_cell(raw, r, fs_c)), status_cap)
            if nxt:
                out[K.col_letter(fs_c) + str(r)] = nxt

    label = str(_cell(formulas, lay.sub_row, lay.name_col))
    if WE_LABEL.match(label):
        sun = monday + dt.timedelta(days=6)
        new = "%d/%d-%d/%d" % (monday.month, monday.day, sun.month, sun.day)
        # keep the board's own spacing ('WE 12/7-12/13' or 'WE9/7-9/13')
        rng = re.compile(r"\d{1,2}/\d{1,2}\s*-\s*\d{1,2}/\d{1,2}")
        out[K.col_letter(lay.name_col) + str(lay.sub_row)] = (
            rng.sub(new, label, count=1) if rng.search(label) else "WE%s" % new)
    return out


# --- weekly history (Eve 2026-10-25: "sumás los históricos semanales a medida
# que pasan las semanas?") -----------------------------------------------------
# A table under the board's own stats ('% of Reps on the Board'), newest week
# on top, one row per closed week: its TOTALS (Apps..Cx) plus Reps in the Field
# and % on the Board. Each Monday's copy carries the table and gets the week
# that just closed inserted on top. Found by its title, never by row number.

HISTORY = "WEEKLY HISTORY"
HISTORY_HEAD = ["Week", "Apps", "INT", "INT UP", "DTV", "NL", "Cx",
                "Reps in the Field", "% on the Board"]
STATS_LAST = "% OF REPS ON THE BOARD"      # the history goes 3 rows under it
IN_FIELD = "REPS IN THE FIELD"


def _row_of(values, col: int, label: str, start: int = 1) -> int:
    return next((r for r in range(start, len(values) + 1)
                 if " ".join(str(_cell(values, r, col)).split()).upper() == label), 0)


def week_label(sunday: dt.date) -> str:
    mon = sunday - dt.timedelta(days=6)
    return "WE %d/%d - %d/%d" % (mon.month, mon.day, sunday.month, sunday.day)


def history_row(values, raw, sunday: dt.date) -> list:
    """The closed week's line, read off ITS tab: TOTALS Apps..Cx + stats."""
    lay = K.layout(values)
    tot = lay.last + 1
    nums = [_cell(raw, tot, c) for c in range(lay.name_col + 1, lay.name_col + 7)]
    field = _cell(raw, _row_of(values, lay.name_col, IN_FIELD, tot), lay.name_col + 1)
    pct = _cell(raw, _row_of(values, lay.name_col, STATS_LAST, tot), lay.name_col + 1)
    return [week_label(sunday)] + [0 if x in ("", None) else x for x in nums + [field, pct]]


def add_history(sh, ws, values, line: list) -> str:
    """Put `line` on top of the tab's history table, making the table first if
    the tab has none. Returns what it did, for the log. Every row takes the
    TOTALS row's look: it sits outside the board's filter (a filtered-out rep
    row can't be a copyPaste source, 2026-10-25)."""
    lay = K.layout(values)
    nc = lay.name_col
    width = len(HISTORY_HEAD)
    c2 = nc + width - 1
    tot = lay.last + 1
    title = _row_of(values, nc, HISTORY, tot)
    sid = ws.id
    rows = []
    if not title:
        stats = _row_of(values, nc, STATS_LAST, tot)
        if not stats:
            return "no '% of Reps on the Board' row -- no history table"
        title = stats + 3
        for r in (title, title + 1):
            if any(str(_cell(values, r, c)).strip() for c in range(nc, c2 + 1)):
                return "rows %d-%d are not empty -- no history table" % (title, title + 1)
        rows = [[HISTORY] + [""] * (width - 1), HISTORY_HEAD]
        made = "made the history table at row %d, " % title
    else:
        made = ""
    at = title + 2
    reqs = [{"insertDimension": {"range": {"sheetId": sid, "dimension": "ROWS",
                                           "startIndex": at - 1, "endIndex": at},
                                 "inheritFromBefore": False}}]
    tot_now = tot + 1 if tot >= at else tot    # the insert pushed it down
    for r1 in ((title, title + 1, at) if rows else (at,)):
        reqs.append({"copyPaste": {"source": _grid(sid, tot_now, tot_now, nc, c2),
                                   "destination": _grid(sid, r1, r1, nc, c2),
                                   "pasteType": "PASTE_FORMAT"}})
    for c, pattern in ((c2 - 1, "0"), (c2, "0.0%")):   # Reps in the Field, % on the Board
        reqs.append({"repeatCell": {"range": _grid(sid, at, at, c, c),
                                    "cell": {"userEnteredFormat": {"numberFormat": {
                                        "type": "NUMBER" if pattern == "0" else "PERCENT",
                                        "pattern": pattern}}},
                                    "fields": "userEnteredFormat.numberFormat"}})
    sh.batch_update({"requests": reqs})
    ws.update(range_name="%s%d:%s%d" % (K.col_letter(nc), at - len(rows), K.col_letter(c2), at),
              values=rows + [line], value_input_option="RAW")
    return made + "added %s on row %d" % (line[0], at)


# --- Kash's history rows (Eve 2026-12-10) -----------------------------------
# Kash's board has its own empty, formatted rows under 'Reps that rolled a
# Zero' for the weekly history. owners.json "history_rows": {"under": <that
# label>, "rows": 9}. One line per closed week, newest on top: the week label
# in the names column, then the TOTAL row's values from the first number column
# to the end of the running totals. The box keeps its size (a blank row comes
# off its bottom) until it is full; then it grows. The first time, the box is
# empty and older week tabs with the same columns fill it too.

def _week_line(values, raw, sunday: dt.date) -> Tuple[List[object], int, int]:
    """(line, first col, last col) of one week tab's TOTAL row."""
    lay = K.layout(values)
    tot = lay.last + 1
    run = totals_cols(values).get(RUNNING, {})
    end = max(run.values()) if run else max(len(r) for r in values[:lay.sub_row])
    c1 = lay.name_col + 1
    line = [week_label(sunday)] + [(lambda v: 0 if v in ("", None) else v)(_cell(raw, tot, c))
                                   for c in range(c1, end + 1)]
    return line, lay.name_col, end


def add_history_rows(sh, ws, lines: List[list], cfg: dict, c1: int, c2: int) -> str:
    """Put `lines` (oldest first) on top of the history box of `ws`."""
    values = ws.get_all_values()
    lay = K.layout(values)
    anchor = _row_of(values, lay.name_col, " ".join(cfg["under"].split()).upper(), lay.last + 1)
    if not anchor:
        return "no %r row -- no history" % cfg["under"]
    top, size = anchor + 2, int(cfg.get("rows", 9))
    have = [r for r in range(top, top + size)
            if any(str(_cell(values, r, c)).strip() for c in range(c1, c2 + 1))]
    # never write the same week twice (a rerun after a half-made Monday)
    old_labels = {str(_cell(values, r, c1)).strip() for r in range(top, top + size + 60)}
    lines = [x for x in lines if x[0] not in old_labels]
    if not lines:
        return "history already has these weeks"
    sid = ws.id
    reqs = []
    for _ in lines:
        reqs.append({"insertDimension": {"range": {"sheetId": sid, "dimension": "ROWS",
                                                   "startIndex": top - 1, "endIndex": top},
                                         "inheritFromBefore": False}})
    blanks = size - len(have)          # empty rows the box still had
    drop = min(blanks, len(lines))
    if drop:                           # keep the box its size: blanks off its bottom
        start = top - 1 + len(lines) + size - drop
        reqs.append({"deleteDimension": {"range": {"sheetId": sid, "dimension": "ROWS",
                                                   "startIndex": start, "endIndex": start + drop}}})
    sh.batch_update({"requests": reqs})
    rows = list(reversed(lines))       # newest on top
    ws.update(range_name="%s%d:%s%d" % (K.col_letter(c1), top, K.col_letter(c2), top + len(rows) - 1),
              values=rows, value_input_option="RAW")
    return "history: %s on top (rows %d-%d)" % (", ".join(r[0] for r in rows), top, top + len(rows) - 1)


def _older_lines(sh, meta, nm: Naming, today: dt.date, before: dt.date, sub_row: list,
                 n: int) -> List[list]:
    """Up to n closed weeks before `before`, oldest first, from tabs whose
    column headers are the same as this week's (else the numbers would land
    under the wrong columns)."""
    tabs = sorted(((tab_date(s["properties"]["title"], today, nm), s["properties"]["title"])
                   for s in meta["sheets"] if not s["properties"].get("hidden")
                   and tab_date(s["properties"]["title"], today, nm)), reverse=True)
    out = []
    for d, t in tabs:
        if d >= before or len(out) >= n:
            continue
        ws = sh.worksheet(t)
        v = ws.get_all_values()
        if [x.strip().lower() for x in v[K.layout(v).sub_row - 1]] != sub_row:
            break                      # the layout changed: stop going back
        line, _, _ = _week_line(v, ws.get_all_values(value_render_option="UNFORMATTED_VALUE"), d)
        out.append(line)
    return list(reversed(out))


def _grid(sid: int, r1: int, r2: int, c1: int, c2: int) -> dict:
    return {"sheetId": sid, "startRowIndex": r1 - 1, "endRowIndex": r2,
            "startColumnIndex": c1 - 1, "endColumnIndex": c2}


def seed_history(sh, today: dt.date, apply: bool, o: Optional[dict] = None) -> int:
    """One time, for a board that already has this week's tab: give it the
    history table with the week before it (the table then grows on Mondays)."""
    meta = sh.fetch_sheet_metadata({"fields": "sheets(properties(sheetId,title,index,hidden))"})
    nm = naming(o or {})
    weeks = sorted(((tab_date(s["properties"]["title"], today, nm), s["properties"]["title"])
                    for s in meta["sheets"] if not s["properties"].get("hidden")
                    and tab_date(s["properties"]["title"], today, nm)), reverse=True)
    if len(weeks) < 2:
        print("  needs this week's tab and last week's -- nothing to seed")
        return 2
    (_, cur), (sun, prev) = weeks[0], weeks[1]
    ws = sh.worksheet(cur)
    values = ws.get_all_values()
    if _row_of(values, K.layout(values).name_col, HISTORY, K.layout(values).last + 1):
        print("  '%s' already has its history table" % cur)
        return 0
    pv = sh.worksheet(prev)
    line = history_row(pv.get_all_values(), pv.get_all_values(value_render_option="UNFORMATTED_VALUE"), sun)
    print("  '%s' history <- %s" % (cur, line))
    if apply:
        print("  " + add_history(sh, ws, values, line))
    return 0


def repoint(sh, meta, tabs, old: str, new: str, apply: bool) -> None:
    """Formulas on `tabs` (owners.json "repoint_tabs": the Line Up that pulls
    the names with ={'12/7'!B4:B138}) read the new week tab from now on."""
    ids = {s["properties"]["title"]: s["properties"]["sheetId"] for s in meta["sheets"]}
    for t in tabs:
        if t not in ids:
            print("  repoint: no tab %r -- skipped" % t)
            continue
        if not apply:
            print("  repoint: %r would read %r instead of %r" % (t, new, old))
            continue
        res = sh.batch_update({"requests": [{"findReplace": {
            "find": "'%s'!" % old.replace("'", "''"), "replacement": "'%s'!" % new.replace("'", "''"),
            "sheetId": ids[t], "includeFormulas": True, "matchCase": True}}]})
        n = (res.get("replies") or [{}])[0].get("findReplace", {}).get("formulasChanged", 0)
        print("  repoint: %r now reads %r (%d formulas)" % (t, new, n))


def _totals_by_name(values, raw) -> Dict[str, Dict[str, list]]:
    """{rep name (upper): {RUNNING/LAST: [values]}} off one week tab, plus the
    TOTALS row under the key 'TOTALS'."""
    lay = K.layout(values)
    first, last = K.block_rows(values)
    cols = totals_cols(values)
    out: Dict[str, Dict[str, list]] = {}
    for r in list(range(first, last + 1)) + [last + 1]:
        name = " ".join(str(_cell(values, r, lay.name_col)).split()).upper()
        if not name or name in out:
            continue
        out[name] = {g: {h: (lambda v: 0 if v in ("", None) else v)(_cell(raw, r, c))
                         for h, c in hs.items()} for g, hs in cols.items()}
    return out


def resync(sh, today: dt.date, apply: bool, o: dict) -> int:
    """This week's tab (made by Lucy this morning) takes last week's totals
    again: LAST <- last week's RUNNING, PRIOR <- its LAST, row by rep name."""
    nm = naming(o)
    meta = sh.fetch_sheet_metadata({"fields": "sheets(properties(sheetId,title,index,hidden))"})
    want = R.week_sunday(today)
    weeks = {tab_date(s["properties"]["title"], today, nm): s["properties"]["title"]
             for s in meta["sheets"] if not s["properties"].get("hidden")}
    new_t, old_t = weeks.get(want), weeks.get(want - dt.timedelta(days=7))
    if not (new_t and old_t):
        print("  resync: this week's or last week's tab is missing -- nothing to do")
        return 0
    old = sh.worksheet(old_t)
    src = _totals_by_name(old.get_all_values(), old.get_all_values(value_render_option="UNFORMATTED_VALUE"))
    ws = sh.worksheet(new_t)
    values = ws.get_all_values()
    formulas = ws.get_all_values(value_render_option="FORMULA")
    raw = ws.get_all_values(value_render_option="UNFORMATTED_VALUE")
    lay = K.layout(values)
    first, last = K.block_rows(values)
    pairs = list(carry_pairs(totals_cols(values)))
    if not pairs:
        print("  resync: '%s' has no week totals blocks -- nothing to do" % new_t)
        return 0
    cells: Dict[str, object] = {}
    for r in list(range(first, last + 1)) + [last + 1]:
        name = " ".join(str(_cell(values, r, lay.name_col)).split()).upper()
        if name not in src:
            continue
        for g, _, h, _, c in pairs:
            v = src[name].get(g, {}).get(h)
            if v is not None and _typed(formulas, r, c) and v != _cell(raw, r, c):
                cells[K.col_letter(c) + str(r)] = v
    print("  resync '%s' <- '%s': %d cells changed" % (new_t, old_t, len(cells)))
    if apply and cells:
        ws.batch_update([{"range": a1, "values": [[v]]} for a1, v in cells.items()],
                        value_input_option="RAW")
    return 0


# --- what this Monday already did, so the half-hourly agent acts once ---------
STATE_FILE = R.OUT_DIR / "owner_week_tab_state.json"


def _state() -> dict:
    try:
        return json.loads(STATE_FILE.read_text(encoding="utf-8"))
    except Exception:  # noqa: BLE001 -- missing / broken file = nothing done yet
        return {}


def _save_state(st: dict) -> None:
    STATE_FILE.parent.mkdir(parents=True, exist_ok=True)
    STATE_FILE.write_text(json.dumps(st, indent=1), encoding="utf-8")


def _hhmm(s: str) -> dt.time:
    h, m = s.split(":")
    return dt.time(int(h), int(m))


def roll_history_rows(sh, meta, new, values, raw, sunday, today, nm, cfg) -> str:
    line, c1, c2 = _week_line(values, raw, sunday)
    lines = [line]
    lay = K.layout(values)
    anchor = _row_of(values, lay.name_col, " ".join(cfg["under"].split()).upper(), lay.last + 1)
    size = int(cfg.get("rows", 9))
    empty = anchor and not any(str(_cell(values, r, c)).strip()
                               for r in range(anchor + 2, anchor + 2 + size) for c in range(c1, c2 + 1))
    if empty:                          # first time: the weeks before it as well
        sub = [x.strip().lower() for x in values[lay.sub_row - 1]]
        lines = _older_lines(sh, meta, nm, today, sunday, sub, size - 1) + lines
    return add_history_rows(sh, new, lines, cfg, c1, c2)


def roll(sh, today: dt.date, apply: bool, o: Optional[dict] = None) -> int:
    """0 made or already there, 2 refused (no board / a week missing)."""
    o = o or {}
    nm = naming(o)
    meta = sh.fetch_sheet_metadata({"fields": "sheets(properties(sheetId,title,index,hidden))"})
    want = R.week_sunday(today)
    found = newest_week(meta["sheets"], today, nm)
    if not found:
        print("  no dated week tab (%r) -- nothing to copy" % nm.fmt)
        return 2
    sunday, src = found
    if sunday >= want:
        print("  '%s' is already there -- nothing to do" % src["title"])
        return 0
    if (want - sunday).days != 7:
        print("  newest week tab is '%s' but this week is %s: a week is missing, not guessing"
              % (src["title"], tab_name(want, nm)))
        return 2
    ws = sh.worksheet(src["title"])
    values = ws.get_all_values()
    formulas = ws.get_all_values(value_render_option="FORMULA")
    raw = ws.get_all_values(value_render_option="UNFORMATTED_VALUE")
    if not K.is_board(values):
        print("  '%s' does not read as a sales board -- not copying it" % src["title"])
        return 2
    monday = want - dt.timedelta(days=6)
    cells = plan(values, formulas, raw, monday, int(o.get("status_cap", 5)))
    name = tab_name(want, nm)
    if name in {s["properties"]["title"] for s in meta["sheets"]}:
        print("  a tab called '%s' is already there (hidden?) -- not guessing" % name)
        return 2
    print("  '%s' -> new tab '%s' (left of it), %d cells: %d day cells blank, Monday = %d"
          % (src["title"], name, len(cells), sum(1 for v in cells.values() if v == ""), monday.day))
    if not apply:
        for a1 in list(cells)[:15]:
            print("    %s = %r" % (a1, cells[a1]))
        repoint(sh, meta, o.get("repoint_tabs", []), src["title"], name, False)
        print("  PREVIEW -- nothing written (--apply writes)")
        return 0
    sh.batch_update({"requests": [{"duplicateSheet": {
        "sourceSheetId": src["sheetId"], "insertSheetIndex": src["index"], "newSheetName": name}}]})
    new = sh.worksheet(name)
    if cells:
        new.batch_update([{"range": a1, "values": [[v]]} for a1, v in cells.items()],
                         value_input_option="RAW")
    print("  made '%s'" % name)
    o["_made"] = name
    repoint(sh, meta, o.get("repoint_tabs", []), src["title"], name, True)
    if o.get("history"):
        # the copy still holds last week's grid, so last week's layout finds its table
        print("  " + add_history(sh, new, values, history_row(values, raw, sunday)))
    if o.get("history_rows"):
        print("  " + roll_history_rows(sh, meta, new, values, raw, sunday, today, nm, o["history_rows"]))
    return 0


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--apply", action="store_true", help="make the tab (default: preview)")
    ap.add_argument("--owner", help="only this owner (name in owners.json)")
    ap.add_argument("--sheet", help="test copy: use this sheet id instead of the owner's")
    ap.add_argument("--today", help="YYYY-MM-DD, for a test (default: the owner's today)")
    ap.add_argument("--resync", action="store_true",
                    help="this week's tab takes last week's totals again (by rep name)")
    ap.add_argument("--seed-history", action="store_true",
                    help="one time: history table on this week's tab, with last week")
    a = ap.parse_args(argv)
    if a.sheet and not a.owner:
        ap.error("--sheet needs --owner: the test copy is rolled the way that owner names weeks")
    # a test copy can try an owner who is not switched on yet
    owners = [o for o in json.loads(R.OWNERS_FILE.read_text(encoding="utf-8"))["owners"]
              if (o.get("new_week_tab") or a.sheet) and (not a.owner or o["name"].lower() == a.owner.lower())]
    if not owners:
        print("no owner with \"new_week_tab\" in owners.json")
        return 2
    scheduled = a.apply and not a.sheet and not a.today and not a.seed_history
    st = _state() if scheduled else {}
    worst, failed = 0, []
    for o in owners:
        now = None
        if a.today:
            today = dt.date.fromisoformat(a.today)
        else:
            from zoneinfo import ZoneInfo
            now = dt.datetime.now(ZoneInfo(o.get("tz", "America/Chicago")))
            today = now.date()
        sheet = a.sheet or o["sheet_id"]
        print("%s (%s), today %s:" % (o["name"], "TEST COPY " + sheet if a.sheet else sheet, today))
        day = st.setdefault(today.isoformat(), {}).setdefault(o["name"], {})
        if scheduled and now.time() < _hhmm(o.get("roll_at", "07:30")):
            print("  not yet: rolls at %s on the owner's clock (Sunday's sales first)"
                  % o.get("roll_at", "07:30"))
            continue
        try:
            if a.resync or (scheduled and day.get("made") and not day.get("resynced")
                            and now.time() >= _hhmm(o.get("resync_at", "12:00"))):
                rc = resync(R._book(sheet), today, a.apply, o)
                day["resynced"] = True
            elif a.seed_history:
                rc = seed_history(R._book(sheet), today, a.apply, o)
            else:
                rc = roll(R._book(sheet), today, a.apply, o)
                if o.get("_made"):
                    day["made"] = o["_made"]
        except Exception as e:  # noqa: BLE001 -- one owner's board never stops the next
            print("  FAILED: %s: %s" % (type(e).__name__, e))
            rc = 1
        if rc and not day.get("told"):
            failed.append(o["name"])
            day["told"] = True        # one DM a Monday, not one every 30 minutes
        worst = max(worst, rc)
    if scheduled:
        _save_state({k: v for k, v in st.items() if k >= (dt.date.today() - dt.timedelta(days=14)).isoformat()})
    if failed and a.apply and not a.sheet:
        tell_eve(failed)
    return worst


def tell_eve(names) -> None:
    """A Monday with no new tab means the owner starts the week on last week's
    board: DM Eve instead of failing quietly (the agent has no Hub card)."""
    try:
        from automations.shared import slack_metrics_post as smp
        client = smp._client()
        if "lucy" not in client.auth_test().get("user", "").lower():
            print("! this machine does not post as Lucy -- no DM")
            return
        text = ("New week tab: Lucy could not make this week's sales board tab for %s. "
                "Log: output/logs/owner-week-tab-*.log on Lucy 4." % ", ".join(names))
        ch = client.conversations_open(users=R.EVE_USER_ID)["channel"]["id"]
        client.chat_postMessage(channel=ch, text=text)
        print("  DM to Eve: %s" % ", ".join(names))
    except Exception as e:  # noqa: BLE001 -- the DM never hides the real exit code
        print("! DM to Eve failed: %s" % e)


if __name__ == "__main__":
    sys.exit(main())
