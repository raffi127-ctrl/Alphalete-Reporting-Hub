"""Daily NDS Sales Board shots for the NDS Metrics thread (Carlos 2026-10-28).

Two images every morning, both off a temp copy of the NDS Sales Board:

  * DAY   — REP + yesterday's day column only. Reps whose day cell is X
            (didn't work), F or T (terminated) or blank are filtered OUT;
            everyone with a number stays, zeros included. Sorted highest
            to lowest. ("the people marked 'X' are filtered out. if anyone
            is marked 'f' or 't' they would also be filtered out")
  * WEEK  — REP | Current Week | Last Wk | Monday..yesterday ("the whole
            week up until the day prior. so if today was friday it would
            show up until thursday"), same filtered roster, sorted by
            Current Week highest to lowest.

Both end on the campaign totals row.

MONDAY = LAST WEEK'S FINAL (Carlos 2026-12-14: "Yes I want last weeks final
numbers on Monday"). The week roll runs Monday 05:15 (sales_boards.week_roll,
since 2026-09-18), before the NDS thread and the Morning Reports PDF, so the
live board already shows the new, empty week. week_tab() hands every Monday
shot a temp copy with the closed week put back from the roll's own snapshot --
the same rewind the post-roll Slack pass uses (sales_boards.run.roll_snapshot /
rewind_writes) -- so Sunday's board, the full Mon-Sun week, % on the Board and
the Teams box all show where the week finished. The live board is only read.
"""
from __future__ import annotations

import contextlib
import datetime as dt
import os
import time
from pathlib import Path

TEMP_TAB = "_nds_shots_tmp"
LIVE_TAB = "NDS Sales Board"
LAST_WEEK_TEAMS_LABEL = "Teams — Last Week (final)"
# 12/14 first Monday preview: % on the Board and Teams exported off the rewound
# copy came back HTTP 400 even after 22s. The cause was the NAME: fill.open_by_key
# shares one workbook handle per process and remembers each tab title's id, so a
# second copy under the same title was looked up to the FIRST copy's id, already
# deleted ("the old gid made export?format=pdf answer 400", pnl_office). Every
# copy gets its own title now (COPY_PREFIX + the time + the pid); a leftover
# older than ORPHAN_S (a crashed run) is removed, never another run's live copy.
COPY_PREFIX = "_nds_lastweek_"
ORPHAN_S = 3600
SETTLE_S = 2.0
EXPORT_TRIES, EXPORT_WAIT_S = 3, 8.0
_SEQ = [0]
_MEMO: dict = {}


def is_orphan(title: str, now: int) -> bool:
    """A rewound copy made more than ORPHAN_S ago (its run is over)."""
    try:
        made = int(title[len(COPY_PREFIX):].split("_")[0])
    except ValueError:
        return False
    return now - made > ORPHAN_S


def retry_export(fn, *args, log=print, tries: int = EXPORT_TRIES, wait: float = EXPORT_WAIT_S, **kw):
    """fn(*args, **kw), again after a pause when the sheet export answers 400."""
    import requests
    for i in range(tries):
        try:
            return fn(*args, **kw)
        except requests.HTTPError as e:
            code = getattr(getattr(e, "response", None), "status_code", None)
            if code != 400 or i == tries - 1:
                raise
            log(f"[nds] sheet export answered {code} -- trying again in {wait:.0f}s")
            time.sleep(wait)


@contextlib.contextmanager
def week_tab(today: dt.date, log=print):
    """Yield the title of the tab to shoot for `today`'s pages.

    Not a Monday, or a Monday the board has not rolled yet: the live board
    (nothing copied). A Monday after the roll: a temp copy rewound to the week
    that just closed -- its seven day cells per rep, Last Wk and the campaign
    totals from the roll's snapshot (on the machine that rolled: Lucy 2), B2 set
    back to that week, the Teams box relabelled -- removed again afterwards.
    Raises when the board has rolled and no snapshot of the closed week is here.
    """
    if today.weekday() != 0:
        yield LIVE_TAB
        return
    from automations.recruiting_report.fill import open_by_key, _retry
    from automations.sales_boards.run import (SHEET_ID, check_we, expected_we, rewind_writes,
                                              roll_snapshot, shown_sunday)
    yday = today - dt.timedelta(days=1)
    sh = open_by_key(SHEET_ID)
    src = sh.worksheet(LIVE_TAB)
    ok, shown, want = check_we(_retry(src.get, "A1:C3"), yday)
    if ok:
        log(f"[nds] board still on week {shown} (not rolled yet) -- shooting it live")
        yield LIVE_TAB
        return
    sunday, _ = expected_we(yday)
    on = shown_sunday(shown, sunday)
    snap = roll_snapshot(want, on) if on and on > sunday else None
    if snap is None:
        raise RuntimeError(f"the board reads week {shown!r}; no roll snapshot of week {want!r} "
                           "on this machine to put last week back")
    _SEQ[0] += 1
    now = int(time.time())
    title = f"{COPY_PREFIX}{now}_{os.getpid()}_{_SEQ[0]}"
    for w in sh.worksheets():                  # a copy a crashed run left behind
        if w.title.startswith(COPY_PREFIX) and is_orphan(w.title, now):
            sh.del_worksheet(w)
    tmp = sh.duplicate_sheet(src.id, new_sheet_name=title)
    try:
        sh.batch_update({"requests": [{"clearBasicFilter": {"sheetId": tmp.id}}]})
        g = _retry(tmp.get_all_values)
        writes, gone = rewind_writes(g, snap, tab=LIVE_TAB)
        for r, row in enumerate(g, start=1):   # the Teams box header says which week it is
            if len(row) > 1 and row[1].strip().lower().startswith("teams") and "current week" in row[1].lower():
                writes.append({"range": f"B{r}", "values": [[LAST_WEEK_TEAMS_LABEL]]})
                writes += last_week_heads(_retry(tmp.get, f"B{r}:H{r + 40}", value_render_option="FORMULA"), r)
        _retry(tmp.batch_update, writes, value_input_option="USER_ENTERED")
        # RAW, so 12.20 stays "12.20" for the day cells' keys
        _retry(tmp.update, values=[[want]], range_name="B2", value_input_option="RAW")
        log(f"[nds] Monday: board rolled to {shown}; shooting week {want} off a rewound copy "
            f"({len(writes)} range(s)" + (f"; gone since: {', '.join(gone)}" if gone else "") + ")")
        time.sleep(SETTLE_S)
        yield title
    finally:
        try:
            sh.del_worksheet(tmp)
        except Exception as e:  # noqa: BLE001 -- the next run clears an orphan
            log(f"[nds] couldn't remove {title}: {type(e).__name__}")


def last_week_heads(f, top: int) -> list:
    """Monday's copy of the Teams box without the new-start part of its head
    counts (teams_box.NEW_STARTS): that part is THIS week's new starts, and last
    week's are rep rows In Training by now -- the roll put them on the board."""
    from automations.sales_boards import teams_box as TB
    out = []
    for k, row in enumerate(f):
        for i, cell in enumerate(row):
            if "Stations!" in str(cell):
                out.append({"range": f"{TB._letter(2 + i)}{top + k}", "values": [[TB.without_new_starts(cell)]]})
    return out


def kept_rows(grid, first: int, last: int, dcol: int, yday: dt.date) -> tuple:
    """(rows on the DAY board, rows on the WEEK board). Day = a number in
    yesterday's cell. Week = the same roster, but after a day nobody worked (a
    holiday) or a Sunday, everyone with a number since Monday: one Sunday sale
    would otherwise leave a one-rep week (2026-12-11, when the two boards went
    into the Morning Reports PDF)."""
    from automations.sales_boards import render as R

    def worked(r, cols):
        return any(R.as_int(R.cell(grid, r, c)) is not None for c in cols)
    rows = range(first, last + 1)
    day = {r for r in rows if worked(r, (dcol,))}
    if day and yday.weekday() != 6:
        return day, day
    return day, {r for r in rows if worked(r, range(R.FIRST_DAY_COL, dcol + 1))}


def render(today: dt.date, out_dir: Path, log=print) -> dict:
    """{'day': Path, 'week': Path} for `today`, built once per process. 'day' is
    None when nobody has a number for yesterday; the week board still comes.
    Monday: last week's final (week_tab)."""
    if _MEMO.get("day") == today.isoformat():
        return _MEMO["paths"]
    with week_tab(today, log=log) as tab:
        paths = _render_from(tab, today, out_dir, log=log)
    _MEMO.update(day=today.isoformat(), paths=paths)
    return paths


def _render_from(tab: str, today: dt.date, out_dir: Path, log=print) -> dict:
    from automations.pnl_office.run import _token
    from automations.recruiting_report.fill import open_by_key, _retry
    from automations.sales_boards import render as R
    from automations.sales_boards.run import SHEET_ID

    yday = today - dt.timedelta(days=1)
    sh = open_by_key(SHEET_ID)
    src = sh.worksheet(tab)
    token = _token()
    out_dir.mkdir(parents=True, exist_ok=True)
    tmp = sh.duplicate_sheet(src.id, new_sheet_name=TEMP_TAB)
    try:
        sh.batch_update({"requests": [
            {"clearBasicFilter": {"sheetId": tmp.id}}]})
        g = _retry(tmp.get_all_values)
        ts, _te = R.totals_range(g)
        first, last = R.rep_region(g, ts)
        dayname = yday.strftime("%A")
        dcol = R.day_column(g, dayname)
        if dcol is None:
            raise RuntimeError(f"no {dayname!r} column on the board")
        gid, width = tmp.id, tmp.col_count
        day_letter = __import__("gspread").utils.rowcol_to_a1(1, dcol)[:-1]
        day_png = None
        if not kept_rows(g, first, last, dcol, yday)[1]:
            raise RuntimeError(f"no numeric cells Monday..{dayname} — board "
                               "not filled yet")

        # ---------- DAY: REP + yesterday, day desc --------------------
        R.sort_region(sh, gid, first, last,
                      [(dcol, False), (R.NAME_COL, True)], width)
        g = _retry(tmp.get_all_values)
        keep = kept_rows(g, first, last, dcol, yday)[0]
        if keep:
            hide_r = [r for r in range(first, last + 1) if r not in keep]
            R.set_rows_hidden(sh, gid, hide_r, True)
            hide_c = [c for c in range(R.CURRENT_WEEK_COL, R.LAST_DAY_COL + 1)
                      if c != dcol]
            R.set_cols_hidden(sh, gid, hide_c, True)
            img = R.export(SHEET_ID, gid,
                           f"B{R.DAY_HEADER_ROW}:{day_letter}{ts}", token)
            day_png = out_dir / f"nds_day_board_{today.isoformat()}.png"
            R.stitch([R.title_bar(
                img.width, f"NDS — {dayname} {yday.month}/{yday.day}"),
                img]).save(day_png)
            log(f"[nds] day board: {len(keep)} rep(s), {dayname} {yday}")
            R.set_cols_hidden(sh, gid, hide_c, False)
            R.set_rows_hidden(sh, gid, hide_r, False)
            time.sleep(1.2)
        else:
            log(f"[nds] day board: no numeric {dayname} cells — week board only")

        # ---------- WEEK: through yesterday, Current Week desc --------
        R.sort_region(sh, gid, first, last,
                      [(R.CURRENT_WEEK_COL, False), (R.NAME_COL, True)],
                      width)
        g = _retry(tmp.get_all_values)
        keep = kept_rows(g, first, last, dcol, yday)[1]
        hide_r = [r for r in range(first, last + 1) if r not in keep]
        R.set_rows_hidden(sh, gid, hide_r, True)
        hide_c = [c for c in range(dcol + 1, R.LAST_DAY_COL + 1)]
        R.set_cols_hidden(sh, gid, hide_c, True)
        img = R.export(SHEET_ID, gid,
                       f"B{R.DAY_HEADER_ROW}:{day_letter}{ts}", token)
        week_png = out_dir / f"nds_week_board_{today.isoformat()}.png"
        R.stitch([R.title_bar(
            img.width, (f"NDS — Last Week, Final (Mon {yday - dt.timedelta(days=6):%-m/%-d} – Sun {yday:%-m/%-d})"
                        if today.weekday() == 0 else f"NDS — Week to Date (through {dayname})")),
            img]).save(week_png)
        log(f"[nds] week board: {len(keep)} rep(s), Mon..{dayname}")
    finally:
        sh.del_worksheet(tmp)
    return {"day": day_png, "week": week_png}
