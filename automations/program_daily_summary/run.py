#!/usr/bin/env python3
"""Country Campaign Board — daily fill + Tuesday rollover.

  python -m automations.program_daily_summary.run --dry-run
  python -m automations.program_daily_summary.run --enable-rollover
  python -m automations.program_daily_summary.run --no-tableau      # Credico only
  python -m automations.program_daily_summary.run --today 2026-11-24 --dry-run
  python -m automations.program_daily_summary.run --enable-rollover --post  # daily

Each run: gather COUNTRY per-day totals for every campaign (this week AND last
week, so a Tuesday roll freezes the closing week with its final Sunday), then
board.run (roll if due, then fill), then board.verify — a campaign with nothing
for yesterday exits 1 so the orchestrator flags it (Country Sales Board rule).

Sources:
  Fios / Frontier  credico_pdf  — mail PDFs, land ~9:30am CT (sales thru yesterday)
  ATT Fiber        Tableau D2D1-PAGERV4 'Summary Product by Day' Grand Total
                   row (this week) + 'Sales By ICD (ATT) (V2) (LW2)' summed
                   over all owners (last week — Tuesdays only, for the roll)
  ATT NDS / B2B    same workbooks/worksheets as the ORG Sales Board, BASE view
                   (country), NDS = WIRELESS like the board

Raf 2026-11-29 (Loom 'Clarifying Fiber Count and Active Reps'):
  ATT Fiber '- fiber only'  the NEW INTERNET row of that same pull (no extra
                   download: its Grand Total row IS the ATT Fiber row).
  Active Reps      reps with at least one sale this week, the country total:
                   Fiber  D2D1-PAGERV4 'ICD Summary - ATT (V2)' Rep Count
                   B2B    D2D1-PAGERV3 'ICD Summary - ATT (V2) (TW) (3)' Rep Count
                   NDS    NDSDailyTracker 'TT-LineN/P Detail' Rep Count
                   Fios / Frontier  Credico PDF totals row 'Scoring HC' (the
                   PDFs the run already reads — no extra fetch)
Tableau downloads per run: 6 (Tuesday 7) — 3 of them are the rep counts.
"""
from __future__ import annotations

import argparse
import csv
import datetime as dt
import io
import re
import sys
import tempfile
from pathlib import Path
from typing import Dict, Optional

try:
    sys.stdout.reconfigure(encoding="utf-8")
except Exception:  # noqa: BLE001 — Windows console
    pass

from automations.program_daily_summary import board, credico_pdf
from automations.program_daily_summary import layout as L

OUT = Path(__file__).resolve().parents[2] / "output" / "program_daily_summary"

_TB = "https://us-east-1.online.tableau.com/#/site/sci/views/"
FIBER_VIEW = _TB + "ATTTRACKER2_1-D2D/D2D1-PAGERV4"
FIBER_BYDAY_SHEET = "Summary Product by Day"
FIBER_PRODUCT = "NEW INTERNET"          # 'fiber only' (Raf: "how many fibers")
REP_SHEETS = {
    # campaign -> (view, worksheet). Each one's 'This Week' = the board's week
    # (on a Monday both still show the week that just closed).
    "ATT Fiber": (FIBER_VIEW, "ICD Summary - ATT (V2)"),
    "B2B": (_TB + "ATTTRACKER-B2B/D2D1-PAGERV3", "ICD Summary - ATT (V2) (TW) (3)"),
    "ATT NDS": (_TB + "NDS-SNRES-ATT-OOFWorkbook/NDSDailyTracker",
                "TT-LineN/P Detail"),
}
_DAYHDR = re.compile(r"^(Mon|Tue|Wed|Thu|Fri|Sat|Sun) \((\d{1,2})-(\d{1,2})\)$")
_MD = re.compile(r"(\d{1,2})/(\d{1,2})")


def _read_rows(path: Path) -> list:
    """A Tableau crosstab (UTF-16 TSV, sometimes UTF-8 CSV) as row lists."""
    raw = Path(path).read_bytes()
    text = ""
    for enc in ("utf-16", "utf-8-sig", "latin-1"):
        try:
            text = raw.decode(enc)
            break
        except UnicodeDecodeError:
            continue
    delim = "\t" if text.count("\t") > text.count(",") else ","
    return list(csv.reader(io.StringIO(text), delimiter=delim))


def _int(s) -> Optional[int]:
    s = str(s or "").strip().replace(",", "")
    try:
        return int(float(s))
    except ValueError:
        return None


def _md_date(mo: int, d: int, today: dt.date) -> dt.date:
    """m/d with no year -> the date nearest `today` (a Dec/Jan week)."""
    out = dt.date(today.year, mo, d)
    return out.replace(year=today.year - 1) if out > today + dt.timedelta(days=7) else out


def parse_product_by_day(rows: list, today: dt.date,
                         product: str = FIBER_PRODUCT) -> Dict[dt.date, int]:
    """{date: units} for one product row of 'Summary Product by Day'
    (header 'Mon (11-23)' .. 'Sun (11-29)'). A blank cell = no number (not 0)."""
    for i, r in enumerate(rows):
        cols = {}
        for j, c in enumerate(r):
            m = _DAYHDR.match((c or "").strip())
            if m:
                cols[j] = _md_date(int(m.group(2)), int(m.group(3)), today)
        if not cols:
            continue
        for r2 in rows[i + 1:]:
            if r2 and r2[0].strip().upper() == product:
                out = {}
                for j, d in cols.items():
                    n = _int(r2[j]) if j < len(r2) else None
                    if n is not None:
                        out[d] = n
                return out
        return {}
    return {}


def parse_rep_total(rows: list) -> Optional[int]:
    """The 'Rep Count' of the crosstab's Grand Total / Total row."""
    for i, r in enumerate(rows):
        hdr = [c.strip() for c in r]
        if "Rep Count" not in hdr:
            continue
        col = hdr.index("Rep Count")
        for r2 in rows[i + 1:]:
            if r2 and r2[0].strip().lower() in ("grand total", "total") \
                    and col < len(r2):
                return _int(r2[col])
        return None
    return None


def parse_viewing_monday(rows: list, today: dt.date) -> Optional[dt.date]:
    """NDS 'TT-LineN/P Detail': the Monday of the week its 'Currently Viewing'
    column ('11/23 - 11/28') covers."""
    for i, r in enumerate(rows):
        hdr = [c.strip() for c in r]
        if "Currently Viewing" not in hdr:
            continue
        col = hdr.index("Currently Viewing")
        for r2 in rows[i + 1:]:
            m = _MD.search(r2[col] if col < len(r2) else "")
            if m:
                return board.week_monday(
                    _md_date(int(m.group(1)), int(m.group(2)), today))
        return None
    return None


def _pull_rows(page, name: str, view: str, sheet: str) -> list:
    from automations.shared.tableau_patchright import download_crosstab_patchright
    path = OUT / f"country_campaign_{name}.csv"
    download_crosstab_patchright(f"{view}?:refresh=yes", sheet, path,
                                 page=page, verbose=False)
    return _read_rows(path)


def fiber_this_week(page, today: dt.date, logfn=print):
    """(all units, fiber only) — {date: n} each — from ONE pull of
    D2D1-PAGERV4 'Summary Product by Day'. Its Grand Total row equals the
    'Sales By ICD (ATT) (V2)' sheet summed over every owner (the board's ATT
    Fiber row until 2026-11-29: Mon..Sat 11/23-11/28 identical, 6 of 6), and
    its NEW INTERNET row is the fiber-only count."""
    rows = _pull_rows(page, "fiber_byday", FIBER_VIEW, FIBER_BYDAY_SHEET)
    all_units = parse_product_by_day(rows, today, product="GRAND TOTAL")
    fiber_only = parse_product_by_day(rows, today)
    logfn("  ATT Fiber this week: " + ", ".join(
        f"{d:%a %m/%d}={all_units[d]}-{fiber_only.get(d, '?')}"
        for d in sorted(all_units)))
    return all_units, fiber_only


def rep_counts(page, today: dt.date, fiber_week: Optional[dt.date] = None,
               logfn=print) -> dict:
    """{campaign: {week Monday: country Rep Count}} for the AT&T campaigns,
    one pull each (no sheet the run already downloads carries a rep count).
    The week comes from the data where the sheet shows it (NDS 'Currently
    Viewing', Fiber's by-day pull); B2B's has no dates, so it is the week
    holding yesterday — what every ATT 'This Week' sheet shows (measured,
    org_active_headcount.pull._monday_run). One failing pull leaves that
    campaign's cell as it is, never the run."""
    out = {}
    for camp, (view, sheet) in REP_SHEETS.items():
        try:
            rows = _pull_rows(page, f"reps_{camp.lower().replace(' ', '_')}",
                              view, sheet)
            n = parse_rep_total(rows)
            if camp == "ATT NDS":
                wk = parse_viewing_monday(rows, today)
            elif camp == "ATT Fiber" and fiber_week:
                wk = fiber_week            # same view, same 'This Week'
            else:
                wk = board.target_monday(today)
            if n is None or wk is None:
                logfn(f"  Active Reps {camp}: no total/week in {sheet!r} — skipped")
                continue
            out[camp] = {wk: n}
            logfn(f"  Active Reps {camp}: {n} (week of {wk})")
        except Exception as e:  # noqa: BLE001
            logfn(f"  Active Reps {camp} FAILED: {type(e).__name__}: {str(e)[:200]}")
    return out


def credico_reps(reps_by_we: dict) -> dict:
    """{program: {week ending Sat: n}} -> {program: {board Monday: n}}. A
    Credico week is Sun..Sat; the board's Mon..Sun shares its Mon..Sat."""
    return {prog: {we - dt.timedelta(days=5): n for we, n in weeks.items()}
            for prog, weeks in reps_by_we.items() if weeks}


def _sum_owners(parsed) -> dict:
    """{owner: {'Total': {date: n}}} -> {date: country total}."""
    out = {}
    for m in parsed.values():
        for days in m.values():
            for d, n in days.items():
                out[d] = out.get(d, 0) + int(n or 0)
    return out


def _country_specs():
    """NDS + B2B = the SAME workbooks/worksheets the ORG Sales Board reads
    (Eve 2026-11-20), but the BASE view instead of the board's saved custom
    view — those are scoped to our org/captainship ('LuissCaptainship',
    'Thisweekandlast'), the base view carries every owner in the country."""
    import dataclasses
    from automations.org_sales_board import section_pull as sp
    nds = dataclasses.replace(
        sp.NDS_SPEC,
        view_url=sp._BASE + "NDS-SNRES-ATT-OOFWorkbook/ProductSalesSummaryRep",
        total_label="", include_products=("WIRELESS",),   # = the board's metric
        out_name="country_campaign_nds.csv")
    b2b = dataclasses.replace(
        sp.B2B_SPEC,
        view_url=sp._BASE + "ATTTRACKER-B2B/D2D1-PAGERV3",
        out_name="country_campaign_b2b.csv")
    return {"ATT NDS": nds, "B2B": b2b}


def tableau_days(today: dt.date, logfn=print, last_week: bool = False,
                 extras: Optional[dict] = None) -> dict:
    """{campaign: {date: n}} for the AT&T campaigns. Fiber reads this week
    (+ last week on Tuesdays); NDS/B2B read the reporting week only (see
    below). `extras`, if given, gets {'fiber': fiber-only by day, 'reps':
    rep_counts()} from the same browser session."""
    import dataclasses
    from automations.shared.tableau_patchright import tableau_session
    from automations.country_sales_board import pull as fiber
    from automations.org_sales_board import section_pull as sp
    got = {}
    fiber_only = {}
    with tableau_session(verbose=False) as page:
        days = {}
        # LAST week only matters to the Tuesday roll (it freezes the closing
        # week with its final Sunday) and to --backfill-last-week; any other
        # day it is a week already frozen, so it is not pulled (Megan
        # 2026-11-29: as few pulls as possible).
        if last_week or today.weekday() == 1:
            try:
                days.update(_sum_owners(fiber.pull_icd_days(
                    page, OUT, last_week=True, logfn=logfn)))
            except fiber.NoDataYet as e:
                logfn(f"  ATT Fiber LW: {e}")
            except Exception as e:  # noqa: BLE001 — a Tableau load flake on
                # one pull must not sink the other campaigns (2026-11-20: a
                # toolbar timeout here killed the whole run)
                logfn(f"  ATT Fiber LW FAILED: {type(e).__name__}: {str(e)[:200]}")
        # THIS week: ONE pull carries both numbers the row shows.
        try:
            all_units, fiber_only = fiber_this_week(page, today, logfn)
            days.update(all_units)
        except Exception as e:  # noqa: BLE001
            msg = str(e)
            if "Couldn't find" in msg and FIBER_BYDAY_SHEET in msg:
                logfn(f"  ATT Fiber this week: {FIBER_BYDAY_SHEET!r} not offered "
                      f"— Tableau hides an empty sheet, so no sales yet")
            else:
                logfn(f"  ATT Fiber this week FAILED: {type(e).__name__}: "
                      f"{msg[:200]}")
        if days:
            got["ATT Fiber"] = days
        for camp, spec in _country_specs().items():
            days = {}
            # ONE pull, pinned to the REPORTING week (Tuesday-rolling): on a
            # Monday that is the closing week, so Sunday lands before Tuesday's
            # roll freezes it. A last-week pin on these BASE views renders the
            # worksheet empty (Tableau drops it from the Crosstab dialog —
            # verified on Lucy 1 2026-11-20), so there is no second pull.
            for back in (0,):
                when = today - dt.timedelta(days=back)
                s = dataclasses.replace(
                    spec, out_name=spec.out_name.replace(".csv", f"_{back}.csv"))
                try:
                    path = sp.pull_section_byday(s, OUT, page, logfn=logfn,
                                                 today=when)
                    parsed = sp.parse_byday(s, path, when)
                except Exception as e:  # noqa: BLE001 — one campaign never sinks the rest
                    logfn(f"  {camp} ({'LW' if back else 'this week'}) "
                          f"FAILED: {type(e).__name__}: {str(e)[:200]}")
                    continue
                owners = len(parsed)
                d = _sum_owners(parsed)
                logfn(f"  {camp} {'LW' if back else 'this week'}: {owners} "
                      f"owners, " + ", ".join(f"{k:%a %m/%d}={v}"
                                               for k, v in sorted(d.items())))
                days.update(d)
            if days:
                got[camp] = days
        if last_week:
            for camp, d in _last_week_att(page, today, logfn).items():
                got.setdefault(camp, {}).update(
                    {k: v for k, v in d.items() if k not in got.get(camp, {})})
        if extras is not None:
            extras["fiber"] = {d: n for d, n in fiber_only.items() if d < today}
            wk = board.week_monday(min(fiber_only)) if fiber_only else None
            extras["reps"] = rep_counts(page, today, wk, logfn)
    for camp, d in got.items():
        logfn(f"  {camp}: " + ", ".join(f"{k:%m/%d}={v}" for k, v in sorted(d.items())))
    return got


MIN_COUNTRY_OWNERS = 40     # this week's base NDS view: 50 owners (2026-11-20)


def _last_week_att(page, today: dt.date, logfn=print) -> dict:
    """LAST week for NDS + B2B, for --backfill-last-week (found by the probe,
    Lucy 1 2026-11-20):
      B2B  base D2D1-PAGERV3, sheet 'Sales By ICD (ATT) (V2) (LW2)' — same
           metric as this week (WE 11/15 Grand Total 6,024).
      NDS  the ORG board's 'Thisweekandlast' view, WIRELESS rows, the week
           picked off its date row — same metric as this week. Used only if it
           carries the whole country (>= MIN_COUNTRY_OWNERS owners): the
           tracker's 'TT-LineN/P2 (LW)' counts Air too, so mixing it in would
           make the vs-prior % lie by ~4%.
    """
    import dataclasses
    from automations.org_sales_board import section_pull as sp
    lw_day = today - dt.timedelta(days=7)
    specs = {
        "B2B": dataclasses.replace(
            sp.B2B_SPEC, view_url=sp._BASE + "ATTTRACKER-B2B/D2D1-PAGERV3",
            crosstab_sheet="Sales By ICD (ATT) (V2) (LW2)", week_pin=False,
            out_name="country_campaign_b2b_lw.csv"),
        "ATT NDS": dataclasses.replace(
            sp.NDS_BOARD_SPEC, out_name="country_campaign_nds_twl.csv"),
    }
    out = {}
    for camp, spec in specs.items():
        try:
            path = sp.pull_section_byday(spec, OUT, page, logfn=logfn, today=lw_day)
            parsed = sp.parse_byday(spec, path, lw_day)
        except Exception as e:  # noqa: BLE001 — a backfill never sinks the run
            logfn(f"  {camp} LW FAILED: {type(e).__name__}: {str(e)[:200]}")
            continue
        d = _sum_owners(parsed)
        logfn(f"  {camp} LW: {len(parsed)} owners, "
              + ", ".join(f"{k:%a %m/%d}={v}" for k, v in sorted(d.items())))
        if camp == "ATT NDS" and len(parsed) < MIN_COUNTRY_OWNERS:
            logfn(f"  {camp} LW: only {len(parsed)} owners — that view is "
                  f"org-scoped, not country; NOT used")
            continue
        out[camp] = d
    return out


def catch_up(today: dt.date, logfn=print) -> int:
    """Eve 2026-11-21: when the 11am image went out with 'Pending update: X',
    send the complete one as soon as X's mail lands. Runs a few times in the
    afternoon (schedule: program_daily_summary_catchup_*). Exit 0 in every
    'nothing to do yet' case, so a late mail never paints the card red."""
    from automations.program_daily_summary import post
    pending = post.pending_in_thread(today)
    if not pending:
        logfn("catch-up: nothing pending today (image was complete, or the "
              "UPDATED one is already in the thread)")
        return 0
    logfn(f"catch-up: today's image went out without {pending} — re-checking")
    data = {}
    with tempfile.TemporaryDirectory() as tmp:
        for prog, days in credico_pdf.country_days(tmp).items():
            if days:
                data[prog] = days
    if any(c not in data for c in pending):     # an AT&T row is the one missing
        OUT.mkdir(parents=True, exist_ok=True)
        data.update(tableau_days(today))
    monday = board.run(data, today=today, dry_run=False, enable_rollover=False)
    still = [c for c in board.verify(board._tab(), monday, today) if c in pending]
    if still:
        logfn(f"catch-up: still waiting on {still} — next pass tries again")
        return 0
    logfn(f"catch-up: {pending} in now — posting the complete image")
    return 0 if post.post(today, dry_run=False, filled=pending) else 1


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--enable-rollover", action="store_true")
    ap.add_argument("--no-tableau", action="store_true",
                    help="skip the AT&T pulls (no Tableau session here)")
    ap.add_argument("--no-verify", action="store_true")
    ap.add_argument("--today", help="YYYY-MM-DD, for testing")
    ap.add_argument("--backfill-last-week", action="store_true",
                    help="also add LAST week to the history for every campaign "
                         "whose full week came back and isn't stored yet")
    ap.add_argument("--post", action="store_true",
                    help="after a clean verify, send the top table to the "
                         "trackers thread + Raf DM (post.py)")
    ap.add_argument("--catch-up", action="store_true",
                    help="afternoon pass: if today's image went out with a "
                         "'Pending update', refill and post the complete one "
                         "once the missing mail is in; otherwise do nothing")
    args = ap.parse_args()
    today = dt.date.fromisoformat(args.today) if args.today else dt.date.today()
    if args.catch_up:
        return catch_up(today)

    data = {}
    with tempfile.TemporaryDirectory() as tmp:
        cdays, creps = credico_pdf.country_data(tmp)
        for prog, days in cdays.items():
            if days:
                data[prog] = days
            else:
                print(f"  {prog}: no scorecard PDF in the last days")
    reps = credico_reps(creps)
    extras = {}
    if not args.no_tableau:
        OUT.mkdir(parents=True, exist_ok=True)
        data.update(tableau_days(today, last_week=args.backfill_last_week,
                                 extras=extras))
        reps.update(extras.get("reps") or {})

    monday = board.run(data, today=today, dry_run=args.dry_run,
                       enable_rollover=args.enable_rollover,
                       fiber=extras.get("fiber"), reps=reps)
    if args.backfill_last_week:
        board.backfill_week(monday - dt.timedelta(days=7), data,
                            dry_run=args.dry_run)
    if args.dry_run or args.no_verify:
        return 0
    expected = [c for c in L.CAMPAIGNS
                if c in data or not args.no_tableau]
    missing = [c for c in board.verify(board._tab(), monday, today)
               if c in expected]
    if missing and not args.post:
        print(f"VERIFY FAILED: nothing for yesterday on the board for {missing}")
        return 1
    if missing:
        # The readiness gate already waited for the mails up to its time cap.
        # Past it, Raf still gets the board, with the missing campaign(s)
        # named on the image + caption (Eve 2026-11-21).
        print(f"VERIFY: nothing for yesterday for {missing} — posting anyway "
              f"with a 'Pending update' note")
    else:
        print("verify OK")
    if args.post:
        from automations.program_daily_summary import post
        if not post.post(today, dry_run=False, missing=missing):
            print("POST: not every target got the image (see above)")
            return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
