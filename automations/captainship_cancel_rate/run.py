"""Captainship Cancel Rate — daily fill of the 5 ATT Fiber captains' tabs.

WHAT IT FILLS
  Workbook: "Captainship Metrics Report - Cancel Rate"
  Tabs:     Cancel Rate - Wayne / Starr / Chan / Tony / Sahil (ATT Fiber)
  Sections: CANCEL RATE 0-30 DAYS  and  CANCEL RATE 30-60 DAYS
  Rows:     Captainship Avg + one row per ICD owner
  Column:   today's — inserted at B, history shifts right

WHERE THE NUMBERS COME FROM (full path — see pull.py for the detail)
  Tableau -> ATT TRACKER 2_1 - D2D -> view "Metrics"
          -> worksheet "Metrics Call Last week data (Internet)"
          -> rows grouped by "Captain's Bonus Teams", read at ICD-owner level
             (the export's 'Rep Name' column is optional — see pull.py)
  0-30  : column "0-30 day New Internet cancel rate"           (verbatim)
  30-60 : column "30-60 day New Internet activation rate", INVERTED
          (100% - activation), because the workbook has no 30-60 cancel column.

Writes to the LIVE workbook by default. --sandbox retargets the whole run at
a duplicate of it for practice; --dry-run writes nothing at all.

  python -m automations.captainship_cancel_rate.run                # live
  python -m automations.captainship_cancel_rate.run --sandbox      # practice
  python -m automations.captainship_cancel_rate.run --dry-run
  python -m automations.captainship_cancel_rate.run --only wayne
  python -m automations.captainship_cancel_rate.run --skip-download
  python -m automations.captainship_cancel_rate.run --force-insert
"""
from __future__ import annotations

import argparse
import datetime as dt
import sys
import tempfile
from pathlib import Path
from zoneinfo import ZoneInfo

from automations.shared.tableau_patchright import tableau_session
from automations.captainship_cancel_rate import captains as C, fill, pull

REPORT_ID = "captainship-cancel-rate"
CSV_NAME = "captainship_cancel_rate.csv"
# Texas company — the report date is always Central, never the box's clock.
TZ = ZoneInfo("America/Chicago")


def _today(arg: str | None) -> dt.date:
    if arg:
        return dt.date.fromisoformat(arg)
    return dt.datetime.now(TZ).date()


def _fill_one(cap, parsed: dict, today: dt.date, args) -> dict:
    """Fill one captain's tab. Returns a per-captain result dict."""
    label = f"{cap.team} -> {cap.tab}"
    print(f"\n--- {label} ---")
    data = pull.for_team(parsed, cap.team)
    if not data.get("reps") and not data.get("avg"):
        raise RuntimeError(
            f"No rows for Captain's Bonus Teams == {cap.team!r} in the Metrics "
            f"crosstab (teams present: {', '.join(parsed.get('teams_seen', []))}). "
            f"The team was renamed or dropped from the view's filter.")

    print(f"  Tableau: {len(data['reps'])} ICD owner(s); "
          f"avg 0-30 {data['avg'].get(pull.P_030, '-')}, "
          f"30-60 {data['avg'].get(pull.P_3060, '-')}")

    ws = fill.open_ws(cap.tab, sandbox=args.sandbox)
    sections = fill.find_sections(ws)
    if len(sections) != len(fill.SECTION_LABELS):
        raise RuntimeError(
            f"Expected {len(fill.SECTION_LABELS)} sections on '{cap.tab}', found "
            f"{sorted(sections)}. The col-A section labels changed.")
    for period, sect in sections.items():
        print(f"    {period:>5}: header row {sect['header_row']}, "
              f"{len(sect['rep_rows'])} ICD row(s)")

    fill.ensure_columns(ws, dry_run=args.dry_run, logfn=print)

    already = fill.today_already_filled(ws, sections, today)
    if already and not args.force_insert:
        print(f"  '{fill._date_label(today)}' already in B — skipping the column "
              f"insert (idempotent). Values still refresh from today's pull.")
    else:
        fill.insert_col_at_b(ws, sections, dry_run=args.dry_run, logfn=print)

    # Who this tab already carried, BEFORE the insert updates `sections` in
    # place. A rep gaining their FIRST 30-60 row while their 0-30 row is weeks
    # old is a maturing cohort, not a new rep — see captain_watch.observe_added.
    roster_before = {n for s in sections.values() for n in s["rep_rows"]}

    added = fill.insert_missing_reps(ws, sections, data,
                                     dry_run=args.dry_run, logfn=print)
    for period, names in added.items():
        print(f"  + {period}: added {len(names)} ICD row(s): {names}")
    if not added:
        print("  (no new ICD rows to add)")

    # A rep who is new to this captainship gets ONE heads-up in
    # #revision-emails, from whichever report sees them first — the log tab
    # keeps the other four quiet. Advisory: the rows are already in.
    # [[project_new_owners]]
    try:
        from automations.new_owners import captain_watch as _cw
        _cw.observe_added(added, captain=cap.slug,
                          source="Captainship Cancel Rate",
                          known=roster_before,
                          dry_run=args.dry_run)
    except Exception as _e:  # noqa: BLE001 — never break the fill on a notice
        print(f"  (new-rep notice skipped: {type(_e).__name__}: {str(_e)[:60]})")

    print(f"  Write {fill._date_label(today)}...")
    summary = fill.write_today(ws, sections, today, data,
                               dry_run=args.dry_run, logfn=print)
    if not args.dry_run:
        # An owner added today sits on a row with no borders (Eve 2026-12-23).
        from automations.shared import box_borders
        box_borders.tidy_safe(ws, logfn=print)

    # An owner MISSING FROM THE PULL who has recent history stopped filling —
    # a dropped view filter or a rename past the alias. Never a silent pass.
    #
    # An owner Tableau HAS but has no number for is a different animal: the rate
    # is undefined (0 sales in the window), the cell now says "No Data", and
    # there is nothing to chase. write_today separates the two, so only the
    # genuinely-absent ones reach this guard (Megan 2026-08-15) — which is what
    # stops Melik El Jaiez, present in the view all along, from being reported
    # as a drop every morning.
    history = ({} if args.dry_run
               else fill.recent_history(ws, sections))
    went_dark: dict = {}
    expected_blank: dict = {}
    no_data_all: dict = {}
    for period, s in summary.items():
        if s.get("no_data"):
            no_data_all[period] = list(s["no_data"])
        dark = [n for n in s["blank"]
                if history.get(period, {}).get(fill._norm(n))]
        # A known wind-down going blank is EXPECTED, not a dropped filter —
        # note it, but never fail the report on it (see C.INACTIVE_ICDS).
        # Off the captainship or terminated counts too (Megan 2026-12-31).
        winding = [n for n in dark if C.blank_is_expected(n, cap.slug)]
        dark = [n for n in dark if n not in winding]
        if winding:
            expected_blank[period] = sorted(winding)
        if dark:
            went_dark[period] = sorted(dark)
        extra = ""
        if s["unmatched"]:
            extra += f", {len(s['unmatched'])} not on the tab: {s['unmatched']}"
        if s.get("no_data"):
            extra += f", {len(s['no_data'])} '{fill.NO_DATA}'"
        if s["blank"]:
            extra += f", {len(s['blank'])} blank"
        print(f"    {period:>5}: avg {s['avg'] or '-'}, {s['filled']} filled{extra}")
    for period, names in no_data_all.items():
        print(f"  · {period}: Tableau has no number for {', '.join(names)} — "
              f"the rate is undefined (no sales in that window), so the cell "
              f"says '{fill.NO_DATA}'. Nothing to chase.")
    for period, names in expected_blank.items():
        print(f"  · {period}: blank as expected (winding down, row kept for the "
              f"history): {', '.join(names)}")
    for period, names in went_dark.items():
        # This one IS worth a look: the owner has dropped out of the pull
        # entirely while their recent history is still on the tab.
        print(f"  · {period}: not in today's pull at all (had recent data): "
              f"{', '.join(names)} — check the Captain's Bonus Teams filter or "
              f"an alias if it repeats.")

    return {"summary": summary, "added": added, "went_dark": went_dark,
            "no_data": no_data_all}


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="captainship_cancel_rate")
    ap.add_argument("--date", default=None, help="Override today (YYYY-MM-DD).")
    ap.add_argument("--sandbox", action="store_true",
                    help="Practice run: write to the SANDBOX duplicate instead "
                         "of the live workbook.")
    # Accepted and ignored — the live workbook is now the default, but saved
    # rerun commands and older scheduler configs still pass --real.
    ap.add_argument("--real", action="store_true", help=argparse.SUPPRESS)
    ap.add_argument("--dry-run", action="store_true",
                    help="Print what would happen; write nothing.")
    ap.add_argument("--skip-download", action="store_true",
                    help="Reuse the cached Metrics crosstab in the temp dir.")
    ap.add_argument("--force-insert", action="store_true",
                    help="Insert a new column even if today's label is in B.")
    ap.add_argument("--only", choices=C.SLUGS, default=None,
                    help="Run one captain only.")
    args = ap.parse_args(argv)

    today = _today(args.date)
    selected = [c for c in C.CAPTAINS if args.only is None or c.slug == args.only]
    target = C.sheet_id(args.sandbox)

    mode = "DRY-RUN" if args.dry_run else ("SANDBOX" if args.sandbox else "LIVE")
    print(f"=== Captainship Cancel Rate — {today.isoformat()} ({mode}) ===")
    print(f"Workbook: https://docs.google.com/spreadsheets/d/{target}/edit")
    print(f"Captains: {[c.slug for c in selected]}")

    # --- Phase 1: one Tableau session, one crosstab, all 5 captains ---
    csv_path = Path(tempfile.gettempdir()) / CSV_NAME
    if args.skip_download:
        if not csv_path.exists():
            print(f"  ⚠ --skip-download set but no cached CSV at {csv_path}")
            return 1
        print(f"\nPhase 1: cached crosstab {csv_path}")
    else:
        print("\nPhase 1: Tableau — Metrics crosstab "
              f"('{pull.METRICS_SHEET}')...")
        with tableau_session(verbose=False) as page:
            csv_path = pull.fetch(csv_path, page=page, verbose=False)
        print(f"  ✓ {csv_path}")

    parsed = pull.parse(csv_path)
    shape = parsed.get("shape", "?")
    print(f"  Crosstab shape: {shape} "
          f"('Rep Name' is optional — both shapes give owner-level rows)")
    print(f"  Teams in the crosstab: {', '.join(parsed['teams_seen'])}")

    # Both shapes parse, but they are NOT equally correct. Only the collapsed
    # (owner-level) export gives an honest 30-60 rate — expanding restricts the
    # rows to reps with current-week data while 30-60 is a 30-60-days-ago
    # cohort, so reps who sold then and not now fall out of the owner subtotal
    # (pull.py's docstring has the measured drift). 0-30 is unaffected. That
    # would fill silently-wrong numbers with no crash, so say so LOUDLY.
    shape_warning = None
    if shape == "rep-expanded":
        shape_warning = (
            "The Metrics crosstab came back REP-EXPANDED. 0-30 is fine, but "
            "the 30-60 rates are computed over a partial cohort and read a few "
            "tenths (up to several points on low-volume ICDs) off the truth. "
            "This report wants the COLLAPSED owner-level export — check that "
            "pull.METRICS_URL still points at the plain view with no saved "
            "rep-expanded custom view attached.")
        print(f"\n  ⚠ {shape_warning}\n")

    # --- Phase 2: fill each captain's tab ---
    print("\nPhase 2: fill the captain tabs")
    failed: list = []
    went_dark_all: dict = {}
    filled_tabs: list = []
    unmatched_all: dict = {}
    # One readable line per owner who didn't fill — "Melik El Jaiez (Tony's
    # team, 0-30)". The ALERT names these, not the tab, because the reader's
    # question is "which owner?" and a bare tab title makes a fine run look like
    # a broken tab (Megan 2026-08-15).
    dark_rows: list = []          # (tab, owner, that line)
    for cap in selected:
        try:
            res = _fill_one(cap, parsed, today, args)
        except Exception as e:  # noqa: BLE001 — one bad tab must not kill the rest
            print(f"  ⚠ {cap.tab}: FAILED — {type(e).__name__}: "
                  f"{str(e).splitlines()[0][:200]}")
            failed.append(cap.slug)
            continue
        filled_tabs.append(cap.tab)
        if res["went_dark"]:
            went_dark_all[cap.tab] = res["went_dark"]
            for period in sorted(res["went_dark"]):
                for name in res["went_dark"][period]:
                    dark_rows.append((
                        cap.tab, name,
                        f"{name} ({cap.slug.title()}'s team, {period})"))
        um = sorted({n for s in res["summary"].values() for n in s["unmatched"]})
        if um:
            unmatched_all[cap.tab] = um

    # The volume beside each name on the mail's 0-30 picture (Dylan 2026-12-29).
    from automations.captainship_cancel_rate import sales_log
    sales_log.write_safe(parsed, [c.team for c in selected], today,
                         sandbox=args.sandbox, dry_run=args.dry_run)

    for tab, names in unmatched_all.items():
        print(f"\n  ℹ {tab}: Tableau has ICD(s) with no row on the tab — a row "
              f"was appended for each: {', '.join(names)}")

    # Sahil's tab is also copied to Raf's "Sahils Cancels" sheet (Megan
    # 2026-12-17). Only from the live workbook. A copy that fails counts as
    # that captain failing: the shared sheet is behind, and `--only <slug>`
    # refills (same-day idempotent) and copies again.
    from automations.shared import tab_mirror
    for tab in tab_mirror.after_fill(target, filled_tabs, dry_run=args.dry_run):
        failed.append(next(c.slug for c in selected if c.tab == tab))

    # A blank owner is posted once, when it means something -- not every morning
    # (Megan 2026-12-31, dark_watch). The blank itself is always printed above.
    post = None
    if not args.dry_run and not args.sandbox and args.only is None:
        try:
            from automations.captainship_cancel_rate import dark_watch
            post = dark_watch.worth_a_post(
                went_dark_all, today,
                unread=tuple(c.tab for c in selected if c.slug in failed))
        except Exception as e:  # noqa: BLE001 -- unsure = say it
            print(f"  (blank-owner check skipped: {type(e).__name__}: "
                  f"{str(e)[:120]})")
    if post is not None:
        quiet = [i for t, n, i in dark_rows if (t, n) not in post]
        if quiet:
            print(f"\n  · blank today, not posted (one or two owners post "
                  f"once, on day 3): {', '.join(quiet)}")
        dark_rows = [d for d in dark_rows if (d[0], d[1]) in post]
        went_dark_all = {
            t: {p: [n for n in ns if (t, n) in post] for p, ns in per.items()
                if any((t, n) in post for n in ns)}
            for t, per in went_dark_all.items()
            if any((t, n) in post for ns in per.values() for n in ns)}
    dark_items = [i for _, _, i in dark_rows]

    # --- Manifest (Hub 'Retry failed only' + failure-help callout) ---
    if not args.dry_run and args.only is None:
        _write_manifest(failed, went_dark_all, args, shape_warning,
                        dark_items=dark_items, filled_tabs=filled_tabs)

    # Owners on pause: say so if they start selling again. Never breaks the fill.
    if not args.dry_run and not args.sandbox and args.only is None:
        try:
            from automations.captainship_cancel_rate import paused_watch
            paused_watch.check(today)
        except Exception as e:  # noqa: BLE001
            print(f"  (paused-owner check skipped: {type(e).__name__}: "
                  f"{str(e)[:120]})")

    # EXIT-CODE CONTRACT (Megan 2026-08-15 — same class as owners_metrics_churn
    # e568bf9 and vantura_board_audit 8fa4e2e). The day-orchestrator reads ANY
    # non-zero exit as a hard FAILED page and fires the immediate failure email,
    # short-circuiting the graceful manifest -> reconcile -> INCOMPLETE path. So
    # non-zero is reserved for a GENUINE crash — a Tableau pull that RAISED, a
    # sheet write that blew up, the missing-column case (9cced82). An ICD that
    # merely STOPPED FILLING on an otherwise-complete run is a data-quality
    # FINDING (fill-but-flag): every tab filled, one owner is just absent from
    # the view. That exits 0 and surfaces as a SOFT INCOMPLETE through the
    # run-manifest (ok=False + remediation, written above), which
    # verify:manifest reads at the checkpoint. The MANIFEST — not the exit code
    # — is what keeps a data-missing run from reading as a green DONE
    # (Megan 2026-06-08).
    if failed:
        # A tab whose fill RAISED = a genuine Tableau/sheet exception (caught so
        # the other tabs still fill). NEVER say "done" when data is missing.
        print(f"\n=== run INCOMPLETE — NOT marking complete. "
              f"{len(selected) - len(failed)}/{len(selected)} tabs filled; "
              f"MISSING: {failed} ===")
        return 1   # genuine crash → hard FAILED page (a human is needed now)
    if went_dark_all:
        # Says INCOMPLETE (never "done") so the Hub's success markers can't
        # trip on a run with a blank — but reads as the minor FYI it is.
        print(f"\n=== ran fine, INCOMPLETE — all {len(selected)} tabs filled; "
              f"{len(dark_items)} ICD(s) with no value today: "
              f"{', '.join(dark_items)} ===")
        print("  Not a failure and nothing to re-run: a blank is correct when "
              "an owner has no sales left in that window. Recorded as a soft "
              "INCOMPLETE via the run-manifest.")
        return 0   # finding, not a crash → soft INCOMPLETE via manifest, no page
    print("\n=== done ===")
    return 0


def _write_manifest(failed: list, went_dark_all: dict, args,
                    shape_warning: str | None = None,
                    dark_items: list = (), filled_tabs: list = ()) -> None:
    try:
        from automations.shared import run_manifest as _rm
    except Exception:
        return
    dark_note = None
    if went_dark_all:
        bits = [f"{tab} — " + ", ".join(sorted({n for ns in per.values() for n in ns}))
                for tab, per in went_dark_all.items()]
        dark_note = ("ICD(s) stopped filling (recent history, nothing today): "
                     + "; ".join(bits))
    dark_items = list(dark_items)
    n_dark = len(dark_items)
    icd_s = "" if n_dark == 1 else "s"
    try:
        if failed:
            _rm.write_manifest(
                REPORT_ID, failed=list(failed),
                retry_args=(["--only", failed[0]] if len(failed) == 1 else [])
                           + (["--sandbox"] if args.sandbox else []),
                kind="report",
                note=f"{len(failed)} captain tab(s) failed: {failed}."
                     + (f" ⚠ {dark_note}" if dark_note else ""),
                remediation=_rm.make_remediation(
                    reason=f"The Cancel Rate fill failed for: {', '.join(failed)}.",
                    fix="Usually a flaky Tableau load (a re-run often clears it) "
                        "or a renamed team / column in the Metrics view. If the "
                        "log says a column is missing, the view changed — update "
                        "automations/captainship_cancel_rate/pull.py.",
                    link=pull.METRICS_URL,
                    message="The Captainship Cancel Rate report couldn't fill "
                            f"these captain tabs today: {', '.join(failed)}. "
                            "Can someone check the Metrics view is loading?"))
        elif dark_items:
            # LOW-KEY BY DESIGN (Megan 2026-08-15: "the alert on Melik just
            # needs to say his is the only one not filled so we know that's not
            # a big deal / fail"). The run did its whole job; the only news is
            # WHICH owner has no number. So:
            #   - `failed` names the OWNERS, not the tabs — kind 'unfilled_icd'
            #     puts them straight in the channel headline, so the reader
            #     never has to open the thread to know who it is.
            #   - `succeeded` names every tab that filled, which is what makes
            #     outcome() read PARTIAL (orange) instead of failed (red).
            #   - no retry_args: there is nothing a re-run fixes.
            # A blank here is usually CORRECT — an owner with no sales left in
            # the rolling window has no rate to compute, and no data != 0%. So
            # the remediation leads with "usually nothing to do" instead of the
            # old "almost always a Tableau-side change", which sent people
            # hunting a filter that was never broken (Melik El Jaiez, 8/15: his
            # 30-60 row filled the same minute his 0-30 went blank).
            _rm.write_manifest(
                REPORT_ID, failed=dark_items, succeeded=list(filled_tabs),
                retry_args=[], kind="unfilled_icd",
                note=f"Every captain tab filled. {n_dark} ICD{icd_s} had recent "
                     f"history but no value today — usually just no sales left "
                     f"in that window, not a break.",
                remediation=_rm.make_remediation(
                    reason=f"The run filled every captain tab. {n_dark} "
                           f"ICD{icd_s} didn't fill: {', '.join(dark_items)}.",
                    fix="Usually nothing. An owner with no sales left inside "
                        "that window has no rate to compute, so a blank is the "
                        "correct answer (no data is not 0%). Only if the SAME "
                        "ICD stays blank for several days: check they're still "
                        "on the Captain's Bonus Teams filter in the Metrics "
                        "view, or add an alias if they were renamed (via "
                        "automations.focus_office_att.aliases.save_alias). "
                        "A re-run won't change either way.",
                    link=pull.METRICS_URL,
                    message="FYI, nothing broken — the Cancel Rate report ran "
                            "and filled every captain tab. The only ICD"
                            f"{icd_s} without a number today: "
                            f"{', '.join(dark_items)}. Can someone confirm "
                            "they're still selling on that program?"))
        elif shape_warning:
            # Tabs all filled, so this is not a failure — but the 30-60 numbers
            # are off and a re-run can't fix it (the view's shape is the
            # problem, not a flaky load). Flag it; don't mark clean.
            _rm.write_manifest(
                REPORT_ID, failed=[], retry_args=[], kind="report",
                note="⚠ 30-60 rates may be slightly off — " + shape_warning,
                remediation=_rm.make_remediation(
                    reason="Every captain tab filled, but the Metrics crosstab "
                           "came back rep-expanded: " + shape_warning,
                    fix="Re-running will NOT fix this — the Tableau view's row "
                        "depth is the problem. Open the Metrics view, make sure "
                        "no rep-expanded custom view is applied (the rep '+' "
                        "above the ICD name is collapsed), then re-run. 0-30 is "
                        "unaffected either way.",
                    link=pull.METRICS_URL,
                    message="Heads up — the Cancel Rate report filled every "
                            "captain tab, but the Tableau view came back "
                            "rep-expanded, so today's 30-60 numbers are a bit "
                            "off. 0-30 is fine. Can someone check the view?"))
        else:
            _rm.mark_clean(REPORT_ID, kind="report")
    except Exception:
        pass


if __name__ == "__main__":
    sys.exit(main())
