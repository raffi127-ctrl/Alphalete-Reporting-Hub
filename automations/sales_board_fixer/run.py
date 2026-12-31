"""Lucy Salesboard Fixer -- audit a Sales Board tab (and its Line Up), fix
what is safe, write down what it did.

Raf's ask (Slack, 2026-10-06): once a day Lucy audits every sales board, fixes
it, tells the owner "this is what I noticed, I just fixed this", and Eve gets a
weekly list of everything Lucy touched. Eve, 2026-10-07: test it on OUR board
first (Alphalete SALES BOARD 2025), on a SANDBOX twin, then roll out.

LIVE since 2026-10-12 (Eve: "aplica en produccion y podes eliminar esas
sandbox"). Every morning it audits and fixes this week's 'Sales Board WE m.d',
'Line Up WE m.d' and 'Stations' -- so each new week's board is covered the day
the week roll creates it. Since 2026-10-19 also the 'Lanes' tab (Rafael's list
of main spreadsheets, #2) -- what gets fixed there is in lanes_check.py.
The SANDBOX twins (2026-10-07..10-11) are gone.

WHAT GETS FIXED vs ONLY REPORTED -- see checks.py for the why of each:
  fixed     formula put back in a formula column (X / number typed over it,
            formula deleted, a row added without formulas); font + size put
            back to the column's majority; Roll Call filled when Int carries
            X/T and the Roll Call is empty; conditional-format rules that can
            never fire (#REF!, pointing outside the tab, exact duplicates).
  reported  error values outside the rep block; conditional formats that stop
            short of the last rep row.

SAFETY. A backup of the tab's values, formulas and rules goes to the output
folder before any write. The board re-sorts itself during the day, so right
before writing the names in col C are read again and any row whose rep moved
is dropped from the batch, never written to the wrong person.

    python -m automations.sales_board_fixer.run                     # audit this week (read-only)
    python -m automations.sales_board_fixer.run --apply             # fix this week + Stations
    python -m automations.sales_board_fixer.run --date 2026-10-05 --apply   # a past week
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import re
import sys
import time
from pathlib import Path

try:
    sys.stdout.reconfigure(encoding="utf-8")
except Exception:  # noqa: BLE001 -- Windows console, best effort
    pass

from automations.alphalete_sales_board import tab_names as TN
from automations.sales_board_fixer import checks as K
from automations.sales_board_fixer import chip_colors as CC
from automations.sales_board_fixer import chip_model as CM
from automations.sales_board_fixer import lanes_check as LC
from automations.sales_board_fixer import spaced_tabs as ST
from automations.sales_board_fixer import stray as SF
from automations.sales_board_fixer import cf_merge as CFM
from automations.sales_board_fixer import week_dates as WD
from automations.sales_board_fixer import last_week as LW
from automations.sales_board_fixer import tenure as T
from automations.sales_board_fixer import details as DT

SHEET_ID = "1MC9pfKryQrRtcMthUBL2hOciDCaa83U059pz0N2CmHc"   # Alphalete SALES BOARD 2025
STATIONS_TAB = "Stations"         # one tab, not per week
LANES_TAB = LC.TAB                # 'Lanes' -- see lanes_check.py
SANDBOX_PREFIX = "SANDBOX — "     # a test copy of a tab, checked like the real one
# Lanes tabs on owners' sheets: 'Exit Lanes' (Frank, Drew), 'Lanes' (Cyrus),
# 'Lanes JAIRO' (Miami) -- Eve 2026-10-19: "deben ser todos"
LANE_NAME = re.compile(r"\blanes?\b", re.I)
LINEUP_NAME = re.compile(r"\bline ?up\b", re.I)   # 'Line Up WE 10.25', 'Line Up NDS'
MAX_FIXES = 300                   # more than this on one tab = flagged in the log, still written
REPO_ROOT = Path(__file__).resolve().parents[2]
OUT_DIR = REPO_ROOT / "output" / "sales_board_fixer"
LANES_GOOD_FILE = OUT_DIR / "lanes_good.json"   # last healthy Lanes formulas + headers
CITY_TOLD_FILE = OUT_DIR / "lineup_city_told.json"   # Line Up City lines Eve already got


def week_sunday(today: dt.date) -> dt.date:
    """The board names a week by its SUNDAY (Mon..Sun, 'WE 10.11')."""
    return today + dt.timedelta(days=(6 - today.weekday()))


def week_tabs(today: dt.date):
    s = week_sunday(today)
    tag = "%d.%d" % (s.month, s.day)
    return "Sales Board WE " + tag, "Line Up WE " + tag


def _book(sheet_id: str):
    from automations.recruiting_report.fill import open_by_key
    return open_by_key(sheet_id)


def _tabs(sh) -> dict:
    """{title: sheetId} read fresh -- open_by_key memoises worksheets(), and a
    tab deleted or created a second ago must not be served from that memo."""
    meta = sh.fetch_sheet_metadata({"fields": "sheets(properties(sheetId,title))"})
    return {s["properties"]["title"]: s["properties"]["sheetId"] for s in meta["sheets"]}


def load(sh, title: str, titles=()) -> dict:
    """titles: the whole run, so a Line Up knows its board in use (_home_board)."""
    ws = sh.worksheet(title)
    values = ws.get_all_values()
    formulas = ws.get_all_values(value_render_option="FORMULA")
    meta = sh.fetch_sheet_metadata({
        "fields": "sheets(properties(sheetId,title,gridProperties),conditionalFormats,basicFilter)"})
    sheet = next(s for s in meta["sheets"] if s["properties"]["title"] == title)
    ncols = sheet["properties"]["gridProperties"]["columnCount"]
    fonts, numfmts, styles, notes, dropdowns, borders, bgs = [], [], [], [], [], [], []
    hidden_rows = set()
    own_numfmts = []
    strikes = []
    if K.is_board(values):
        _, last = K.block_rows(values)
        rng = "'%s'!A1:%s%d" % (title, K.col_letter(ncols), last)
        grid = sh.fetch_sheet_metadata({
            "includeGridData": True, "ranges": [rng],
            "fields": "sheets(data(rowData(values(effectiveFormat("
                      "textFormat(fontFamily,fontSize,bold),numberFormat,"
                      "horizontalAlignment,borders),"
                      "userEnteredFormat(backgroundColor,numberFormat,textFormat(bold,strikethrough)),"
                      "note,dataValidation)),rowMetadata(hiddenByFilter)))"})
        rows = grid["sheets"][0]["data"][0].get("rowData", [])
        hidden_rows = {i for i, m in enumerate(grid["sheets"][0]["data"][0].get("rowMetadata", []), 1)
                       if m.get("hiddenByFilter")}
        for rd in rows:
            vs = rd.get("values", [])
            fonts.append([_font(v) for v in vs])
            numfmts.append([_numfmt(v) for v in vs])
            own_numfmts.append([bool(((v or {}).get("userEnteredFormat") or {}).get("numberFormat"))
                                for v in vs])
            styles.append([_style(v) for v in vs])
            notes.append([(v or {}).get("note", "") for v in vs])
            dropdowns.append([(v or {}).get("dataValidation") for v in vs])
            borders.append([_borders(v) for v in vs])
            bgs.append([_given_bg(v) for v in vs])
            strikes.append([bool((((v or {}).get("userEnteredFormat") or {})
                                  .get("textFormat") or {}).get("strikethrough"))
                            for v in vs])
    t = {"ws": ws, "title": title, "sheet_id": ws.id, "values": values,
         "formulas": formulas, "rules": sheet.get("conditionalFormats", []),
         "basic_filter": sheet.get("basicFilter"),
         "ncols": ncols, "fonts": fonts, "numfmts": numfmts, "styles": styles,
         "notes": notes, "dropdowns": dropdowns, "hidden_rows": hidden_rows,
         "own_numfmts": own_numfmts,
         "borders": borders, "bgs": bgs, "strikes": strikes}
    if ws.spreadsheet.id == SHEET_ID and LW.TAB.match(title) and K.is_board(values):
        t.update(load_older(sh, title, ws))
    if LANE_NAME.search(title):
        t.update(load_lanes(sh, t))
    elif LINEUP_NAME.search(title):
        t["home"], t["run_boards"] = _home_board(titles, title)
        t["boards"] = lineup_boards(sh, formulas, t["home"])
    elif not K.is_board(values):
        # Stations: its pool links the Line Up cell by cell (check_mirror)
        pat = K.mirror_pattern(formulas)
        if pat and pat[0] in _tabs(sh):
            t["mirror_source"] = sh.worksheet(pat[0]).get_all_values()
    return t


def load_older(sh, title: str, ws) -> dict:
    """Our board's week tab: last week's and the week before's tabs, to keep
    LAST/PRIOR WEEK'S TOTALS and the history in step with them (last_week.py)."""
    today = dt.date.today()
    sun = LW.week_sunday(title, today)
    older, prev = [], None
    for (other, days, dest) in zip(LW.older_titles(title, list(_tabs(sh)), today), (7, 14),
                                   (LW.WR.LAST, LW.WR.PRIOR)):
        if not other:
            continue
        o = sh.worksheet(other)
        if days == 7:
            prev = _prev_dropdowns(sh, o)
        older.append((other, sun - dt.timedelta(days=days), o.get_all_values(),
                      o.get_all_values(value_render_option="UNFORMATTED_VALUE"), dest))
    return {"raw": ws.get_all_values(value_render_option="UNFORMATTED_VALUE"), "older": older,
            "prev_dropdowns": prev}


def _prev_dropdowns(sh, o):
    """(sheet id, values, dropdown rules, hidden rows) of last week's tab: the right list of
    each dropdown column (checks.check_dropdown_lists). None if unreadable."""
    try:
        values = o.get_all_values()
        _, last = K.block_rows(values)
        width = max((len(r) for r in values[:3]), default=1)
        grid = sh.fetch_sheet_metadata({
            "includeGridData": True,
            "ranges": ["'%s'!A1:%s%d" % (o.title, K.col_letter(width), last)],
            "fields": "sheets(data(rowData(values(dataValidation)),rowMetadata(hiddenByFilter)))"})
        data = grid["sheets"][0]["data"][0]
        rows = data.get("rowData", [])
        hidden = {i for i, m in enumerate(data.get("rowMetadata", []), 1) if m.get("hiddenByFilter")}
        return (o.id, values, [[(v or {}).get("dataValidation") for v in rd.get("values", [])]
                               for rd in rows], hidden)
    except Exception as e:  # noqa: BLE001 -- no reference = only the pinned lists
        print("  desplegables de %r: no se pudieron leer (%s)" % (o.title, type(e).__name__))
        return None


def lineup_boards(sh, formulas, home: str = None) -> dict:
    """{board tab: (name column, first rep row, last rep row)} for every sales
    board the Line Up's name lists read, plus `home` -- what
    check_lineup_names stretches to or moves to."""
    names = {K.ref_tab(m) for row in formulas for f in row for m in [K._name_list(f)] if m}
    if home:
        names.add(home)
    out = {}
    for name in sorted(names & set(_tabs(sh))):
        v = sh.worksheet(name).get_all_values()
        if K.is_board(v):
            out[name] = (K.layout(v).name_col,) + K.block_rows(v)
    return out


def _home_board(titles, title: str):
    """(home, run boards): the board a Line Up belongs to is the last board
    listed before it ('COLTEN', 'Line Up NDS', 'JAIRO', 'Line Up NDS JAIRO').
    A list already reading one of this run's boards keeps it (Jacob has two)."""
    titles = list(titles)
    boards = [x for x in titles
              if not (LINEUP_NAME.search(x) or LANE_NAME.search(x) or "station" in x.lower())]
    before = [x for x in titles[:titles.index(title)] if x in boards] if title in titles else []
    return (before[-1] if before else None), set(boards)


def _lanes_key(sh, title: str) -> str:
    return "%s|%s" % (sh.id, title[len(SANDBOX_PREFIX):] if title.startswith(SANDBOX_PREFIX)
                      else title)


def _lanes_good() -> dict:
    """{sheet|tab: healthy copy}. The first version (10/19) held only ours."""
    try:
        d = json.loads(LANES_GOOD_FILE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return {"%s|%s" % (SHEET_ID, LANES_TAB): d} if "formulas" in d else d


def load_lanes(sh, t: dict) -> dict:
    """What lanes_check needs beyond the tab itself: which cells a person
    typed (vs spilled), the board tabs the lanes read, and -- ours only --
    where lanes.py says each week should point."""
    from automations.alphalete_sales_board import lanes as L
    from automations.alphalete_sales_board import fill
    v = t["values"]
    grid = sh.fetch_sheet_metadata({
        "includeGridData": True, "ranges": ["'%s'!A1:%s%d" % (t["title"], K.col_letter(t["ncols"]),
                                                             max(len(v), 1))],
        "fields": "sheets(data(rowData(values(userEnteredValue,note))))"})
    rows = grid["sheets"][0]["data"][0].get("rowData", [])
    entered = [[bool((c or {}).get("userEnteredValue")) for c in rd.get("values", [])]
               for rd in rows]
    notes = [[(c or {}).get("note", "") for c in rd.get("values", [])] for rd in rows]
    have = _tabs(sh)
    ours = sh.id == SHEET_ID
    boards, targets = {}, ({} if ours else None)
    anchor = L.lanes_week(dt.date.today())
    for key, back in ((("current", 0), ("last", 7)) if ours else ()):
        title = TN.find(have, fill.tab_title(anchor - dt.timedelta(days=back)))
        if title is None:
            continue
        g = sh.worksheet(title).get_all_values()
        end = L.totals_row([r[2] if len(r) > 2 else "" for r in g])
        if end:
            boards[title], targets[key] = g, (title, end - 1)
    # the tabs the lanes point at today count too (Monday: last week's pair)
    for f in (t["formulas"][r][c] for r in range(min(len(t["formulas"]), 6))
              for c in range(len(t["formulas"][r]))):
        for tab, *_ in LC.ranges(f):
            if tab not in boards and tab in have:
                boards[tab] = sh.worksheet(tab).get_all_values()
    return {"lanes": {"entered": entered, "boards": boards, "targets": targets,
                      "good": _lanes_good().get(_lanes_key(sh, t["title"]))},
            "notes": notes}


def lanes_findings(t: dict) -> list:
    """lanes_check on a loaded tab; [] when it is not a lanes tab after all
    (no 'Current Week' / 'Last week' banner) or our week tab isn't built yet."""
    x = t["lanes"]
    if x["targets"] is not None and len(x["targets"]) < 2:
        return []                      # a week tab missing: lanes.py waits too
    try:
        return LC.check(t["formulas"], t["values"], x["entered"], x["boards"], x["good"],
                        x["targets"], tab=t["title"])
    except RuntimeError:
        if not (x["good"] or {}).get("formulas"):
            return []                  # never had lanes: not a lanes tab
        return [K.Finding("lane_banners_gone", t["title"], "fila de títulos",
                          "'Current Week' and 'Last week' are both gone; the lanes "
                          "stop moving until someone puts them back")]


def _font(v: dict):
    tf = ((v or {}).get("effectiveFormat") or {}).get("textFormat") or {}
    if not tf.get("fontFamily"):
        return None
    return (tf["fontFamily"], tf.get("fontSize"))


def _style(v: dict):
    # bold as it was given: the effective one carries the conditional rules, and
    # writing over those changes nothing (AO60, BK57 2026-11-01)
    ef = (v or {}).get("effectiveFormat") or {}
    given = (v or {}).get("userEnteredFormat") or {}
    return (bool((given.get("textFormat") or {}).get("bold")),
            ef.get("horizontalAlignment"))


def _given_bg(v: dict) -> str:
    bg = ((v or {}).get("userEnteredFormat") or {}).get("backgroundColor")
    return json.dumps(bg, sort_keys=True) if bg else ""


def _borders(v: dict):
    b = ((v or {}).get("effectiveFormat") or {}).get("borders") or {}
    return tuple(sorted((side, x.get("style", ""), json.dumps(x.get("color") or {}, sort_keys=True))
                        for side, x in b.items()))


def _numfmt(v: dict):
    nf = ((v or {}).get("effectiveFormat") or {}).get("numberFormat") or {}
    kind, pat = nf.get("type", ""), nf.get("pattern", "")
    # 'm/d/yyyy' and 'M/d/yyyy' print the same date -- not a difference
    return (kind, pat.lower() if kind.startswith("DATE") else pat)


def audit(t: dict, tenure=None, owner: bool = False) -> list:
    """tenure = (history, earliest sunday) from tenure_history(), or None.
    owner: an owner's board -- the Roll Call word is learned off the board."""
    title, v, f = t["title"], t["values"], t["formulas"]
    if "lanes" in t:
        found = lanes_findings(t)
        found += K.check_conditional(title, t["sheet_id"], t["rules"], t["ncols"])
    elif K.is_board(v):
        # our board: these columns have a known right list (Raf 2026-11-27)
        prev = None if owner else t.get("prev_dropdowns")
        listed = {} if owner else K.dropdown_list_cols(v, t.get("dropdowns") or [], prev)
        found = (K.check_formulas(title, v, f) + _one_per_cell(
                     ([] if owner else K.check_team_totals(title, v, f))
                     + K.check_day_rows(title, v, f) + K.check_outside_block(title, v, f)
                     + K.check_day_stats(title, v, f) + K.check_status_words(title, v, f))
                 + K.check_roll_call(title, v, learn=owner)
                 + K.check_fonts(title, t["sheet_id"], v, t["fonts"], fill_blank=not owner,
                                 names=not owner)
                 + K.check_number_formats(title, t["sheet_id"], v, t["numfmts"],
                                          fill_blank=not owner, own_format=t.get("own_numfmts"))
                 + K.check_styles(title, t["sheet_id"], v, t["styles"], fill_blank=not owner,
                                  names=not owner)
                 + K.check_background_shift(title, t["sheet_id"], v, t.get("bgs") or [])
                 + K.check_dropdown_blank_paint(title, t["sheet_id"], v, t.get("dropdowns") or [],
                                                t.get("bgs") or [])
                 + K.check_checkbox_leftovers(title, v, t.get("dropdowns") or [])
                 + K.check_dropdowns(title, t["sheet_id"], v, t.get("dropdowns") or [],
                                     fill_blank=True, hidden=t.get("hidden_rows") or (),
                                     skip_cols=set(listed)))
        if listed:
            found += K.check_dropdown_lists(title, t["sheet_id"], v, t.get("dropdowns") or [],
                                            prev)
        if not owner:
            found += K.check_borders(title, t["sheet_id"], v, t.get("borders") or [],
                                     fill_blank=True, names=True)
            found += K.check_campaign(title, v)
            found += K.check_baked_cf_paint(title, t["sheet_id"], v, t["rules"],
                                            t.get("bgs") or [])
            # Trainer / Team / Field Status / Leadership never blank (Eve 2026-11-22)
            prev = (t.get("older") or [None])[0]
            found += DT.check(title, v, prev[2] if prev else None)
            # Location / Team crossed out on a rep who is NOT terminated (Raf 12/7)
            found += DT.check_strikes(title, t["sheet_id"], v, t.get("strikes") or [])
            # Field Status label colors from Eve's model cell (2026-12-05). LAST,
            # so it pastes after check_dropdowns' own copies.
            if t["ws"].spreadsheet.id == SHEET_ID and LW.TAB.match(title):
                found += CM.check(title, t["sheet_id"], v, t.get("dropdowns") or [],
                                  hidden=t.get("hidden_rows") or ())
        first, last = K.block_rows(v)
        fixed_cells = {x.where for x in found if x.value is not None}
        found += [e for e in K.check_errors(title, v, f) if e.where not in fixed_cells]
        found += K.check_conditional(title, t["sheet_id"], t["rules"], t["ncols"],
                                     block=(first, last))
        if not owner:   # rule copies -> one rule, when no color can change (Eve 12/9)
            found = CFM.fix(title, t["sheet_id"], t["rules"], found)
        if not owner and t.get("older"):
            found += LW.check(title, v, f, t["raw"], t["older"])
        if tenure and T.has_tenure(v):
            found += T.audit(title, t["sheet_id"], v, f, t.get("basic_filter"), *tenure)
    else:
        found = K.check_errors(title, v, f)
        found += K.check_conditional(title, t["sheet_id"], t["rules"], t["ncols"])
        if owner:   # Line Up / Stations of an owner: Wk2 written their own way
            found += K.check_week_tags(title, t["sheet_id"], t["rules"], v)
        found += K.check_mirror(title, v, f, t.get("mirror_source"))
        if t.get("boards"):
            found += K.check_lineup_names(title, f, t["boards"], t.get("home"),
                                          keep=t.get("run_boards", ()))
    return found


def _one_per_cell(found: list) -> list:
    """Day-to-day, neighbour and summary-row checks can land on the same cell:
    the first fix for a cell wins, a later one there is dropped."""
    seen, out = set(), []
    for x in found:
        if x.fixable and x.where in seen:
            continue
        if x.fixable:
            seen.add(x.where)
        out.append(x)
    return out


def tenure_history(sh, today: dt.date):
    """(history, earliest sunday) off every 'Sales Board WE m.d' tab up to this
    week -- one read. Unformatted, so dates come back as serials."""
    from automations.terminated_reps.board import week_tabs as all_weeks
    weeks = [(d, t) for d, t in all_weeks(sh, today) if d <= week_sunday(today)]
    if not weeks:
        return None
    res = sh.values_batch_get(["'%s'" % t for _, t in weeks],
                              params={"valueRenderOption": "UNFORMATTED_VALUE"})
    grids = [(d, vr.get("values", [])) for (d, _), vr in zip(weeks, res["valueRanges"])]
    return T.history(grids), weeks[0][0]


def backup(t: dict, stamp: str) -> Path:
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    # the sheet id too: owners share tab names ('Line Up ' on Cyrus AND Salik),
    # and one run's stamp is the same for all of them (2026-10-22, one backup ate the other)
    p = OUT_DIR / ("backup_%s_%s_%s.json" % (stamp, t["ws"].spreadsheet.id[:8], _slug(t["title"])))
    p.write_text(json.dumps({"title": t["title"], "values": t["values"],
                             "formulas": t["formulas"], "rules": t["rules"],
                             "basic_filter": t.get("basic_filter"),
                             "cleared": t.get("cleared") or {}},
                            ensure_ascii=False), encoding="utf-8")
    return p


def apply(sh, t: dict, found: list, notes: bool = True) -> list:
    """Write the fixable findings. Returns the ones actually written.
    notes=False: no hover notes (owners' boards had none 10/12-10/20)."""
    ws = t["ws"]
    # The board re-sorts during the day: re-read the names and drop any row
    # whose rep is no longer the one the finding was made for.
    names_now = (ws.col_values(K.layout(t["values"]).name_col)
                 if any(x.row and x.name for x in found) else [])
    def still_there(x):
        if x.row is None or not x.name:
            return True
        now = names_now[x.row - 1] if x.row - 1 < len(names_now) else ""
        # labels under TOTALS wrap ('Total Reps in the Field / \nBoard / Zero')
        # and the findings carry them on one line
        return " ".join(now.split()) == " ".join(x.name.split())
    todo = [x for x in found if x.fixable and still_there(x)]
    skipped = [x for x in found if x.fixable and not still_there(x)]
    for x in skipped:
        print("  SALTEADA (la fila %d ya no es %s): %s" % (x.row, x.name, x.where))

    cells = [x for x in todo if x.value is not None]
    if cells:
        ws.batch_update([{"range": x.where, "values": [[x.value]]} for x in cells],
                        value_input_option="USER_ENTERED")
    fmt = [x.request for x in todo if x.request
           and ("updateCells" in x.request or "copyPaste" in x.request)]
    # a note on every touched cell, so a person can hover and see what changed
    if notes:
        fmt += K.note_requests(todo, t["sheet_id"], t.get("notes") or [],
                               dt.date.today().strftime("%m/%d"))
    # rule edits by index before any delete moves the indices; deletes last,
    # highest index first (checks.py already sorted them)
    ups = [x.request for x in todo if x.request and "updateConditionalFormatRule" in x.request]
    dels = sorted((x.request for x in todo if x.request and "deleteConditionalFormatRule" in x.request),
                  key=lambda q: -q["deleteConditionalFormatRule"]["index"])
    reqs = fmt + ups + dels
    if reqs and t.get("basic_filter") and any(
            x.kind == "dropdown_wrong_list" and x.request for x in todo):
        reqs = lift_filter(t["sheet_id"], t["basic_filter"], reqs)
    if reqs:
        sh.batch_update({"requests": reqs})
    return todo


def lift_filter(sheet_id: int, flt: dict, reqs: list) -> list:
    """reqs between taking the filter off and putting it back. A paste into a
    row the filter hides lands on the next visible row (TOTALS, 2026-11-01);
    Direct Deposit's wrong list sat on 11 hidden rows (2026-11-28). The filter
    goes back with the same hidden values, minus its saved sort: put back with
    it, it re-sorts the rows (see week_roll)."""
    back = {k: v for k, v in flt.items() if k != "sortSpecs"}
    return ([{"clearBasicFilter": {"sheetId": sheet_id}}] + reqs
            + [{"setBasicFilter": {"filter": back}}])


def _slug(s: str) -> str:
    return re.sub(r"[^A-Za-z0-9.]+", "-", s).strip("-")


def report(results: dict, stamp: str, applied: bool) -> Path:
    """One plain-Spanish page for Eve: what was found, grouped by kind."""
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    lines = ["# Lucy Salesboard Fixer — %s" % stamp, "",
             "Modo: **%s**" % ("ARREGLÓ" if applied else "solo mirar"), ""]
    data = {}
    for title, found in results.items():
        data[title] = [x.as_dict() for x in found]
        lines += ["## %s — %d hallazgos" % (title, len(found)), ""]
        by = {}
        for x in found:
            by.setdefault(x.kind, []).append(x)
        for kind, xs in sorted(by.items(), key=lambda kv: -len(kv[1])):
            fx = sum(1 for x in xs if x.fixable)
            lines.append("### %s — %d (%s)" % (K.KIND_LABEL.get(kind, kind), len(xs),
                                               "se arregla sola" if fx == len(xs)
                                               else "%d se arreglan, %d a mano" % (fx, len(xs) - fx)))
            for x in xs[:40]:
                who = (" · %s" % x.name) if x.name else ""
                lines.append("- `%s`%s — %s → %s" % (x.where, who, x.before, x.after or "—"))
            if len(xs) > 40:
                lines.append("- … y %d más (ver JSON)" % (len(xs) - 40))
            lines.append("")
    md = OUT_DIR / ("%s_report.md" % stamp)
    md.write_text("\n".join(lines), encoding="utf-8")
    (OUT_DIR / ("%s_report.json" % stamp)).write_text(
        json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
    return md


# Hub: steps on the Sales Board card ('alphalete-sales-board' phases)
HUB_PHASE = "sales-board-fixer"
HUB_PHASE_OWNERS = "sales-board-fixer-owners"


def hub_phase(phase_id: str, name: str, ok: bool) -> None:
    """Colour this fixer's step on the card of the report it fixes (Eve
    2026-10-19: a fixer is a gate behind its report, not a card of its own).
    register_card=False: a PHASE row, never a library card. Best-effort."""
    try:
        from automations.shared import hub_activity
        hub_activity.log_completed(phase_id, name, status="success" if ok else "failed",
                                   register_card=False)
    except Exception as e:  # noqa: BLE001 -- a Hub hiccup never fails the fix
        print("  hub: %s" % e)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--tab", action="append",
                    help="tab a revisar (repetible). Default: Sales Board + Line Up de esta semana y Stations")
    ap.add_argument("--apply", action="store_true", help="arreglar (backup antes de escribir)")
    ap.add_argument("--sheet-id", default=SHEET_ID)
    ap.add_argument("--max-fixes", type=int, default=MAX_FIXES,
                    help="arriba de esto por tab, avisa en el log (escribe igual)")
    ap.add_argument("--date", help="YYYY-MM-DD dentro de la semana (default: hoy)")
    ap.add_argument("--owners", nargs="?", const="", default=None, metavar="NOMBRE",
                    help="revisar los All-in-One de los dueños (owners.json); "
                         "sólo escribe en los que tienen \"apply\": true")
    ap.add_argument("--restore", metavar="BACKUP",
                    help="poner una tab como la vio un backup de output/sales_board_fixer/ "
                         "(nombre del archivo); solo compara sin --restore-write")
    ap.add_argument("--restore-write", action="store_true")
    a = ap.parse_args(argv)
    if a.restore:
        # through the owners job's rerun (it adds --owners --apply): those are
        # ignored here, and the Hub card is never coloured by a restore
        from automations.sales_board_fixer import restore
        from automations.recruiting_report.fill import open_by_key
        f = OUT_DIR / Path(a.restore).name
        sid = a.sheet_id
        if sid == SHEET_ID:   # owners' backups carry the first 8 of their sheet id
            for o in json.loads((Path(__file__).parent / "owners.json")
                                .read_text(encoding="utf-8"))["owners"]:
                if o["sheet_id"][:8] in f.name:
                    sid = o["sheet_id"]
        return restore.run(open_by_key(sid), f, a.restore_write, OUT_DIR)
    # only the full scheduled pass colours the card; a --tab / one owner / a
    # read-only look doesn't
    if a.owners is not None:
        phase = HUB_PHASE_OWNERS if a.apply and a.owners == "" else None
        name = "Lucy Salesboard Fixer (owners)"
    else:
        phase = HUB_PHASE if a.apply and not a.tab and a.sheet_id == SHEET_ID else None
        name = "Lucy Salesboard Fixer"
    try:
        rc = _main(a)
    except Exception:
        if phase:
            hub_phase(phase, name, False)
        raise
    if phase:
        hub_phase(phase, name, rc == 0)
    return rc


def _main(a) -> int:
    if a.owners is not None:
        stamp = dt.datetime.now().strftime("%Y-%m-%d_%H%M") + "_owners"
        results = run_owners(a.owners, a.apply, stamp)
        print("reporte:", report(results, stamp, a.apply))
        return 0

    today = dt.date.fromisoformat(a.date) if a.date else dt.date.today()
    sh = _book(a.sheet_id)
    stamp = dt.datetime.now().strftime("%Y-%m-%d_%H%M")
    titles = a.tab or list(week_tabs(today)) + [STATIONS_TAB, LANES_TAB]
    # Monday 04:xx runs before the week roll makes this week's Sales Board:
    # skip it (tomorrow's run picks it up), don't crash
    have = _tabs(sh)
    titles = [TN.find(have, t) or t for t in titles]
    for title in [t for t in titles if t not in have]:
        print("  no existe %r todavía -- salteada" % title)
    titles = [t for t in titles if t in have]
    _spare_rows(sh, [t for t in titles if t.lower().startswith("sales board")], "",
                a.apply, stamp)
    _box_dropdowns(sh, [t for t in titles if t.lower().startswith("sales board")], a.apply)
    eve = _box_fixes(sh, [t for t in titles if t.lower().startswith("sales board")], a.apply)
    results = run_tabs(sh, titles, stamp, a.apply, tenure=tenure_history(sh, today),
                       max_fixes=a.max_fixes)
    if not a.tab:
        _line_up_city(sh, today, have, a.apply)
        _line_up_names(sh, today, have, a.apply)
    spaced = _spaced_tabs(sh, today)
    if spaced:
        results["nombres de tabs"] = spaced
    _warn_spaced([("Alphalete", sh.id, x.tab) for x in spaced], a.apply)
    _warn_dates(_dated_rows("Alphalete", sh.id, results), a.apply)
    _warn_list_changed(results, a.apply)
    _warn_unsure(results, eve, a.apply)
    print("reporte:", report(results, stamp, a.apply))
    return 0


def _line_up_names(sh, today: dt.date, have, do_apply: bool) -> None:
    """Eve 2026-12-07: this week's Line Up names spelled like this week's board
    -- the car rides and the lists under them (week_roll.lineup_step). The roll
    does it on Monday 4am, but the Line Up is often refreshed by hand after
    that: every morning catches it. Never stops the fixer; the roll DMs."""
    from automations.alphalete_sales_board import week_roll as WR
    board_t, lineup_t = week_tabs(today)
    board, lineup = TN.find(have, board_t), TN.find(have, lineup_t)
    if board and lineup:
        WR.lineup_step(sh, lineup, None, board, do_apply)


def _line_up_city(sh, today: dt.date, have, do_apply: bool) -> None:
    """Maud 2026-11-09: City = the zip's formula, locked. This week's tab and
    next week's, which a person makes on Friday (lineup_city.py). Eve only hears
    about what needs a person."""
    from automations.sales_board_fixer import lineup_city
    lines = []
    for day in (today, today + dt.timedelta(days=7)):
        title = TN.find(have, week_tabs(day)[1])
        if title:
            lines += lineup_city.do_tab(sh, title, do_apply)
    if not do_apply:
        return
    # once per thing: a morning DM repeating the same zip is noise
    try:
        told = set(json.loads(CITY_TOLD_FILE.read_text(encoding="utf-8")))
    except (OSError, ValueError):
        told = set()
    fresh = [x for x in lines if x not in told]
    if fresh and _dm_eve("Line Up City:\n" + "\n".join("• " + x for x in fresh)):
        OUT_DIR.mkdir(parents=True, exist_ok=True)
        CITY_TOLD_FILE.write_text(json.dumps(sorted(told | set(fresh)), ensure_ascii=False),
                                  encoding="utf-8")


def _box_dropdowns(sh, titles, do_apply: bool) -> None:
    """Eve 2026-12-04: the New Starts boxes' dropdowns (Team, Campaign) are
    always a copy of the roster's, colors included (box_dropdowns.py). Never
    stops the fixer."""
    from automations.sales_board_fixer import box_dropdowns
    for title in titles:
        try:
            box_dropdowns.do_tab(sh, title, do_apply)
        except Exception as e:  # noqa: BLE001
            print("%s: desplegables del cuadro no se pudo (%s)" % (title, type(e).__name__))


def _box_fixes(sh, titles, do_apply: bool) -> list:
    """Eve 2026-12-09: New Starts box rows struck through from last week's
    terminated rep, and Locations missing from the box's dropdown
    (box_fixes.py). Returns what Eve has to decide. Never stops the fixer."""
    from automations.sales_board_fixer import box_fixes
    out = []
    for title in titles:
        try:
            out += box_fixes.do_tab(sh, title, do_apply)
        except Exception as e:  # noqa: BLE001
            print("%s: cuadro New Starts (tachado / Location) no se pudo (%s)"
                  % (title, type(e).__name__))
    return out


# Eve 2026-12-09: "no tenés que dejar nada sin hacer, solo si no estás seguro de
# algo tenés que avisármelo por DM para que yo decida". Whatever the fixer could
# not write on OUR board goes to her, once per thing (UNSURE_FILE remembers).
UNSURE_FILE = OUT_DIR / "unsure_told.json"
UNSURE_SKIP = {"chip_model",            # pasted every day by design
               "date_wrong",            # _warn_dates DMs these
               "tab_name_space",        # _warn_spaced DMs these
               "dropdown_list_changed"}  # _warn_list_changed DMs these
UNSURE_MAX = 25


def unsure_lines(results: dict) -> dict:
    """{told key: DM line} for every report-only finding on our board."""
    out = {}
    for tab, found in results.items():
        for x in found:
            if x.fixable or x.kind in UNSURE_SKIP:
                continue
            who = (" (%s)" % x.name) if x.name else ""
            key = "%s|%s|%s|%s" % (tab, x.kind, x.where, x.before)
            out[key] = "%s %s%s: %s" % (tab, x.where, who, x.detail)
    return out


def _warn_unsure(results: dict, extra: list, do_apply: bool) -> None:
    if not do_apply:
        return
    lines = unsure_lines(results)
    lines.update({"box|" + x: x for x in extra})
    fresh = ST.new_ones(UNSURE_FILE, list(lines))
    if not fresh:
        return
    body = [lines[k] for k in fresh]
    more = len(body) - UNSURE_MAX
    text = ("Salesboard Fixer: esto no lo arreglé porque no estoy segura -- decidí vos "
            "(te lo digo una sola vez):\n") + "\n".join("• " + l for l in body[:UNSURE_MAX])
    if more > 0:
        text += "\n• ... y %d más (reporte de hoy en output/sales_board_fixer)" % more
    try:
        if _dm_eve(text):
            print("  DM a Eve: %d cosas para decidir" % len(body))
    except Exception as e:  # noqa: BLE001 -- a warning never stops the fixer
        print("  DM a Eve (para decidir) no salió (%s)" % type(e).__name__)


def _spare_rows(sh, titles, label: str, do_apply: bool, stamp: str) -> None:
    """Raf 2026-10-27: at least 10 spare rows at the bottom of every board,
    TOTALS reaching all of them (extra_rows.py). Before the audit, so the
    audit sees the board as it is left. Never stops the fixer."""
    from automations.sales_board_fixer import extra_rows
    for title in titles:
        try:
            extra_rows.do_tab(sh, title, label, do_apply, stamp + "_extra")
        except Exception as e:  # noqa: BLE001
            print("%s%s: filas libres no se pudo (%s)" % (label, title, type(e).__name__))


def _drop_past(found: list, values, stop: str) -> list:
    """Font / number-format findings at or right of the `stop` header go.
    Jairo's board (2026-10-21) keeps a rep-info section after SUN (Campaign,
    Start Date, Termination Date, checklist): dates and $ there on purpose, and
    with no banner after SUN its columns read as part of Sunday."""
    if not stop or not K.is_board(values):
        return found
    row = values[K.layout(values).day_row - 1]
    col = next((c for c, x in enumerate(row, start=1)
                if " ".join(str(x).split()).lower() == stop.lower()), 0)
    if not col:
        return found
    return [x for x in found if x.kind not in ("font", "number_format", "style")
            or _col_of(x.where) < col]


def _col_of(a1: str) -> int:
    n = 0
    for ch in re.match(r"[A-Z]+", a1).group():
        n = n * 26 + ord(ch) - 64
    return n


def _look(sh, t: dict) -> list:
    """What an owner's tab LOOKS like, the whole tab and not only the rep rows
    (Eve 2026-12-10): leftovers outside the tables (stray.py) and dropdown label
    colors that don't match the column or last week (chip_colors.py). Neither
    one ever stops the fixer."""
    out = []
    try:
        if not LANE_NAME.search(t["title"]):      # Lanes is nothing but loose columns
            out += SF.check(t["title"], t["sheet_id"], *SF.read(sh, t["title"]))
        # what gets cleared, formats included: the backup file keeps it
        t["cleared"] = {x.where: x.extra["was"] for x in out}
    except Exception as e:  # noqa: BLE001
        print("  %s: no pude mirar restos sueltos (%s)" % (t["title"], type(e).__name__))
    if not K.is_board(t["values"]):
        return out
    try:
        got = CC.read(sh, t["ws"], t["values"], t.get("dropdowns") or [])
        if got and got["want"]:
            print("  %s: colores de desplegable leídos en %d de %d celdas"
                  % (t["title"], len(got["looks"]), got["want"]))
            out += CC.check(t["title"], t["sheet_id"], t["values"], t["dropdowns"], got,
                            _last_weeks_look(sh, t["title"]))
    except Exception as e:  # noqa: BLE001
        print("  %s: no pude leer los colores de los desplegables (%s)"
              % (t["title"], type(e).__name__))
    return out


def _last_weeks_look(sh, title: str):
    """(values, dropdowns, label colors) of the owner's tab one week older, or
    None: a board with no date in its name has no last week."""
    today = dt.date.today()
    mine = WD.week_of(title, today)
    if mine is None:
        return None
    other = next((x for x in _tabs(sh) if x != title and BOARD_NAME.search(x)
                  and not COPY_PREFIX.match(x) and not SIDE_NAME.search(x)
                  and WD.week_of(x, today) == mine - dt.timedelta(days=7)), None)
    if not other:
        return None
    t = load(sh, other)
    if not K.is_board(t["values"]):
        return None
    return t["values"], t["dropdowns"], CC.read(sh, t["ws"], t["values"], t["dropdowns"])


def run_tabs(sh, titles, stamp: str, do_apply: bool, label: str = "",
             tenure=None, kinds=None, max_fixes: int = MAX_FIXES,
             format_stop: str = "", dates: bool = True) -> dict:
    """kinds: only these finding kinds get written, the rest is just reported
    (owners' boards: OWNER_KINDS, no notes).
    max_fixes: per-owner cap (owners.json 'max_fixes').
    format_stop: header (day-banner row) where the board's own section ends --
    font / number-format checks skip that column and everything right of it
    (owners.json 'format_stop').
    dates: False skips the wrong-dates check (owners.json 'no_dates')."""
    results = {}
    owner = kinds is not None
    for title in titles:
        t = load(sh, title, titles)
        widened = []
        if do_apply and tenure:
            # Widening the filter re-sorts the rows, so it goes first, alone,
            # and everything else is read again after it.
            widened = [x for x in audit(t, tenure, owner) if x.kind == "filter_short"]
            if widened:
                print("  backup:", backup(t, stamp + "_prefilter"))
                sh.batch_update({"requests": [x.request for x in widened]})
                print("  filtro ampliado: %s -> %s" % (widened[0].before, widened[0].after))
                t = load(sh, title, titles)
        if do_apply:
            # last week's 'Lucy fixed this' notes come along when a week tab
            # is copied: take Lucy's old ones off first, so today's go on clean
            # our own board gets none at all (Eve 2026-10-26: too many corners)
            clear, t["notes"] = K.old_note_requests(t["sheet_id"], t.get("notes"), dt.date.today(),
                                                    every=not owner)
            if clear:
                sh.batch_update({"requests": clear})
                print("  notas viejas de Lucy borradas: %d" % len(clear))
        found = _drop_past(audit(t, tenure, owner), t["values"], format_stop)
        if owner:
            found += _look(sh, t)
        if dates:
            found += _wrong_dates(t["values"], title, t.get("formulas"))
        if owner:
            held = _hold_owner_cells(found, t["values"], kinds)
            if held:
                print("  OJO: %d desplegables en una tab de dueño -- solo reporto, no escribo"
                      % held)
        n_fix = sum(1 for x in found if x.fixable)
        print("%s%s: %d hallazgos (%d arreglables)" % (label, title, len(found), n_fix))
        if do_apply and n_fix > max_fixes:
            # Eve 2026-10-27: a big week (15 new reps in the wrong font) is
            # real, and skipping it left the board broken for days -- write
            # anyway; the backup below is the way back if it was a misread
            print("  OJO: %d arreglos, más que el tope %d -- escribo igual (backup)"
                  % (n_fix, max_fixes))
        if do_apply:
            print("  backup:", backup(t, stamp))
            done = apply(sh, t, found, notes=owner)
            print("  escritos: %d" % len(done))
            t2 = load(sh, title, titles)
            left = _drop_past(audit(t2, tenure, owner), t2["values"], format_stop)
            if owner and any(x.kind in ("stray_format", "chip_color") for x in done):
                left += _look(sh, t2)
            # the color paste runs every day by design: never "left to fix"
            left = [x for x in left if x.kind != "chip_model"]
            if owner:
                # same rules as the first pass, or the '#' column an owner
                # writes their own way reads as work left (Eve 2026-11-03)
                _hold_owner_cells(left, t2["values"], kinds)
                left = [x for x in left if x.kind in kinds]
            print("  después de arreglar quedan: %d (%d arreglables)"
                  % (len(left), sum(1 for x in left if x.fixable)))
            if not owner:
                _report_red_x(title, done, left)
        if LANE_NAME.search(title) and not title.startswith(SANDBOX_PREFIX):
            remember_lanes(sh, title)       # never learn from a sandbox copy
        results[label + title] = widened + found
    return results


def remember_lanes(sh, title: str) -> None:
    """Save the Lanes formulas + the headers they read as the healthy copy --
    only when the tab, read again now, has nothing to fix or report on its
    formulas. That copy is what a deleted lane is rebuilt from."""
    t = load(sh, title)
    x = t["lanes"]
    if x["targets"] is not None and len(x["targets"]) < 2:
        return
    try:
        left = [f for f in LC.check(t["formulas"], t["values"], x["entered"], x["boards"],
                                    x["good"], x["targets"], tab=title)
                if f.kind in LC.REPAIRS]
        good = LC.remember(t["formulas"], t["values"], x["boards"])
    except RuntimeError:               # not a lanes tab
        return
    if left or not good["formulas"]:
        return
    allgood = _lanes_good()
    allgood[_lanes_key(sh, title)] = good
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    LANES_GOOD_FILE.write_text(json.dumps(allgood, ensure_ascii=False, indent=1), encoding="utf-8")


# --- owners' All-in-One workbooks (2026-10-12) -------------------------------

OWNERS_FILE = Path(__file__).with_name("owners.json")
# a bare week date ('10.12', '10/12') is a board too: Cyrus keeps one set of
# tabs per week, '10.12' + '10.12 Linep' + '10.12 Stations' (2026-10-13);
# Salik/Hammad one tab per Monday, '10/12', '10/5'... (2026-10-14)
# With a year too: Dover's '11/15/26' -- without it the fixer fell back to his
# dead June 'NEW Sales Board' (2026-11-30). Cody's say '12/13 SB' (2026-12-11).
BOARD_NAME = re.compile(r"sales\s*board|^\s*w\.?\s*e\b|^\s*\d{1,2}[./]\d{1,2}(?:[./]\d{2}(?:\d{2})?)?(?:\s+SB)?\s*$", re.I)
NEWEST_TAB_DAYS = 21
COPY_PREFIX = re.compile(r"^\s*(?:copy of\s+)+", re.I)
SIDE_NAME = re.compile(r"line\s*u?p|stations|car\s*rides?", re.I)   # Eveliz: 'Car Rides B2B'
WEEK_PREFIX = re.compile(r"^\s*(\d{1,2}[./]\d{1,2})\b")
DATED_TAB = re.compile(r"^\s*(\d{1,2})[./](\d{1,2})\s*$")


def tab_monday(month: int, day: int, today: dt.date, week_end: bool = False):
    """The Monday of the week a bare-date tab names (week_end: the name is the
    week's Sunday), or None. '01/03' read on 12/28/2026 is next year's (Omar,
    2026-12-28) -- only when it falls on its weekday, so a '1.4' left from last
    January is not. A December tab read in January is last year's."""
    back = dt.timedelta(days=6 if week_end else 0)
    try:
        d = dt.date(today.year + 1, month, day) - back
        if d.weekday() == 0 and d <= today + dt.timedelta(days=6):
            return d
        d = dt.date(today.year, month, day) - back
        if d > today + dt.timedelta(days=6):
            d = d.replace(year=today.year - 1)
    except ValueError:
        return None
    return d


def this_weeks_tab(visible, today: dt.date, week_end: bool = False,
                   newest_right: bool = False):
    """The bare-date tab ('10/12') dated in the last 7 days, newest wins.
    Salik/Hammad keep a dead 'Fiber Sales Board' (WE 8/24) leftmost, so
    leftmost-with-reps alone would pick the wrong board.
    week_end: the tab is named by the week's Sunday, not its Monday (Kash's
    Palace board, '10.18' = 10/12-10/18).
    Owners add each new week on the LEFT, so a tab dated later than one left
    of it is last year's (Palace keeps a year of '10.19'-style tabs, 2026-10-19).
    newest_right: this owner adds each new week on the RIGHT (Omar, 2026-10-25)."""
    best, left = None, None
    for t in (list(reversed(visible)) if newest_right else visible):
        m = DATED_TAB.match(t)
        if not m:
            continue
        d = tab_monday(int(m.group(1)), int(m.group(2)), today, week_end)
        if d is None:
            continue
        if left is not None and d > left:
            continue
        left = d
        # tabs are named by Monday: next week's tab can exist by Sunday
        if 0 <= (today - d).days <= 6 and (best is None or d > best[0]):
            best = (d, t)
    return best[1] if best else None


def side_tabs(visible, picked) -> list:
    """Line Up / Stations tabs to check. One that starts with a week date
    belongs to that week: only the picked board's week counts, not every old
    week the owner left visible."""
    weeks = {m.group(1) for m in map(WEEK_PREFIX.match, picked) if m}
    out = []
    for t in visible:
        if not SIDE_NAME.search(t) or t.lower().startswith("copy of"):
            continue
        m = WEEK_PREFIX.match(t)
        if m and m.group(1) not in weeks:
            continue
        out.append(t)
    return out


def newest_week_tab(visible, today: dt.date, copies: bool = False):
    """The board tab with the newest week in its name, when this_weeks_tab finds
    none: Dover's 'WE 11/1/26' isn't a bare date, and Salik's '10/26' is 8 days
    old until he adds this week's. Eve, 2026-11-03: leftmost-with-reps had the
    fixer on Salik's dead 'Fiber Sales Board' and Dover's 'w.e 10/12/26'.
    Next week's tab can exist early, so it doesn't count. Past NEWEST_TAB_DAYS
    the dates are an archive beside a board with no date (Frank, Drew).
    A name with no year, right of an older tab, is last year's: Isaiah keeps
    'Sales Board WE 11.03' from 2025 behind 'WE 12.21.25 NEW'.
    copies: this owner starts each week by duplicating the last one and works
    on 'Copy of ...' (Dover, Eve 2026-11-03), so a copy beats the tab it has the
    same date as. Off for everyone else: a copy is usually a backup.
    Each 'Copy of' of the newest named tab is one more week: Dover stopped
    renaming, so 'Copy of Copy of 11/15/26' is WE 11/29 (its empty Thursday
    is Thanksgiving, 2026-11-30). A copy of an older tab is left over."""
    this_week = today - dt.timedelta(days=today.weekday())
    named = [WD.week_of(t, today) for t in visible
             if not COPY_PREFIX.match(t) and BOARD_NAME.search(t)]
    newest_named = max([w for w in named if w is not None], default=None)
    best, oldest_left = None, None
    for t in visible:
        is_copy = bool(COPY_PREFIX.match(t))
        if not BOARD_NAME.search(COPY_PREFIX.sub("", t)) or (is_copy and not copies):
            continue
        week = WD.week_of(t, today)
        if week is None:
            continue
        if is_copy and (newest_named is None or week >= newest_named):
            week += dt.timedelta(weeks=COPY_PREFIX.match(t).group(0).lower().count("copy of"))
        stale = not ST.has_year(t) and oldest_left is not None and week > oldest_left
        oldest_left = week if oldest_left is None else min(oldest_left, week)
        if stale or week > this_week or (this_week - week).days > NEWEST_TAB_DAYS:
            continue
        if best is None or week > best[0] or (is_copy and week == best[0]):
            best = (week, t)
    return best[1] if best else None


def owner_tabs(sh, boards: int = 1, week_end: bool = False,
               newest_right: bool = False, copies: bool = False) -> list:
    """The tabs to check in an owner's All-in-One: the leftmost visible sales
    board(s) with reps on it -- owners keep the current week first, and name
    it anything ('Sales Board', 'NEW Sales Board', 'Sales Board W.E 10.11') --
    plus the visible Line Up / Stations tabs (side_tabs). A tab named with
    this week's date ('10/12') goes ahead of the leftmost one."""
    meta = sh.fetch_sheet_metadata({"fields": "sheets(properties(title,hidden))"})
    visible = [s["properties"]["title"] for s in meta["sheets"]
               if not s["properties"].get("hidden")]
    picked = []
    today = dt.date.today()
    dated = this_weeks_tab(visible, today, week_end, newest_right) or newest_week_tab(visible, today, copies)
    for title in ([dated] if dated else []) + [t for t in visible if t != dated]:
        if len(picked) >= boards:
            break
        if title == dated or (BOARD_NAME.search(title) and not title.lower().startswith("copy of")):
            v = sh.worksheet(title).get_all_values()
            first, last = K.block_rows(v)
            if K.is_board(v) and any(K.name_at(v, r) for r in range(first, last + 1)):
                picked.append(title)
    return picked + side_tabs(visible, picked)


def lane_weeks(visible, today: dt.date, week_end: bool = False):
    """{'current': title, 'last': title} -- the two newest dated week tabs
    ('10/25', '10/19') the Lanes of a "lanes_roll" owner should read, or None
    when this week's tab isn't there yet (keep what the lanes show).
    Monday counts as the Sunday before, same as ours (lanes.lanes_week): the
    A-players meeting looks at the two closed weeks, the roll happens Tuesday."""
    from automations.alphalete_sales_board import lanes as L
    anchor = L.lanes_week(today)
    weeks = []
    for t in visible:
        m = DATED_TAB.match(t)
        if not m:
            continue
        d = tab_monday(int(m.group(1)), int(m.group(2)), anchor, week_end)
        if d is not None and d <= anchor:      # next week's tab can exist early
            weeks.append((d, t))
    weeks.sort(reverse=True)
    if len(weeks) < 2 or (anchor - weeks[0][0]).days > 6:
        return None
    return {"current": weeks[0][1], "last": weeks[1][1]}


def roll_lanes(sh, title: str, o: dict, on: bool, stamp: str) -> list:
    """Owners whose Lanes read one dated tab per week ("lanes_roll" in
    owners.json): put each block on its week before the audit, so the check
    and the healthy copy it saves see this week's lanes."""
    meta = sh.fetch_sheet_metadata({"fields": "sheets(properties(title,hidden))"})
    visible = [x["properties"]["title"] for x in meta["sheets"]
               if not x["properties"].get("hidden")]
    targets = lane_weeks(visible, dt.date.today(), o.get("week_end", False))
    if not targets:
        print("  %s: la tab de esta semana no está todavía -- Lanes queda como está" % title)
        return []
    t = load(sh, title)
    boards = {w: sh.worksheet(w).get_all_values() for w in set(targets.values())}
    try:
        found = LC.roll(t["formulas"], t["values"], boards, targets, tab=title)
    except RuntimeError:                       # not a lanes tab
        return []
    for x in found:
        print("  %s %s: %s" % (title, x.where, x.detail))
    if on and found:
        print("  backup:", backup(t, stamp + "_roll"))
        apply(sh, t, found)
    return found


def lane_tabs(sh, only_for=None) -> list:
    """Visible Lanes tabs of an owner's sheet. A book shared by several owners
    (Miami) names them by owner -- 'Lanes JAIRO' -- so with `only_for` (that
    owner's tabs from owners.json) only the ones naming one of them count."""
    meta = sh.fetch_sheet_metadata({"fields": "sheets(properties(title,hidden))"})
    out = []
    for s in meta["sheets"]:
        t = s["properties"]["title"]
        if s["properties"].get("hidden") or not LANE_NAME.search(t) \
                or t.lower().startswith("copy of"):
            continue
        if only_for is not None and not any(o.strip().lower() in t.lower() for o in only_for):
            continue
        out.append(t)
    return out


# What Lucy writes on an OWNER's board. Eve 2026-10-12: broken formulas and
# color rules only. Eve 2026-10-20: everything ours gets -- fonts, number
# formats, Roll Call, hover notes -- each judged by THAT board's own way: the
# column majority of that board, the Roll Call word that board writes
# (checks.roll_call_words). An X typed over a formula is put back only when the
# Roll Call carries the same status, so the formula shows the X again (_x_kept).
# 'style' (bold/centering, 2026-10-27) is ours only for now: on owners' boards
# bold is often a per-rep highlight, and Eveliz alone went 214 -> 360 fixes,
# past the cap, which would have stopped every fix on her board.
OWNER_KINDS = {"typed_over_formula", "missing_formula", "different_formula",
               "row_added_wrong", "cf_broken", "cf_foreign", "cf_duplicate", "cf_self",
               "cf_strike_stray", "cf_row_shift", "cf_week_tag", "day_stats_formula", "lineup_short", "lineup_old_week",
               "font", "number_format", "roll_call_blank", "x_over_formula",
               "date_wrong",
               "dropdown_missing", "dropdown_blank_paint", "checkbox_leftover",
               "stray_format", "chip_color",     # the look of the whole tab, 2026-12-10
               *LC.REPAIRS}


def _x_kept(x, values, found) -> bool:
    """An X/T typed over an owner's Int formula: putting the formula back is
    safe only if it reads that day's Roll Call and the Roll Call says the same
    status (already, or by today's roll_call_blank fix) -- otherwise the X,
    the attendance record, would vanish."""
    m = re.match(r"([A-Z]+)(\d+)$", x.where or "")
    if not m:
        return False
    c, r = K.col_index(m.group(1)), int(m.group(2))
    status = str(x.before).strip().upper()
    for ic, rc in K.roll_call_cols(values).values():
        if ic != c:
            continue
        rc_cell = K.a1(r, rc)
        if not re.search(r"(?<![A-Z$])\$?%s\$?%d(?!\d)" % (K.col_letter(rc), r), x.value or ""):
            return False
        now = K._g(values, r, rc).strip()
        if not now:
            return any(y.kind == "roll_call_blank" and y.where == rc_cell and y.value
                       for y in found)
        word = K.roll_call_words(values).get(status)
        return now.upper() == status or (word is not None and now == word)
    return False


def _hold_owner_cells(found: list, values, kinds) -> int:
    """Owners' boards: turn what Lucy must not write into report-only findings.
    Returns how many dropdowns the board cap held back (0 = under the cap)."""
    name_col = K.layout(values).name_col if K.is_board(values) else 0
    for x in found:
        if (x.kind not in kinds or _owners_rank_cell(x, name_col)
                or (x.kind == "x_over_formula" and not _x_kept(x, values, found))):
            x.value = x.request = None
    drops = [x for x in found if x.kind == "dropdown_missing" and x.fixable]
    if len(drops) <= K.DROPDOWN_BOARD_CAP:
        return 0
    for x in drops:
        x.value = x.request = None
    return len(drops)


def _owners_rank_cell(x, name_col: int) -> bool:
    """The '#' column left of the names. Owners write it their own way --
    Rashad switched to =IF(B5<>"",ROW()-3,"") on purpose (2026-10-13) and a
    column majority would put the old =A4+1 chain back. Only a #REF! gets fixed."""
    m = re.match(r"([A-Z]+)\d+$", x.where or "")
    if not m or not name_col or "#REF!" in (x.before or ""):
        return False
    col = 0
    for ch in m.group(1):
        col = col * 26 + ord(ch) - 64
    return col < name_col


REPEATS_FILE = OUT_DIR / "owner_repeats.json"
SPACED_FILE = OUT_DIR / "spaced_tabs_told.json"
DATES_FILE = OUT_DIR / "week_dates_told.json"
REPEAT_DAYS = 3                   # same fix N days in a row -> tell Eve
EVE_USER_ID = "U088E2KJEV8"       # Evelyn Sobrino


def repeat_key(tab: str, x) -> str:
    """What counts as "the same fix" from one day to the next. A name list that
    is stretched again only repeats when it goes back to the SAME range: a new
    range means the board grew, nobody undid anything (Atef, 2026-12-31)."""
    key = "%s | %s | %s" % (tab, x.where, x.kind)
    return key + " | " + str(x.after) if x.kind == "lineup_short" else key


def repeats(history: dict, written, today: dt.date) -> list:
    """Record today's fixes in `history` ({key: [iso dates]}) and return the
    keys fixed exactly REPEAT_DAYS days in a row ending today -- somebody keeps
    putting it back by hand. Exactly, so Eve hears once, not every day after."""
    days = [(today - dt.timedelta(days=i)).isoformat() for i in range(REPEAT_DAYS + 1)]
    for key in written:
        seen = history.setdefault(key, [])
        if days[0] not in seen:
            seen.append(days[0])
    for key in list(history):                     # keep two weeks
        history[key] = [d for d in history[key]
                        if d >= (today - dt.timedelta(days=14)).isoformat()]
        if not history[key]:
            del history[key]
    return [k for k in written
            if all(d in history[k] for d in days[:REPEAT_DAYS])
            and days[REPEAT_DAYS] not in history[k]]


def _spaced_tabs(sh, today: dt.date) -> list:
    """Recent week tabs with a stray space in the name. Never stops the fixer."""
    try:
        found = ST.findings(sh, today)
    except Exception as e:  # noqa: BLE001
        print("  nombres de tabs: no se pudo mirar (%s)" % type(e).__name__)
        return []
    for x in found:
        print("  OJO: tab %s con un espacio de más en el nombre" % x.before)
    return found


def _warn_spaced(tabs: list, do_apply: bool) -> None:
    """DM Eve once per tab, on real runs only. tabs: (who, sheet id, title).
    A book shared by two owners lists its tab twice: one line is enough."""
    if not do_apply or not tabs:
        return
    who_by_key = {}
    for who, sheet_id, title in tabs:
        who_by_key.setdefault("%s|%s" % (sheet_id, title), (who, title))
    fresh = ST.new_ones(SPACED_FILE, list(who_by_key))
    if not fresh:
        return
    lines = ["%s: %r" % who_by_key[k] for k in fresh]
    text = ("Salesboard Fixer: these week tabs have a stray space in their name. A formula "
            "that builds the name from the date won't find them (that's what broke Cy Wade's "
            "Lanes). Nothing was renamed:\n") + "\n".join("• " + l for l in lines)
    try:
        if _dm_eve(text):
            print("  DM a Eve: %d tabs con espacios" % len(lines))
    except Exception as e:  # noqa: BLE001 -- a warning never stops the fixer
        print("  DM a Eve no salió (%s)" % type(e).__name__)


LIST_TOLD_FILE = OUT_DIR / "dropdown_lists_told.json"


def list_changed_lines(results: dict) -> dict:
    """{told key: DM line} for the whole dropdown columns with new options."""
    out = {}
    for tab, found in results.items():
        for x in found:
            if getattr(x, "kind", "") != "dropdown_list_changed":
                continue
            col = x.detail.split("columna ")[-1]
            out["%s|%s|%s" % (tab, x.extra.get("key", x.where), x.after)] = (
                "%s, %s (col %s): was %s, now %s" % (tab, col, x.where, x.before, x.after))
    return out


def _warn_list_changed(results: dict, do_apply: bool) -> None:
    """A whole dropdown column with other options than last week: Lucy leaves it
    (it may be on purpose) and DMs Eve once per tab + column + new list."""
    if not do_apply:
        return
    seen = list_changed_lines(results)
    fresh = ST.new_ones(LIST_TOLD_FILE, list(seen))
    if not fresh:
        return
    text = ("Salesboard Fixer: these dropdown columns show different options than last "
            "week, on every row. Lucy left them as they are (someone may have changed them on "
            "purpose). If it's a mistake, tell Claude:\n") + "\n".join("• " + seen[k] for k in fresh)
    try:
        if _dm_eve(text):
            print("  DM a Eve: %d desplegables cambiados" % len(fresh))
    except Exception as e:  # noqa: BLE001 -- a warning never stops the fixer
        print("  DM a Eve no salió (%s)" % type(e).__name__)


CHIP_TOLD_FILE = OUT_DIR / "chip_week_told.json"


def _warn_chip_week(results: dict, do_apply: bool) -> None:
    """A word the whole column shows in another color than last week: the owner
    may have picked it, so Lucy leaves it and DMs Eve once per tab + word."""
    if not do_apply:
        return
    seen = {"%s|%s|%s" % (tab, x.where, x.after): "%s, column %s: %s (was %s, now %s)"
            % (tab, x.where, x.detail.split("columna ", 1)[-1], x.before, x.after)
            for tab, found in results.items() for x in found if x.kind == "chip_color_week"}
    fresh = ST.new_ones(CHIP_TOLD_FILE, list(seen))
    if not fresh:
        return
    text = ("Salesboard Fixer: these dropdown labels changed color since last week, on every "
            "row. Lucy left them as they are (the owner may have picked the new color). If it's "
            "a mistake, tell Claude:\n") + "\n".join("• " + seen[k] for k in fresh[:UNSURE_MAX])
    try:
        if _dm_eve(text):
            print("  DM a Eve: %d colores de desplegable cambiados" % len(fresh))
    except Exception as e:  # noqa: BLE001 -- a warning never stops the fixer
        print("  DM a Eve no salió (%s)" % type(e).__name__)


def _wrong_dates(values, title: str, formulas=None) -> list:
    """Wrong day numbers / week label on a board tab: the ones Lucy can settle by
    the tab's name get written, the rest warn. Never stops the fixer."""
    if not K.is_board(values) or SIDE_NAME.search(title) or LANE_NAME.search(title):
        return []
    try:
        found = WD.findings(values, title, dt.date.today(), formulas)
    except Exception as e:  # noqa: BLE001
        print("  fechas: no se pudo mirar %r (%s)" % (title, type(e).__name__))
        return []
    for x in found:
        print("  OJO fechas %r %s: %s" % (title, x.where, x.detail))
    return found


def _dated_rows(who: str, sheet_id: str, results: dict) -> list:
    """(who, sheet id, tab, line for the DM), one per tab with wrong dates that
    Lucy isn't writing herself."""
    rows = []
    for found in results.values():
        wrong = [x for x in found if x.kind == "date_wrong" and not x.fixable]
        if wrong:
            rows.append((who, sheet_id, wrong[0].tab, WD.warning_line(wrong)))
    return rows


def _warn_dates(rows: list, do_apply: bool) -> None:
    """DM Eve once per tab per week, on real runs only."""
    if not do_apply or not rows:
        return
    today = dt.date.today()
    monday = today - dt.timedelta(days=today.weekday())
    by_key = {"%s|%s|%s" % (sheet_id, tab, monday): (who, tab, line)
              for who, sheet_id, tab, line in rows}
    fresh = ST.new_ones(DATES_FILE, list(by_key))
    if not fresh:
        return
    text = ("Salesboard Fixer: these current boards show the wrong dates. "
            "Nothing was changed:\n") + "\n".join(
        "• %s: %r: %s" % by_key[k] for k in fresh)
    try:
        if _dm_eve(text):
            print("  DM a Eve: %d boards con fechas mal" % len(fresh))
    except Exception as e:  # noqa: BLE001
        print("! no pude avisar las fechas a Eve (%s)" % type(e).__name__)


def _dm_eve(text: str) -> bool:
    """DM Eve as Lucy. False when this machine posts as someone else."""
    from automations.shared import slack_metrics_post as smp
    client = smp._client()
    try:
        who = client.auth_test().get("user", "")
    except Exception:  # noqa: BLE001
        who = ""
    if who and "lucy" not in who.lower():
        print("! esta máquina postea como %s, no Lucy -- no mando el DM" % who)
        return False
    ch = client.conversations_open(users=EVE_USER_ID)["channel"]["id"]
    client.chat_postMessage(channel=ch, text=text)
    return True


def red_x_message(title: str, done: list, left: list) -> str:
    """'' when there was nothing to clear. Eve 2026-11-30: the fixer has had its
    misses, so every day this check finds red-painted Apps cells she hears what
    it cleared AND whether the re-read after writing still sees any."""
    fixed = [x for x in done if x.kind == "baked_cf_paint"]
    still = [x for x in left if x.kind == "baked_cf_paint"]
    if not fixed and not still:
        return ""
    who = sorted({x.name for x in fixed if x.name})
    # Eve 2026-12-04: "dejó en blanco" read as "erased" -- say plainly it is
    # only the color, and whether she has to do anything.
    lines = ["Salesboard Fixer, celdas rojas en '%s':" % title]
    if fixed:
        n = len(fixed)
        lines.append("• %d %s de Apps %s rojas sin motivo (el color se había quedado pegado). "
                     "Lucy les sacó el rojo. Lo escrito NO se tocó."
                     % (n, "celda" if n == 1 else "celdas", "estaba" if n == 1 else "estaban"))
        lines.append("• De: " + ", ".join(who[:12]) + (" ..." if len(who) > 12 else ""))
    if still:
        lines.append("• ❌ NO FUNCIONÓ: siguen rojas %d celdas (%s). Hay que mirarlas a mano."
                     % (len(still), ", ".join(x.where for x in still[:15])))
    else:
        lines.append("• Volví a mirar: ya no queda ninguna roja ✅ No tenés que hacer nada.")
    return "\n".join(lines)


def _report_red_x(title: str, done: list, left: list) -> None:
    text = red_x_message(title, done, left)
    if not text:
        print("  X rojas: ninguna pintada")
        return
    print("  " + text.replace("\n", "\n  "))
    try:
        _dm_eve(text)
    except Exception as e:  # noqa: BLE001 -- a warning never stops the fixer
        print("  DM a Eve (X rojas) no salió (%s)" % type(e).__name__)


def _tell_eve(lines) -> None:
    text = ("Salesboard Fixer: Lucy fixed these %d days in a row -- someone keeps "
            "changing them back by hand. Ask the owner if they want it that way:\n"
            % REPEAT_DAYS) + "\n".join("• " + l for l in lines)
    if _dm_eve(text):
        print("  DM a Eve: %d repetidos" % len(lines))


def run_owners(only, do_apply: bool, stamp: str) -> dict:
    owners = json.loads(OWNERS_FILE.read_text(encoding="utf-8"))["owners"]
    results, written, spaced, wrong_dates = {}, {}, [], []
    # rep rows wiped by hand (Eve 2026-11-30): looked at before anything is written
    from automations.alphalete_sales_board import wiped_rows as WR
    try:
        wiped_state = json.loads(WR.OWNERS_STATE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        wiped_state = {}
    wiped = []
    for o in owners:
        if only and only.lower() not in o["name"].lower():
            continue
        try:
            sh = _book(o["sheet_id"])
            # one book shared by several owners names its tabs by owner
            # ('COLTEN', 'JAIRO'): list them in owners.json (2026-10-14)
            tabs = ([t for t in o["tabs"] if t in _tabs(sh)] if o.get("tabs")
                    else owner_tabs(sh, o.get("boards", 1), o.get("week_end", False),
                                    o.get("newest_right", False), o.get("copy_tabs", False)))
            lanes = lane_tabs(sh, o.get("tabs"))
            tabs += [t for t in lanes if t not in tabs]
        except Exception as e:  # noqa: BLE001 -- one owner's sheet never stops the rest
            print("== %s: NO se pudo abrir (%s)" % (o["name"], type(e).__name__))
            continue
        print("== %s: %s" % (o["name"], tabs or "sin board en uso"))
        # writing on an owner's sheet is switched on owner by owner, in owners.json
        on = do_apply and o.get("apply", False)
        # Sunday's sales typed on the new week's tab (Eve 2026-12-14): moved
        # before the audit, so it reads the tabs as they end up
        from automations.sales_board_fixer import sunday_late
        sunday_late.owner_step(sh, o, sunday_late.owner_today(o), on)
        rolled = []
        try:
            for title in (lanes if o.get("lanes_roll") else []):
                rolled += roll_lanes(sh, title, o, on, stamp)
        except Exception as e:  # noqa: BLE001
            print("== %s: Lanes no se pudo pasar de semana (%s)" % (o["name"], type(e).__name__))
        try:
            wiped += WR.owner_step(sh, o["name"], o["sheet_id"],
                                   [t for t in tabs if t not in lanes], wiped_state)
            # saved owner by owner: the 12/01 run was killed at 90 min and the
            # whole baseline (written only at the end) was lost
            if do_apply and not only:
                WR.save_owners_state(wiped_state)
        except Exception as e:  # noqa: BLE001 -- a look, never stops the fixer
            print("== %s: no pude mirar filas borradas (%s)" % (o["name"], type(e).__name__))
        _spare_rows(sh, [t for t in tabs if t not in lanes], o["name"] + " · ", on, stamp)
        # Miami's big book (2026-10-14) ran the read quota out mid-owner: wait
        # out the minute and redo that owner (a fix already written re-audits
        # clean). Anything else skips the owner, never the rest of the run.
        res = {}
        for attempt in (1, 2):
            try:
                res = run_tabs(sh, tabs, stamp, on, label=o["name"] + " · ", kinds=OWNER_KINDS,
                               max_fixes=o.get("max_fixes", MAX_FIXES),
                               format_stop=o.get("format_stop", ""),
                               dates=not o.get("no_dates", False))
                break
            except Exception as e:  # noqa: BLE001
                if attempt == 1 and "429" in str(e):
                    print("  cuota de lectura de Google -- espero 70s y repito")
                    time.sleep(70)
                    continue
                print("== %s: se cortó (%s)" % (o["name"], type(e).__name__))
        if rolled:
            res.setdefault(o["name"] + " · lanes week", []).extend(rolled)
        results.update(res)
        names = _spaced_tabs(sh, dt.date.today())
        if names:
            results[o["name"] + " · nombres de tabs"] = names
        spaced += [(o["name"], o["sheet_id"], x.tab) for x in names]
        wrong_dates += _dated_rows(o["name"], o["sheet_id"], res)
        if on:
            for tab, found in res.items():
                for x in found:
                    if x.fixable:
                        written[repeat_key(tab, x)] = (
                            "%s %s: %s" % (tab, x.where, K.KIND_LABEL.get(x.kind, x.kind)))
    if written:
        try:
            history = json.loads(REPEATS_FILE.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            history = {}
        again = repeats(history, list(written), dt.date.today())
        OUT_DIR.mkdir(parents=True, exist_ok=True)
        REPEATS_FILE.write_text(json.dumps(history, indent=1), encoding="utf-8")
        if again:
            _tell_eve([written[k] for k in again])
    _warn_spaced(spaced, do_apply)
    _warn_dates(wrong_dates, do_apply)
    _warn_chip_week(results, do_apply)
    if do_apply and not only:        # the full scheduled pass keeps the baseline
        WR.save_owners_state(wiped_state)
        if wiped:
            try:
                if _dm_eve(WR.owner_message(wiped)):
                    print("  DM a Eve: filas borradas en %d tabs de dueños" % len(wiped))
            except Exception as e:  # noqa: BLE001
                print("! no pude avisar filas borradas a Eve (%s)" % type(e).__name__)
    elif wiped:
        print(WR.owner_message(wiped))
    return results


if __name__ == "__main__":
    raise SystemExit(main())
