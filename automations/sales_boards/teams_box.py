"""'Teams — Current Week' screenshot off a board tab (Carlos 2026-11-19: "Send a
screenshot of the teams board on the NDS metrics thread and as text message to
the Aplayer and leaders chat").

The box sits under the '% on the Board' block: a header row whose first cell
starts with 'Teams' (labels in column B, the stats to its right), the campaign
total row, one row per team -- ranked by Apps by the sheet's own formulas --
and 'Unaccounted For'. Rows are found by label, never by index: the box moves
whenever the roster above it grows, and gets a row longer or shorter whenever
a team is added or emptied (the board's script, _refreshTeamsBoxOn).

Shot straight off the LIVE tab, like pct_block: the VA's basic filter only
covers the rep rows, and this box is below it, so no temp copy is needed.
"""
from __future__ import annotations

import os
import re
import time
from pathlib import Path
from typing import List, Optional, Tuple

_PROD_SHEET_ID = "1Hltk25zTudsaoYJFKvKqWlpT_4MF5_ZZq734XKVCJKY"
SHEET_ID = os.environ.get("SALES_BOARD_SHEET_ID", _PROD_SHEET_ID)

LABEL_COL = 2                      # column B holds the box's labels
HEADER_MARK = "total head count"   # the header row carries this column title
LAST_LABEL = "unaccounted for"     # the box's closing row
MAX_ROWS = 40                      # the script never lets the box run longer
LIVE_TAB = "NDS Sales Board"
# This week's new starts count as In Training, and so in Total Head Count
# (Carlos 2026-12-17: "The in-training should also count the new starts that
# are starting this week, even though they're not on the sales board"). Who
# they are = the hidden helper the Stations rep list reads: New Start on the
# Roll Call for the board's week, no Date Gone, not on the board yet. Each is
# on their Trainer's team; no trainer yet = Unaccounted For.
NEW_STARTS = {"NDS": "Stations!$X$5:$X$47"}
NEW_START_COLS = ("Total Head Count", "In Training")
_TERM_AT = re.compile(r"\+(?:COUNTIF|IFERROR)\([^+]*Stations!.*$", re.S)
READ_RANGE = "A1:T220"             # the reps and the box; never the whole tab


def _norm(v) -> str:
    return " ".join(str(v or "").split()).lower()


def _letter(c: int) -> str:
    out = ""
    while c:
        c, r = divmod(c - 1, 26)
        out = chr(65 + r) + out
    return out


def box_rows(g: List[List[str]]) -> Tuple[int, int, int]:
    """(header row, last row, last column), all 1-based, of the Teams box in
    grid `g`. The header is the row whose column-B cell starts with 'teams'
    and that names 'Total Head Count'; the box ends on its 'Unaccounted For'
    row (a team that just lost its last rep leaves a blank row above it until
    the script rebuilds, so look for the label, not for the first blank).
    Raises when the tab has no such box."""
    hdr = None
    for r, row in enumerate(g, start=1):
        cells = [_norm(c) for c in row]
        if len(cells) >= LABEL_COL and cells[LABEL_COL - 1].startswith("teams") \
                and HEADER_MARK in cells:
            hdr = r
            last_col = max(i for i, c in enumerate(cells, start=1) if c)
            break
    if hdr is None:
        raise RuntimeError("no 'Teams' box header (a row naming Total Head Count)")
    last = run_end = hdr
    in_run = True
    for r in range(hdr + 1, min(len(g), hdr + MAX_ROWS) + 1):
        row = g[r - 1]
        label = _norm(row[LABEL_COL - 1]) if len(row) >= LABEL_COL else ""
        if label == LAST_LABEL:
            last = r
            break
        if not label:
            in_run = False
        elif in_run:
            run_end = r
    if last == hdr:
        last = run_end
    if last == hdr:
        raise RuntimeError("the Teams box has no rows under its header")
    return hdr, last, last_col


def picture_rows(g: List[List[str]]) -> Tuple[int, int, int]:
    """box_rows for the PICTURE: the last team's row, not 'Unaccounted For'
    (Carlos 2026-12-11: "The unaccounted-for can stay on the board, but we
    don't need them in the screenshot"), nor the blank row a team leaves above
    it until the script rebuilds the box. A box with nothing but the campaign
    row and 'Unaccounted For' ends on the campaign row."""
    hdr, last, last_col = box_rows(g)

    def label(r):
        row = g[r - 1]
        return _norm(row[LABEL_COL - 1]) if len(row) >= LABEL_COL else ""
    while last > hdr + 1 and label(last) in ("", LAST_LABEL):
        last -= 1
    return hdr, last, last_col


def new_start_term(camp: str, who: Optional[str], last_rep: int) -> str:
    """What a box formula gets added for this week's new starts. `who` = the
    cell with the row's team, '""' for Unaccounted For, None = the total row."""
    src = NEW_STARTS[camp]
    if who is None:
        return '+COUNTIF(%s,"?*")' % src
    return ('+IFERROR(SUMPRODUCT(--(MAP(FILTER(%s,%s<>""),LAMBDA(nm,IFERROR(XLOOKUP(XLOOKUP(nm,'
            "'Roll Call'!$E$3:$E,'Roll Call'!$G$3:$G),$B$5:$B$%d,$O$5:$O$%d,\"\"),\"\")))=%s)),0)"
            % (src, src, last_rep, last_rep, who))


def without_new_starts(formula: str) -> str:
    """The formula as the board's own script writes it."""
    return _TERM_AT.sub("", str(formula or ""))


def new_start_writes(f: List[List[str]], top: int) -> List[dict]:
    """`f` = the box's FORMULAS from its header row (sheet row `top`) to
    'Unaccounted For' -> the cells still missing the new starts. The board's
    script rebuilds the box without them when a team is added or emptied."""
    head = [_norm(c) for c in f[0]]
    cols = [head.index(_norm(c)) for c in NEW_START_COLS if _norm(c) in head]
    out = []
    for k, row in enumerate(f[1:], start=1):
        label = _norm(row[0]) if row else ""
        if not label:
            continue
        for i in cols:
            cell = str(row[i]) if i < len(row) else ""
            m = re.search(r'\$L\$5:\$L\$(\d+)="([^"]+)"', cell)
            if not m or m.group(2) not in NEW_STARTS or "Stations!" in cell:
                continue
            who = None if k == 1 else '""' if label == LAST_LABEL else "$B%d" % (top + k)
            out.append({"range": "%s%d" % (_letter(LABEL_COL + i), top + k),
                        "values": [[cell + new_start_term(m.group(2), who, int(m.group(1)))]]})
    return out


def count_new_starts(ws, log=print) -> int:
    """Put this week's new starts in the live box where they are missing."""
    from automations.recruiting_report.fill import _retry
    g = _retry(lambda: ws.get(READ_RANGE))
    hdr, last, last_col = box_rows(g)
    f = _retry(lambda: ws.get("B%d:%s%d" % (hdr, _letter(last_col), last), value_render_option="FORMULA"))
    writes = new_start_writes(f, hdr)
    if writes:
        _retry(lambda: ws.batch_update(writes, value_input_option="USER_ENTERED"))
        log("[teams] the box had lost this week's new starts -- put back in %d cell(s)" % len(writes))
        time.sleep(3)                      # let the sheet recalculate before the shot
    return len(writes)


def render_teams_box(tab_name: str, out_path, log=print) -> Path:
    """Export the tab's Teams box as a PNG at `out_path` (see picture_rows)."""
    from automations.pnl_office.run import _token
    from automations.recruiting_report.fill import open_by_key, _retry
    from automations.sales_boards import render as R

    sh = open_by_key(SHEET_ID)
    ws = sh.worksheet(tab_name)
    if tab_name == LIVE_TAB:               # never Monday's rewound copy (board_shots.week_tab)
        try:
            count_new_starts(ws, log=log)
        except Exception as e:  # noqa: BLE001 -- the board still goes out
            log(f"[teams] NOTE new starts not checked ({type(e).__name__}: {str(e)[:120]})")
    g = _retry(lambda: ws.get(READ_RANGE))
    try:
        hdr, last, last_col = picture_rows(g)
    except RuntimeError as e:
        raise RuntimeError(f"{tab_name}: {e}") from None
    rng = f"{_letter(LABEL_COL)}{hdr}:{_letter(last_col)}{last}"
    img = R.export(SHEET_ID, ws.id, rng, _token())
    out_path = Path(out_path)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    img.save(out_path)
    log(f"[teams] {tab_name}: {rng} ({last - hdr - 1} row(s) under the header) "
        f"-> {out_path.name}")
    return out_path


# ------------------------------------------------------------ last week ----
# Carlos 2026-11-23 (Monday): "send a screenshot of the team totals for last
# week on there" -- the NDS Metrics thread. By Monday the board has rolled to
# the new week, so the live box reads 0 everywhere, and flipping the gold WE
# cell would rewrite the live board for everyone (and today's typed zeros
# would sit in the old week's Monday). Instead the box is rebuilt from the
# rep rows' own 'Last Wk' column with the box's own filters: campaign = the
# box's campaign, Term? = 0 (a terminated rep's apps are out of the box, as
# on the board), grouped by today's Team. Head counts are the live box's
# (today's roster); Sales Avg = Apps / Total Head Count, as the box does.
STAT_COLS = ("Apps", "Total Head Count", "Leaders", "Entry Level", "In Training",
             "Sales Avg by Rep")


def _col_of(row, name):
    n = _norm(name)
    return next((i for i, c in enumerate(row) if _norm(c) == n), None)


def _num(v) -> float:
    try:
        return float(str(v).replace(",", "").strip() or 0)
    except ValueError:
        return 0.0


def last_week_rows(g: List[List[str]]):
    """-> (week label e.g. 'WE 11.22', [(label, is_total, {stat: text})]):
    the campaign row first, the teams by last week's Apps (high first), then
    'Unaccounted For' -- the live box's shape, last week's Apps."""
    rh = next(i for i, row in enumerate(g)
              if len(row) > 1 and _norm(row[1]) == "rep"
              and any(_norm(c) == "last wk" for c in row))
    H = g[rh]
    i_last, i_camp = _col_of(H, "Last Wk"), _col_of(H, "Campaign")
    i_team, i_term = _col_of(H, "Team"), _col_of(H, "Term?")
    if None in (i_last, i_camp, i_team):
        raise RuntimeError("the rep header has no Last Wk / Campaign / Team column")
    hdr, last, _last_col = box_rows(g)
    bh = g[hdr - 1]
    stat_i = {s: _col_of(bh, s) for s in STAT_COLS}
    box = []
    for r in range(hdr + 1, last + 1):
        row = list(g[r - 1]) + [""] * 60
        label = row[LABEL_COL - 1].strip()
        if label:
            box.append((label, row))
    camp_label = box[0][0]
    width = max(i_last, i_camp, i_team, i_term or 0) + 1
    reps, camp_code = [], ""
    for row in g[rh + 1:]:
        row = list(row) + [""] * width
        if _norm(row[1]) == _norm(camp_label):
            camp_code = row[i_camp].strip()          # the total row's own campaign cell
            break
        if row[1].strip():
            reps.append(row)
    if not camp_code:
        camp_code = max({r[i_camp].strip() for r in reps if r[i_camp].strip()} or {""},
                        key=lambda c: sum(1 for r in reps if r[i_camp].strip() == c))

    def counted(r):
        term = r[i_term].strip() if i_term is not None else ""
        return r[i_camp].strip() == camp_code and term in ("", "0")

    def apps(team):
        return sum(_num(r[i_last]) for r in reps if counted(r)
                   and (team is None or r[i_team].strip() == team))

    out = []
    for label, row in box:
        if _norm(label) == _norm(camp_label):
            a = apps(None)
        elif _norm(label) == LAST_LABEL:
            a = apps("")
        else:
            a = apps(label)
        stats = {}
        for s in STAT_COLS[1:5]:
            i = stat_i.get(s)
            stats[s] = row[i].strip() if i is not None else ""
        hc = _num(stats.get("Total Head Count"))
        stats["Apps"] = "%d" % a
        stats["Sales Avg by Rep"] = ("%.1f" % (a / hc)) if hc else ""
        out.append((label, _norm(label) == _norm(camp_label), stats))
    first, teams, unacc = out[:1], out[1:], []
    if teams and _norm(teams[-1][0]) == LAST_LABEL:
        teams, unacc = teams[:-1], teams[-1:]
    teams.sort(key=lambda t: (-_num(t[2]["Apps"]), t[0].lower()))
    week = ""
    for row in g:
        if len(row) > 3 and _norm(row[1]) == "last week" and str(row[3]).strip():
            week = str(row[3]).strip()
            break
    return week, first + teams + unacc


def render_last_week(tab_name: str, out_path, log=print) -> Path:
    """Last week's Teams box (see last_week_rows) as a PNG at `out_path`."""
    from automations.b2b_metrics.rep_boards import render_table_png
    from automations.recruiting_report.fill import open_by_key, _retry
    ws = open_by_key(SHEET_ID).worksheet(tab_name)
    g = _retry(lambda: ws.get("A1:AT220"))
    week, rows = last_week_rows(g)
    rows = [r for r in rows if _norm(r[0]) != LAST_LABEL]     # not in the picture, like picture_rows
    table = [(label, "", is_total, {s: {"rate": v, "color": ""} for s, v in stats.items()})
             for label, is_total, stats in rows]
    sub = ("%s — Apps = each rep's Last Wk on the %s, grouped by today's Team "
           "(terminated reps left out, like the board's Teams box); head counts are "
           "today's roster" % (week or "last week", tab_name))
    out = render_table_png("TEAMS — LAST WEEK%s" % ((" (%s)" % week) if week else ""),
                           sub, list(STAT_COLS), table, Path(out_path))
    log("[teams] %s last week %s: %s" % (tab_name, week,
                                        ", ".join("%s %s" % (l, s["Apps"]) for l, _t, s in rows)))
    return out
