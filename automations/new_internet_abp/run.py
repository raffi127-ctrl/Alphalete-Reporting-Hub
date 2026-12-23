"""New Internet ABP% — daily run (Raf's Local Office).

Pulls the ABP crosstab from the ALLEXP custom view (ATT TRACKER 2.1 -
D2D → Metrics tab; all-owners, This Week, rep-rows expanded — see
pull.VIEW_URL and [[reference_abp_allexp_view]]), self-filters to the
office owner, fills the 'Local Office - New Internet ABP%' tab, then
renders a multi-week PNG and posts it into today's 7am Metrics thread in
#alphalete-sales (💳 reaction on the parent).

  python -m automations.new_internet_abp.run                # today, live
  python -m automations.new_internet_abp.run --dry-run      # no writes / no post
  python -m automations.new_internet_abp.run --skip-download
  python -m automations.new_internet_abp.run --skip-slack   # sheet-only
"""
from __future__ import annotations

import argparse
import os
import datetime as dt
import sys
import tempfile
from pathlib import Path

from automations.new_internet_abp import pull, fill, render

try:
    sys.stdout.reconfigure(encoding="utf-8")
except Exception:
    pass


def proven_zero(counts) -> bool:
    """Every rep in the view shows a New Internet Count of 0 -- the data itself
    says nobody has sold new internet this week, so a blank ABP % is the true
    answer (Salik, Wed 10/21: 8 reps, count 0 each, checked by Megan). Needs at
    least one real 0; a view of blanks proves nothing."""
    vals = list((counts or {}).values())
    return (bool(vals) and all(v in (0, None) for v in vals)
            and any(v == 0 for v in vals))


def nothing_yet_this_week(in_view: bool, today, n_roster: int,
                          counts=None) -> bool:
    """An office with no new internet sales YET, not a broken pull (2026-10-20).
    The view is 'This Week', so on a Tuesday morning it holds only Monday:
    Cyrus and Salik had their 22 reps in it with no ABP % because nobody sold
    new internet Monday -- and the metric failed, on 10/06 and 10/20, both
    Tuesdays. Mon/Tue: the owner in the view with reps is enough. Any other
    day it needs PROOF: every rep's New Internet Count is 0 (2026-10-21).
    An office missing from the view, or blank counts, still fails loudly."""
    if not (in_view and n_roster > 0):
        return False
    return today.weekday() in (0, 1) or proven_zero(counts)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="new_internet_abp")
    ap.add_argument("--date", default=None, help="Override date (YYYY-MM-DD).")
    ap.add_argument("--dry-run", action="store_true",
                    help="Print the plan; write nothing; don't post to Slack.")
    ap.add_argument("--skip-download", action="store_true",
                    help="Reuse the cached crosstab CSV in the temp dir.")
    ap.add_argument("--force-insert", action="store_true",
                    help="Insert a fresh B+C column even if today's date is "
                         "already present (side-by-side verification).")
    ap.add_argument("--skip-slack", action="store_true",
                    help="Fill the sheet but don't post to Slack.")
    ap.add_argument("--reformat", action="store_true",
                    help="Re-stamp the house style onto EVERY day pair already "
                         "on the tab, then stop. No pull, no new column, no "
                         "Slack — the repair pass for a tab whose older columns "
                         "drifted before the stamping fix.")
    args = ap.parse_args(argv)

    today = dt.date.fromisoformat(args.date) if args.date else dt.date.today()
    mode = "DRY-RUN" if args.dry_run else "LIVE"
    print(f"=== New Internet ABP% — Local Office — {today.isoformat()} ({mode}) ===")

    if args.reformat:
        ws = fill.open_ws()
        if not fill.style_for(ws):
            print(f"  ⚠ no house style configured for this workbook "
                  f"({ws.spreadsheet.id}) — nothing to stamp.")
            return 1
        rep_rows = fill.find_rep_rows(ws)
        cols = fill.day_columns(ws)
        print(f"Re-stamping {len(cols)} day pair(s) on '{fill.TAB}'...")
        for c0 in cols:
            if args.dry_run:
                continue
            fill.format_pair(ws, rep_rows, first_col_0=c0, logfn=print)
        print("=== done ===" if not args.dry_run
              else "(dry-run) nothing written")
        return 0

    # --- Pull ---
    # Name the view we're ACTUALLY pulling, derived from the URL — so this line
    # can't go stale the way the old hardcoded 'RafLocalofficeINTABP' did once the
    # source moved to ALLEXP (2026-08-07).
    _view_name = pull.VIEW_URL.rstrip("/").split("/")[-1].split("?")[0] or "ABP view"
    print(f"Step 1: Tableau ABP crosstab pull ({_view_name})...")
    if args.skip_download:
        csv_path = Path(tempfile.gettempdir()) / "new_internet_abp_local_office.csv"
        if not csv_path.exists():
            print(f"  ⚠ --skip-download but no cached CSV at {csv_path}")
            return 1
        print(f"  ✓ Reusing cached {csv_path}")
    else:
        csv_path = pull.fetch_crosstab(verbose=False)
        print(f"  ✓ {csv_path}")

    parsed = pull.parse(csv_path)
    in_view = pull.owner_in_view(csv_path)
    if not in_view:
        # Not "sold nothing" — the owner isn't in the Metrics data at all. Rebuild
        # the same numbers from the Order Log (proof in pull.py, 2026-10-10).
        print(f"  ↪ {pull.OWNER} isn't in the Metrics view — computing ABP "
              f"from the Order Log (ALLREPS, Mon→today) instead")
        try:
            ol_path = pull.fetch_order_log(today)
        except RuntimeError as e:
            # Monday morning the Mon→today window is just today, often still
            # empty — Tableau then serves only 'Last Refresh'. That's "no orders
            # yet this week", not a broken view (any other day it still fails).
            if today.weekday() == 0 and "Last Refresh" in str(e):
                print("  ↪ no orders in the Order Log yet this week (Monday) "
                      "— nothing to fill today")
                print("=== done ===")
                return 0
            raise
        parsed = pull.parse_order_log(ol_path, today)
    office = parsed["office_total"]
    reps = parsed["reps"]
    n_data = sum(1 for s in reps.values() if pull.has_pct(s))
    print(f"Step 2: Parsed — office {office.get('pct','-')} "
          f"({pull.fmt_units(office) or '-'}); {n_data} reps with ABP data "
          f"({len(reps)} in roster).")
    if not office and n_data == 0:
        if nothing_yet_this_week(in_view, today, len(reps),
                                 parsed.get("new_internet_counts")):
            print("  ↪ %s is in the view with %d reps but no new internet "
                  "sales yet this week — nothing to fill today (tab left as "
                  "is, nothing posted)" % (pull.OWNER, len(reps)))
            print("=== done ===")
            return 0
        if os.environ.get("PAUSE_WHEN_NO_SALES") == "1":
            # offices.Office.pause_when_no_sales: this owner sells AT&T only
            # some weeks. No sales this week = paused, not broken.
            print("  ⏸ PAUSED: %s has no AT&T sales this week — nothing filled, "
                  "nothing posted; comes back with the first sale" % pull.OWNER)
            print("=== done ===")
            return 0
        print("  ⚠ No ABP data parsed — aborting so we don't blank the tab.")
        return 1

    # --- Fill ---
    print(f"Step 3: Fill '{fill.TAB}'...")
    ws = fill.open_ws()
    fill.fill_office(ws, today, parsed, force_insert=args.force_insert,
                     dry_run=args.dry_run, logfn=print)

    if not args.dry_run:
        # A rep added today sits on a row with no borders (Eve 2026-12-23).
        from automations.shared import box_borders
        box_borders.tidy_safe(ws, logfn=print)

    # --- Standing terminated-rep check (advisory, never fails the run) ---
    try:
        from automations.shared import terminated_icds as ti
        names = [n for n, s in reps.items() if pull.has_pct(s)]
        ti.alert_terminated(names, "New Internet ABP%")
    except Exception as e:  # noqa: BLE001
        print(f"  (terminated check skipped: {e})")

    # --- Copy to a shared sheet, if this office's tab has one ---
    # (Sahil's, onto Raf's "Sahils Cancels" — Megan 2026-12-17.) Never fails
    # the run: a re-run would post the image twice, and tomorrow's fill copies
    # the whole tab again anyway. A failure prints a ⚠ line.
    from automations.shared import tab_mirror
    tab_mirror.after_fill(fill.SHEET_ID, [fill.TAB], dry_run=args.dry_run)

    # --- Render + Slack ---
    if args.dry_run:
        print("Step 4: (dry-run) skipping render + Slack post.")
        print("=== done ===")
        return 0
    if args.skip_slack:
        print("Step 4: (--skip-slack) sheet filled, no Slack post.")
        print("=== done ===")
        return 0

    print("Step 4: Render PNG + post to Metrics thread...")
    from automations.shared.slack_metrics_post import post_reply_with_file, SlackPostError
    out_dir = Path(tempfile.gettempdir()) / "abp_slack_post"
    subtitle = os.environ.get("ABP_SUBTITLE", "Raf's Local Office")
    png = render.render(ws, today, out_dir / f"New Internet ABP {today:%m-%d-%Y}.png",
                        subtitle=subtitle)
    print(f"  rendered {png}")
    try:
        result = post_reply_with_file(
            png,
            comment="💳 New Internet ABP %",
            react_emoji="credit_card",
            file_name=f"New Internet ABP {today:%m-%d-%Y}.png",
        )
        print(f"  posted (file={result.get('file')})")
        if not result.get("ok", True):
            print("  ✗ Slack post returned ok=false")
            return 1
    except SlackPostError as e:
        print(f"  ✗ Slack post failed: {e}")
        return 1

    print("=== done ===")
    return 0


if __name__ == "__main__":
    sys.exit(main())
