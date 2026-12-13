"""Weekly TUESDAY rollover for the Alphalete ORG Sales Board.

Run FIRST thing TUESDAY, BEFORE the new week's daily fill (Megan 2026-06-03).
NOT Monday: Monday is when the VAs enter the prior week's SUNDAY production, so
the just-finished week isn't complete until Monday's entry is done. Running the
rollover Tuesday freezes a COMPLETE week; running it Monday would freeze a week
still missing Sunday. (The week math — new_week_ending — resolves the same
Mon–Sun week for any weekday, so only the run-DAY matters, not the code.)
Three mechanics:

1. LEADERBOARDS (the ALPHALETE ORG weekly-history block + the 10 captainship
   strips): col C = the live current week (a =SUM formula for ORG, a =SUMIF
   formula for captainships); cols D→ = frozen static history (WE dates,
   newest→oldest left→right). Rollover GROWS by one column (Megan 2026-06-01,
   keep full history): each data row's values shift one column RIGHT
   (C-value→D, D→E, …) freezing the completed week into D; col C keeps its
   formula in BOTH cases — the daily-clear (step 4) zeroes the source the
   captainship =SUMIF reads, so it drops to 0 for the new week WITHOUT the
   rollover overwriting the formula with a literal (Eve 2026-06-26). The
   header row shifts the same way and the new col-C header becomes the new
   week-ending date. (Captainship C headers are =C24, so only the ORG C24 is
   re-dated — the rest follow.)

2. DELTA tables (per-captainship, "this wk / last wk / Delta"): freeze each
   "this week" cell's VALUE into its adjacent "last week" cell. No shifting —
   the table only holds 2 weeks. "this week" cells are formulas that
   auto-show the new week once the daily tables refill.

3. (later) the per-captain ORG-vs-prior summary history rows.

WORKSHEET-SCOPED writes only ([[reference_org_board_sandbox_scoping]]). Preview
with dry_run=True first ([[feedback_preview_marcellus]]).
"""
from __future__ import annotations

import datetime as dt
import re
from dataclasses import dataclass, field
from typing import Dict, List, Optional, Tuple


def a1col(c: int) -> str:          # 1-based col -> letter(s)
    s = ""
    while c > 0:
        c, r = divmod(c - 1, 26)
        s = chr(65 + r) + s
    return s


def we_label(week_ending: dt.date) -> str:
    """'WE MM.DD' matching the sheet's header format (zero-padded)."""
    return f"WE {week_ending.month:02d}.{week_ending.day:02d}"


def new_week_ending(today: dt.date) -> dt.date:
    """The Sunday that ENDS the week containing `today` (Mon-anchored)."""
    return today + dt.timedelta(days=6 - today.weekday())


def _cell(grid, r, c):  # 0-based
    return (grid[r][c] if r < len(grid) and c < len(grid[r]) else "").strip()


@dataclass
class LeaderboardBlock:
    title: str
    header_row: int                       # 1-based
    data_rows: List[int] = field(default_factory=list)  # rows w/ a col-C value
    first_col: int = 3                    # col C
    last_col: int = 16                    # last WE col (P)
    c_keeps_formula: bool = True          # ORG=True; captainship=False
    rewrite_c_header: bool = True         # ORG=True; captainship C hdr is =C24


def find_org_block(grid: List[List[str]]) -> LeaderboardBlock:
    """The ALPHALETE ORG weekly-history block. All columns 1-based."""
    n = len(grid)
    hr = next(i for i in range(n)
              if _cell(grid, i, 0).upper().startswith("ALPHALETE ORG"))
    # Scan the FULL header row — the history is ~2 years wide (C..DC), so a
    # capped range would mis-detect the last column and overwrite real weeks.
    last_col = max((c + 1 for c in range(2, len(grid[hr])) if _cell(grid, hr, c)),
                   default=16)                                   # 1-based
    rows = []
    for i in range(hr + 1, n):
        if _cell(grid, i, 2).lower() == "monday":               # daily section
            break
        if _cell(grid, i, 2):
            rows.append(i + 1)
        elif rows and i + 1 - rows[-1] > 1:
            break
    return LeaderboardBlock(title="ALPHALETE ORG", header_row=hr + 1,
                            data_rows=rows, first_col=3, last_col=last_col,
                            c_keeps_formula=True, rewrite_c_header=True)


def plan_leaderboard_rollover(ws, block: LeaderboardBlock, new_label: str):
    """Build the shift-right writes (grow by one col). All cols 1-based.
    Reads VALUES so frozen cells become static. For data rows col C is left
    untouched (keeps its formula, ORG) or zeroed (captainships); D..last+1
    receive old C..last. Header: new col-C label + the old headers shifted."""
    c0, c1 = block.first_col, block.last_col       # C .. last WE col (1-based)
    width = c1 - c0 + 1
    Cl, Dl, ANl = a1col(c0), a1col(c0 + 1), a1col(c1 + 1)
    updates = []

    # --- header row ---
    hdr = (ws.get(f"{Cl}{block.header_row}:{a1col(c1)}{block.header_row}",
                  value_render_option="UNFORMATTED_VALUE") or [[]])[0]
    hdr = (list(hdr) + [""] * width)[:width]       # old C..last
    if block.rewrite_c_header:
        updates.append({"range": f"{Cl}{block.header_row}:{ANl}{block.header_row}",
                        "values": [[new_label] + hdr]})         # C..AN
    else:                                          # captainship C hdr is =C24
        updates.append({"range": f"{Dl}{block.header_row}:{ANl}{block.header_row}",
                        "values": [hdr]})                        # D..AN = old C..last

    # --- data rows: shift old C..last -> D..last+1 ---
    rng = f"{Cl}{block.data_rows[0]}:{a1col(c1)}{block.data_rows[-1]}"
    vals = ws.get(rng, value_render_option="UNFORMATTED_VALUE")
    rowmap = {block.data_rows[0] + i: (list(r) + [""] * width)[:width]
              for i, r in enumerate(vals)}
    preview = []
    for row in block.data_rows:
        cur = rowmap.get(row, [""] * width)        # old C..last
        updates.append({"range": f"{Dl}{row}:{ANl}{row}", "values": [cur]})
        if not block.c_keeps_formula:
            updates.append({"range": f"{Cl}{row}", "values": [[0]]})
        if len(preview) < 5:
            preview.append((row, cur[0], cur[:4]))
    return updates, {"new_label": new_label, "rows": len(block.data_rows),
                     "grow_into": ANl, "sample": preview}


def plan_captainship_leaderboard_rollover(ws, header_row, data_rows, last_col,
                                          org_header_row, org_last_col):
    """Roll a captainship leaderboard. Mirrors the ORG data shift (old C..last
    VALUES -> D..last+1, freezing the just-finished week into D) but:
      • col-C is LEFT INTACT — it holds the live `=SUMIF` this-week total. The
        daily-clear (step 4) blanks the daily table that =SUMIF sums, so it
        reads 0 for the new week ON ITS OWN. Writing a literal 0 here would
        destroy the formula (Eve 2026-06-26 — the just-finished week is already
        frozen into D from col C's VALUE, read below before any write);
      • col-C HEADER is left alone (it's `=C24`, auto-follows the ORG);
      • the static D..last HEADERS are replaced by the (already-rolled) ORG
        header row D..end, so every leaderboard tracks identical week columns.
    Returns (updates, info). Read-only until applied."""
    c0, c1 = 3, last_col
    width = c1 - c0 + 1
    Cl, Dl, ANl = a1col(c0), a1col(c0 + 1), a1col(c1 + 1)
    updates = []
    # Headers D..(last+1) = ORG header row D..(org_last+1) — same week set.
    org_hdr = (ws.get(f"{a1col(4)}{org_header_row}:{a1col(org_last_col + 1)}{org_header_row}",
                      value_render_option="UNFORMATTED_VALUE") or [[]])[0]
    org_hdr = (list(org_hdr) + [""] * width)[:width]
    updates.append({"range": f"{Dl}{header_row}:{ANl}{header_row}",
                    "values": [org_hdr]})
    # Data rows: shift old C..last -> D..last+1. Col C's VALUE (the =SUMIF
    # result for the just-finished week) is READ here via UNFORMATTED_VALUE and
    # frozen into D BEFORE any write, so the week is preserved. Col C itself is
    # NOT written — its =SUMIF stays live and self-zeroes when step 4 clears the
    # daily table it sums (no literal-0 overwrite of the formula).
    rng = f"{Cl}{data_rows[0]}:{a1col(c1)}{data_rows[-1]}"
    vals = ws.get(rng, value_render_option="UNFORMATTED_VALUE")
    rowmap = {data_rows[0] + i: (list(r) + [""] * width)[:width]
              for i, r in enumerate(vals)}
    for row in data_rows:
        cur = rowmap.get(row, [""] * width)
        updates.append({"range": f"{Dl}{row}:{ANl}{row}", "values": [cur]})
    return updates, {"rows": len(data_rows), "grow_into": ANl}


DAILY_SECTION_LABELS = [
    "Retail NL", "ATT Fiber Team", "Retail JE", "ATT NDS Team", "B2B",
    "BOX", "Retail Internet",          # Frontier retired 2026-08-19
    "Verizon",                         # added 2026-10-27 where Frontier was
    "Spectrum",                        # added 2026-12-13 (Rafael Hidalgo)
]

# Weekday name -> Python weekday() index. A daily section's week starts on the
# weekday named in its first day column: Monday for most, SUNDAY for Frontier —
# which is why Frontier carries its own static date anchor (see step 5/5).
_WD_INDEX = {"monday": 0, "tuesday": 1, "wednesday": 2, "thursday": 3,
             "friday": 4, "saturday": 5, "sunday": 6}


def week_label_of(grid) -> str:
    """The week a board tab is currently ON — its ORG-leaderboard col-C header
    ('WE 07.19'). Works on either tab. '' if the block can't be found."""
    try:
        ob = find_org_block(grid)
        return _cell(grid, ob.header_row - 1, ob.first_col - 1).strip()
    except Exception:  # noqa: BLE001
        return ""


def target_week_label(today=None) -> str:
    """The week the board SHOULD be on right now — the label of the REPORTING
    week's Sunday (week.reporting_sunday), i.e. the week the daily fill is about
    to write into.

    NOT new_week_ending(today), which is the calendar week and rolls a day early.
    The board's reporting week does not advance until TUESDAY: on MONDAY,
    reporting_sunday is still the CLOSING Sunday, because Monday's fill exists to
    write SUNDAY's production into the week that just ended (JE/Frontier post a day
    behind). Rolling on Monday would advance the columns out from under that fill —
    day-12 columns would no longer exist and Sunday would be lost from the frozen
    history, every week. Anchoring to the reporting week keeps the board on exactly
    the week the fill targets."""
    import datetime as _dt
    from automations.org_sales_board import week as _wk
    return we_label(_wk.reporting_sunday(today or _dt.date.today()))


def needs_rollover(cS, today=None, vS=None) -> tuple:
    """Should the COPY roll? True when the copy is NOT on the week the fill is
    about to write (target_week_label). Fires on the first run of a Tuesday and is
    a no-op every other run.

    Self-healing by construction: the target stays fixed all week, so if Tuesday's
    run is missed entirely, Wednesday's rolls instead and its fill still backfills
    every completed day. That is the whole point — the rollover used to be a MANUAL
    step, and when a human forgot it (2026-07-14) the copy sat a full week behind
    the VA: the fill had no columns for the new week, a week of data silently never
    landed, and the board email was gated for days.

    `vS` (the VA grid) is optional and used ONLY as a cross-check signal — if the
    VA is on a different week than we computed, something is off and the caller
    should say so rather than silently diverge.

    Returns (needed, target_label, copy_label, va_label)."""
    tgt = target_week_label(today)
    cp = week_label_of(cS)
    va = week_label_of(vS) if vS is not None else ""
    return (bool(cp and tgt and cp != tgt), tgt, cp, va)


BACKUP_TAB = "backup_pre_rollover"


def _snapshot_pre_rollover(ws, grid, dry_run: bool = False, logfn=print) -> None:
    """Freeze the tab's CURRENT state into a fixed backup tab BEFORE the rollover
    mutates anything — a static, values-only safety net so a bad roll is always
    recoverable.

      • ONE fixed tab (BACKUP_TAB), OVERWRITTEN every week — never a new tab per
        run. Created if it doesn't exist.
      • STATIC VALUES, never formulas: `grid` is get_all_values() (FORMATTED —
        formulas already resolved to their shown value), written with
        value_input_option='RAW' so a cell that displayed '-58%' (or even a
        literal '=…') is stored as text, never re-evaluated into a live formula.
      • FIRST + MUST SUCCEED: any failure raises, so run_rollover aborts BEFORE
        its first write. An un-rolled board with no backup beats a rolled board
        with no backup.
      • OUT of the bot's radar: the tab name matches neither SANDBOX_TAB nor
        PROD_TAB, and nothing in the module enumerates worksheets (every access
        is by explicit name), so discover_captainships / the daily fill /
        compare.py / the 3d product-summary step never read or write it.

    dry_run: log what WOULD be snapshotted, write nothing."""
    import datetime as _dt
    stamp = _dt.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    rows = len(grid)
    cols = max((len(r) for r in grid), default=1)
    if dry_run:
        logfn(f"  0/5 snapshot: WOULD freeze {rows}x{cols} of {ws.title!r} into "
              f"{BACKUP_TAB!r} (static values, RAW) @ {stamp} — dry-run, skipped")
        return
    try:
        sh = ws.spreadsheet
        try:
            bws = sh.worksheet(BACKUP_TAB)
        except Exception:                         # tab doesn't exist yet — create
            bws = sh.add_worksheet(title=BACKUP_TAB, rows=max(rows, 1),
                                   cols=max(cols, 1))
            logfn(f"  0/5 snapshot: created backup tab {BACKUP_TAB!r}")
        # Exact-size the tab so a board that SHRANK leaves no stale trailing
        # rows/cols from a previous, wider snapshot.
        bws.resize(rows=max(rows, 1), cols=max(cols, 1))
        rect = [row + [""] * (cols - len(row)) for row in grid]   # rectangular
        # Named args: gspread 6 swapped update()'s positional order to
        # (values, range_name); be explicit so the call is unambiguous + warning-
        # free. RAW so nothing is re-parsed into a live formula.
        bws.update(range_name="A1", values=rect, value_input_option="RAW")
    except Exception as e:  # noqa: BLE001 — abort the roll; never swallow
        raise RuntimeError(
            f"pre-rollover snapshot to {BACKUP_TAB!r} FAILED "
            f"({type(e).__name__}: {e}) — NOT rolling (an un-rolled board beats a "
            f"rolled board with no backup)") from e
    logfn(f"  0/5 snapshot: froze {rows}x{cols} of {ws.title!r} into "
          f"{BACKUP_TAB!r} (static values) @ {stamp}")


def run_rollover(ws, today=None, dry_run: bool = False, logfn=print) -> dict:
    """The whole TUESDAY rollover in order — run BEFORE the new week's daily
    fill, AFTER a fresh pull has finalized the just-finished week:

      1. ORG leaderboard      — shift right, new col-C week header, freeze col C.
      2. 10 captainship leaderboards — same shift (headers copied from the rolled
         ORG so all strips track identical weeks).
      3. 12 delta tables      — freeze each 'this week' value into 'last week'.
      4. daily charts cleared — every Mon-Sun day cell blanked, so the
         formula-driven current cells (leaderboard col C, delta 'this week')
         drop to 0 for the fresh week.

    WORKSHEET-SCOPED. Steps 1-3 must run before 4 (they read the live values
    that step 4 zeroes). Step 2 re-reads the grid after step 1 so it copies the
    ALREADY-rolled ORG headers."""
    import datetime as _dt
    from automations.org_sales_board import captainship as cap
    today = today or _dt.date.today()
    if today.weekday() != 1:   # 1 == Tuesday
        logfn(f"  ℹ rollover running on {today:%A} {today.isoformat()} (not the "
              f"historical Tuesday slot). Expected when it's VA-driven — the copy "
              f"follows whenever the VA rolls. The closing week is frozen from the "
              f"copy's CURRENT daily grid, so it must be filled first "
              f"(auto_rollover does this); a day-behind source missing its Sunday "
              f"would otherwise freeze short.")
    # Target the REPORTING week (the week the fill writes), NOT the calendar week —
    # new_week_ending() rolls a day early and on a MONDAY would advance the board
    # out from under the fill that is about to write Sunday. See target_week_label.
    new_label = target_week_label(today)
    logfn(f"=== ORG board rollover — new week {new_label} "
          f"(dry_run={dry_run}) ===")
    summary = {"new_label": new_label, "captainships": 0, "delta_tables": 0,
               "org_history_tables": 0, "cleared_ranges": 0}

    grid = ws.get_all_values()
    org = find_org_block(grid)
    # Idempotency: if the leaderboard's col-C header is ALREADY this week's WE
    # label, the rollover ran already this week — skip (re-running would double-
    # shift the history). Lets the Tuesday daily run call this safely every time.
    if _cell(grid, org.header_row - 1, org.first_col - 1).strip() == new_label:
        logfn(f"  rollover already done this week (col C = {new_label!r}) — skip")
        summary["skipped"] = True
        return summary
    # SNAPSHOT FIRST — freeze the pre-rollover state into the fixed backup tab
    # before ANY write. Placed AFTER the idempotency skip so a no-op re-run never
    # clobbers a good backup with post-rollover state; still before the first
    # mutation below. Raises on failure (aborting the roll), so `grid` (the
    # pre-rollover values already read for the idempotency check) is the exact
    # snapshotted state.
    _snapshot_pre_rollover(ws, grid, dry_run=dry_run, logfn=logfn)
    summary["backup_tab"] = BACKUP_TAB
    upd, _ = plan_leaderboard_rollover(ws, org, new_label)
    if not dry_run:
        ws.batch_update(upd, value_input_option="USER_ENTERED")
    logfn(f"  1/4 ORG leaderboard frozen (hdr {org.header_row}); "
          f"new col {new_label}")

    grid = ws.get_all_values()                 # ORG headers changed
    org = find_org_block(grid)
    # Roll EVERY leaderboard box, not just the first. Fiber captains carry two
    # stacked boxes (📶 New Internet + 🛜 All Units); find_captainship (one box)
    # left the All Units box un-shifted, desyncing its weekly history from the
    # NI box + the ORG week after week (Eve 2026-06-26). discover_captainships
    # replaces the hardcoded CAPTAIN_NAMES list, and find_captainship_boxes
    # iterates both boxes — the same pair the daily fill writes.
    for title, _tkey in cap.discover_captainships(grid):
        try:
            boxes = cap.find_captainship_boxes(grid, title)
        except Exception as e:
            logfn(f"      ⚠ captainship {title} not found: {e}")
            continue
        for _variant, a in boxes:
            hdr_row = a.leaderboard[0][0] - 2
            lb_rows = [r for r, _ in a.leaderboard]
            # …PLUS the box's own 'TOTALS' row. CaptainAnchor.leaderboard stops
            # AT that row (it's the terminator, never a member), so shifting only
            # a.leaderboard left the totals line standing still while every rep
            # row moved: its col-C '=SUM' kept the open week right, but its
            # frozen D.. history drifted one column further behind every week —
            # 2 columns off on 17 of 18 boxes by 2026-07-28, so the column
            # labelled 'WE 07.26' was showing WE 07.12's total (Eve). Col C is
            # never written (see plan_captainship_leaderboard_rollover), so the
            # =SUM survives the shift.
            _tot = next((r for r in range(max(lb_rows) + 1,
                                          min(max(lb_rows) + 5, len(grid) + 1))
                         if _cell(grid, r - 1, 0).upper().startswith("TOTAL")),
                        None)
            if _tot:
                lb_rows.append(_tot)
            else:
                logfn(f"      ⚠ {title}: no leaderboard TOTALS row below "
                      f"row {max(lb_rows)} — its history will not shift")
            last_col = max((c + 1 for c in range(2, len(grid[hdr_row - 1]))
                            if (grid[hdr_row - 1][c] or "").strip()), default=16)
            upd, _ = plan_captainship_leaderboard_rollover(
                ws, hdr_row, lb_rows, last_col, org.header_row, org.last_col)
            if not dry_run:
                ws.batch_update(upd, value_input_option="USER_ENTERED")
            summary["captainships"] += 1
    logfn(f"  2/4 {summary['captainships']} captainship leaderboard box(es) frozen")

    tables = find_delta_tables(grid)
    for t in tables:
        upd = plan_delta_rollover(ws, t)
        if upd and not dry_run:
            ws.batch_update(upd, value_input_option="USER_ENTERED")
    summary["delta_tables"] = len(tables)
    logfn(f"  3/4 {len(tables)} delta tables frozen (this week -> last week)")

    # 3b. THE SHAPE INVARIANT, checked at the one moment that can break it.
    # A delta box has exactly one kind of flat cell: the per-day 'Last week'
    # columns, which THIS STEP just pasted as values — the week that closed is
    # history now, so it stops being computed on purpose. Everything else in
    # the box is live: the per-day 'This week' =SUMIFs and the Delta % beside
    # them. So "the only flat numbers are Last week" is the shape a correct
    # roll leaves behind (Eve 2026-08-26), and this is where to assert it: the
    # freeze is the only routine step that writes values into these boxes, so a
    # freeze that lands one column off would clobber the live side and leave a
    # box that still adds up and never moves again. That is exactly what went
    # unseen for a week. Report-only — a roll that already happened is not
    # undone by failing here; the daily fill re-checks and alerts.
    try:
        shape = check_delta_live_formulas(ws.get_all_values(), ws=ws)
    except Exception as e:                       # noqa: BLE001
        logfn(f"  3b/4 shape check skipped ({type(e).__name__}: {str(e)[:70]})")
        shape = []
    summary["delta_shape_frozen"] = len(shape)
    if shape:
        boxes = sorted({b for b, _a1, _r, _v in shape})
        # On a dry run the freeze above wrote nothing, so this is the board's
        # CURRENT shape, not something the roll did. Say which, or the line
        # accuses a roll that never happened.
        lead = ("the board already has" if dry_run else "the roll left")
        logfn(f"  3b/4 [!] {lead} {len(shape)} LIVE cell(s) as frozen "
              f"values in {len(boxes)} box(es): {', '.join(boxes)}")
        for b, a1, rep, v in shape[:10]:
            logfn(f"        [{b}] {a1} {rep}: {v!r}")
        if len(shape) > 10:
            logfn(f"        ...and {len(shape) - 10} more")
        logfn("        fix: python -m automations.org_sales_board."
              "delta_formula_repair --apply --verify")
    else:
        logfn("  3b/4 [ok] shape intact: the only flat cells are 'Last week'")

    # 3b. 'X ORG - Current vs Prior Weeks' summary tables (CARLOS/COLTEN/BEN):
    # shift the static 4-week history down + seed Last Week from this week.
    # MUST run before the daily clear (their 'Sales - This Week' is a live
    # SUMIF over the daily area). Feeds the 4-Week AVG. (Megan 2026-06-03.)
    org_tables = find_org_history_tables(grid)
    for t in org_tables:
        upd = plan_org_history_rollover(ws, t)
        if upd and not dry_run:
            ws.batch_update(upd, value_input_option="USER_ENTERED")
    summary["org_history_tables"] = len(org_tables)
    logfn(f"  3b/5 {len(org_tables)} ORG history table(s) shifted down "
          f"(this wk → Last Week → Prior → 2 Weeks → 3 Weeks)")

    # 3c. Per-campaign history blocks (Retail NL, ATT Fiber, Retail JE, ATT NDS,
    # B2B, BOX, Frontier, Retail Internet): same down-shift, but seeded from each
    # section's 'Totals' (=SUM current week) row instead of a 'Sales - This Week'
    # SUMIF — the X-ORG finder above missed them (Eve 2026-06-26). MUST also run
    # before the daily clear: the 'Totals' row is a live =SUM over the daily
    # cells step 4 zeroes, so its value has to be frozen first. The Totals row is
    # only READ — its formula is never written (plan_org_history_rollover writes
    # only Last/Prior/2wk/3wk, all static data cells).
    camp_tables = find_campaign_history_tables(grid)
    for t in camp_tables:
        upd = plan_org_history_rollover(ws, t)
        if upd and not dry_run:
            ws.batch_update(upd, value_input_option="USER_ENTERED")
    summary["campaign_history_tables"] = len(camp_tables)
    logfn(f"  3c/5 {len(camp_tables)} per-campaign history block(s) shifted down "
          f"(Totals → Last Week → Prior → 2 Weeks → 3 Weeks)")

    # 3d. Per-captainship Product-Summary WE-stack week-logs: insert the just-
    # closed week at the TOP of each stack (static values) + re-anchor the two
    # summary formulas ('Sales (Last Week)' → new top row, 'Sales (4 Week AVG)'
    # → new top 4 rows). MUST run BEFORE the daily clear — each block's 'Totals'
    # is a live =SUM whose value has to be frozen first. Idempotent by label: a
    # block whose top already reads this week's 'WE m.d' row is skipped, so a
    # re-run never double-shifts (the same self-heal guard the leaderboards use).
    #
    # Re-automated 2026-07-16 (Eve): this was made MANUAL 2026-06-30 to avoid an
    # unattended double-shift, but the hand-maintained block drifts — it is how
    # the KHALIL / ATT-NDS 'Sales (Last Week)' Grand-Total formula picked up a
    # stray +J1346 (found 2026-07-16). The double-shift fear is moot now that
    # run_rollover is idempotent AND apply_product_summary_rollover skips any
    # block already carrying this week's WE row.
    ps = apply_product_summary_rollover(ws, today=today, dry_run=dry_run,
                                        logfn=logfn)
    summary["product_summaries"] = len(ps)
    logfn(f"  3d/5 {len(ps)} captainship product-summary WE-stack(s) processed "
          f"(new WE row at top + summary formulas re-anchored)")
    # The real row inserts above shift every row BELOW the first insert, so the
    # row numbers in `grid` are now stale — re-read before the daily clear and
    # the date-anchor step, both of which locate their rows by this grid.
    grid = ws.get_all_values()

    # 3e. Prior-week columns ("LAST WEEK'S TOTALS" / "PREVIOUS WEEK'S TOTALS").
    # The row shift above carries these down correctly on its own, but nothing
    # seeded the TOP of each stack, so 'Totals'!K/L sat frozen at whatever the
    # VA last typed by hand — 2 weeks stale on all 26 blocks when Eve caught it
    # (2026-07-28), and shown in the emailed board. Re-deriving the whole stack
    # from the rule is idempotent, so this also self-heals a missed week.
    # MUST run AFTER 3b/3c/3d (it reads the just-frozen week totals) and it
    # never reads the live 'Totals' col-J, so the daily clear below is
    # unaffected either way.
    apply_prior_week_totals(ws, grid, dry_run=dry_run, logfn=logfn)
    summary["prior_week_blocks"] = len(find_week_stacks(grid))
    logfn(f"  3e/5 prior-week columns re-derived on "
          f"{summary['prior_week_blocks']} block(s)")

    # 3f. The same two columns on the REP rows. 3e covers only the week stack
    # (the 'Totals' row + the history rows); the rep rows were left to the VA's
    # hand-roll and froze at WE 07.12 when that stopped, so the Totals row and
    # the reps under it drifted a week further apart every Tuesday until Eve
    # caught it 2026-08-11. MUST run BEFORE the daily clear — col J is a live
    # =SUM over the cells step 4 blanks.
    perrep = apply_per_rep_kl_freeze(ws, grid, dry_run=dry_run, logfn=logfn)
    summary["per_rep_kl_cells"] = len(perrep)
    logfn(f"  3f/5 per-rep prior-week columns frozen (J→K→L); "
          f"{len(perrep)} cell(s)")

    ranges = plan_daily_clear(ws, grid)
    if not dry_run:
        ws.batch_clear(ranges)
    summary["cleared_ranges"] = len(ranges)
    logfn(f"  4/5 daily charts cleared ({len(ranges)} ranges) — new week blank")

    # 5/5 Advance the daily-section week dates. Most daily sections' day-of-month
    # rows derive from ONE static anchor cell (the first/Retail NL section's
    # Monday); the others reference it (=C81…), so setting that cell rolls them
    # all. Without this the daily fill skips the new week's pulls ("not on the
    # sheet's current week → 0 cells") and the whole current week stays blank
    # (found 2026-06-02).
    #
    # But there is MORE THAN ONE static anchor: a section whose week does not start
    # on Monday can't reference the Monday anchor and carries its own. Frontier runs
    # SUNDAY–Saturday (automated 2026-07-07, after this step was written) and has a
    # second static anchor. The old code set the first static anchor it found and
    # `break`ed, so Frontier never advanced — it sat a full week behind the rest of
    # the board, its daily fill silently wrote nothing, and the VA-compare lit up
    # (found 2026-07-14). So: advance EVERY static anchor, and derive each section's
    # start date from ITS OWN first weekday header rather than assuming Monday.
    from automations.org_sales_board import fill_section as fs
    from automations.org_sales_board import week as _wk
    new_monday = _wk.reporting_sunday(today) - dt.timedelta(days=6)   # reporting wk
    anchors = []
    for label in DAILY_SECTION_LABELS:
        try:
            a = fs.find_daily_section(grid, label)
        except Exception:
            continue
        first_col = min(a.day_col_by_daynum.values())
        cell = f"{a1col(first_col)}{a.daynum_row}"
        try:
            fcur = ws.get(cell, value_render_option="FORMULA")
            cur = (fcur[0][0] if fcur and fcur[0] else "")
        except Exception:
            cur = ""
        if str(cur).startswith("="):     # derives from another section's anchor
            continue
        # This section's week starts on the weekday named in its first day column
        # (header row sits directly above the day-number row) — Monday for most,
        # Sunday for Frontier. Sunday-first means the Sunday BEFORE the new Monday.
        hdr = grid[a.daynum_row - 2] if 1 < a.daynum_row <= len(grid) + 1 else []
        wd = (hdr[first_col - 1] if first_col - 1 < len(hdr) else "").strip().lower()
        idx = _WD_INDEX.get(wd)
        start = (new_monday - dt.timedelta(days=(7 - idx) % 7)
                 if idx is not None else new_monday)
        # Rewrite the WHOLE row, not just this cell. D..I used to be a
        # `=<prev>+1` chain hanging off it, and that chain dies at a month end
        # (31 + 1 = 32): Mon 8/31 rolled to 31 32 33 34 35 36 37 and every
        # section dropped 9/1 (Eve 2026-09-02). Seven literals can't.
        upd = fs.daynum_row_update(a, start)
        if not dry_run:
            ws.batch_update([upd], value_input_option="USER_ENTERED")
        anchors.append((label, cell, start))
    if anchors:
        summary["daily_anchors"] = [(c, s.isoformat()) for _l, c, s in anchors]
        summary["daily_anchor"] = anchors[0][1]        # back-compat: master anchor
        for label, cell, start in anchors:
            logfn(f"  5/5 daily date anchor {cell} → {start.day} "
                  f"({label}, week of {start.isoformat()})")
    else:
        logfn("  ⚠ 5/5 no static daily date anchor found — daily dates may not "
              "have advanced (daily fill could skip the new week)")

    # 6/6 Cosmetic, and LAST because it changes no value: re-hide any daily
    # section's 'Prior Week' / '2 Weeks Prior' / '3 Weeks Prior' row that drifted
    # back into view. Someone opening one to read history and leaving it open
    # gives that section a different shape from the other seven in the posted
    # board (Eve 2026-08-11). Costs one metadata read when nothing is wrong.
    hid = apply_history_row_visibility(ws, grid, dry_run=dry_run, logfn=logfn)
    summary["history_rows_rehidden"] = len(hid)

    # 7/7 FORMATTING, and last because it moves no value: an insertDimension
    # carries neither the WE row's A:B merge nor the data-cell borders, and the
    # leaderboard's new right-hand column is virgin. rollover_format has repaired
    # exactly that since 2026-07-21 — but nothing ever CALLED it (its own
    # docstring said "let run_rollover call apply_all() as its final step"; no
    # one did), so every Tuesday reopened the same defects and they were fixed by
    # hand. Measured 2026-09-01, the morning after the roll: 'WE 8.30' carried
    # LR only on C..I where every settled row below it had TBLR, and five WE rows
    # (Sahil/Colten/Jairo/Luis/Atef) sat unmerged next to fourteen merged ones —
    # "que el historico semanal de la fila se combine la celda y se vea como los
    # demas, y que haya bordes en el desglose diario" (Eve). Idempotent, so a
    # re-run is a no-op. BEST-EFFORT: a cosmetic repair must never fail a
    # rollover whose values all landed correctly.
    try:
        from automations.org_sales_board import rollover_format as _rf
        counts = _rf.apply_all(ws, dry_run=dry_run, logfn=logfn)
        summary["format_requests"] = counts.get("total", 0)
    except Exception as e:  # noqa: BLE001
        summary["format_requests"] = 0
        logfn(f"  ⚠ 7/7 formatting repair SKIPPED ({type(e).__name__}: {e}) — "
              f"the values are correct; repair the look with "
              f"`python -m automations.org_sales_board.rollover_format --apply`")

    logfn("=== rollover done ===")
    return summary


def plan_daily_clear(ws, grid) -> List[str]:
    """Blank ranges for the daily-chart day cells (Mon-Sun) of every daily
    section + every captainship daily table. Deleting them (Megan: "leave
    blank") makes the formula-driven current-week cells — leaderboard col C
    (=SUMIF of a section's running totals) and each delta table's "this week"
    (=SUMIF of a captainship's daily) — read 0 for the fresh week. Running-total
    formulas (col J) are left intact; clearing the day cells zeroes them. Never
    touches the frozen history columns."""
    from automations.org_sales_board import fill_section as fs
    from automations.org_sales_board import captainship as cap
    ranges: List[str] = []
    for label in DAILY_SECTION_LABELS:
        try:
            a = fs.find_daily_section(grid, label)
        except Exception:
            continue
        rows = list(a.icd_rows.values())
        cols = sorted(a.day_col_by_daynum.values())
        if rows and cols:
            ranges.append(f"{a1col(cols[0])}{min(rows)}:"
                          f"{a1col(cols[-1])}{max(rows)}")
    # Auto-discovered from the board — same source the fill uses — so adding/
    # removing a captainship needs no edit here either. Both boxes of a fiber
    # captain are cleared (find_captainship_boxes), so the 🛜 All Units daily
    # table is blanked too (the NI box was the only one cleared before).
    for title, _tkey in cap.discover_captainships(grid):
        try:
            boxes = cap.find_captainship_boxes(grid, title)
        except Exception:
            continue
        for _variant, a in boxes:
            if a.daily and a.day_cols:
                d_rows = [r for r, _ in a.daily]
                ranges.append(f"{a1col(a.day_cols[0])}{min(d_rows)}:"
                              f"{a1col(a.day_cols[-1])}{max(d_rows)}")
    return ranges


def find_delta_tables(grid: List[List[str]]) -> List[dict]:
    """Locate every per-captainship DELTA table (the 'this wk / last wk / Delta'
    blocks). A header row has 'Total this week' in col C; the per-day columns run
    as strict THIS WEEK / LAST WEEK / DELTA triplets.
    Data rows run until col B blanks out or hits the 'Captainship' total row.

    A 'This week' header only counts as a real this-week column when 'Delta'
    sits two columns to its right — the triplet signature. The label alone is
    NOT enough: the Sunday 'Last week' header is typed as 'This week' on the
    JAIRO / RAF SPECIAL / LUIS tables (both tabs), so a label-only scan picked
    up col Y — the FROZEN Sunday last-week value — as a live this-week column.
    That did two bad things (2026-07-20):
      • the compare gated col Y as a current-week cell. The copy and the VA
        freeze their history at different moments, so it always differs there —
        the 9am VA-compare failed with 8 phantom 'va_ahead's on data that is
        report-only by design.
      • plan_delta_rollover writes each this-col into col+1, so it would have
        written Y into Z — clobbering the live '=Iferror((X-Y)/Y,0)' Delta
        formula with a static number on the next Tuesday rollover.
    The triplet check keys on structure, so a mistyped header can't move it."""
    out = []
    n = len(grid)
    for i in range(n):
        if _cell(grid, i, 2) != "Total this week":
            continue
        this_cols = [c + 1 for c in range(len(grid[i]))
                     if _cell(grid, i, c) == "This week"
                     and _cell(grid, i, c + 2) == "Delta"]   # per-day triplets
        rows = []
        j = i + 1
        while j < n:
            b = _cell(grid, j, 1)
            if not b or b.lower().startswith("captainship") \
                    or _cell(grid, j, 2) == "Total this week":
                break
            rows.append(j + 1)
            j += 1
        out.append({"header_row": i + 1, "data_rows": rows,
                    "this_cols": this_cols})
    return out


def delta_block_range(grid: List[List[str]], table: dict,
                      today: Optional[dt.date] = None) -> str:
    """The A1 range that SHOWS a delta table — for a screenshot, not a write.

    Lives here, beside find_delta_tables, because both the Country board and the
    All Units board render this block into their email and the two derivations
    have to stay identical; they were copy-pasted once and that is exactly how a
    fix to one silently leaves the other cropped.

    Four things this gets right that a naive f-string does not:

    • Starts at col B, not A — col A is the rank gutter and the block's own header
      sits in B.

    • Starts one row ABOVE the header, which is the 'Monday'…'Sunday' row. The
      header row alone is just 'This week / Last week / Delta' repeated seven times
      with nothing saying which day each triplet belongs to.

    • Pulls the country-wide TOTALS row back in. find_delta_tables stops at the
      first row with no NAME in col B, and that is precisely what the totals row
      looks like — blank name, numbers across every triplet. Dropping it cuts the
      single most-read line of the block.

    • TRIMS THE DAYS THAT HAVE NOT HAPPENED (Eve 2026-07-31). The block is 25
      columns — B is the rep, C/D/E the 'Total for week' triplet, then seven more
      triplets, one per day. Mid-week four of those days are all zeros and '-100%',
      and each costs ~12% of the width the real days need: 25 columns in a mail
      column puts the text at ~4px tall. Cutting the days that have not happened
      makes every remaining column proportionally bigger. The block widens on its
      own as the week fills and a closed week still shows all seven, so nothing
      has to be re-tuned.

      WHERE IT CUTS: at the last ELAPSED day (week.completed_days — Monday counts
      all 7 of the week that just closed, Tue 1, Wed 2 …), or at the last day with
      sales if data runs past it. Elapsed-first, NOT last-day-with-sales alone:
      that is the same day count the 'Last week' week-total formula is sized to
      (plan_delta_lastweek_reset), so the image and the number it is compared
      against always span the SAME days. On sales alone they came apart — on Wed
      2026-08-05 the 'Last week' total covered Mon+Tue while the image stopped at
      Monday, because Tuesday's per-rep 'This week' cells were still all 0 when the
      screenshot was taken (the day's sales land later in the run). An elapsed day
      that genuinely sold nothing is real data and belongs in the picture; a zero
      column that reads as "nobody sold" is the point, not noise (Eve 2026-08-05).

    Splitting the block up instead was tried and rejected: the names live in col B,
    so a Fri–Sun image (R..Z) would be a wall of numbers with nothing naming its
    rows, and an A1 range cannot skip the middle. A narrow name+totals strip
    (`B..E`) beside it reads fine but is 4 columns over ~80 rows, so it renders
    very tall and Eve cut it — "queda muy feo". A two-half split (names on both,
    via a momentary column-hide) was built and vetoed the same day Raf flagged
    the inline result as blurry (2026-08-23) — the board stays WHOLE. What the
    email does instead: full-bleed inline (board_email_html.FULL_BLEED) with a
    clean pre-shrink, plus the full-size PNG attached so it can be opened crisp
    (screenshot_email.build_email / _inline_bytes).
    """
    hdr = table["header_row"]
    last_row = max(table["data_rows"]) if table.get("data_rows") else hdr
    day_cols = sorted(table["this_cols"])          # each day's 'This week' column
    rows = table.get("data_rows") or [hdr + 1]

    # A day HAPPENED if any rep has a non-zero 'This week' value under it. Reading
    # the REPS and not the Totals row matters: a blank day's totals row still
    # carries a formula-produced 0, and 0 is exactly what a blank day looks like.
    # Anything unparseable counts as sales — better a column too many than
    # silently cutting a day that has numbers.
    def happened(c: int) -> bool:
        for r in rows:
            v = _cell(grid, r - 1, c - 1).replace(",", "").strip()
            if not v:
                continue
            try:
                if float(v) != 0:
                    return True
            except ValueError:
                return True
        return False

    live = [c for c in day_cols if happened(c)]
    if day_cols:
        # How many days to show: the ELAPSED ones, and never fewer than the days
        # that already carry sales (data past the elapsed count is still data).
        # Both counts are day POSITIONS in day_cols, so an inserted column moves
        # the edge with them. [[feedback_no_hardcoded_columns]]
        from automations.org_sales_board import week as _week
        elapsed = len(_week.completed_days(today or dt.date.today()))
        sold = (day_cols.index(max(live)) + 1) if live else 0
        # Every day UP TO the last shown one — never punch a hole in the middle. A
        # genuinely zero Wednesday between two selling days is real data.
        n_days = max(1, min(elapsed, len(day_cols)), sold)
        last_col = day_cols[n_days - 1] + 2
    else:
        last_col = 5                               # no day triplets at all: B..E

    # The TOTALS row: find_delta_tables stopped at it because col B is blank.
    if last_row + 1 <= len(grid):
        nxt = grid[last_row]
        name = str(nxt[1]).strip() if len(nxt) > 1 else ""
        vals = [str(nxt[c - 1]).strip() for c in range(3, last_col + 1)
                if c - 1 < len(nxt)]
        if not name and any(vals):
            last_row += 1
    return f"B{hdr - 1}:{a1col(last_col)}{last_row}"


def plan_delta_rollover(ws, table: dict):
    """Freeze each per-day 'This week' VALUE into its 'Last week' cell (the
    next column). The Total/Delta columns are formulas and auto-recompute, so
    they're left alone. Read-only until applied."""
    this_cols = table["this_cols"]
    rows = table["data_rows"]
    if not this_cols or not rows:
        return []
    c0, c1 = min(this_cols), max(this_cols)        # F .. X
    rng = f"{a1col(c0)}{rows[0]}:{a1col(c1)}{rows[-1]}"
    block = ws.get(rng, value_render_option="UNFORMATTED_VALUE")
    updates = []
    for idx, row in enumerate(rows):
        vals = block[idx] if idx < len(block) else []
        for tc in this_cols:
            v = vals[tc - c0] if (tc - c0) < len(vals) else ""
            updates.append({"range": f"{a1col(tc + 1)}{row}",
                            "values": [[v if v != "" else 0]]})
    return updates


def plan_delta_lastweek_reset(grid, table: dict, days: int = 1) -> List[dict]:
    """Size each delta row's 'Total for week -> Last week' cell (col D) to the
    first `days` days of the week — MONDAY ONLY by default, which is what the
    rollover wants.

    That cell is an enumerated sum of the per-day 'Last week' sub-columns
    (=G+J+M+P+S+V+Y) which grows one day at a time so the comparison spans the
    SAME elapsed days as 'Total this week'. The new week starts over with a
    single completed day, so on rollover every day carried over from the closed
    week has to come OUT of the formula — leave it at seven and Tuesday's board
    compares one day of this week against a full week of last (Megan
    2026-07-28). The daily fill then calls this again with the days completed so
    far, so Wednesday's board is Mon+Tue against Mon+Tue. Col C ('Total this
    week') is left alone: its per-day cells are =SUMIFs that read 0 for days not
    yet entered, so summing all seven is already elapsed-correct.

    Rows covered: the table's data rows PLUS the totals row underneath them.
    That totals row carries no col-B label on these boards, so
    `find_delta_tables` stops one row short of it — it's the totals row when the
    next row's 'Total this week' cell is non-empty.

    Both columns come off the header row by label: the FIRST 'Last week' is the
    week total, the ones after it are the per-day cells, so Monday's is the
    second ([[feedback_no_hardcoded_columns]])."""
    rows = list(table["data_rows"])
    hdr = table["header_row"] - 1                       # 0-based
    lw_cols = [c + 1 for c in range(len(grid[hdr]))
               if _cell(grid, hdr, c).strip().lower() == "last week"]
    tw_col = next((c + 1 for c in range(len(grid[hdr]))
                   if _cell(grid, hdr, c).strip().lower() == "total this week"),
                  None)
    if len(lw_cols) < 2 or not rows:
        return []
    total_col = a1col(lw_cols[0])
    elapsed = [a1col(c) for c in lw_cols[1:][:max(1, days)]]
    tail = rows[-1] + 1                                 # label-less totals row
    if tw_col and _cell(grid, tail - 1, tw_col - 1):
        rows.append(tail)
    return [{"range": f"{total_col}{r}",
             "values": [["=" + "+".join(f"{c}{r}" for c in elapsed)]]}
            for r in rows]


def apply_delta_lastweek(ws, today: Optional[dt.date] = None,
                         dry_run: bool = False, logfn=print) -> List[dict]:
    """Size the delta box's 'Last week' week-total to the days COMPLETED so far.

    Called by the daily fill so the formula grows Mon -> Mon+Tue -> … on its own
    instead of a VA extending it by hand; the Tuesday rollover resets it back to
    Monday. Day count comes from the board's reporting week (Monday counts all 7
    of the week that's closing), same source the ORG board's elapsed totals use.
    """
    from automations.org_sales_board.elapsed_totals import elapsed_day_count

    today = today or dt.date.today()
    grid = ws.get_all_values()
    n = elapsed_day_count(today)
    updates: List[dict] = []
    for t in find_delta_tables(grid):
        updates += plan_delta_lastweek_reset(grid, t, days=n)
    if updates:
        sample = updates[0]["values"][0][0]
        logfn(f"  delta 'Last week' total -> {n} day(s) elapsed ({sample}): "
              f"{len(updates)} cell(s)"
              f"{' [dry-run]' if dry_run else ''}")
        if not dry_run:
            ws.batch_update(updates, value_input_option="USER_ENTERED")
    return updates


_ORG_WEEKDAYS = {"monday", "tuesday", "wednesday", "thursday",
                 "friday", "saturday", "sunday"}


# --------------------------------------------------------------------------
# "LAST WEEK'S TOTALS" / "PREVIOUS WEEK'S TOTALS" (cols K/L) — the prior-week
# columns that sit to the right of RUNNING WEEK TOTALS on every daily chart.
# --------------------------------------------------------------------------
# ONE rule governs them, confirmed against ~2 years of untouched captainship
# week-log history (Eve 2026-07-28): for ANY row of a block's week stack,
#     K = the RUNNING-WEEK-TOTAL (col J) of the row ONE week older, and
#     L = the col-J of the row TWO weeks older.
# The 'Totals' row is just the top of that stack (its "one week older" is the
# just-closed week), so it needs no special case.
#
# The rollover's row shift CARRIES K/L down correctly all by itself — a row
# that satisfied the rule still satisfies it one position lower, because its
# two source weeks move down with it. The ONE thing the shift cannot do is
# seed the TOP of the stack, and that was never ported from the VA's manual
# process: 'Totals'!K/L were left frozen at whatever a human last typed, so
# the "Last Week Totals" COLUMN drifted away from the "Last Week" ROW — 2
# rollovers stale on all 26 blocks by 2026-07-28, and visible in the emailed
# board (screenshot_email crops through col L).
#
# A cell is written ONLY when its source row exists in the stack, so the
# bottom rows — whose source weeks have already fallen off the block — keep
# the values the shift correctly handed them instead of being blanked.

_K_HDR = "LAST WEEK'S TOTALS"
_L_HDR = "PREVIOUS WEEK'S TOTALS"
_J_HDR = "RUNNING WEEK TOTALS"
_HIST_ROW_LABELS = ("last week", "prior week", "2 weeks prior", "3 weeks prior")


def find_week_stacks(grid: List[List[str]]) -> List[dict]:
    """Every block carrying the prior-week columns, with its ordered week
    stack (newest first). Works for BOTH block shapes:
      • daily-section blocks — 'Totals' + the 4 'Last Week'…'3 Weeks Prior' rows
      • captainship blocks   — 'Totals' + the dated 'WE m.d' week-log
    Everything is located by HEADER LABEL / ROW LABEL, never by index
    ([[feedback_no_hardcoded_columns]]).

    The stack STOPS at the first LABELLED row that is not a week row (blank
    spacer rows inside a week-log are tolerated). A block's region runs all the
    way to the next prior-week header, which sweeps past the following box's
    leaderboard 'TOTALS' row — and, for the LAST block on the board, past the
    'X ORG - Current vs Prior Weeks' summaries whose own 'Last Week' / 'Prior
    Week' rows would otherwise be pulled into the stack and get K/L written
    into columns those blocks do not even have (Eve 2026-07-28).
    Returns dicts {name, header_row, j, k, l, stack:[(row, label)]} (1-based
    rows, 1-based cols)."""
    n = len(grid)
    hdr_rows = [r for r in range(n)
                if any(_cell(grid, r, c).upper() == _K_HDR
                       for c in range(len(grid[r])))]
    out: List[dict] = []
    for hi, hr in enumerate(hdr_rows):
        end = hdr_rows[hi + 1] if hi + 1 < len(hdr_rows) else n
        def _col(label):
            return next((c + 1 for c in range(len(grid[hr]))
                         if _cell(grid, hr, c).upper() == label), None)
        j, k, l = _col(_J_HDR), _col(_K_HDR), _col(_L_HDR)
        if not (j and k and l):
            continue
        stack: List[Tuple[int, str]] = []
        for r in range(hr + 1, end):
            lab = (_cell(grid, r, 0) or _cell(grid, r, 1)).strip()
            low = lab.lower()
            is_totals = low in ("totals", "total")
            is_week = low in _HIST_ROW_LABELS or bool(_WE_ROW_RE.match(lab))
            if not stack:
                if is_totals:
                    stack.append((r + 1, lab))
                continue
            if is_week:
                stack.append((r + 1, lab))
            elif lab:
                break                    # a new labelled table — the stack ends
        if len(stack) >= 2:
            out.append({"name": _cell(grid, hr, 0) or _cell(grid, hr, 1),
                        "header_row": hr + 1, "j": j, "k": k, "l": l,
                        "stack": stack})
    return out


def plan_prior_week_totals(ws, blocks: List[dict], extra=None) -> List[dict]:
    """Build the K/L writes for `blocks` (from find_week_stacks).

    col-J totals are read UNFORMATTED — the displayed text carries thousands
    separators ('1,199') on some rows, and writing that back as a string would
    turn a number into text.

    `extra` optionally supplies a value for a stack's missing older weeks, as
    {header_row: [week_after_last, week_after_that]} — used by the one-off
    repair to reach a week recovered from the VA tab. Without it, a cell whose
    source row is off the block is simply NOT written.
    Read-only until applied."""
    extra = extra or {}
    updates: List[dict] = []
    for b in blocks:
        stack = b["stack"]
        rng = (f"{a1col(b['j'])}{stack[0][0]}:"
               f"{a1col(b['j'])}{stack[-1][0]}")
        got = ws.get(rng, value_render_option="UNFORMATTED_VALUE") or []
        span = stack[-1][0] - stack[0][0] + 1
        flat = [(row[0] if row else "") for row in got] + [""] * span
        jval = {stack[0][0] + i: flat[i] for i in range(span)}
        tail = list(extra.get(b["header_row"], []))
        # totals for [one week older, two weeks older] of each stack row
        def older(i, step):
            if i + step < len(stack):
                return jval.get(stack[i + step][0], "")
            t = i + step - len(stack)                 # 0,1 -> the extra weeks
            return tail[t] if t < len(tail) else None
        for i, (row, _lab) in enumerate(stack):
            for col, step in ((b["k"], 1), (b["l"], 2)):
                v = older(i, step)
                if v is None:                         # off the block — leave be
                    continue
                updates.append({"range": f"{a1col(col)}{row}", "values": [[v]]})
    return updates


def check_prior_week_totals(grid: List[List[str]]) -> List[tuple]:
    """SELF-consistency check of the prior-week columns — no Sheet reads, no VA
    tab. Returns [(block, a1, row_label, which, found, expected)] for every cell
    that disagrees with the rule.

    This is the guard that would have caught the original drift: a copy-vs-VA
    comparison cannot, because the VA's own daily-section history rows carry the
    same defect, and the compare deliberately stops gating on these frozen
    columns (66c5720). Checking the board against ITSELF needs neither."""
    bad: List[tuple] = []
    for b in find_week_stacks(grid):
        st = b["stack"]
        jv = {r: _cell(grid, r - 1, b["j"] - 1).replace(",", "")
              for r, _l in st}
        for i, (row, lab) in enumerate(st):
            for col, step, which in ((b["k"], 1, "K"), (b["l"], 2, "L")):
                if i + step >= len(st):
                    continue          # source week is off the block — not a bug
                got = _cell(grid, row - 1, col - 1).replace(",", "")
                want = jv[st[i + step][0]]
                if got != want:
                    bad.append((b["name"], f"{a1col(col)}{row}", lab, which,
                                got, want))
    return bad


def apply_prior_week_totals(ws, grid=None, extra=None, dry_run: bool = False,
                            logfn=print) -> List[dict]:
    """Re-derive every block's 'LAST WEEK'S TOTALS' / 'PREVIOUS WEEK'S TOTALS'
    from the rule above. Idempotent — a board already consistent produces the
    same values, so this is safe to call on every rollover."""
    grid = ws.get_all_values() if grid is None else grid
    blocks = find_week_stacks(grid)
    updates = plan_prior_week_totals(ws, blocks, extra=extra)
    changed = 0
    for b in blocks:
        for row, _lab in b["stack"]:
            for col in (b["k"], b["l"]):
                cur = _cell(grid, row - 1, col - 1)
                new = next((str(u["values"][0][0]) for u in updates
                            if u["range"] == f"{a1col(col)}{row}"), None)
                if new is not None and cur.replace(",", "") != new:
                    changed += 1
    logfn(f"  prior-week columns: {len(blocks)} block(s), {len(updates)} cell(s) "
          f"derived, {changed} differ from the sheet"
          f"{' [dry-run]' if dry_run else ''}")
    if updates and not dry_run:
        ws.batch_update(updates, value_input_option="USER_ENTERED")
    return updates


# --------------------------------------------------------------------------
# Per-REP prior-week columns (the rep rows, not the week stack)
# --------------------------------------------------------------------------
# Every daily block carries J/K/L on its REP rows too, and the same rule the VA
# applied by hand governs them: on the roll each rep's RUNNING WEEK TOTAL (col
# J, a live =SUM over the day cells) freezes into LAST WEEK'S (K), and the old K
# slides into PREVIOUS WEEK'S (L).
#
# Nothing here ever did that. apply_prior_week_totals (3e) re-derives the week
# STACK — the 'Totals' row plus the 'Last Week'…/'WE m.d' rows — and
# plan_org_history_rollover shifts the history ROWS; both skip the rep rows.
# The copy tab inherited correct rep columns from the VA until the 2026-07-14
# roll and then simply froze: four rollovers later every one of the 26 blocks
# still showed WE 07.12 in K and WE 07.05 in L, while the Totals row above them
# kept advancing. So the board's own invariant — Σ(per-rep K) == Totals-row K —
# was broken on 26/26 blocks, and the gap grew by a week every Tuesday (Eve
# 2026-08-11: 'Retail NL Last week deberían sumar 90 y los individuales suman
# 111'). One-off state repair: output/org_board_perrep_kl_backfill.py.
#
# MUST run BEFORE the daily clear — col J is a live =SUM over the very cells
# step 4 blanks, so its value has to be frozen first.

def find_daily_kl_blocks(grid: List[List[str]]) -> List[dict]:
    """Every daily block's REP rows plus its J/K/L columns, located by header
    label and col-A/B row label ([[feedback_no_hardcoded_columns]]). Rep rows
    are the col-B-labelled rows between the header and the block's 'Totals'.
    Returns [{name, header_row, j, k, l, rows:[(row, rep)], totals_row}]."""
    out: List[dict] = []
    for r in range(len(grid)):
        cols = {_cell(grid, r, c).strip().upper(): c + 1
                for c in range(len(grid[r]))}
        j, k, l = (cols.get(_J_HDR), cols.get(_K_HDR), cols.get(_L_HDR))
        if not (j and k and l):
            continue
        rows: List[Tuple[int, str]] = []
        tot = None
        for rr in range(r + 1, min(r + 80, len(grid))):
            a, b = _cell(grid, rr, 0).strip(), _cell(grid, rr, 1).strip()
            if a.lower() in ("totals", "total"):
                tot = rr + 1
                break
            if b:
                rows.append((rr + 1, b))
        if rows and tot:
            out.append({"name": _cell(grid, r, 0).strip() or _cell(grid, r, 1).strip(),
                        "header_row": r + 1, "j": j, "k": k, "l": l,
                        "rows": rows, "totals_row": tot})
    return out


def plan_per_rep_kl_freeze(ws, blocks: List[dict]) -> List[dict]:
    """Per rep: J (value) → K, old K → L. Values are read UNFORMATTED in ONE
    call — the displayed text carries thousands separators on the bigger rows,
    and writing that back would turn a number into text
    ([[project_sheets-spill-cells-read-as-typed-text]] neighbours)."""
    if not blocks:
        return []
    last_row = max(r for b in blocks for r, _n in b["rows"])
    last_col = max(max(b["j"], b["k"], b["l"]) for b in blocks)
    vals = ws.get(f"A1:{a1col(last_col)}{last_row}",
                  value_render_option="UNFORMATTED_VALUE") or []

    def raw(row, col):                       # 1-based -> cell value
        r = vals[row - 1] if row - 1 < len(vals) else []
        return r[col - 1] if col - 1 < len(r) else ""

    updates: List[dict] = []
    for b in blocks:
        for row, _rep in b["rows"]:
            jv, kv = raw(row, b["j"]), raw(row, b["k"])
            updates.append({"range": f"{a1col(b['l'])}{row}",
                            "values": [[kv if kv != "" else 0]]})
            updates.append({"range": f"{a1col(b['k'])}{row}",
                            "values": [[jv if jv != "" else 0]]})
    return updates


def check_per_rep_kl(grid: List[List[str]]) -> List[tuple]:
    """Tripwire for the defect above: on every daily block the per-rep K / L
    column must sum to the block's own 'Totals' row. Pure SELF-check — no Sheet
    reads, no VA tab. Returns [(block, which, sum_of_reps, totals_row_value)].

    Known legitimate exception: a rep dropped from a block's roster after a week
    he sold in leaves THAT week's column short for good — the Totals row keeps
    his sales, the roster no longer can (Ethan McKendree / 'B2B - All Units',
    88 units in WE 08.02). So a ONE-column gap on a single block is a roster
    change to confirm, not necessarily a rollover failure; the whole board
    drifting together is the failure."""
    bad: List[tuple] = []
    for b in find_daily_kl_blocks(grid):
        for col, which in ((b["k"], "K"), (b["l"], "L")):
            tot = _num(_cell(grid, b["totals_row"] - 1, col - 1))
            if tot is None:
                continue
            s = sum(_num(_cell(grid, r - 1, col - 1)) or 0 for r, _n in b["rows"])
            if s != tot:
                bad.append((b["name"], which, s, tot))
    return bad


def check_delta_totals_lastweek(grid: List[List[str]]) -> List[tuple]:
    """Tripwire: on every DELTA box, the totals row's per-day 'Last week' cell
    must equal the sum of the rep rows above it. Returns
    [(box_title, column_letter, sum_of_reps, totals_row_value)].

    THE DEFECT IT WATCHES. `plan_delta_rollover` freezes This -> Last only over
    `find_delta_tables`' data_rows, and that list stops AT the totals row. So
    the totals row's own 'Last week' cells are rolled by nobody. They were
    hand-written by the VA and froze at WE 07.12 when that stopped — the same
    date, and the same shape, as the per-rep K/L freeze above, except mirrored:
    there the Totals rolled and the reps didn't. Raf's two boxes were comparing
    against a five-week-old week (-18.3% shown where the honest number was
    +5.9%) until 2026-08-20.

    THE FIX IS A FORMULA, NOT A ROLL. All 20 boxes now carry
    `=SUM(<rep rows>)` there — the same shape the 'This week' cell in that row
    already had. A formula cell is SKIPPED by this check: it cannot drift. So a
    hit here means someone typed a literal over one, or a NEW box was built
    with literals and needs converting (output/fix_delta_totals_lastweek.py).

    Why summing the visible reps is the right number and not merely a
    consistent one: 'This week' is a sum over the CURRENT roster, so 'Last
    week' has to span that same roster or the delta is not apples-to-apples.
    """
    # Takes the same VALUES grid as its two sibling checks (full_compare's
    # `cS`, a get_all_values()). A =SUM cell reads as its own result there, so
    # it passes on the arithmetic and never needs the formula text. Cells are
    # coerced to str rather than read through _cell so an UNFORMATTED_VALUE
    # grid (numbers, not strings) can't blow the check up.
    def _c(g, r, c) -> str:
        row = g[r] if 0 <= r < len(g) else []
        return str(row[c]).strip() if 0 <= c < len(row) else ""

    bad: List[tuple] = []
    for t in find_delta_tables(grid):
        hdr, rows = t["header_row"] - 1, [r - 1 for r in t["data_rows"]]
        if not rows:
            continue
        # the totals row sits right under the last rep row, labelled or not
        tot = rows[-1] + 1
        # col B or col A — the title bar spans both and the text sits in the
        # merge's top-left, which is col A on every box with a rank gutter.
        title = next((_c(grid, rr, 1) or _c(grid, rr, 0)
                      for rr in range(hdr - 1, max(-1, hdr - 4), -1)
                      if _c(grid, rr, 1) or _c(grid, rr, 0)), "?")
        for c in t["this_cols"]:                 # 1-based 'This week' columns
            lw = c + 1                           # its 'Last week' neighbour
            raw = _c(grid, tot, lw - 1)
            if raw.startswith("="):
                continue                         # a formula cannot go stale
            got = _num(raw)
            if got is None:
                continue
            s = sum(_num(_c(grid, r, lw - 1)) or 0 for r in rows)
            if s != got:
                bad.append((title, a1col(lw), s, got))
    return bad


# Col E: the row's Delta %, '=Iferror((C-D)/D,0)'. Beside 'Total this
# week' (C) and 'Last week' (D), never inside the per-day triplets.
DELTA_PCT_COL = 5


def check_delta_live_formulas(grid: List[List[str]], ws=None) -> List[tuple]:
    """Tripwire: every LIVE cell on every delta box must still be a FORMULA —
    the seven per-day 'This week' =SUMIFs, the seven per-day Delta % beside
    them, AND the row's weekly Delta %.
    Returns [(box_title, a1_cell, rep_name, what_is_there)].

    BOTH COLUMNS, because the same event took both. The 2026-08-26 clobber was
    found and repaired on the 'This week' side first; the Delta column of those
    same twelve fiber boxes was still frozen hours later — 86 static percentages,
    84 of them showing a number that no longer matched their own row's C and D.
    A check that watches one half of a box teaches you the box is fine.

    THE DEFECT IT WATCHES. Those cells are `=SUMIF` over the captainship's daily
    table; the row's 'Total this week' and the box's totals row are both derived
    from them. Paste a value over one and NOTHING looks wrong — it shows a
    number, correct for the day it was frozen on, and every total still adds up.
    It simply stops moving. On 2026-08-26 all 602 of them across the twelve FIBER
    boxes were literals frozen at the Tuesday-morning state (Monday's real number
    in the first day column, 0 in the other six), so Monday read perfectly and no
    day after it ever landed. It went a week before Eve spotted it by hand, and
    no existing check could see it: `check_delta_totals_lastweek` looks at the
    totals row, which was intact, and the copy-vs-VA passes gate on values, which
    were plausible.

    WHY THIS ONE NEEDS THE FORMULA TEXT. Its siblings are arithmetic invariants
    and read the same VALUES grid the compare already has. This defect has no
    arithmetic signature — a frozen literal and a live formula are the same
    number on the day it froze — so it is a SHAPE check and needs a formula-
    rendered read. Pass `ws` and it fetches ONLY the delta span (the rows and
    columns the boxes actually occupy), not the whole 2100-row tab. Without `ws`
    it returns [] rather than guessing.

    NOT EVERY LITERAL IS A CLOBBER. A few rows are hand-filled BY DESIGN: the
    cross-cutting boxes carry people who have no daily row anywhere on the board
    (Jacob Morgan and Jonathan Franco in TRANG'S ORG), so there is no range to
    SUMIF over and their numbers are keyed in daily off Tableau's Product Sales
    Summary (Eve 2026-08-26). Writing a formula there would not just be wrong,
    it would overwrite what somebody typed that morning. The rule that separates
    the two is the rep, not the cell: a literal for a rep who DOES have a daily
    row is a clobbered formula; a literal for a rep who appears nowhere else in
    col B is the manual fill. Only the first kind is returned — the second is
    reported by `manual_fill_rows()` if you want to see it.

    Fix: python -m automations.org_sales_board.delta_formula_repair --apply
    """
    if ws is None:
        return []
    tables = find_delta_tables(grid)
    tables = [t for t in tables if t["data_rows"] and t["this_cols"]]
    if not tables:
        return []
    r0 = min(t["data_rows"][0] for t in tables)
    r1 = max(t["data_rows"][-1] for t in tables)
    # from the Delta column (E, beside 'Total this week') out to the last
    # per-day 'This week' — one read covering both live columns.
    c0 = min([DELTA_PCT_COL] + [min(t["this_cols"]) for t in tables])
    # +2 to reach the DELTA cell of the LAST day's triplet. Stopping at the
    # last 'This week' column is what left the per-day Delta cells unwatched
    # until 2026-09-03 — see the per-day note below.
    c1 = max(max(t["this_cols"]) for t in tables) + 2
    span = f"{a1col(c0)}{r0}:{a1col(c1)}{r1}"
    block = ws.get(span, value_render_option="FORMULA") or []

    def _f(r: int, c: int) -> str:
        row = block[r - r0] if 0 <= r - r0 < len(block) else []
        i = c - c0
        return str(row[i]).strip() if 0 <= i < len(row) else ""

    manual = {rep for _t, rep in manual_fill_rows(grid)}
    bad: List[tuple] = []
    for t in tables:
        hdr = t["header_row"] - 1
        title = next((_cell(grid, rr, 1) or _cell(grid, rr, 0)
                      for rr in range(hdr - 1, max(-1, hdr - 4), -1)
                      if _cell(grid, rr, 1) or _cell(grid, rr, 0)), "?")
        for r in t["data_rows"]:
            rep = _cell(grid, r - 1, 1)
            # A hand-filled rep's PER-DAY cells are literals by design — but
            # their Delta % is not: it is row-local arithmetic over their own C
            # and D, so it stays a formula like everybody else's. Skipping the
            # whole row would have left that one cell unwatched.
            # THE PER-DAY DELTA CELLS (each day's third column) BELONG HERE
            # TOO. Watching only DELTA_PCT_COL — the single WEEKLY Delta beside
            # 'Total this week' — is how 616 frozen per-day percentages went
            # unseen from the 2026-08-26 clobber until Eve found them by eye on
            # 2026-09-03: every fiber box read '-100%' from Tuesday to Friday
            # (the state they froze in on a Monday) while their totals still
            # balanced. German Lopez's Wednesday said -100% on a day he sold 10
            # against 5. `delta_formula_repair` reported '0 to rewrite' on the
            # same board because it, and this check, both looked past them.
            #
            # A hand-filled rep's per-day 'This week' cells are literals BY
            # DESIGN, but no Delta cell ever is: they are row-local arithmetic
            # over the two cells to their left, so they stay formulas for
            # everybody. That is also why they can be repaired on a box with no
            # daily table at all.
            pct_cols = [DELTA_PCT_COL] + [c + 2 for c in t["this_cols"]]
            cols = pct_cols if rep.strip().lower() in manual \
                else list(t["this_cols"]) + pct_cols
            for c in cols:
                v = _f(r, c)
                if not v.startswith("="):
                    bad.append((title, f"{a1col(c)}{r}", rep, v))
    return bad


def manual_fill_rows(grid: List[List[str]]) -> List[tuple]:
    """The delta-box rows that are keyed in by hand: [(box_title, rep_lower)].

    A rep whose ONLY appearance in col B of the whole tab is their delta row has
    no daily table to sum, so their per-day cells are literals somebody types in
    each morning off Tableau's Product Sales Summary. Derived, not listed: add
    such a person to a cross-cutting box tomorrow and this follows, and give one
    of them a real daily row and they stop being manual — the same day, with no
    code edit.

    Worth knowing that these rows exist: the box's totals row sums them, so a
    day nobody keys them in is a total that reads low, silently."""
    seen: Dict[str, int] = {}
    for row in grid:
        b = str(row[1]).strip().lower() if len(row) > 1 else ""
        if b:
            seen[b] = seen.get(b, 0) + 1
    out: List[tuple] = []
    for t in find_delta_tables(grid):
        hdr = t["header_row"] - 1
        title = next((_cell(grid, rr, 1) or _cell(grid, rr, 0)
                      for rr in range(hdr - 1, max(-1, hdr - 4), -1)
                      if _cell(grid, rr, 1) or _cell(grid, rr, 0)), "?")
        for r in t["data_rows"]:
            rep = _cell(grid, r - 1, 1)
            if rep and seen.get(rep.strip().lower(), 0) <= 1:
                out.append((title, rep.strip().lower()))
    return out


def check_delta_lastweek_vs_leaderboard(grid: List[List[str]]) -> List[tuple]:
    """Tripwire: a rep's seven per-day 'Last week' cells must add up to what that
    rep actually did the week the board just closed. Returns
    [(box_title, rep, a1_of_leaderboard_cell, sum_of_seven_days, leaderboard)].

    THE INDEPENDENT SOURCE. The per-day 'Last week' cells are frozen literals —
    `plan_delta_rollover` writes each 'This week' VALUE into them every Tuesday
    and nothing recomputes them afterwards, so nothing inside the box can catch a
    bad freeze. But the same rep's closed week is ALSO frozen, separately, in
    their captainship leaderboard's first history column (col D — col C is the
    live week). Two independent freezes of one number: if they disagree, one of
    the two rolls went wrong.

    This is the 'Last week' half of `check_delta_live_formulas`, and the two
    together cover the box: shape on the live side, arithmetic on the frozen one.
    `check_delta_totals_lastweek` is the third — it checks the totals ROW against
    the rep rows; this checks the rep rows against the world outside the box.

    Boxes are matched to leaderboards the way `delta_formula_repair` does it (a
    fiber captain owns two of each, paired in tab order). A box no captainship
    claims, or one whose counts do not line up, is skipped rather than guessed
    at, and a rep missing from the leaderboard is reported with a blank cell ref.
    """
    from automations.org_sales_board import captainship as cap
    from automations.new_owners import cap_insert as ci

    CLOSED_COL = 4                        # col D: the week just frozen

    by_cap = {}
    for title, _prog in cap.discover_captainships(grid):
        try:
            boxes = cap.find_captainship_boxes(grid, title)
        except Exception:                 # noqa: BLE001 — a malformed block
            continue
        for _variant, anchor in boxes:
            if anchor.leaderboard:
                by_cap.setdefault(cap._cap_key(title), []).append(anchor)

    deltas = {}
    for t in find_delta_tables(grid):
        title = ci._delta_captain(grid, t["header_row"])
        if title:
            deltas.setdefault(cap._cap_key(title), []).append((t, title))

    bad: List[tuple] = []
    for key, anchors in by_cap.items():
        ds = deltas.get(key, [])
        if len(ds) != len(anchors):
            continue                      # unpaired: delta_formula_repair reports it
        for anchor, (t, title) in zip(anchors, ds):
            if not t["data_rows"] or not t["this_cols"]:
                continue
            lb = {n.strip().lower(): r for r, n in anchor.leaderboard}
            lw_cols = [c + 1 for c in sorted(t["this_cols"])]
            for r in t["data_rows"]:
                rep = _cell(grid, r - 1, 1)
                lrow = lb.get(rep.strip().lower())
                if lrow is None:
                    bad.append((title, rep, "", None, None))
                    continue
                week = sum(_num(_cell(grid, r - 1, c - 1)) or 0 for c in lw_cols)
                board = _num(_cell(grid, lrow - 1, CLOSED_COL - 1))
                if board is None:
                    continue
                if abs(week - board) >= 0.001:
                    bad.append((title, rep, f"{a1col(CLOSED_COL)}{lrow}",
                                week, board))
    return bad


def apply_per_rep_kl_freeze(ws, grid=None, dry_run: bool = False,
                            logfn=print) -> List[dict]:
    """Freeze every daily block's per-REP running total into its prior-week
    columns. NOT idempotent on its own (it shifts, it does not derive), so it
    relies on run_rollover's once-a-week leaderboard-label guard — the same
    guard the history shifts in 3b/3c depend on."""
    grid = ws.get_all_values() if grid is None else grid
    blocks = find_daily_kl_blocks(grid)
    updates = plan_per_rep_kl_freeze(ws, blocks)
    reps = sum(len(b["rows"]) for b in blocks)
    logfn(f"  per-rep prior-week columns: {len(blocks)} block(s), {reps} rep "
          f"row(s), {len(updates)} cell(s){' [dry-run]' if dry_run else ''}")
    if updates and not dry_run:
        ws.batch_update(updates, value_input_option="USER_ENTERED")
    return updates


def _num(s) -> Optional[float]:
    s = str(s).replace(",", "").replace("$", "").strip()
    if not s:
        return None
    try:
        return float(s)
    except ValueError:
        return None


def check_leaderboard_totals_front(grid: List[List[str]], data_rows: List[int],
                                   totals_row: int,
                                   frozen_col: int) -> Tuple[bool, str]:
    """Did the leaderboard's TOTALS row shift right along with its rep rows?

    `frozen_col` is the column the roll has just frozen — the FIRST static
    history column (col D on the Country and All Campaigns boards). Right after
    a correct roll it must hold, on the TOTALS row, exactly the sum of the rep
    rows above it: both were carried over from the same live col-C '=SUM'.

    ONLY that one column is checked. Deeper history legitimately disagrees with
    today's rep sums — roster churn drops departed reps from the leaderboard but
    not from the frozen weekly totals — so comparing the whole row would cry
    wolf every week. This is the tripwire for the defect where the TOTALS row is
    left out of the shift and its frozen history slides one column further
    behind every Tuesday ([[project_org-board-leaderboard-totals-row]])."""
    col = a1col(frozen_col)
    tot = _num(_cell(grid, totals_row - 1, frozen_col - 1))
    reps = [_num(_cell(grid, r - 1, frozen_col - 1)) for r in data_rows]
    rsum = sum(v for v in reps if v is not None)
    if tot is None:
        return False, (f"leaderboard TOTALS {col}{totals_row} is blank — the "
                       f"row did not take the frozen week (reps sum {rsum:g})")
    if abs(tot - rsum) > 0.5:
        return False, (f"leaderboard TOTALS {col}{totals_row} = {tot:g} but the "
                       f"rep rows in {col} sum to {rsum:g} — the TOTALS row did "
                       f"not shift with them, so its frozen history is now one "
                       f"column behind")
    return True, (f"leaderboard TOTALS {col}{totals_row} = {tot:g} = the rep "
                  f"rows' sum — the row shifted with them")


def find_org_history_tables(grid: List[List[str]]) -> List[dict]:
    """Find each 'X ORG - Current vs Prior Weeks' summary table that carries a
    STATIC 4-week history — Last Week / Prior Week / 2 Weeks Prior / 3 Weeks
    Prior — plus a 'Sales - This Week' row (CARLOS / COLTEN / BEN). RAF ORG is
    formula-driven (its 'Sales (Last Week)' is a live =SUM over the daily
    sections, with no static history rows), so it lacks these labels and is
    skipped. These four rows are the VAs' manual weekly shift-down that feeds
    the 4-Week AVG (=AVERAGE of the four); the Tuesday rollover replicates it.
    Returns dicts with each row's 1-based number + the column span (first
    weekday col .. Grand-Total col)."""
    tables = []
    for i, row in enumerate(grid):
        if not any("ORG - Current vs Prior" in (c or "") for c in row[:6]):
            continue
        hdr = i + 1
        rows, dayrow = {}, None
        for r in range(hdr, min(hdr + 15, len(grid) + 1)):
            lab = (_cell(grid, r - 1, 0) or _cell(grid, r - 1, 1)).strip().lower()
            if lab == "sales - this week":
                rows["this"] = r
            elif lab == "last week":
                rows["lw"] = r
            elif lab == "prior week":
                rows["pw"] = r
            elif lab == "2 weeks prior":
                rows["2wp"] = r
            elif lab == "3 weeks prior":
                rows["3wp"] = r
            if dayrow is None and sum(
                    1 for c in grid[r - 1]
                    if (c or "").strip().lower() in _ORG_WEEKDAYS) >= 4:
                dayrow = r
        if not all(k in rows for k in ("this", "lw", "pw", "2wp", "3wp")):
            continue
        if dayrow is None:
            continue
        daycols = [c + 1 for c, v in enumerate(grid[dayrow - 1])
                   if (v or "").strip().lower() in _ORG_WEEKDAYS]
        tables.append({"header_row": hdr, "c0": min(daycols),
                       "cN": max(daycols) + 1, **rows})   # cN = Grand-Total col
    return tables


def find_campaign_history_tables(grid: List[List[str]]) -> List[dict]:
    """Per-campaign Last/Prior/2wk/3wk history blocks — one under each daily
    section (Retail NL, ATT Fiber, Retail JE, ATT NDS, B2B, BOX, Frontier,
    Retail Internet). Each is four consecutive label rows ('Last Week' / 'Prior
    Week' / '2 Weeks Prior' / '3 Weeks Prior') sitting directly beneath the
    section's 'Totals' (=SUM current-week) row. Unlike the X-ORG blocks (seeded
    from a 'Sales - This Week' SUMIF, handled by find_org_history_tables), these
    seed Last Week from that 'Totals' row — so the returned dict's "this" key
    points at the Totals row and the SAME plan_org_history_rollover shifts them.

    The 'Totals' row is the signal that distinguishes a campaign block from an
    X-ORG block: a campaign block's first non-blank row above 'Last Week' is
    'Totals'; an X-ORG block's is a 'Sales (...)' row, so it's skipped here.
    Returns dicts shaped like find_org_history_tables (this/lw/pw/2wp/3wp +
    c0/cN). [No hardcoded rows — found by their col-A/B labels.]"""
    seq = ("last week", "prior week", "2 weeks prior", "3 weeks prior")
    out: List[dict] = []
    n = len(grid)
    for i in range(n):
        if (_cell(grid, i, 0) or _cell(grid, i, 1)).lower() != "last week":
            continue
        if i + 3 >= n or not all(
                (_cell(grid, i + k, 0) or _cell(grid, i + k, 1)).lower() == seq[k]
                for k in range(4)):
            continue
        # First NON-BLANK row above 'Last Week' must be the section 'Totals'
        # (=SUM). If it's a 'Sales (...)' row instead, this is an X-ORG block —
        # leave it to find_org_history_tables.
        tot = None
        for r in range(i - 1, max(i - 4, -1), -1):
            if not _cell(grid, r, 0) and not _cell(grid, r, 1):
                continue                       # blank spacer — keep scanning up
            if _cell(grid, r, 0).lower() in ("totals", "total"):
                tot = r
            break                              # first non-blank row decides
        if tot is None:
            continue
        # Value-column span = every column carrying a value across the Totals +
        # the 4 history rows (robust to a 0 that displays blank in one row). This
        # FULL span (incl. the frozen 'LAST WEEK'/'PREVIOUS WEEK' total columns)
        # is what plan_org_history_rollover shifts, so keep c0/cN wide.
        scan = [tot, i, i + 1, i + 2, i + 3]
        maxc = max(len(grid[r]) for r in scan)
        daycols = [c + 1 for c in range(2, maxc)
                   if any(_cell(grid, r, c) for r in scan)]
        if not daycols:
            continue
        # LIVE this-week span (Monday .. RUNNING-WEEK-TOTAL) for the go-live GATE:
        # the frozen 'LAST WEEK'S TOTALS' / 'PREVIOUS WEEK'S TOTALS' columns of the
        # Totals row are prior-week history — they roll on the two tabs at
        # different moments and would false-flag if gated (mirrors how
        # find_org_history_tables spans only Monday..Grand-Total). Found from the
        # weekday header row above 'Totals'; running-total col = Sunday + 1.
        dv0 = dvN = None
        # scan up to the campaign's own weekday header (the FIRST weekday row above
        # 'Totals' — the rep rows between carry no weekday labels); cap generously
        # so a big roster (header sits well above Totals) is still reached.
        for hr in range(tot - 1, max(tot - 45, -1), -1):
            wk = [c + 1 for c in range(len(grid[hr]))
                  if _cell(grid, hr, c).strip().lower() in _ORG_WEEKDAYS]
            if len(wk) >= 4:
                dv0, dvN = min(wk), max(wk) + 1        # +1 = RUNNING WEEK TOTAL
                break
        out.append({"this": tot + 1, "lw": i + 1, "pw": i + 2,
                    "2wp": i + 3, "3wp": i + 4,
                    "c0": min(daycols), "cN": max(daycols),
                    "day_c0": dv0 if dv0 is not None else min(daycols),
                    "day_cN": dvN if dvN is not None else max(daycols)})
    return out


# --------------------------------------------------------------------------
# History-row VISIBILITY on the daily sections
# --------------------------------------------------------------------------
# Each daily section keeps four history rows but the board only ever SHOWS
# 'Last Week'; 'Prior Week' / '2 Weeks Prior' / '3 Weeks Prior' are hidden. That
# is a DISPLAY convention, not a data one — the hidden rows still carry the
# weeks the roll shifts into them, and all 8 sections on the VA's own tab follow
# it.
#
# The rows are hidden by hand, so opening one to look at history and forgetting
# to re-hide it leaves that section a different SHAPE from the other seven:
# three pale rows carrying no section colour, right at the top of the posted
# board. Nothing else on the board notices, because every value is correct —
# Retail NL sat like that in the 2026-08-11 post until Eve spotted it ("unas
# celdas que se veían sin formato").
#
# Idempotent: one metadata read, and a write ONLY for a row actually out of
# line, so a clean board costs nothing. Scoped to the CAMPAIGN blocks — the
# 'X ORG - Current vs Prior Weeks' summaries carry the same four labels and are
# meant to stay visible.

_HIST_HIDDEN_LABELS = ("prior week", "2 weeks prior", "3 weeks prior")


def _section_of(grid, row: int) -> str:
    """Name of the daily section a row belongs to — the nearest header row above
    it carrying 'RUNNING WEEK TOTALS'."""
    for r in range(row - 1, max(row - 90, 0), -1):
        if any(_cell(grid, r - 1, c).strip().upper() == _J_HDR
               for c in range(len(grid[r - 1]))):
            return _cell(grid, r - 1, 0).strip() or _cell(grid, r - 1, 1).strip()
    return "?"


def _hidden_row_map(ws, last_row: int) -> dict:
    """{1-based row: hidden?} straight off the sheet's row metadata."""
    meta = ws.spreadsheet.fetch_sheet_metadata({
        "includeGridData": True,
        "ranges": [f"{ws.title}!A1:A{last_row}"],
        "fields": "sheets.data.rowMetadata(hiddenByUser)",
    })
    data = ((meta.get("sheets") or [{}])[0].get("data") or [{}])[0]
    rm = data.get("rowMetadata") or []
    return {i + 1: bool((rm[i] or {}).get("hiddenByUser")) for i in range(len(rm))}


def find_history_row_visibility_drift(ws, grid) -> List[Tuple[int, str, str]]:
    """[(row, label, section)] for every daily-section history row that the
    board's convention says should be hidden and that is currently showing."""
    tables = find_campaign_history_tables(grid)
    if not tables:
        return []
    wanted = {}
    for t in tables:
        for key, lab in (("pw", "Prior Week"), ("2wp", "2 Weeks Prior"),
                         ("3wp", "3 Weeks Prior")):
            wanted[t[key]] = lab
    hidden = _hidden_row_map(ws, max(wanted))
    return [(row, lab, _section_of(grid, row))
            for row, lab in sorted(wanted.items()) if not hidden.get(row)]


def apply_history_row_visibility(ws, grid=None, dry_run: bool = False,
                                 logfn=print) -> List[Tuple[int, str, str]]:
    """Re-hide any daily-section history row that drifted back into view."""
    grid = ws.get_all_values() if grid is None else grid
    try:
        drift = find_history_row_visibility_drift(ws, grid)
    except Exception as e:  # noqa: BLE001 — cosmetic; never abort a good roll
        logfn(f"  ⚠ history-row visibility check skipped ({type(e).__name__}: "
              f"{str(e)[:70]})")
        return []
    if not drift:
        logfn("  history rows: all 'Prior Week'/'2 Weeks'/'3 Weeks' hidden ✓")
        return []
    for row, lab, sec in drift:
        logfn(f"      re-hiding row {row} '{lab}' ({sec}) — it was showing")
    if not dry_run:
        ws.spreadsheet.batch_update({"requests": [
            {"updateDimensionProperties": {
                "range": {"sheetId": ws.id, "dimension": "ROWS",
                          "startIndex": row - 1, "endIndex": row},
                "properties": {"hiddenByUser": True},
                "fields": "hiddenByUser"}}
            for row, _lab, _sec in drift]})
    logfn(f"  history rows: re-hid {len(drift)} row(s)"
          f"{' [dry-run]' if dry_run else ''}")
    return drift


def plan_org_history_rollover(ws, table: dict):
    """Shift the static 4-week history DOWN one row, seeding Last Week from the
    just-finished week's 'Sales - This Week' (read as VALUES before the daily
    area is cleared): Last Week ← this week, Prior Week ← Last Week, 2 Weeks
    Prior ← Prior Week, 3 Weeks Prior ← 2 Weeks Prior. Every source is read
    BEFORE any write, so the cascade can't corrupt. All written as static
    values (Grand-Total column included — it's static, not a formula). Read-only
    until applied."""
    c0, cN = table["c0"], table["cN"]

    def span(r):
        return f"{a1col(c0)}{r}:{a1col(cN)}{r}"

    src = [table["this"], table["lw"], table["pw"], table["2wp"]]
    dst = [table["lw"], table["pw"], table["2wp"], table["3wp"]]
    got = ws.batch_get([span(r) for r in src],
                       value_render_option="UNFORMATTED_VALUE")
    updates = []
    for d, block in zip(dst, got):
        vals = list(block[0]) if block else []
        if vals:
            updates.append({"range": span(d), "values": [vals]})
    return updates


# --------------------------------------------------------------------------
# Per-captainship Product-Summary WE-stack week-log (insert-at-top, grows down)
# --------------------------------------------------------------------------
# Unlike the daily-section history blocks (fixed 4 rows 'Last Week'…'3 Weeks
# Prior', value-shift, drops the 5th — see find_campaign_history_tables), each
# captainship's Product Summary keeps a FULL dated week-log: a 'Totals' row
# (live =SUM of the captain's daily chart) sitting directly above a stack of
# 'WE m.d' rows, newest first, growing DOWN. The Tuesday rollover INSERTS the
# just-finished week as a new row at the TOP (static values) and re-anchors the
# two summary formulas ('Sales (Last Week)' = top row, 'Sales (4 Week AVG)' =
# top 4 rows) so they keep tracking the top after the shift — a raw insert makes
# Google auto-adjust them the WRONG way (they'd follow the OLD top down and drop
# the new week), so the re-anchor is mandatory. Eve 2026-06-30.

_WEEKDAYS_LOWER = {"monday", "tuesday", "wednesday", "thursday", "friday",
                   "saturday", "sunday"}
_WE_ROW_RE = re.compile(r"^WE\s+\d", re.IGNORECASE)


def we_label_short(week_ending: dt.date) -> str:
    """'WE M.D' (NON-zero-padded) matching the captainship week-log rows
    ('WE 6.21'), distinct from we_label()'s zero-padded leaderboard form
    ('WE 06.21')."""
    return f"WE {week_ending.month}.{week_ending.day}"


def _captain_span(grid: List[List[str]], title: str):
    """(start_row, end_row) 1-based of a captain's block, bounded by the NEXT
    different captain's '… CAPTAIN(SHIP) TEAM' title (col B). Used to scope a
    preview to one captainship."""
    pat = re.compile(r"\bcaptain(?:ship)?\s+team\b")
    tl = title.strip().lower()
    n = len(grid)
    start = next((i for i in range(n)
                  if tl in _cell(grid, i, 1).lower()
                  and pat.search(_cell(grid, i, 1).lower())), None)
    if start is None:
        return None
    end = n
    for i in range(start + 1, n):
        b = _cell(grid, i, 1).lower()
        m = pat.search(b)
        if m and b[:m.start()].strip() and tl not in b[:m.start()]:
            end = i
            break
    return (start + 1, end)


def find_captainship_product_summaries(grid: List[List[str]]) -> List[dict]:
    """Every captainship Product-Summary WE-stack block, anchored by label:
      • a 'Totals' row (col A) DIRECTLY above a 'WE …' history row (col A) — the
        signal that separates a captainship week-log from the daily-section
        history blocks (those carry literal 'Last Week' text under Totals);
      • the weekly day columns (Monday..Sunday) + the Grand-Total column to
        their right, read from the daily chart's weekday header above Totals;
      • the two summary rows 'Sales (Last Week)' / 'Sales ( 4 Week AVG)' (col B)
        above Totals, whose per-day cells reference the stack top.
    Returns dicts {totals_row, top_row, day_cols, gt_col, last_week_row,
    avg_row} (all 1-based). [No hardcoded rows.]"""
    out: List[dict] = []
    n = len(grid)
    for i in range(n):
        if _cell(grid, i, 0).lower() not in ("totals", "total"):
            continue
        if i + 1 >= n or not _WE_ROW_RE.match(_cell(grid, i + 1, 0)):
            continue
        # weekday header = nearest weekday-name row ABOVE Totals. Scan up to the
        # previous block boundary (its leaderboard 'TOTALS' row) with NO fixed
        # cap — big teams (15+ reps) push the daily header well above Totals, so
        # a tight window silently dropped RAF/CARLOS/COLTEN (Eve 2026-06-30).
        dayrow = None
        for r in range(i - 1, -1, -1):
            if _cell(grid, r, 0).lower() in ("totals", "total"):
                break                            # previous block's totals — stop
            if sum(1 for c in grid[r]
                   if (c or "").strip().lower() in _WEEKDAYS_LOWER) >= 4:
                dayrow = r
                break
        if dayrow is None:
            continue
        day_cols = [c + 1 for c in range(len(grid[dayrow]))
                    if (grid[dayrow][c] or "").strip().lower() in _WEEKDAYS_LOWER]
        gt_col = max(day_cols) + 1               # Grand-Total col (after Sunday)
        # summary rows above Totals (col B), found by label. The summary block
        # sits above the leaderboard, so it can be ~40 rows up for big teams —
        # scan generously, but STOP at a 'WE …' row (that means we've crossed up
        # into the PREVIOUS box's week-log, so THIS box has no summary rows and
        # we must not borrow the other box's). [No fixed offset.]
        lw_row = avg_row = None
        for r in range(i - 1, max(i - 120, -1), -1):
            if _WE_ROW_RE.match(_cell(grid, r, 0)):
                break
            b = _cell(grid, r, 1).lower().replace(" ", "")
            if b == "sales(lastweek)":
                lw_row = r + 1
            elif b == "sales(4weekavg)":
                avg_row = r + 1
            if lw_row and avg_row:
                break
        out.append({"totals_row": i + 1, "top_row": i + 2,
                    "day_cols": day_cols, "gt_col": gt_col,
                    "last_week_row": lw_row, "avg_row": avg_row})
    return out


def _captain_for_row(grid: List[List[str]], row1: int) -> str:
    """Captain name owning a given 1-based row — the nearest '… CAPTAIN(SHIP)
    TEAM' title (col B) above it. For readable per-block logging."""
    pat = re.compile(r"\bcaptain(?:ship)?\s+team\b")
    for r in range(row1 - 1, -1, -1):
        b = _cell(grid, r, 1)
        m = pat.search(b.lower())
        if m and b[:m.start()].strip():
            return b[:m.start()].strip()
    return "?"


def we_row_format_requests(sheet_id: int, top_row: int,
                           last_col: int) -> List[dict]:
    """Make a just-INSERTED WE history row look like the settled rows under it.

    An insertDimension / insert_row carries neither the `A:B` merge every WE row
    in a stack uses nor, reliably, the data-cell borders — `inherit_from_before=
    False` takes the row after, and the borders still land partial. Measured on
    'WE 8.30' the morning after the 2026-09-01 roll: C..I carried LR where every
    settled row below had TBLR, and on the All Campaigns tab the new row sat
    unmerged under eight merged ones. Eve: "que el historico semanal de la fila
    se combine la celda y se vea como los demas, y que haya bordes en el
    desglose diario".

    Two requests, in this order:
      • merge A{top}:B{top} — the caller must have JUST created the row, so the
        merge cannot collide with an existing one (a repeat merge ERRORS; the
        whole-board repair in rollover_format checks first for that reason);
      • PASTE_FORMAT from row top+1 across A..last_col — the settled week
        directly below is the only honest template for borders/fill/alignment.

    Shared by every board that grows a WE stack: the ORG board and the All
    Campaigns board (both via _roll_one_product_summary) and the Country Sales
    Board (its own insert_row). `last_col` is 1-based and INCLUSIVE, and differs
    per board — the ORG stacks end at their Grand-Total column, Country's carry
    two more (LAST WEEK'S / PREVIOUS WEEK'S TOTALS) — so each caller passes its
    own, found by label. [[feedback_no_hardcoded_columns]]"""
    return [
        {"mergeCells": {"range": {
            "sheetId": sheet_id,
            "startRowIndex": top_row - 1, "endRowIndex": top_row,
            "startColumnIndex": 0, "endColumnIndex": 2},
            "mergeType": "MERGE_ALL"}},
        {"copyPaste": {
            "source": {"sheetId": sheet_id,
                       "startRowIndex": top_row, "endRowIndex": top_row + 1,
                       "startColumnIndex": 0, "endColumnIndex": last_col},
            "destination": {"sheetId": sheet_id,
                            "startRowIndex": top_row - 1, "endRowIndex": top_row,
                            "startColumnIndex": 0, "endColumnIndex": last_col},
            "pasteType": "PASTE_FORMAT", "pasteOrientation": "NORMAL"}},
    ]


def _roll_one_product_summary(ws, b: dict, label: str) -> dict:
    """Apply ONE WE-stack insert + re-anchor using b's CURRENT (freshly-read)
    row numbers. Caller must pass row numbers read AFTER any prior insert."""
    top, tot = b["top_row"], b["totals_row"]
    c0, gtc = min(b["day_cols"]), b["gt_col"]
    # freeze the Totals values (read just before the insert, off the live =SUM)
    tot_vals = (ws.get(f"{a1col(c0)}{tot}:{a1col(gtc)}{tot}",
                       value_render_option="UNFORMATTED_VALUE") or [[]])[0]
    # 1) structural insert of ONE blank row at the stack top
    ws.spreadsheet.batch_update({"requests": [{"insertDimension": {
        "range": {"sheetId": ws.id, "dimension": "ROWS",
                  "startIndex": top - 1, "endIndex": top},
        "inheritFromBefore": False}}]})           # inherit history-row formatting
    # 2) new WE row: label in col A, frozen day+grand-total values in C..gt
    updates = [
        {"range": f"A{top}", "values": [[label]]},
        {"range": f"{a1col(c0)}{top}:{a1col(gtc)}{top}", "values": [list(tot_vals)]},
    ]
    # 3) re-anchor the two summary formulas to the (new) top window. The insert
    #    pushed the old top from `top` to `top+1`; the freshly inserted row now
    #    occupies `top`, so the original references (=X$top, AVERAGE(X$top:
    #    X$top+3)) are exactly right — Google auto-rewrote them off the top, so
    #    we set them back. (J/Grand-Total of these rows is a self-sum owned by
    #    elapsed_totals.py — left untouched.)
    for col in b["day_cols"]:
        X = a1col(col)
        if b["last_week_row"]:
            updates.append({"range": f"{X}{b['last_week_row']}",
                            "values": [[f"={X}${top}"]]})
        if b["avg_row"]:
            updates.append({"range": f"{X}{b['avg_row']}",
                            "values": [[f"=AVERAGE({X}${top}:{X}${top + 3})"]]})
    ws.batch_update(updates, value_input_option="USER_ENTERED")
    # 4) LOOK like the rows below it — the merge and the borders the insert
    #    dropped. Runs for the ORG board AND the All Campaigns board, which
    #    reuses this engine (all_campaigns_board.rollover step 4/6).
    #    rollover_format.plan_we_stack_requests still repairs stacks rolled
    #    before this existed; re-applying it is a no-op.
    ws.spreadsheet.batch_update(
        {"requests": we_row_format_requests(ws.id, top, gtc)})
    return {**b, "label": label, "frozen": list(tot_vals)}


def apply_product_summary_rollover(ws, today=None, dry_run: bool = False,
                                   only_title: str | None = None,
                                   logfn=print) -> List[dict]:
    """Insert the just-closed week at the TOP of each captainship Product-Summary
    WE-stack (newest-first, full history kept) and re-anchor the two summary
    formulas to the fixed top window. MUST run BEFORE the daily clear (the Totals
    row is a live =SUM whose value has to be frozen first).

    A real row insert SHIFTS every row below it, so processing block N would
    invalidate stale row numbers for blocks N+1… . We therefore RE-READ the grid
    and RE-FIND every block BY LABEL after each insert, and pick the next block
    whose top WE row is not yet this week's label — never carrying fixed row
    numbers across an insert. Progress (and idempotency, within and across runs)
    is tracked by the label itself: a rolled block's top now reads `label`, so
    it's skipped next pass; the loop ends when every in-scope block carries this
    week's WE row. `only_title` scopes to ONE captainship (preview)."""
    import datetime as _dt
    today = today or _dt.date.today()
    just_closed = new_week_ending(today) - dt.timedelta(days=7)
    label = we_label_short(just_closed)
    logfn(f"  product-summary week-log — freeze {label!r} (just-closed Sunday "
          f"{just_closed.isoformat()}; today {today:%a} {today.isoformat()}; "
          f"dry_run={dry_run})")

    def _scope(grid):
        span = _captain_span(grid, only_title) if only_title else None
        if only_title and span is None:
            return None, None
        blocks = find_captainship_product_summaries(grid)
        if span:
            blocks = [b for b in blocks if span[0] <= b["totals_row"] <= span[1]]
        return blocks, span

    # DRY-RUN: one read, list every block + what WOULD be frozen (no insert, so
    # the by-label loop can't make progress — iterate once instead).
    if dry_run:
        grid = ws.get_all_values()
        blocks, span = _scope(grid)
        if blocks is None:
            logfn(f"  ⚠ captain title {only_title!r} not found — nothing to do")
            return []
        results = []
        for b in blocks:
            cap = _captain_for_row(grid, b["totals_row"])
            cur = _cell(grid, b["top_row"] - 1, 0)
            c0, gtc = min(b["day_cols"]), b["gt_col"]
            if cur == label:
                logfn(f"    [{cap}] rows {b['totals_row']}/{b['top_row']}: "
                      f"top already {label!r} — would skip")
                results.append({**b, "captain": cap, "label": label, "skipped": True})
                continue
            tv = (ws.get(f"{a1col(c0)}{b['totals_row']}:{a1col(gtc)}{b['totals_row']}",
                         value_render_option="UNFORMATTED_VALUE") or [[]])[0]
            logfn(f"    [{cap}] rows {b['totals_row']}/{b['top_row']}: would insert "
                  f"{label!r} = {list(tv)} (was top {cur!r}); summary rows "
                  f"LW={b['last_week_row']} AVG={b['avg_row']}")
            results.append({**b, "captain": cap, "label": label, "frozen": list(tv),
                            "prev_top_label": cur, "skipped": False})
        return results

    # LIVE: re-read + re-find by label after every insert.
    results: List[dict] = []
    guard = 0
    while True:
        guard += 1
        if guard > 200:            # backstop; never expected to trip
            raise RuntimeError("product-summary rollover did not converge")
        grid = ws.get_all_values()
        blocks, span = _scope(grid)
        if blocks is None:
            logfn(f"  ⚠ captain title {only_title!r} not found — nothing to do")
            break
        target = next((b for b in blocks
                       if _cell(grid, b["top_row"] - 1, 0) != label), None)
        if target is None:
            break                  # every in-scope block carries this week's WE
        cap = _captain_for_row(grid, target["totals_row"])
        prev = _cell(grid, target["top_row"] - 1, 0)
        info = _roll_one_product_summary(ws, target, label)
        info["captain"] = cap
        info["prev_top_label"] = prev
        results.append(info)
        logfn(f"    [{cap}] rows {target['totals_row']}/{target['top_row']}: "
              f"inserted {label!r} = {info['frozen']} (was top {prev!r}); "
              f"re-anchored LW→row {target['top_row']}, "
              f"AVG→{target['top_row']}:{target['top_row'] + 3}")
    logfn(f"  product-summary week-log: {len(results)} block(s) rolled to {label!r}")
    return results
