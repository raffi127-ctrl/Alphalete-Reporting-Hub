"""Consolidated Applicant Tracker sync — the four ApplicantStream reports merged
into ONE module with two phases, so the whole thing is one Hub card + one login.

WHY TWO PHASES (not one run): it's about what each part READS, not the sheet.
  * MORNING  reads YESTERDAY  -> runs in the 4am orchestrator, ready by morning:
        - Export Call List      (Call List tab: owner A, data B-H)
        - Update 2R Status      (2R tab: Offered H / Follow-up I / Notes J)
  * EVENING  reads TODAY       -> must run end-of-day (~8pm), after the data exists:
        - Export 2R Retention   (2R tab: owner AT, 9 cols AU-BC)
        - Confirm First-Day     (2R tab: col R = Y/N)  [DRY until verified]

EFFICIENCY: one ApplicantStream login for the whole phase; each office is
selected ONCE and its Retention report loaded ONCE — all the detail links that
phase needs are collected from that single load (detail_href doesn't navigate),
then each is visited. That replaces the old 4-separate-logins,
reload-report-before-every-metric approach.
"""
from __future__ import annotations  # Lucy 1 / mini run Python 3.9

import argparse
import datetime as dt
import os
import sys
import threading
import time

from . import config
from . import sheets
from .applicantstream import OfficeNotAvailable, session

# --- Hub card identity (the pill counts successful runs by this id) ---
CARD_ID = "applicant-tracker-sync"
CARD_NAME = "Applicant Tracker Sync"

# Set by --office: the run looked at a SUBSET of OFFICE_IDS, so it cannot speak
# for the ones it never selected. Read by _finish before it closes the gap
# thread. Empty = a full sweep.
SCOPED_TO = []

ESTIMATED_MINUTES = 12
REPORT_BREAKDOWN = """
WHAT IT DOES: One login syncs all of ApplicantStream into the Applicant Tracker.
MORNING phase (reads YESTERDAY): appends the Call List (owner A, B-H) and updates
second-round status on the 2R tab (Offered H, Follow-up I, BOB/Notes J).
EVENING phase (reads TODAY): appends Total Second Interviews to 2R (owner AT,
AU-BC) and marks first-day-training show-up in 2R col R.
SOURCE: ApplicantStream Retention Details detail pages, per office (16 offices).
PRE-FLIGHT: (1) service-account key present + sheet shared with it;
(2) one-time headed browser login saved; (3) ApplicantStream login current in
the sheet's README tab (B1/B2). First-Day is DRY until verified on a real
first-day-of-training day (FIRST_DAY_LIVE).
""".strip()

# First-Day (col R) stays computed-but-not-written until it's verified on a day
# with real first-day-of-training people (build day had zero) — it still prints
# the marks it WOULD write, so a real day can be checked without risk.
#
# HOW TO VERIFY (Francia, 2026-07-24): nobody runs orientation on Fridays, so the
# first checkable day is a MONDAY. Compare the [first-day dry] Y/N counts against
# the "CR Show" column = column AG on the "Accounts" tab of the tracker sheet
# (that tab's HEADER IS ROW 2, not row 1; AG is near-empty on non-orientation
# days — expected). If they agree, flip this True. If they don't, the mapping is
# probably wrong: swap L_TRAINING to "Total New Starts Scheduled".
FIRST_DAY_LIVE = False

# --- Time budgets ---------------------------------------------------------
# 2026-08-18: the morning run restored a LIVE console at 04:17 and was still
# inside the office loop when the orchestrator SIGKILLed the process group at
# 04:42 (25m, schedule_config timeout_minutes). Nothing synced, and the kill
# took the gap report, the Hub pill and the corrections post with it.
#
# So the run now polices its own clock instead of waiting to be killed:
#   OFFICE_BUDGET_S  one office's whole slice. Past it the office is abandoned
#                    and flagged — 16 good offices beat 1 stuck one.
#   RUN_BUDGET_S     stop STARTING offices here, leaving time to finish the one
#                    in flight and report. The rest are flagged as skipped.
#   HARD_BUDGET_S    watchdog. If something wedges below the checks anyway, say
#                    where and exit ourselves, under the orchestrator's cap, so
#                    the log names the stuck office + step instead of going dark.
# Typical office is well under a minute (the card budgets 12m for all 17), so
# 2m means "clearly stuck", not "a bit slow". Overridable for a manual catch-up
# run that wants a longer leash.
#
# 2026-10-08: 16 offices no longer fit in 20m — Rashad Reed (23411, added last,
# so last in line) was "never started" at 4:49am, and nothing re-ran him. The
# offices average ~70s each; 30m leaves room for a couple of slow ones. The
# orchestrator's timeout_minutes for applicant_sync_morning moved 25 -> 35 to
# stay above HARD_BUDGET_S, which is the whole point of the watchdog.
OFFICE_BUDGET_S = int(os.environ.get("APPLICANT_OFFICE_BUDGET_S", 120))
# Offices whose pages are slow because they are BIG, not because they are stuck
# (2026-11-11: 11280's Retention Details alone takes ~a minute, see
# applicantstream.RETENTION_NAV_TIMEOUT_MS). They get a longer slice; every
# other office keeps OFFICE_BUDGET_S.
OFFICE_BUDGET_OVERRIDES = {"11280": 240}


def _office_budget(office_id) -> int:
    return OFFICE_BUDGET_OVERRIDES.get(str(office_id), OFFICE_BUDGET_S)
RUN_BUDGET_S = int(os.environ.get("APPLICANT_RUN_BUDGET_S", 30 * 60))
HARD_BUDGET_S = int(os.environ.get("APPLICANT_HARD_BUDGET_S", 33 * 60))
# Once an office has WRITTEN its Call List it gets this long again to finish
# 2R status, instead of being abandoned on the slice it already spent. Same day:
# Cyrus Wade (+64 rows) and Ryan McSpadden (+144) both wrote, then timed out
# "before 'read 2R roster'". Abandoning AFTER a write is the worst place to
# stop — the Call List has no de-dupe, so nothing can retry the office and a
# person has to repair it with --skip-call-list. A big Call List is slow, not
# stuck; the run budget above still bounds the sweep.
FINISH_AFTER_WRITE_S = int(os.environ.get("APPLICANT_FINISH_AFTER_WRITE_S", 120))

# What the run is doing right now, for the watchdog to name. Written by
# _Clock.check on every step; read from the watchdog thread.
_WHERE = {"office": "-", "step": "startup", "since": time.monotonic()}


class OfficeTimeout(Exception):
    """This office ran past OFFICE_BUDGET_S and was abandoned mid-way."""


class _Clock:
    """Wall clock the office steps check between page loads.

    Playwright's sync calls can't be interrupted from outside, so the cap is
    enforced BETWEEN steps rather than inside one. That's enough because every
    step is itself bounded (applicantstream sets a default timeout + navigation
    timeout on the page), so the worst case is one step's overshoot instead of
    the open-ended hang this is here to stop."""

    def __init__(self, budget_s: float, label: str):
        self.budget_s = budget_s
        self.label = label
        self.start = time.monotonic()
        # Set True by the office step the moment it is about to touch the
        # Sheet. The retry in the office loop reads it and REFUSES to re-run an
        # office that got as far as a write: the Call List (morning) and 2R
        # Retention (evening) are both append-at-first-empty-row with NO
        # de-dupe, so a second attempt would duplicate those rows rather than
        # repair them. Same hazard --skip-call-list exists for.
        # [[feedback_dont_touch_user_data]]
        self.wrote = False

    @property
    def elapsed(self) -> float:
        return time.monotonic() - self.start

    def check(self, step: str) -> None:
        """Name the step about to run, and give up if the slice is spent."""
        _WHERE["office"] = self.label
        _WHERE["step"] = step
        _WHERE["since"] = time.monotonic()
        if self.elapsed > self.budget_s:
            raise OfficeTimeout(
                "over its {}s slice ({}s elapsed) — gave up before '{}'".format(
                    int(self.budget_s), int(self.elapsed), step))


def _start_watchdog(report) -> None:
    """Report and exit at HARD_BUDGET_S, before the orchestrator's SIGKILL.

    A SIGKILL is silent: it can't run the gap report and it discards whatever
    the process hadn't flushed. Ending the run ourselves means the log always
    names the office and step that hung."""
    def _tick():
        time.sleep(HARD_BUDGET_S)
        stuck = int(time.monotonic() - _WHERE["since"])
        print("\n!! WATCHDOG: {}s spent and still running — office {} has been "
              "in step '{}' for {}s. Ending the run here so this log says where "
              "it hung (the orchestrator's kill would not).".format(
                  HARD_BUDGET_S, _WHERE["office"], _WHERE["step"], stuck),
              flush=True)
        try:
            report(wedged="{} at '{}'".format(_WHERE["office"], _WHERE["step"]))
        except Exception as e:  # noqa: BLE001 — never trade the exit for a raise
            print("  (gap report failed: {})".format(e), flush=True)
        sys.stdout.flush()
        sys.stderr.flush()
        os._exit(1)

    threading.Thread(target=_tick, daemon=True, name="applicant-watchdog").start()

# --- Retention detail-page row labels ---
L_CALL_LIST = "Sent to Call List"
L_2ND_ROSTER = "Total Second Interviews"
L_2ND_SHOWED = "Second Interviews Showed Up"
L_OFFERED = "Offered Job From Second Round"
L_BOB = "Total Daily Bob"
L_TRAINING = "Total Training"
L_TRAINING_SHOWED = "Training Showed Up"

# The "Sent to Call List" detail table has 8 data cols (First, Last, Email,
# Phone, Rating, Job Board, Date and Time, Ad) — the SAME off-by-one that hit 2R
# below. 7 stopped at Date and Time and dropped the Ad (sheet col I), so every
# Call List row imported with a blank Ad. It only became visible on 2026-07-28,
# when the morning phase moved into the 4am flow and the Call List started
# landing in full every day. Paste starts at B, so 8 fills B..I.
N_CALL_COLS = 8   # Call List tab -> B..I
# The "Total Second Interviews" detail table has 10 data cols (First, Last,
# Email, Phone, Rating, 1STR, 2ND, Job Board, Date and Time, Ad). 9 stopped at
# Date and Time and dropped the Ad (BD) — every 2R Retention row imported with a
# blank Ad. 10 captures through the Ad; paste starts at AU so this fills AU..BD.
N_2R_COLS = 10    # 2R tab -> AU..BD


def date_header_for(target: dt.date) -> str:
    # e.g. "Jul 21, 2026". Not "%-d": Windows strftime rejects it
    # ("Invalid format string") — every report must run on both.
    return "%s %d, %d" % (target.strftime("%b"), target.day, target.year)


def clean_owner_name(name: str) -> str:
    """'Rafael Hidalgo TX' -> 'Rafael Hidalgo' (strip a trailing 2-letter state)."""
    parts = name.strip().split()
    if len(parts) >= 2 and len(parts[-1]) == 2 and parts[-1].isupper():
        parts = parts[:-1]
    return " ".join(parts)


# ---- MORNING: Call List + 2R Status (reads YESTERDAY) --------------------
def _morning_office(app, ws_call, ws_2r, office_id: str, header: str,
                    ad_blank: list, clock: "_Clock",
                    skip_call_list: bool = False) -> None:
    clock.check("select office")
    owner = app.select_office(office_id)  # raw owner (Call List keeps the state)

    # ONE report load -> collect every detail href this phase needs.
    clock.check("open retention report")
    app.open_retention_details()
    h_call = app.detail_href(L_CALL_LIST, header)
    h_roster = app.detail_href(L_2ND_ROSTER, header)
    h_showed = app.detail_href(L_2ND_SHOWED, header)
    h_offered = app.detail_href(L_OFFERED, header)
    h_bob = app.detail_href(L_BOB, header)

    # --- Export Call List ---
    # THE CALL LIST APPENDS AND HAS NO DE-DUPE, so a re-run of an office that
    # already got past this point writes its rows a SECOND time. That is the
    # exact shape of a per-office timeout: OFFICE_BUDGET_S abandons the office
    # wherever it happens to be, and the Call List is the first thing written.
    # 2026-09-03: Haytham Nagi (22524) logged "Call List +14 (row 82021)" and
    # then "TIMED OUT ... gave up before 'read 2R roster'" — so the half that
    # was missing was 2R status, and the obvious `--office 22524` re-run to fix
    # it would have duplicated 14 rows in Francia's Call List.
    # [[feedback_dont_touch_user_data]]
    if skip_call_list:
        print(f"  [{office_id}] {owner}: Call List SKIPPED (--skip-call-list) "
              f"— it already landed on the run being resumed", flush=True)
        call_rows = []
    else:
        clock.check("scrape Call List")
        call_rows = app.scrape_at(h_call, N_CALL_COLS)
    if call_rows:
        clock.check("write Call List")
        clock.wrote = True
        start = sheets.first_empty_row_in_column(ws_call, "A")
        sheets.paste_block(ws_call, start, "A", [[owner]] * len(call_rows))
        sheets.paste_block(ws_call, start, "B", call_rows)
        print(f"  [{office_id}] {owner}: Call List +{len(call_rows)} (row {start})",
              flush=True)
        clock.budget_s = max(clock.budget_s, clock.elapsed + FINISH_AFTER_WRITE_S)
        # The Ad is the LAST data col. A whole office landing with a blank Ad is
        # how the 7-vs-8 column miss hid for days — nobody sees a silently
        # narrow paste. Flag it so the next column the site adds gets caught the
        # next morning instead of by Francia. [[feedback_flag_unfilled_cells]]
        if all(not (r[-1] or "").strip() for r in call_rows if r):
            ad_blank.append(str(office_id))
            print(f"  ⚠ [{office_id}] {owner}: every Call List row has a BLANK Ad "
                  f"— the detail table's columns probably moved (N_CALL_COLS)",
                  flush=True)
    elif not skip_call_list:
        print(f"  [{office_id}] {owner}: no Call List for {header}", flush=True)

    # --- Update 2R Status ---
    clock.check("read 2R roster")
    roster = app.names_at(h_roster)
    if not roster:
        print(f"  [{office_id}] no second interviews {header} -- 2R status skipped",
              flush=True)
        return
    clock.check("read 2R showed/offered/BOB")
    showed = app.names_at(h_showed)
    offered = app.names_at(h_offered)
    bob = app.names_at(h_bob)
    # Brought-on-board dates come from the calendar (only needed if anyone was
    # BOB). Best-effort: on the warm patchright session the jQuery calendar nav
    # is invisible, so bob_dates comes back empty and Notes(J) stays blank — the
    # rest of the status still writes. See applicantstream.open_calendar_for.
    bob_dates = {}
    if bob:
        clock.check("read BOB dates from the calendar")
        app.open_calendar_for(_header_to_date(header))
        bob_dates = app.scrape_calendar_bob_dates()  # {name_lower: "Jul 27"}

    clock.check("write 2R status")
    clock.wrote = True
    updated = 0
    # Collected and written as ONE batched call — per-cell writes blew the
    # per-minute quota on big offices (see sheets.set_cells).
    cells = []
    for name in roster:
        row = sheets.find_row_by_name(ws_2r, name, 1)  # col A = Full Name
        if not row:
            continue
        if name in offered:
            cells.append((row, "H", "yes"))
        if name not in showed:
            cells.append((row, "I", "no show"))
        elif name in bob:
            cells.append((row, "I", "BOB"))
            d = bob_dates.get(name.strip().lower())
            if d:
                cells.append((row, "J", d))
        updated += 1
    sheets.set_cells(ws_2r, cells)
    print(f"  [{office_id}] 2R status: {updated}/{len(roster)} matched", flush=True)


# ---- EVENING: 2R Retention + First-Day (reads TODAY) --------------------
def _evening_office(app, ws_2r, office_id: str, header: str,
                    clock: "_Clock") -> None:
    clock.check("select office")
    owner = clean_owner_name(app.select_office(office_id))  # 2R Retention strips state

    clock.check("open retention report")
    app.open_retention_details()
    h_2nd = app.detail_href(L_2ND_ROSTER, header)
    h_train = app.detail_href(L_TRAINING, header)
    h_show = app.detail_href(L_TRAINING_SHOWED, header)

    # --- Export 2R Retention ---
    clock.check("scrape 2R Retention")
    ret_rows = app.scrape_at(h_2nd, N_2R_COLS)
    if ret_rows:
        clock.check("write 2R Retention")
        clock.wrote = True
        start = sheets.first_empty_row_in_column(ws_2r, "AT")
        sheets.paste_block(ws_2r, start, "AT", [[owner]] * len(ret_rows))
        sheets.paste_block(ws_2r, start, "AU", ret_rows)
        print(f"  [{office_id}] {owner}: 2R Retention +{len(ret_rows)} (row {start})",
              flush=True)
    else:
        print(f"  [{office_id}] {owner}: no Total Second Interviews for {header}",
              flush=True)

    # --- Confirm First-Day (col R) --- gated until verified
    clock.check("read first-day training lists")
    scheduled = app.names_at(h_train)
    if not scheduled:
        return
    showed = app.names_at(h_show)
    clock.check("mark first-day")
    clock.wrote = True
    for name in scheduled:
        row = sheets.find_row_by_name(ws_2r, name, 1)
        if not row:
            continue
        mark = "Y" if name in showed else "N"
        if FIRST_DAY_LIVE:
            sheets.set_cell(ws_2r, row, "R", mark)  # respects sheets.DRY_RUN
        else:
            print(f"    [first-day dry] R{row}={mark} for {name} "
                  "(not written — FIRST_DAY_LIVE off)", flush=True)


def _header_to_date(header: str) -> dt.date:
    return dt.datetime.strptime(header, "%b %d, %Y").date()


def _names(office_ids: list) -> str:
    """Gap lists render as ICD names, not bare account numbers — the Slack
    reader knows 'Rafael Hidalgo', not '11280' (Megan 2026-08-19)."""
    return ", ".join(config.label(o) for o in office_ids)


def run(phase: str, target: dt.date | None = None,
        skip_call_list: bool = False) -> None:
    phase = phase.lower()
    if phase not in ("morning", "evening"):
        raise ValueError(f"phase must be 'morning' or 'evening', got {phase!r}")

    if phase == "morning":
        target = target or (dt.date.today() - dt.timedelta(days=1))  # yesterday
    else:
        target = target or dt.date.today()                            # today
    header = date_header_for(target)
    print(f"=== Applicant Tracker: {phase.upper()} phase for {header} "
          f"({len(config.OFFICE_IDS)} offices)"
          f"{' [DRY-RUN]' if sheets.DRY_RUN else ''} ===", flush=True)

    ws_2r = sheets.open_tab(config.TAB_2R)
    ws_call = sheets.open_tab(config.TAB_CALL_LIST) if phase == "morning" else None

    total = len(config.OFFICE_IDS)
    failed: list[str] = []
    no_access: list[str] = []
    ad_blank: list[str] = []
    timed_out: list[str] = []
    skipped: list[str] = []
    reported = threading.Lock()   # the watchdog and the main path both report

    def _report(wedged: str = "") -> None:
        """Gap report + Hub pill + corrections post. Called once, by whichever
        of the main path and the watchdog gets there first."""
        if not reported.acquire(blocking=False):
            return
        _finish(phase, total, failed=failed, no_access=no_access,
                ad_blank=ad_blank, timed_out=timed_out, skipped=skipped,
                wedged=wedged)

    _start_watchdog(_report)
    run_clock = _Clock(RUN_BUDGET_S, "run")
    with session() as app:
        for i, office_id in enumerate(config.OFFICE_IDS):
            # Stop STARTING offices once the run budget is spent, so the report
            # below still runs. The remaining ids are named as skipped rather
            # than silently missing.
            if run_clock.elapsed > RUN_BUDGET_S:
                skipped = [str(o) for o in config.OFFICE_IDS[i:]]
                print(f"!! run budget ({RUN_BUDGET_S // 60}m) spent after "
                      f"{i} of {total} office(s) — not starting the remaining "
                      f"{len(skipped)}: {', '.join(skipped)}", flush=True)
                break
            print(f"[{office_id}] selecting office... "
                  f"({i + 1}/{total}, {int(run_clock.elapsed)}s in)", flush=True)
            clock = _Clock(_office_budget(office_id), str(office_id))
            try:
                if phase == "morning":
                    _morning_office(app, ws_call, ws_2r, office_id, header,
                                    ad_blank, clock,
                                    skip_call_list=skip_call_list)
                else:
                    _evening_office(app, ws_2r, office_id, header, clock)
                print(f"  [{office_id}] done in {int(clock.elapsed)}s", flush=True)
            except OfficeTimeout as e:
                # The whole point of the slice: this office is abandoned so the
                # rest still get their turn. Kept apart from `failed` because
                # the fix is different — a timeout means slow/stuck, not broken.
                timed_out.append(str(office_id))
                print(f"  ⏱ [{office_id}] TIMED OUT: {e} — skipped so the "
                      "remaining offices still run", flush=True)
            except OfficeNotAvailable as e:
                # Kept apart from `failed`: this one will fail identically every
                # night until somebody grants access or drops the id, so it must
                # not read as a flaky run you can just re-kick.
                no_access.append(str(office_id))
                print(f"  ⛔ [{office_id}] NO ACCESS: {e}", flush=True)
            except Exception as e:  # noqa: BLE001 -- one office must not sink the rest
                # RETRY ONCE, but only if this office never reached a write.
                #
                # WHY (2026-09-17). The 8pm run lost Khalil Mansour (11901),
                # Roshan Amin Ahmad (19833) and Isaiah Revelle (19717) to three
                # separate `Page.goto: Timeout 30000ms exceeded` on the office
                # select — the other 13 offices went through on the SAME warm
                # session, so it was per-navigation slowness, not a broken
                # login. One bad page load cost each of those offices the whole
                # night and opened an incident somebody had to work by hand.
                # daily_focus has retried transients once since Raf + JR Young
                # hit the same thing; this is that, here.
                #
                # THE GUARD IS THE POINT. The Call List (morning) and 2R
                # Retention (evening) append at the first empty row with no
                # de-dupe, so retrying an office that already wrote duplicates
                # its rows in Francia's sheet instead of repairing it — exactly
                # the 2026-09-03 Haytham Nagi shape. clock.wrote is set at each
                # write site; if it is True the office stays failed and a human
                # re-runs it with --skip-call-list, as before.
                #
                # A fresh clock: the first attempt's slice is spent, and the run
                # budget above still bounds the whole sweep either way.
                if clock.wrote:
                    failed.append(str(office_id))
                    print(f"  ! [{office_id}] error: {type(e).__name__}: "
                          f"{str(e)[:120]} — NOT retried, it had already "
                          "written (a retry would duplicate rows)", flush=True)
                    continue
                # A retry spends the SWEEP's budget, not this office's. Once the
                # run budget is gone the loop above stops starting offices, so a
                # retry here would buy one office a second chance with time that
                # belongs to offices which have not had a first one.
                if run_clock.elapsed > RUN_BUDGET_S:
                    failed.append(str(office_id))
                    print(f"  ! [{office_id}] error: {type(e).__name__}: "
                          f"{str(e)[:120]} — not retried, the "
                          f"{RUN_BUDGET_S // 60}m run budget is spent",
                          flush=True)
                    continue
                print(f"  ! [{office_id}] error: {type(e).__name__}: "
                      f"{str(e)[:120]} — retrying once (nothing written yet)",
                      flush=True)
                clock = _Clock(_office_budget(office_id), str(office_id))
                try:
                    if phase == "morning":
                        _morning_office(app, ws_call, ws_2r, office_id, header,
                                        ad_blank, clock,
                                        skip_call_list=skip_call_list)
                    else:
                        _evening_office(app, ws_2r, office_id, header, clock)
                    print(f"  [{office_id}] recovered on retry, done in "
                          f"{int(clock.elapsed)}s", flush=True)
                except OfficeTimeout as e2:
                    timed_out.append(str(office_id))
                    print(f"  ⏱ [{office_id}] TIMED OUT on retry: {e2}",
                          flush=True)
                except OfficeNotAvailable as e2:
                    no_access.append(str(office_id))
                    print(f"  ⛔ [{office_id}] NO ACCESS: {e2}", flush=True)
                except Exception as e2:  # noqa: BLE001
                    failed.append(str(office_id))
                    print(f"  ! [{office_id}] still failing after retry: "
                          f"{type(e2).__name__}: {str(e2)[:120]}", flush=True)

    _report()
    print(f"=== {phase.upper()} phase done ===", flush=True)


def _finish(phase: str, total: int, *, failed: list, no_access: list,
            ad_blank: list, timed_out: list, skipped: list,
            wedged: str = "") -> None:
    """Gap report — name the offices that did NOT sync, at the end where the log
    tail actually shows it. Per-office errors are swallowed above so one bad
    office can't sink the other 16; without this the isolation also hides them.

    Split out of run() so the watchdog can call it too: a run that gets wedged
    should still say which offices it got through before it gave up."""
    if wedged:
        print(f"!! run WEDGED on {wedged} — the offices below are what "
              "finished before that", flush=True)
    if timed_out:
        print(f"!! {len(timed_out)} of {total} office(s) ran past the "
              f"{OFFICE_BUDGET_S}s per-office budget and were skipped: "
              f"{_names(timed_out)}", flush=True)
    if skipped:
        print(f"!! {len(skipped)} of {total} office(s) were never started — the "
              f"run hit its {RUN_BUDGET_S // 60}m budget first: "
              f"{_names(skipped)}", flush=True)
    if failed:
        print(f"!! {len(failed)} of {total} office(s) did NOT sync: "
              f"{_names(failed)}", flush=True)
    if no_access:
        print(f"!! {len(no_access)} of {total} office(s) are NOT VISIBLE to this "
              f"login ({config.__name__} OFFICE_IDS): {_names(no_access)} — "
              "this repeats nightly until access is granted or the id is removed",
              flush=True)
    if ad_blank:
        print(f"!! {len(ad_blank)} of {total} office(s) imported the Call List "
              f"with a BLANK Ad: {_names(ad_blank)} — check whether the "
              "'Sent to Call List' detail table gained/moved a column "
              f"(N_CALL_COLS is {N_CALL_COLS})", flush=True)

    # Report completion for the Hub pill. Only real (non-dry) runs count.
    #
    # The card follows the SAME rules as every other report: a completed run is
    # SUCCESS (green). A missed office no longer holds the pill amber — instead
    # the gap is posted to the corrections channel so it's still visible (Megan
    # 2026-07-25, revised: green + Slack the gap, not an amber pill). A WEDGED
    # run is the exception: it didn't complete, so it isn't a green run.
    if sheets.DRY_RUN:
        return
    # ONE row per phase. Under the orchestrator the runner publishes this run's
    # pill itself (hub_publish maps applicant_sync_morning -> this card), so
    # logging here too would write TWO rows for the morning — enough to fill a
    # daily_runs:2 pill green on its own and hide a missed 8pm evening. The
    # evening phase is a standalone LaunchAgent with no runner above it, so it
    # still logs itself. HUB_REPORT_ID is set by day_orchestrator._run_report on
    # every child. [[reference_phase_pill_id_match]]
    if os.environ.get("HUB_REPORT_ID"):
        print("  (Hub pill left to the orchestrator — HUB_REPORT_ID={})".format(
            os.environ["HUB_REPORT_ID"]), flush=True)
    else:
        try:
            from automations.shared import hub_activity
            hub_activity.log_completed(CARD_ID, CARD_NAME,
                                       status="failed" if wedged else "success")
        except Exception:
            pass
    # Any office that did NOT sync (a genuine error OR a no-access gap) goes
    # to #claudecorrections-and-requests so the miss is seen even though the
    # pill is green. Best-effort — a Slack hiccup never fails the run.
    if not (failed or no_access or ad_blank or timed_out or skipped or wedged):
        # A clean sweep closes the office-gap thread — the fix for a
        # no-access office is granting access, which happens outside any
        # run, so nothing else would ever say "it's over" (Eve 2026-08-17).
        #
        # A SCOPED run (--office) is not a sweep. It saw `total` = the offices
        # it was given, so "no gaps" only means "no gaps among those" — closing
        # on it puts a ✅ on a thread whose other gaps are still open, and the
        # detail line reads "All 1 offices synced", which is how a repair of one
        # office gets read as the whole tracker being clean. The targeted rerun
        # that repairs ONE timed-out office is exactly this shape, so close it
        # by hand instead:
        #   incident_thread --resolve-report applicant-tracker-gaps --note "..."
        # (2026-09-09, repairing Ryan McSpadden's 120s timeout.)
        if SCOPED_TO:
            print("  (gap thread left OPEN — this run only covered {}; a "
                  "scoped run can't declare the sweep clean. Close it with "
                  "`incident_thread --resolve-report applicant-tracker-gaps`)"
                  .format(_names(SCOPED_TO)), flush=True)
            return
        try:
            from automations.shared import incident_thread as _inc
            _inc.resolve_if_open(
                "applicant-tracker-gaps",
                what="*Applicant Tracker*",
                detail="All {} offices synced on the {} run.".format(
                    total, phase))
        except Exception:  # noqa: BLE001 — never sink a good run
            pass
        return
    try:
        from automations.day_orchestrator import notify
        missed = len(failed) + len(no_access) + len(timed_out) + len(skipped)
        lines = ["🗂️ *Applicant Tracker — {} run: {} of {} office(s) "
                 "did not sync*".format(phase, missed, total)
                 if missed else
                 "🗂️ *Applicant Tracker — {} run: all {} office(s) "
                 "synced, but something looks off*".format(phase, total)]
        if wedged:
            lines.append("• Run WEDGED on {} — it was ended at {}m so this "
                         "report could run at all".format(
                             wedged, HARD_BUDGET_S // 60))
        if no_access:
            lines.append("• No access ({}): {}".format(
                len(no_access), _names(no_access)))
        if timed_out:
            lines.append("• Ran past the {}s per-office budget ({}): {}".format(
                OFFICE_BUDGET_S, len(timed_out), _names(timed_out)))
        if skipped:
            lines.append("• Never started, run hit its {}m budget ({}): "
                         "{}".format(RUN_BUDGET_S // 60, len(skipped),
                                     _names(skipped)))
        if failed:
            lines.append("• Errored ({}): {}".format(
                len(failed), _names(failed)))
        if ad_blank:
            lines.append(
                "• Call List imported with a BLANK Ad ({}): {} — the "
                "'Sent to Call List' detail table may have gained or "
                "moved a column".format(len(ad_blank),
                                        _names(ad_blank)))
        # ONE thread for the office gaps, not a post per run. This fired
        # twice a day, every day, with the same office in it — six
        # near-identical posts sat in the channel between 8/13 and 8/17.
        # The run that still has gaps replies inside; a clean sweep
        # closes it above (Eve 2026-08-17).
        notify.post_alert(lines[0], lines[1:], dry_run=False,
                          tag="applicant-tracker-gaps",
                          incident="applicant-tracker-gaps",
                          label="*Applicant Tracker* ({} run)".format(phase))
    except Exception as e:  # noqa: BLE001 — Slack must not fail the run
        print("  (corrections post skipped: {})".format(e), flush=True)


if __name__ == "__main__":
    p = argparse.ArgumentParser(description="Applicant Tracker consolidated sync")
    p.add_argument("phase", choices=["morning", "evening"],
                   help="morning = Call List + 2R Status (yesterday); "
                        "evening = 2R Retention + First-Day (today)")
    p.add_argument("--dry-run", action="store_true",
                   help="run end to end but write NOTHING to the Sheet")
    p.add_argument("--office", action="append", metavar="ID",
                   help="limit to office id(s); repeatable")
    p.add_argument("--date", metavar="YYYY-MM-DD", help="override the target date")
    p.add_argument("--skip-call-list", action="store_true",
                   help="morning only: do the 2R Status half and leave the Call "
                        "List alone. Use it to FINISH an office the run "
                        "abandoned on its 120s budget AFTER its Call List had "
                        "already been written — the Call List appends with no "
                        "de-dupe, so a plain re-run would double its rows.")
    a = p.parse_args()
    if a.dry_run:
        sheets.DRY_RUN = True
    if a.office:
        keep = {str(o).strip() for o in a.office}
        config.OFFICE_IDS = [o for o in config.OFFICE_IDS if o in keep]
        SCOPED_TO = list(config.OFFICE_IDS)
    if a.skip_call_list and a.phase != "morning":
        p.error("--skip-call-list only means anything on the morning phase "
                "(the evening phase never touches the Call List)")
    run(a.phase, dt.date.fromisoformat(a.date) if a.date else None,
        skip_call_list=a.skip_call_list)
