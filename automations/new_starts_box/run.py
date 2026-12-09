# -*- coding: utf-8 -*-
"""Fill the Sales Board's 'New Starts/Raf' box -- Trainers, Location, Team.

WEDNESDAY, IN THE 4AM BATCH, at order 5.5 -- immediately before
alphalete_production (6), which renders the board and posts the production
screenshots to #alphalete-sales. That post goes out ONCE a morning, so the box
has to be finished before it, not after (Eve 2026-09-09).

WHAT THAT COSTS, said plainly: all three sources are typed by hand. The
classroom lands Monday and the line up is built Tuesday night, so at 4am they
are normally complete -- but a row typed later that morning is simply left
blank and nothing retries it. The fix is a hand re-run, which is free because
this only ever fills empty cells:  lucy rerun new_starts_box

The classroom starts Monday, the line up settles Tuesday night, and Wednesday
morning the box is a list of names with three empty columns next to it. This
fills them:

    Trainers  <- 'Line Up WE <m>.<d>', the blue 'Is Training / New Start Name'
                 box. Copied VERBATIM, '(Wk 3)' and all, because that is what
                 the box has always carried and what the sweep reads back out
                 of it.
    Location  <- 'D2D OBCL <m>.<d>' (the classroom Monday) on the recruiting
                 book: first name + last name -> 'Location'.
    Team      <- the TRAINER's team, off this tab's own roster. "New start will
                 always be on the same team as their trainer" (Eve).

Checked against the 31 rows a person had filled by hand on WE 9.13: all 31
trainers and 26 of 31 locations matched exactly. The five that differed were
the SOURCE being right -- 'Seagoville' typed as 'Seagonville', 'Little Elm' as
'Litte Elm', two people left blank, and one row carrying the city of the
person above them.

    python -m automations.new_starts_box.run                 # this week
    python -m automations.new_starts_box.run --dry-run       # print, write nothing
    python -m automations.new_starts_box.run --overwrite     # refresh filled cells
    python -m automations.new_starts_box.run --tab "Sales Board WE 9.13 SANDBOX"
    python -m automations.new_starts_box.run --day 2026-09-09

Re-running is safe: cells that already agree are left alone, and cells a person
filled by hand are never replaced unless --overwrite says so.

DON'T --overwrite IN THE AFTERNOON. 'Line Up WE <m>.<d>' is a LIVE document --
row 1 names the day it is currently showing -- and it is rewritten while people
work. On the afternoon of 2026-09-09 a pair was deleted out of the 'Is
Training' / 'New Start Name' columns and those two shifted UP while the extra
trainee columns beside them did NOT, so every third-trainee cell was one row
out of line with the trainer it belonged to. An --overwrite run then read that
as two real reassignments and wrote them. The guard below now refuses that
case; the 4am pass was never exposed to it, because filling blanks cannot move
anybody.
"""
from __future__ import annotations

import argparse
import datetime as dt
import sys

from automations.new_starts_box import box as X
from automations.new_starts_box import config as C
from automations.new_starts_box import fill as F
from automations.new_starts_box import sources as S


def _box_fixes(book, title: str) -> None:
    """Eve 2026-12-09: a new start written on a row where last week's
    terminated person was crossed out shows up crossed out too. Take that
    strike off (and add a typed Location missing from the dropdown) right
    after the fill -- sales_board_fixer/box_fixes.py. What needs Eve goes to
    her by DM. Never fails the fill."""
    from automations.shared import live_effects
    if live_effects.driven_by_a_test():
        return
    try:
        from automations.sales_board_fixer import box_fixes
        eve = box_fixes.do_tab(book, title, True)
    except Exception as e:  # noqa: BLE001
        print("  box strikethrough / Location check skipped: %s" % type(e).__name__)
        return
    if eve:
        try:
            from automations.sales_board_fixer import run as SBF
            SBF._warn_unsure({}, eve, True)
        except Exception as e:  # noqa: BLE001
            print("  DM to Eve failed: %s" % type(e).__name__)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(
        description="Fill Trainers / Location / Team on the Sales Board's "
                    "New Starts box.")
    ap.add_argument("--day", help="YYYY-MM-DD; defaults to today. Picks the "
                                  "week's board, line up and OBCL tabs.")
    ap.add_argument("--tab", help="write to this board tab instead of the "
                                  "week's (used for the sandbox copy).")
    ap.add_argument("--dry-run", action="store_true",
                    help="print every cell it would write and write nothing.")
    ap.add_argument("--overwrite", action="store_true",
                    help="replace cells that already hold a different value.")
    ap.add_argument("--campaign-only", action="store_true",
                    help="write ONLY the Campaign column (the Tuesday pass, "
                         "Eve 2026-12-04: the line up may still be half "
                         "built, and a trainer written then is never fixed).")
    args = ap.parse_args(argv)

    day = (dt.date.fromisoformat(args.day) if args.day else dt.date.today())

    from automations.recruiting_report.fill import _client
    gc = _client()
    book = gc.open_by_key(C.SPREADSHEET_ID)

    title = args.tab or C.board_tab(day)
    ws = S.open_tab(book, title, "this week's sales board")
    grid = ws.get_all_values()

    try:
        trainer_pairs, tnotes = S.trainers(book, day)
    except RuntimeError as e:
        if not args.campaign_only:
            raise
        trainer_pairs, tnotes = [], ["line up not read (%s) -- not needed "
                                     "for Campaign" % e]
    location_pairs, campaign_pairs, lnotes = S.intake(gc, day)
    fallback = F.prior_week_teams(book, day)

    updates, notes, counts = F.plan(
        grid, day, trainer_pairs, location_pairs,
        fallback_teams=fallback, overwrite=args.overwrite,
        campaign_pairs=campaign_pairs)
    if args.campaign_only:
        _h, bcols = X.find_box(grid)
        ccols = ({X.a1(1, bcols[C.BOX_CAMPAIGN_LABEL])[:-1]}
                 if C.BOX_CAMPAIGN_LABEL in bcols else set())
        updates = [u for u in updates
                   if u["range"].rstrip("0123456789") in ccols]
    el_paso = F.el_paso_plan(grid)
    if el_paso:
        notes.append("El Paso box: %d Campaign cells -> %s"
                     % (len(el_paso), C.EL_PASO_CAMPAIGN))
        updates += el_paso

    print("New Starts box on %r (%s)" % (ws.title, day.isoformat()))
    for n in tnotes + lnotes:
        print("  source: %s" % n)
    if fallback:
        print("  source: last week's box has %d trainer/team pairs as a "
              "fallback" % len(fallback))
    hrow, cols = X.find_box(grid)
    print("  box header row %d: %s" % (hrow, ", ".join(
        "%s=%s" % (lab, X.a1(hrow, cols[lab])[:-len(str(hrow))])
        for lab in (C.BOX_TRAINER_LABEL, C.BOX_LOCATION_LABEL,
                    C.BOX_TEAM_LABEL, C.BOX_CAMPAIGN_LABEL) if lab in cols)))
    for n in notes:
        print("  - %s" % n)
    print("  %d people | %d cells to fill, %d to replace, %d already right, "
          "%d left blank" % (counts["people"], counts["filled"],
                             counts["replaced"], counts["kept"],
                             counts["blank"]))

    # THE HALF-EDITED LINE UP GUARD (2026-09-09). --overwrite is the only mode
    # that can move a trainer somebody already wrote, so it is the only mode
    # that can be wrong in a way nobody sees. It refuses when the line up has
    # LOST a person the box already has a trainer for: that never happens on a
    # settled tab, and it is exactly what a tab being rewritten looks like.
    # Fill-blanks mode is left alone on purpose -- it cannot reassign anybody,
    # so a half-written source there just means fewer cells filled.
    refuse = bool(args.overwrite and counts["orphans"])
    if refuse:
        print("  %s: %d people in the box have a trainer written but match "
              "nobody in %r, so that tab is mid-edit and the rest of it can't "
              "be trusted either. Run again once it settles, or drop "
              "--overwrite to just fill the blanks."
              % ("WOULD REFUSE TO OVERWRITE" if args.dry_run
                 else "REFUSING TO OVERWRITE",
                 counts["orphans"], C.lineup_tab(day)))

    if args.dry_run:
        for u in updates:
            print("  DRY %s = %r" % (u["range"], u["values"][0][0]))
        print("  dry run -- nothing written")
        return 0

    if refuse:
        print("  nothing written")
        # 2, not the repo's usual 75: a hold code would read as FAILED in the
        # Hub, and only a HAND run can reach this line -- the 4am pass never
        # passes --overwrite. [[project_exit-75-hold-fires-the-failed-alert]]
        return 2

    wrote = F.apply(ws, updates)
    print("  wrote %d cells to %r" % (wrote, ws.title))
    _box_fixes(book, ws.title)
    # Wrote what it could, but a source wasn't there or the box had nobody in
    # it -- say which in ONE line (it lands in the alert's log tail) and exit 1
    # so the week reads as not done. `lucy rerun new_starts_box` once fixed.
    missing = [n for n in tnotes + lnotes if n.startswith("MISSING:")]
    # A WEEK WITH NO NEW STARTS IS NOT A FAILURE (Megan 2026-10-20). The week
    # of 10/12 had no classroom (the team was in Cancun), so there was no
    # 'D2D OBCL 10.12' tab and nobody in the box -- and the run failed, opening
    # a ticket that sat open a week. No OBCL tab AND an empty box is simply a
    # quiet week. A missing tab with people in the box still fails.
    obcl_missing = any("D2D OBCL" in n or "OBCL" in n for n in missing)
    if not counts["people"] and obcl_missing:
        print("  no new starts this week (no OBCL tab, nobody in the box) -- "
              "nothing to fill")
        return 0
    if args.campaign_only:
        # Tuesday: an empty box just means nobody typed the names yet, and the
        # OBCL / line up are Wednesday's business -- never a failure.
        return 0
    if not counts["people"]:
        missing.append("MISSING: the New Starts box on %r has no classroom "
                       "names yet" % ws.title)
    if missing:
        print("NOT DONE -- " + "; ".join(m[len("MISSING: "):] for m in missing)
              + ". Fill it in, then: lucy rerun new_starts_box")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
