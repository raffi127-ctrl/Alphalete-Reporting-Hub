"""Orchestrate the weekly recruiting-report fill.

Workflow per run:
  1. Attach to your already-running Chrome (debug port 9222) — you must have
     logged into AppStream manually first.
  2. Refresh the AppStream office list, then auto-onboard: any Sheet tab not
     yet in office-mapping.json whose name matches an AppStream office
     (directly OR via the shared 'ICD Aliases' list) is added to the
     confirmed set and remembered permanently.
  3. For each confirmed office: fetch the target week's metrics, write to the
     office tab + master row. If the tab is empty, first drop in a full
     formatted copy of Template Fiber, then backfill the recent weeks.
       - needs_review / ambiguous name: color the tab red to fix the mapping.
       - no AppStream match:            color the tab blue.
  4. OPT phase — pull the ATT ICD Summary crosstab from Tableau and fill each
     tab's OPT + Office-Metrics section (needs Tableau open + logged in).
  5. Log everything to output/logs/recruiting-<date>.log.

Usage:
  .venv/bin/python -m automations.recruiting_report.run                 # current week, live
  .venv/bin/python -m automations.recruiting_report.run --dry-run       # don't write to Sheet
  .venv/bin/python -m automations.recruiting_report.run --only "Cody Cannon"
  .venv/bin/python -m automations.recruiting_report.run --week 2026-05-10
  .venv/bin/python -m automations.recruiting_report.run --retry-missing # 2nd-login pass for offices a prior login couldn't reach
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import logging
import sys
from pathlib import Path
from typing import Dict, List, Optional

# Make emoji / checkmarks safe on the Windows console (cp1252 default), so the
# Hub can run this on Eve's machine — same guard the other reports use.
try:
    sys.stdout.reconfigure(encoding="utf-8")
except Exception:
    pass

from patchright.sync_api import sync_playwright

from . import fetch_office, fill, recheck

WORKSPACE = Path(__file__).resolve().parent.parent.parent
LOG_ROOT = WORKSPACE / "output" / "logs"


def _hidden_tab_titles(sh) -> set:
    """Set of tab titles currently HIDDEN in the Sheet. Megan hides a tab when
    the rep is retired / no longer producing; the runner uses that as the
    cue to stop fetching for them (their AppStream office is usually
    deprovisioned too, which is why a fetch attempt fails). One API call —
    gspread's Worksheet object doesn't expose the hidden flag, so we ask
    the Sheets API directly."""
    try:
        # On gspread.Spreadsheet, .client is the HTTPClient directly (not a
        # Client wrapper) — call .request on it. Don't reach for a .http_client
        # attribute; that's only on the higher-level Client.
        resp = sh.client.request(
            "get",
            f"https://sheets.googleapis.com/v4/spreadsheets/{sh.id}",
            params={"fields": "sheets(properties(title,hidden))"},
        )
        data = resp.json()
        return {s["properties"]["title"] for s in data.get("sheets", [])
                if s["properties"].get("hidden")}
    except Exception:
        return set()   # fail open — better to attempt all than skip all


def _most_recent_sunday(today: Optional[dt.date] = None) -> dt.date:
    """The Sheet WE (week-ending) Sunday to fill — the week that just ended.

    Same convention as the OPT/sales phase (opt_phase._most_recent_sunday):
    the most recent Sunday on or before today. On a Monday run that's the
    just-ended week's WE column (Mon 6/29 → WE 6/28).

    The AppStream source for this column is read ONE WEEK earlier (week-7)
    at fetch time — recruiting numbers lag a week, and a just-closed AS week
    is still preliminary. So WE 6/28 is filled from AppStream 6/21, which is
    fully settled by the Monday it runs.

    (Eve, 2026-06-29: was AS-picker-week with a +7 forward shift, which
    wrote the NEXT week's column with preliminary data that never got
    overwritten. Now matches ventas/metricas: fill the last closed WE.)"""
    today = today or dt.date.today()
    # weekday(): Mon=0 ... Sun=6 → days back to the most recent Sunday.
    return today - dt.timedelta(days=(today.weekday() + 1) % 7)


def _setup_logging(week: dt.date) -> logging.Logger:
    LOG_ROOT.mkdir(parents=True, exist_ok=True)
    log_path = LOG_ROOT / f"recruiting-{week.isoformat()}.log"
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(message)s",
        handlers=[logging.FileHandler(log_path), logging.StreamHandler()],
    )
    return logging.getLogger("run")


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--week", help="Sheet WE (week-ending) Sunday to fill, YYYY-MM-DD "
                                   "(same as the OPT/sales week). AppStream is read from "
                                   "week-7. Default: most recent Sunday.")
    ap.add_argument("--only", help="Only process this office (by sheet_tab name).")
    ap.add_argument("--retry-missing", action="store_true",
                    help="Re-fetch only the offices still missing from this "
                         "week's results file — for a second pass under a "
                         "different AppStream login. Skips onboarding/pruning "
                         "and the OPT phase.")
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--no-opt", action="store_true",
                    help="Skip the OPT phase at the end of the run. Use when "
                         "the captainship's Tableau views aren't wired up yet "
                         "(e.g. early Carlos rollout — AppStream pull only).")
    ap.add_argument("--backfill-weeks", type=int, default=10,
                    help="When a tab is empty (new ICD), how many recent weeks to auto-fill. Default: 10.")
    args = ap.parse_args()

    week = dt.date.fromisoformat(args.week) if args.week else _most_recent_sunday()
    log = _setup_logging(week)
    log.info("target week (Sheet WE Sunday): %s  (AppStream read from %s)",
             week.isoformat(), (week - dt.timedelta(days=7)).isoformat())
    log.info("dry_run=%s", args.dry_run)

    mapping = fill.load_mapping()
    log.info(
        "mapping: %d confirmed, %d needs_review, %d skip",
        mapping["confirmed_count"], mapping["needs_review_count"], mapping["skip_count"],
    )

    sh = fill.open_sheet()
    log.info("connected to Google Sheet")

    # Step 1a: needs_review tabs -> red
    for nr in mapping["needs_review"]:
        tab_name = nr["sheet_tab"]
        if args.only and tab_name != args.only:
            continue
        try:
            ws = sh.worksheet(tab_name)
            if not args.dry_run:
                fill.mark_needs_review(ws)
            log.info("[needs_review] %s — colored tab red", tab_name)
        except Exception as e:
            log.warning("[needs_review] %s — failed: %s", tab_name, e)

    # Cumulative results across this week's runs (so rhidalgo + rcaptain sessions
    # both contribute to the "filled this week" set, and `still_missing` reflects
    # offices truly unreachable by anyone).
    results_file = WORKSPACE / "output" / "recruiting_results.json"
    prior_filled: set = set()
    retry_targets: set = set()
    if results_file.exists():
        try:
            prior = json.loads(results_file.read_text())
            if prior.get("week") == week.isoformat():
                prior_filled = set(prior.get("filled", []))
                retry_targets = set(prior.get("still_missing", []))
        except Exception:
            pass
    filled_in_run: set = set()
    inaccessible_in_run: set = set()

    if args.retry_missing:
        if not retry_targets:
            log.info("--retry-missing: no offices still missing for week %s — "
                     "run a full report first (or everything is already filled)",
                     week.isoformat())
            return 0
        log.info("--retry-missing: re-fetching %d office(s) under the current "
                 "login: %s", len(retry_targets), ", ".join(sorted(retry_targets)))

    # Unattended AppStream login via patchright (rcaptain) — no human-launched
    # debug Chrome. Replaces the old connect_over_cdp(9222) path, which broke on
    # Chrome 148 ("Browser context management is not supported"). The session is
    # a full AppStream console with the #searchMC office switcher.
    from automations.shared.tableau_patchright import appstream_direct_session
    log.info("logging into AppStream via patchright (rcaptain) — unattended")

    # Manage the AppStream session manually (not a `with`) so the per-owner loop
    # can RELAUNCH it if the browser/page dies mid-run. Previously one transient
    # #searchMC stall closed the Chrome tab, and every remaining owner then
    # failed instantly with TargetClosedError, leaving the report unfilled (Eve,
    # 2026-06-02). The persistent profile means a relaunch reuses the login.
    _appstream_cm = appstream_direct_session(verbose=True)
    target_page = _appstream_cm.__enter__()
    appstream_dead = False

    def _relaunch_appstream():
        """Close the dead session and open a fresh one (reusing the logged-in
        profile — no re-auth). Returns the new page, or None if relaunch fails."""
        nonlocal _appstream_cm
        try:
            _appstream_cm.__exit__(None, None, None)
        except Exception:
            pass
        try:
            _appstream_cm = appstream_direct_session(verbose=True)
            return _appstream_cm.__enter__()
        except Exception as exc:
            log.error("AppStream relaunch failed: %s", exc)
            return None

    def _appstream_page_dead(page, exc) -> bool:
        """True when the error means the page/context/browser is gone (vs. a
        recoverable per-owner issue like a missing office)."""
        try:
            if page.is_closed():
                return True
        except Exception:
            return True
        msg = str(exc).lower()
        return ("has been closed" in msg or "target page" in msg
                or "browser has been closed" in msg or "target closed" in msg)

    # Tabs that graduated from `sales_only` to `confirmed` THIS run (step 2.5).
    # Their recruiting history was never fetched — the tab already holds OPT data,
    # so the "is it populated?" check below would see a full tab and fetch only
    # this week, leaving every prior week blank forever. Tracked here so the fill
    # loop backfills them instead.
    promoted_tabs: set = set()
    # Promoted tabs whose backfill may only overwrite blank/0 cells (mapping
    # `replace_zeros_only`) — a wrong office already wrote zeros there, and the
    # weeks it got right must survive.
    zeros_only_tabs: set = set()
    # What each section got this week, for the second read (recheck.py).
    first_reads: List[dict] = []
    audit_results: List[dict] = []

    try:

        # Steps 2-4 (office-list refresh, onboard, prune, categorize) are
        # skipped on a --retry-missing pass: a different login sees a narrower
        # office list and would mis-categorize tabs against it.
        if not args.retry_missing:
            # Step 2: refresh the AppStream office list BEFORE matching tabs, so an
            # ICD added to AppStream today can still be onboarded this same run.
            try:
                from automations.recruiting_report.list_all_offices import (
                    refresh_offices_from_page,
                )
                log.info(refresh_offices_from_page(target_page))
            except Exception as e:
                log.warning("office-list refresh skipped: %s", e)

            # Step 2.5: a `sales_only` tab flagged `promote_when_visible` whose
            # office has NOW appeared in AppStream graduates to `confirmed`, so
            # its recruiting half starts filling without anyone editing the
            # mapping by hand. Runs right after the live office-list refresh
            # above — that's what makes "access granted today" detectable today.
            for p in fill.promote_visible_sales_only(mapping, dry_run=args.dry_run):
                promoted_tabs.add(p["sheet_tab"])
                if p.get("replace_zeros_only"):
                    zeros_only_tabs.add(p["sheet_tab"])
                log.info("[promoted] %s — AppStream can now see office %s (%s); "
                         "sales_only → confirmed. Backfilling its recruiting "
                         "history this run.",
                         p["sheet_tab"], p["office_id"], p["as_owner"])

            # Step 3: auto-onboard — any tab not yet mapped whose name matches an
            # AppStream office (directly or via the shared 'ICD Aliases' list) is
            # added to the confirmed set and remembered in office-mapping.json.
            onboard = fill.auto_onboard_tabs(sh, mapping, dry_run=args.dry_run)
            for entry in onboard["onboarded"]:
                log.info("[onboarded] %s → AppStream office %s (%s)",
                         entry["sheet_tab"], entry["office_id"], entry["as_owner"])
            for amb in onboard["ambiguous"]:
                tab = amb["tab"]
                _ids = ", ".join(str(c.get("office_id")) for c in amb["candidates"])
                log.warning("[onboard] %s — name matches %d AppStream offices "
                            "(%s); needs a pick in the Hub — marking red",
                            tab, len(amb["candidates"]), _ids)
                try:
                    if not args.dry_run:
                        fill.mark_needs_review(sh.worksheet(tab))
                except Exception as e:
                    log.warning("  couldn't color %s: %s", tab, e)

            # Step 3.5: prune — any confirmed tab the runner has since deleted
            # from the Sheet is dropped from the mapping, so it stops erroring.
            for tab in fill.prune_deleted_tabs(sh, mapping, dry_run=args.dry_run):
                log.info("[pruned] %s — tab no longer in the Sheet, removed from mapping", tab)

            # Step 4: tabs still unmatched -> blue. Likely the AppStream login
            # lacks access, or an alias row is missing from the 'ICD Aliases' Sheet.
            if not args.only:
                for tab in onboard["unmatched"]:
                    try:
                        if not args.dry_run:
                            fill.mark_uncategorized(sh.worksheet(tab))
                        log.info("[uncategorized] %s — no AppStream match "
                                 "(check AppStream access / alias list)", tab)
                    except Exception as e:
                        log.warning("[uncategorized] %s — failed: %s", tab, e)

        # Step 5: build the fetch scope (includes any freshly-onboarded ICDs).
        confirmed = mapping["confirmed"]
        if args.only:
            confirmed = [c for c in confirmed if c["sheet_tab"] == args.only]
        if args.retry_missing:
            confirmed = [c for c in confirmed if c["sheet_tab"] in retry_targets]
        # Drop tabs the user has HIDDEN in the Sheet — hiding is the visual
        # signal that a tab is inactive/retired (often because the underlying
        # AppStream office has also been deprovisioned, which is why these
        # hits return "not accessible"). Mapping stays intact so unhiding the
        # tab later just re-enables it; no edit needed (Megan, 2026-05-20).
        hidden = _hidden_tab_titles(sh)
        skipped_hidden = [c["sheet_tab"] for c in confirmed if c["sheet_tab"] in hidden]
        if skipped_hidden:
            log.info("skipping %d hidden tab(s): %s",
                     len(skipped_hidden), ", ".join(skipped_hidden))
        confirmed = [c for c in confirmed if c["sheet_tab"] not in hidden]
        if not confirmed:
            log.info("nothing to fetch from AS (no confirmed offices in scope)")
            return 0

        # Pre-compute Template Fiber's weekly columns once — drives backfill on
        # newly-onboarded (empty) office tabs.
        template_sundays = fill.list_template_columns(sh)
        log.info("template has %d weekly columns", len(template_sundays))

        # RESUME CHECKPOINT: persist the filled/still-missing state after EACH
        # office (not just at the end) so a killed run — timeout, dropped
        # AppStream session, crash — leaves the results file current. A follow-up
        # `--retry-missing` then re-fetches ONLY the offices not yet done instead
        # of re-scraping the whole ~52-tab report. Local JSON write, cheap.
        def _checkpoint() -> None:
            try:
                _all = prior_filled | filled_in_run
                _cn = {c["sheet_tab"] for c in mapping["confirmed"]}
                _miss = sorted(_cn - _all - hidden)
                results_file.parent.mkdir(parents=True, exist_ok=True)
                results_file.write_text(json.dumps({
                    "week": week.isoformat(),
                    "filled": sorted(_all),
                    "still_missing": _miss,
                    "inaccessible_in_last_run": sorted(inaccessible_in_run),
                    "updated_at": dt.datetime.now().isoformat(timespec="seconds"),
                }, indent=2))
            except Exception:  # noqa: BLE001 — checkpoint is best-effort
                pass

        # Step 3: per-office fetch + fill (handles primary + sibling sections)
        # An office whose AppStream fetch ERRORS (e.g. '#weekStart' not loaded
        # yet) goes to the back of the line ONCE. On 2026-11-16 Raf Hidalgo —
        # always first, one minute after login — timed out on the week picker;
        # the other 58 offices filled fine and Raf's tab stayed empty all week.
        office_queue = list(confirmed)
        retried_tabs: set = set()
        for office in office_queue:
            fetch_error = False
            tab_name = office["sheet_tab"]
            primary_id = office["office_id"]
            owner = office["as_owner"]
            siblings = office.get("siblings", [])
            log.info("→ %s (id %s%s)", tab_name, primary_id,
                     f" + siblings {siblings}" if siblings else "")

            try:
                # _retry so a transient Sheets rate-limit (429) waits + retries
                # instead of being mistaken for a missing tab.
                ws = fill._retry(sh.worksheet, tab_name)
            except Exception as e:
                log.warning("  tab %r — couldn't open it (%s) — skipping", tab_name, e)
                continue

            # Determine weeks to fetch (uses PRIMARY section's populated check)
            if tab_name in promoted_tabs:
                # Just graduated from sales_only: AppStream can see this office
                # for the FIRST time, so no week of its recruiting has ever been
                # fetched — backfill the whole visible history, not just `week`.
                # Deliberately NOT the empty-tab branch below: this tab is not
                # empty (its OPT block is already filled), and dropping a fresh
                # template copy on it would wipe that.
                recent = [s for s in template_sundays if s <= week][-args.backfill_weeks:]
                weeks_to_fetch = sorted(set(recent + [week]))
                log.info("  newly visible in AppStream → backfilling %d week(s) "
                         "of recruiting (template left alone; the tab already "
                         "has OPT data)", len(weeks_to_fetch))
            elif fill.is_office_tab_populated(ws):
                weeks_to_fetch = [week]
            else:
                # Empty tab (freshly-added ICD) — drop in a full formatted copy
                # of Template Fiber, then backfill the recent weeks.
                if args.dry_run:
                    log.info("  tab empty → (dry-run) would insert Template Fiber")
                else:
                    try:
                        fill.duplicate_template_for_tab(sh, tab_name)
                        ws = sh.worksheet(tab_name)
                        log.info("  tab empty → inserted Template Fiber")
                    except Exception as e:
                        log.warning("  template insert failed for %s: %s", tab_name, e)
                recent_template_sundays = [s for s in template_sundays if s <= week][-args.backfill_weeks:]
                weeks_to_fetch = sorted(set(recent_template_sundays + [week]))
                log.info("  backfilling last %d weeks", len(weeks_to_fetch))

            values = fill._retry(ws.get_all_values)
            sunday_to_col = fill.find_sunday_columns(values, header_row_idx=0)

            primary_status: Optional[str] = None  # "filled" | "inaccessible"

            for section_id in [primary_id] + list(siblings):
                if section_id == primary_id:
                    section_label = tab_name
                    anchor = 1
                else:
                    section_label = f"{tab_name} (id {section_id})"
                    anchor_found = fill.find_office_section_anchor(ws, section_id)
                    if not anchor_found:
                        log.warning("  [%s] no section header on tab — skip", section_label)
                        continue
                    anchor = anchor_found

                metric_rows = fill.find_office_metric_rows(ws, anchor_row=anchor, max_rows=30)
                if not metric_rows:
                    log.info("  [%s] no metric rows in section — skip", section_label)
                    continue

                week_data: Dict[dt.date, Dict[str, Optional[float]]] = {}
                inaccessible = False
                for w in weeks_to_fetch:
                    # Recruiting lags AppStream by one week: the Sheet WE column
                    # `w` is filled from AppStream's PRIOR week (w-7), which is
                    # fully settled by the time this runs (a just-closed AS week
                    # is still preliminary). Keeps recruiting on the same WE-Sunday
                    # convention as OPT/sales so every closed week gets final
                    # numbers and no future column is written. (Eve, 2026-06-29 —
                    # replaced the old +7 forward shift.)
                    as_week = w - dt.timedelta(days=7)
                    try:
                        metrics = fetch_office.fetch_one(target_page, section_id, owner, as_week)
                        if metrics:
                            week_data[w] = metrics
                            if section_id == primary_id:
                                log.info("  WE %s ← AppStream %s: pull=%s, 1st_booked=%s",
                                         w, as_week, metrics.get("pull"), metrics.get("first_booked"))
                        elif metrics == {}:
                            log.warning("  [%s] not accessible — skipping (data preserved)", section_label)
                            inaccessible = True
                            break
                    except Exception as e:
                        log.exception("  fetch failed for %s week %s: %s", section_label, w, e)
                        fetch_error = True
                        # If the browser/page died, relaunch the session once and
                        # retry this week — otherwise every remaining owner fails
                        # instantly on the dead page (Eve, 2026-06-02).
                        if _appstream_page_dead(target_page, e):
                            log.warning("  AppStream page/browser closed — relaunching session…")
                            target_page = _relaunch_appstream()
                            if target_page is None:
                                appstream_dead = True
                                break
                            try:
                                metrics = fetch_office.fetch_one(target_page, section_id, owner, as_week)
                                if metrics:
                                    week_data[w] = metrics
                                elif metrics == {}:
                                    inaccessible = True
                                    break
                            except Exception as e2:
                                log.exception("  retry after relaunch failed for %s week %s: %s",
                                              section_label, w, e2)

                if appstream_dead:
                    break

                if section_id == primary_id:
                    if inaccessible:
                        primary_status = "inaccessible"
                    elif week_data:
                        primary_status = "filled"

                if inaccessible or not week_data:
                    continue

                # week_data is already keyed by the Sheet WE Sunday (the AppStream
                # week-7 read happened at fetch time), so write straight through —
                # no forward shift.
                we_sunday_data = dict(week_data)
                if tab_name in zeros_only_tabs:
                    we_sunday_data = fill.keep_blank_or_zero_cells(
                        values, metric_rows, sunday_to_col, we_sunday_data)
                    log.info("  [%s] replace_zeros_only: %d week(s) still have "
                             "blank/0 cells to fill", section_label,
                             len(we_sunday_data))
                for line in fill.fill_office_section(
                    ws, metric_rows, sunday_to_col, we_sunday_data, args.dry_run, label=section_label
                ):
                    log.info(line)
                if week in week_data and tab_name not in zeros_only_tabs:
                    _row = metric_rows.get("first_booked")
                    _col = sunday_to_col.get(week - dt.timedelta(days=7))
                    _before = ""
                    if _row and _col and _row <= len(values) and _col <= len(values[_row - 1]):
                        _before = values[_row - 1][_col - 1]
                    first_reads.append({
                        "label": section_label, "id": section_id, "owner": owner,
                        "ws": ws, "rows": metric_rows, "cols": sunday_to_col,
                        "metrics": week_data[week], "booked_before": _before})

            if appstream_dead:
                break

            if primary_status == "filled":
                filled_in_run.add(tab_name)
            elif primary_status == "inaccessible":
                inaccessible_in_run.add(tab_name)

            # Persist progress now, so a kill on the NEXT office is resumable.
            _checkpoint()

            if (primary_status is None and fetch_error
                    and tab_name not in retried_tabs):
                retried_tabs.add(tab_name)
                office_queue.append(office)
                log.warning("  %s failed — will try again once after the other offices",
                            tab_name)

        if appstream_dead:
            log.error("AppStream session was unrecoverable — stopped the fetch "
                      "phase early; remaining tabs will show as missing and can "
                      "be filled with a --retry-missing run.")
        else:
            # Second read of every office, minutes after the first (Eve 12/22:
            # AppStream handed two offices wrong numbers and nobody noticed).
            log.info("second read: %d section(s)", len(first_reads))

            def _again(r: dict) -> dict:
                nonlocal target_page
                as_week = week - dt.timedelta(days=7)
                try:
                    return fetch_office.fetch_one(target_page, r["id"], r["owner"], as_week)
                except Exception as e:  # noqa: BLE001
                    if not _appstream_page_dead(target_page, e):
                        raise
                    page = _relaunch_appstream()
                    if page is None:
                        raise
                    target_page = page
                    return fetch_office.fetch_one(target_page, r["id"], r["owner"], as_week)

            def _rewrite(r: dict, metrics: dict) -> None:
                for line in fill.fill_office_section(
                        r["ws"], r["rows"], r["cols"], {week: metrics},
                        args.dry_run, label=r["label"]):
                    log.info(line)

            audit_results = recheck.check_all(first_reads, _again, _rewrite, log)
    finally:
        # Close the AppStream session (replaces the old `with`'s auto-teardown).
        try:
            _appstream_cm.__exit__(None, None, None)
        except Exception:
            pass

    # Write the cumulative weekly results so the dashboard can alert on tabs
    # that couldn't be filled by any run this week. Hidden tabs (retired
    # reps Megan has hidden in the Sheet) are dropped from the missing list
    # — we never tried to fill them, so they shouldn't be flagged.
    all_filled = prior_filled | filled_in_run
    confirmed_names = {c["sheet_tab"] for c in mapping["confirmed"]}
    still_missing = sorted(confirmed_names - all_filled - hidden)
    results_file.parent.mkdir(parents=True, exist_ok=True)
    results_file.write_text(json.dumps({
        "week": week.isoformat(),
        "filled": sorted(all_filled),
        "still_missing": still_missing,
        "inaccessible_in_last_run": sorted(inaccessible_in_run),
        "updated_at": dt.datetime.now().isoformat(timespec="seconds"),
    }, indent=2))

    if still_missing:
        log.warning("MISSING TABS (%d): %s", len(still_missing), ", ".join(still_missing))
    else:
        log.info("MISSING TABS: none ✓ (all %d confirmed offices filled this week)", len(confirmed_names))

    # Audit DM to Eve, only when something was wrong: the full weekly run only,
    # never a probe or one office.
    if not args.only and not args.retry_missing:
        _book = {"Raf": "ATT Program", "Alphalete-Org": "Alphalete Org 1on1s",
                 "Carlos": "Carlos 1on1s", "NDS-Program": "NDS Program"}.get(
                     fill.CAPTAINSHIP, fill.CAPTAINSHIP)
        _audit = recheck.message(_book, week, audit_results,
                                 # No access is known and posted elsewhere.
                                 [t for t in still_missing if t not in inaccessible_in_run])
        log.info("[focus audit]\n%s", _audit)
        if not args.dry_run:
            recheck.send(_audit, log)

    # Cross-reference the filled offices against the 'Terminated ICDs' tab and
    # ALERT the runner about anyone terminated who's still on a tab (advisory —
    # prints to the run output + log; never removes a tab). Folded into the
    # manifest note below so the mini email surfaces it on unattended runs.
    _term_note = None
    if not args.only and not args.dry_run:
        try:
            from automations.shared import terminated_icds as _ti
            _hits, _flag = _ti.alert_terminated(
                sorted(confirmed_names),
                report_label=f"the {fill.CAPTAINSHIP} recruiting report")
            if _hits:
                _term_note = ("terminated ICD(s) still on the report (remove them): "
                              + ", ".join(h["report_name"] for h in _hits))
        except Exception:  # noqa: BLE001 — advisory must never fail the run
            pass

    # Card id for the run-manifest. It's written AFTER the OPT phase below so the
    # note can say, per ICD, which PART didn't fill — AppStream recruiting metrics
    # and/or the OPT section. Carlos's card runs via the orchestrator, not this
    # module. (Skip --only / --dry-run at the write site.)
    _card_id = {"Raf": "recruiting",
                "Alphalete-Org": "recruiting-alphalete-org"}.get(fill.CAPTAINSHIP)

    # OPT phase — pull the ATT ICD Summary from Tableau and fill each tab's
    # OPT + Office-Metrics section. Runs after the AppStream phase (its
    # Playwright context is already closed). Wrapped so a Tableau hiccup
    # can't fail the recruiting fill that already succeeded. Skipped on a
    # --retry-missing pass — the OPT data isn't login-dependent and a full
    # run already covered every tab.
    opt_result = None   # stays None if the OPT phase is skipped or errors, so the
                        # per-ICD note below won't falsely flag OPT for everyone
    if args.retry_missing:
        log.info("OPT phase skipped (--retry-missing is an AppStream-only pass)")
    elif args.no_opt:
        log.info("OPT phase skipped (--no-opt)")
    else:
        try:
            from automations.recruiting_report import opt_phase
            opt_result = opt_phase.run_opt_phase(dry_run=args.dry_run, logfn=log.info)
            log.info("OPT phase: %d tabs filled, %d skipped",
                     len(opt_result["filled"]), len(opt_result["skipped"]))
        except Exception as e:
            log.warning("OPT phase skipped (is Tableau open + logged in?): %s", e)

    # Completion-email note: for each ICD, WHICH PART didn't fill this week —
    # AppStream recruiting metrics and/or the OPT section. Run stays COMPLETE
    # (failed=[]); it's a "who's missing what" list, not a failure (Megan
    # 2026-07-05). Only assesses OPT if the OPT phase actually ran (opt_result set),
    # so a skipped OPT phase doesn't flag OPT for everyone. [[feedback_flag_unfilled_cells]]
    if _card_id and not args.only and not args.dry_run:
        try:
            from automations.shared import run_manifest as _rm
            _opt_skipped = set(opt_result["skipped"]) if opt_result else set()
            _entries = []
            _opt_missing = []
            for _tab in sorted(confirmed_names - hidden):
                _parts = []
                if _tab in inaccessible_in_run:
                    _parts.append("recruiting (no access)")
                elif _tab not in all_filled:
                    _parts.append("recruiting")
                if opt_result is not None and _tab in _opt_skipped:
                    _parts.append("OPT")
                    _opt_missing.append(_tab)
                if _parts:
                    _entries.append(f"{_tab} — {', '.join(_parts)}")
            _notes = []
            if _entries:
                _n = (f"⚠ {len(_entries)} ICD(s) missing part(s) this week: "
                      + "; ".join(_entries))
                if _opt_missing:
                    # Re-run JUST the OPT phase (one Tableau pull, minutes) — no
                    # need to redo the whole ~30-min AppStream+OPT run (Megan
                    # 2026-07-05: "rerun just that part" — the OPT part).
                    _n += ("  ·  FIX (refill OPT only): lucy rerun opt_phase"
                           + (f' --only "{_opt_missing[0]}"'
                              if len(_opt_missing) == 1 else ""))
                _notes.append(_n)
            # A Tableau source that fails to download leaves its metrics blank on
            # EVERY tab — and the fill deliberately skips those cells rather than
            # overwriting good data with blanks, so the hole is otherwise SILENT
            # (that's how week-ending 07-12 lost every Metrics-sourced row until
            # someone noticed by eye). Put it in the email with the refill command
            # so the data can be chased same-day (Megan 2026-07-18).
            _gaps = (opt_result or {}).get("gaps", [])
            for _g in [g for g in _gaps if g.startswith("[download]")]:
                _notes.append("⚠ " + _g
                              + "  ·  FIX (refill OPT only): lucy rerun opt_phase")
            # The alias sheet failed to load at all — report-wide, so it goes
            # first: every alias-bridged ICD is unfilled, not just one.
            for _g in [g for g in _gaps if g.startswith("[alias]")]:
                _notes.append("⚠ " + _g.replace("[alias] ", ""))
            # ICDs the fill couldn't find in a Tableau view — usually a name
            # mismatch to fix on the ICD Aliases sheet, not a missing pull.
            # Split by severity: matching NO view at all means the ICD's whole
            # OPT column stays blank (that's what a deleted alias row looks
            # like — Audrey Mendoza, WE 7/26), while a partial miss only costs
            # the rows fed by that one view. The all-views case is called out
            # separately so it doesn't hide inside a long list (Eve 2026-07-27).
            _nomatch_all, _nomatch_some = [], []
            for _g in _gaps:
                if not (_g.startswith("[gap] ") and "not in Tableau view" in _g):
                    continue
                _who = _g.split(" — ")[0].replace("[gap] ", "").strip()
                (_nomatch_all if "(ALL" in _g else _nomatch_some).append(_who)
            if _nomatch_all:
                _notes.append(
                    f"⚠ {len(_nomatch_all)} ICD(s) found in NO Tableau view — "
                    "their whole OPT/sales column is blank. Most likely a "
                    "missing or deleted row on the 'ICD Aliases' sheet "
                    "(alias = the Tableau spelling, canonical = the tab name): "
                    + ", ".join(_nomatch_all[:8])
                    + (" …" if len(_nomatch_all) > 8 else "")
                    + "  ·  FIX (after adding the alias): lucy rerun opt_phase"
                    + (f' --only "{_nomatch_all[0]}"'
                       if len(_nomatch_all) == 1 else ""))
            if _nomatch_some:
                _notes.append(f"⚠ {len(_nomatch_some)} ICD(s) missing from SOME "
                              "Tableau view(s) (check spelling on the ICD "
                              "Aliases sheet): "
                              + ", ".join(_nomatch_some[:8])
                              + (" …" if len(_nomatch_some) > 8 else ""))
            if _term_note:
                _notes.append("⚠ " + _term_note)
            if _notes:
                _rm.write_manifest(_card_id, failed=[], kind="tab",
                                   note=" · ".join(_notes))
            else:
                _rm.mark_clean(_card_id, kind="tab")
        except Exception:  # noqa: BLE001 — manifest is best-effort
            pass

    # '=== done ===' is the Hub's success sentinel (dashboard.py checks it
    # BEFORE scanning for tracebacks) — plain 'done' let recovered fetch-retry
    # tracebacks flip a clean run to 'failed' (badge bug, 2026-06-05).
    log.info("=== done ===")
    return 0


if __name__ == "__main__":
    sys.exit(main())
