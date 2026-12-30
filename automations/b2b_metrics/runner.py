"""Generic B2B Metrics runner — ONE ordered run per office.

  python -m automations.b2b_metrics.runner --office carlos            # plan
  python -m automations.b2b_metrics.runner --office carlos --dry-run  # capture, no post
  python -m automations.b2b_metrics.runner --office carlos --post     # capture + post
  python -m automations.b2b_metrics.runner --office carlos --check    # validate table
  python -m automations.b2b_metrics.runner --office carlos --only order_log

Replaces the SCATTER (Megan 2026-07-20): today the thread is fed by b2b_quality
(Activation/Churn) + vantura_churn (Customer Churn / Activation-by-rep) racing
into one thread with no guaranteed order. This runs the whole ordered set in one
pass, so Carlos's "these in order" holds and there's one schedule + one failure
surface — the same win office_metrics.runner gave the D2D side.

MUST RUN ON LUCY 2: the Tableau captures ride Carlos's login (his custom views).

TRANSITION (do NOT skip): b2b_quality + vantura_churn STILL post today. This
runner is --dry-run until it's verified to post every item into the SAME thread,
then their posting is retired so the thread doesn't double up. Until then this
opens NOTHING new — dry-run captures to output/ only.

CONTINUE-ON-FAILURE: one item that fails to capture is logged and skipped; the
rest still post.

BLANK RENDERS ALERT (2026-08-17). A section that comes back with no content is
now a reportable MISS, not something we post: it lands in the run manifest's
failed[] and so fires the loud 🚨 in #claudecorrections-and-requests, the same
path a dropped section already used. This narrows Carlos's old "if it shows
nothing, we still want the screenshot" (post_when_blank) to what he actually
meant — an empty week we have VERIFIED is empty still posts; an empty render
nobody has checked does not. The morning that made the difference matter: Out of
Bounds posted a header-only confidential report scoped to a week that hadn't
started yet, and nothing alerted.
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import sys
import time
from typing import Optional
import traceback
from pathlib import Path

from automations.b2b_metrics import offices as _off
from automations.b2b_metrics.capture import (
    BlankRender, OrderLogNotFresh, WEEK_SALES_SECTIONS, WeekFilterNotApplied,
    week_proven_empty)
from automations.b2b_metrics.offices import B2BOffice, THREAD_TITLE

try:
    sys.stdout.reconfigure(encoding="utf-8")
except Exception:  # noqa: BLE001
    pass

REPO_ROOT = Path(__file__).resolve().parents[2]

# Seconds to wait after each file post before the next. files_upload_v2 returns
# once the upload completes, but Slack CREATES the in-thread message
# asynchronously when it finishes rendering the image — a wide/heavy screenshot
# (Sales Metrics is the widest) can finalize AFTER a lighter image uploaded
# right after it, flipping their display order (Carlos 2026-07-21: "sales
# metrics should be first then activations"). We can't read this channel back to
# verify order, so a settle delay is the only lever. 1s wasn't enough; 4s gives
# each image time to land before the next uploads. 8 items ≈ +30s, negligible.
POST_SETTLE_SEC = 4


# --- the ordered items ------------------------------------------------------
# Each: id, emoji, title, kind, capture(office, out_dir) -> Path|None. #7
# (Activation report) is intentionally ABSENT until Carlos maps it. Order IS
# Carlos's order (offices.py docstring).
def _tableau_shot(view_key: str):
    def cap(o: B2BOffice, out_dir: Path, log, today=None):
        from automations.b2b_metrics import capture
        return capture.tableau_image(o, view_key, out_dir, log=log, today=today)
    return cap


def _churn(o: B2BOffice, out_dir: Path, log, today=None):
    """Churn Rates: the shared-pull board for CHURN_BOARD_OFFICES (Megan
    2026-10-06), the Tableau screenshot for everyone else (Carlos, Atef — their
    personal saved views are captured as-is)."""
    from automations.b2b_metrics import capture
    if o.key in capture.CHURN_BOARD_OFFICES:
        return capture.churn_board_image(o, out_dir, log=log)
    return capture.tableau_image(o, "churn_wireless", out_dir, log=log,
                                 today=today)


def _sheet_shot(which: str):
    def cap(o: B2BOffice, out_dir: Path, log, today=None):
        from automations.b2b_metrics import capture
        return capture.churn_tab_image(o, which, out_dir, log=log)
    return cap


def _activation_by_rep(o: B2BOffice, out_dir: Path, log, today=None):
    """#7: for a rep_boards office (Carlos 2026-09-05) the rebuilt board —
    0-30 + 31-60 with true office totals, banded by the office's agreed
    rules; everyone else keeps the LUCY CHURN sheet screenshot."""
    if o.rep_boards:
        from automations.b2b_metrics import rep_boards
        return rep_boards.activation_by_rep_capture(o, out_dir, log=log,
                                                    today=today)
    from automations.b2b_metrics import capture
    return capture.churn_tab_image(o, "activation_by_rep", out_dir, log=log)


def _churn_by_rep(o: B2BOffice, out_dir: Path, log, today=None):
    from automations.b2b_metrics import rep_boards
    return rep_boards.churn_by_rep_capture(o, out_dir, log=log, today=today)


def _activation_revenue(o: B2BOffice, out_dir: Path, log, today=None):
    from automations.b2b_metrics import capture
    return capture.activation_revenue_image(o, out_dir, log=log)


def _revenue_board(o: B2BOffice, out_dir: Path, log, today=None):
    from automations.b2b_metrics import capture
    return capture.revenue_board_image(o, out_dir, log=log)


def _pending_orders(o: B2BOffice, out_dir: Path, log, today=None):
    from automations.b2b_metrics import capture
    return capture.pending_orders_image(o, out_dir, log=log)


def _activation_board(o: B2BOffice, out_dir: Path, log, today=None):
    """#2 Activation Rate — recreated full-height board (every rep) instead of
    Tableau's scroll-clipped Download→Image. Applies to EVERY office that posts
    the section; falls back to Download→Image inside capture on failure."""
    from automations.b2b_metrics import capture
    return capture.activation_board_image(o, out_dir, log=log)


def _fiber_cru_activation(o: B2BOffice, out_dir: Path, log, today=None):
    from automations.b2b_metrics import capture
    return capture.fiber_cru_activation_image(o, out_dir, log=log)


def _order_log(o: B2BOffice, out_dir: Path, log, today=None):
    from automations.b2b_metrics import capture
    return capture.order_log_workbook(o, out_dir, log=log)


def _activations_today(o: B2BOffice, out_dir: Path, log, today=None):
    from automations.activations_today import b2b
    return b2b.image(o, out_dir, log=log, today=today)


# Offices whose Total Knocks board carries the 7 consumer-tally columns
# (OwnerVille CRU/IRU Engagement → Consumer Tally). Jamis asked 2026-11-14;
# Megan 2026-11-15: "this is for ALL B2B offices". None = every B2B office
# with a knocks section; a set of keys narrows it again.
CONSUMER_TALLY_OFFICES = None


def _with_consumer(o: B2BOffice, day: dt.date, rows: list, log) -> list:
    """`rows` carrying each rep's consumer tallies, so the board folds them
    into its business columns (render.combine_consumer, Jamis 2026-11-18).

    The office's own machine normally sends them on the rows already; only
    when it did not does Lucy 2 pull them itself. A rep the tally does not
    list gets 0 (the call lists only reps who logged one). A FAILED pull
    returns the rows untouched: the board posts business-only and the log
    says so, rather than the whole section failing."""
    if CONSUMER_TALLY_OFFICES is not None and o.key not in CONSUMER_TALLY_OFFICES:
        return rows
    from automations.total_knocks.render import consumer_end_columns
    if consumer_end_columns(rows):
        log("  [knocks] consumer tallies came with the office's own rows")
        return rows
    from automations.b2b_metrics import consumer_tally as ct
    from automations.shared.ownerville_knocks import CONSUMER_COLUMNS
    try:
        reps = ct.pull(o.knocks_office, day)
    except Exception as e:  # noqa: BLE001
        log("  [knocks] ⚠ consumer tallies FAILED for {} {} — posting the "
            "board without them: {}".format(o.knocks_office, day, str(e)[:160]))
        return rows
    by = {" ".join(r["rep"].split()).lower(): ct.extra_columns([r]) for r in reps}
    out = []
    for row in rows:
        row = dict(row)
        cols = by.get(" ".join(str(row.get("Rep") or "").split()).lower()) or {}
        for c in CONSUMER_COLUMNS:
            row[c] = int(next(iter((cols.get(c) or {0: 0}).values())))
        out.append(row)
    log("  [knocks] consumer tallies: {} rep(s) for {} (Lucy 2 pull)".format(
        len(reps), day))
    return out


class NoKnocksLogged(Exception):
    """The knocks pull COMPLETED and the office logged nothing that day — a
    proven zero, not a failure. Posts one line instead of an image."""


def _eco_sent_nothing(relay_notes) -> bool:
    """The relay's own words: an ACTIVE ECO office whose machine relayed no
    row for the day (knocks_relay.relayed_rows logs exactly 'relayed nothing
    for'). Any other reason — not enrolled, unreadable workbook, unfinished
    day — is not evidence of a quiet day."""
    return any("relayed nothing for" in n for n in relay_notes)


def _no_office_access(exc) -> bool:
    """The scrape died because this login isn't on the office's Office Access
    list ('not on this login's ownerville Office Access list')."""
    return "office access list" in str(exc).lower()


def _knocks(o: B2BOffice, out_dir: Path, log, today=None):
    """🚪 Total Knocks — YESTERDAY'S complete day, the same board the D2D
    metrics threads post (Megan 2026-11-13, Midspire: "show the complete
    previous day like we do for D2D").

    Same source order as the D2D knocks_run: the office's own ECO laptop's
    relayed rows first, the ownerville impersonation scrape only when the relay
    can't vouch for the day. Rendered through render_knocks_boards, which picks
    the board off the row shape — so a B2B AT&T or Box grid gets ITS columns,
    not the fiber layout knocks_run would draw."""
    from automations.rashad_metrics import knocks_relay, knocks_run
    from automations.rashad_metrics.knocks_pull import pull_office_knocks
    from automations.total_knocks import render as knocks_render
    target = (today or dt.date.today()) - dt.timedelta(days=1)
    relay_notes = []

    def _relay_log(msg):
        relay_notes.append(str(msg))
        log(msg)

    rows = knocks_relay.relayed_rows(o.key, o.knocks_office, target,
                                     log=_relay_log)
    if rows is None:
        log("  [knocks] relay can't vouch for {} — scraping ownerville "
            "as {}".format(target, o.knocks_office))
        try:
            target, rows = pull_office_knocks(o.knocks_office, target)
        except Exception as e:  # noqa: BLE001
            if _eco_sent_nothing(relay_notes) and _no_office_access(e):
                # Eve 2026-11-23: Lucy 2's ownerville login lost Office Access
                # to the B2B offices when Carlos moved to NDS (11/22), so the
                # scrape can't be the fallback any more. The office's own ECO
                # machine relays every day it knocks (Luke/Eveliz/Valeria, all
                # week); a day it relayed nothing — Sunday — is "no knocks
                # logged", not a failure that pages every Monday.
                log("  [knocks] ECO relayed nothing for {} and this login has "
                    "no Office Access to {} — posting it as no knocks".format(
                        target, o.knocks_office))
                raise NoKnocksLogged(target)
            raise
    knocks_run._log_day(target, o.knocks_office, rows)
    if not rows:
        raise NoKnocksLogged(target)
    # The ICD's name on top of the chart, like every other office knocks
    # board (Megan 2026-11-13). Consumer tallies ride at the far right for the
    # offices that asked (Jamis 2026-11-14, Megan picked "B, far right").
    pngs, shape = knocks_render.render_knocks_boards(
        target, rows=_with_consumer(o, target, rows, log), out_dir=out_dir,
        title_suffix=o.owner)
    log("  [knocks] {} rep(s), {} board, {}".format(len(rows), shape, target))
    return pngs[0] if len(pngs) == 1 else pngs


def _payout(o: B2BOffice, out_dir: Path, log, today=None):
    from automations.b2b_metrics import capture
    return capture.payout_image(o, out_dir, log=log)


ITEMS = [
    # Carlos-only (rep_boards gate): the Vantura Revenue Board opens his
    # thread (2026-09-14: "let's make the revenue board number one"); its
    # standalone 5:20 agent dedups on the same 'Revenue Board M.D' name.
    dict(id="revenue_board", emoji="\U0001F4B0", title="Revenue Board",
         capture=_revenue_board),
    dict(id="sales_metrics", emoji="\U0001F4CA", title="Sales Metrics",
         capture=_tableau_shot("sales_metrics")),
    dict(id="activation_rate", emoji="\U000026A1", title="Activation Rate",
         capture=_activation_board),
    # Opt-in per office (FIBER_CRU_OFFICES) — Eveliz 2026-10-06.
    dict(id="fiber_cru_activation", emoji="\U0001F310",
         title="Fiber CRU Activation Rate", capture=_fiber_cru_activation),
    # Consolidated 2026-09-05 (Carlos): Tableau merged the churn products into
    # ONE board (AIR/AWB + BYOD/NON BYOD wireless + New Internet), so the old
    # churn_int / churn_air sections are RETIRED and this one shot carries all
    # four. The id stays 'churn_wireless' so office overrides, manifests and
    # thread history keep working.
    dict(id="churn_wireless", emoji="\U0001F4C9", title="Churn Rates",
         capture=_churn),
    # rep_boards offices only (expected_items drops it elsewhere) — Carlos
    # 2026-09-05: the activation-by-rep board's sibling, every churn bucket,
    # active reps only, office total = the TRUE office total.
    dict(id="churn_by_rep", emoji="\U0001F4C9", title="Churn by Rep",
         capture=_churn_by_rep),
    dict(id="customer_churn", emoji="\U0001F43A", title="Customer Churn",
         capture=_sheet_shot("customer_churn")),
    dict(id="activation_by_rep", emoji="\U0001F4C8", title="Activation Rate by Rep",
         capture=_activation_by_rep),
    dict(id="pending_orders", emoji="\u23F3", title="Pending Orders",
         capture=_pending_orders),
    dict(id="order_log", emoji="\U0001F4C4", title="Order Log", is_file=True,
         capture=_order_log),
    # Raf 2026-11-10: the D2D offices' 📆 board, from the same ORDERLOG pull.
    dict(id="activations_today", emoji="\U0001F4C6",
         title="Activations Scheduled Today", capture=_activations_today),
    dict(id="order_tiered_bonus", emoji="\U0001F3C6",
         title="Order Tiered Bonus - Rep Ranking",
         capture=_tableau_shot("order_tiered_bonus")),
    dict(id="activation_overview", emoji="\U0001F4B5",
         title="Activation Report Overview", capture=_payout),
    # Carlos-only (rep_boards gate in expected_items): the overview's revenue
    # twin off the SaraPlus activations (Carlos 2026-09-14, mirroring Box).
    dict(id="activation_revenue", emoji="\U0001F4B0",
         title="Activation Revenue Overview", capture=_activation_revenue),
    dict(id="out_of_bounds", emoji="\U0001F6A7", title="Out of Bounds",
         capture=_tableau_shot("out_of_bounds"), post_when_blank=True),
    # Yesterday's full day of knocks (Megan 2026-11-13) — only for offices
    # whose row names their ownerville office (knocks_office).
    dict(id="knocks", emoji="\U0001F6AA", title="Total Knocks",
         capture=_knocks),
]


def _publish_hub(status: str) -> None:
    """Record this run on the Hub so the B2B Metrics card pill reflects it.

    Without this, the report posts its whole thread every morning but the card
    stays grey — a silent miss looks identical to a clean run (the bug the
    codebase keeps fixing for standalone LaunchAgents). Best-effort: a publish
    failure must NEVER fail the report. Mirrors b2b_quality/run.py; the
    report_id 'b2b_metrics' resolves to the 'b2b-metrics' card via
    day_orchestrator.hub_publish._HUB_CARD."""
    try:
        from automations.day_orchestrator import hub_publish
        hub_publish.publish_done(
            "b2b_metrics", "B2B Metrics → office channels", status)
    except Exception:  # noqa: BLE001
        pass


def _publish_running() -> None:
    """Open a live 'running' pill so the B2B Metrics card PULSES while the run
    works; _publish_hub closes that same row into green/red. Best-effort — a
    publish failure must NEVER fail the report (Megan 2026-07-29)."""
    try:
        from automations.day_orchestrator import hub_publish
        hub_publish.publish_running("b2b_metrics", "B2B Metrics → office channels")
    except Exception:  # noqa: BLE001
        pass


# The last scheduled pass of the morning (com.alphalete.b2b-metrics.plist: 7:45
# + 8:30 local). Sections DEFERRED on ORDERLOG freshness are expected to land on
# that 8:30 FLOOR pass, so a miss before it is on-plan, not news — the alert is
# held until this clock (see _alert_after_for). Past it the miss is real and
# alerts as before. Keep in sync with the plist if the floor pass moves.
FLOOR_PASS_HOUR, FLOOR_PASS_MIN = 8, 30
# Grace after the floor pass kicks off: a floor pass that actually has to capture
# re-pulls the ~120MB ORDERLOG export and rebuilds the workbook, so it isn't done
# the second it starts. 09:00 is comfortably past a full floor pass and still
# leaves the whole morning to react.
FLOOR_PASS_GRACE_MIN = 30


def _alert_after_for(per_office: list, now: dt.datetime = None) -> str:
    """ISO 'stay quiet until' clock for this run's manifest, or None to alert now.

    Returns a clock ONLY when EVERY missing section across EVERY office was
    DEFERRED on ORDERLOG freshness (capture raised OrderLogNotFresh) and the
    floor pass hasn't run yet. Any other miss — a Tableau capture that blew up, a
    Slack upload that failed, an office whose whole run raised — alerts
    immediately, exactly as before.

    WHY (Eve 2026-08-13): the freshness ladder is working as designed when the
    order-log sections defer, and the 8:30 floor pass posts them. Paging on the
    05:00 miss meant a 🚨 for something already fixed by 07:00 — noise that
    trains you to re-check finished work."""
    now = now or dt.datetime.now()
    missed = [(po["key"], sid) for po in per_office for sid in po.get("missed", [])]
    if not missed:
        return None
    deferred = {(po["key"], sid) for po in per_office
                for sid in po.get("deferred", [])}
    if any(m not in deferred for m in missed):
        return None                      # a REAL failure is in the set → alert now
    floor = now.replace(hour=FLOOR_PASS_HOUR, minute=FLOOR_PASS_MIN,
                        second=0, microsecond=0) \
        + dt.timedelta(minutes=FLOOR_PASS_GRACE_MIN)
    return floor.isoformat(timespec="seconds") if now < floor else None


# --- the run's own clock ----------------------------------------------------
# WHY (2026-09-04): the 4am pass was SIGKILLed at its 30-minute cap. Nothing
# hung — this report simply outgrew the cap. It was written for TWO offices
# (Carlos + Atef, 2026-07-23); Jamis joined 8/1 and Sabrina 8/26, so one
# `--all --post` now captures 41 sections across four offices. Measured on the
# morning it died: Carlos's 9 sections took 05:04→05:11, Atef's 10 took
# 05:11→05:31, and the kill landed at 05:34 with Jamis and Sabrina never
# started. The two auto-retries then finished the thread only because the
# pre-capture skip made them cheap — i.e. the batch was rescued by luck, and
# the channel got a 🚨 for a report whose thread ended up complete.
#
# A SIGKILL is the expensive part, not the lateness: the process dies between
# the capture loop and `_write_manifest`, so the run records NOTHING. No
# manifest means the orchestrator can't name which sections are still missing
# and the retry can't be scoped to them — it re-runs the whole 41 again,
# against the same cap.
#
# So the run now watches its OWN budget (HUB_REPORT_TIMEOUT_S, exported by
# day_orchestrator.run for exactly this kind of use) and stops BEFORE the cap:
# an office it cannot plausibly finish is left unstarted and recorded as
# missing, the manifest is written, and the Hub pill closes. Late and honest
# beats killed and silent. With no budget in the environment (a hand run, a
# LaunchAgent) there is no deadline and the behaviour is byte-for-byte what it
# was.
_WRAPUP_SEC = 90        # manifest write + Hub publish must fit inside the cap
_MIN_OFFICE_SEC = 8 * 60  # floor for "can another office fit?" before any office
                          # has finished and taught us its real cost
_PROCESS_START = time.monotonic()


def _budget_deadline(now: float = None) -> float:
    """Monotonic clock this run must be DONE by, or None when uncapped.

    HUB_REPORT_TIMEOUT_S is the whole budget the orchestrator gave the child,
    and it is set at launch — so the deadline is measured from process start,
    not from here. Anything unparseable is treated as "no budget": a bad env
    var must never shorten a report."""
    import os
    raw = (os.environ.get("HUB_REPORT_TIMEOUT_S") or "").strip()
    try:
        budget = float(raw)
    except ValueError:
        return None
    if budget <= 0:
        return None
    return _PROCESS_START + budget - _WRAPUP_SEC


_CRASH_TAG = " (office run failed)"


def _entry_base(entry: str) -> str:
    """The '<office>: <section>' identity of a manifest entry, with the
    office-run-crash marker stripped — so the same section is recognised
    whichever way it was recorded last time."""
    return entry[:-len(_CRASH_TAG)] if entry.endswith(_CRASH_TAG) else entry


def _manifest_id(office: Optional[str]) -> str:
    """Which manifest this run speaks for.

    A per-office report (`jamis_metrics`, `luke_metrics`, … — base_args
    `--office <key> --post`) is verified against ITS OWN manifest, so it must
    write `<office>_metrics`; writing `b2b_metrics` left its verify pointing at a
    file that never existed (every clean run read "can't confirm DELIVERED") and
    clobbered the --all run's manifest. The orchestrator names the report it is
    running in HUB_REPORT_ID; only when that is this office's own report does
    the run switch. A repair of the --all report (`lucy rerun b2b_metrics
    --office carlos --only X`) still merges into `b2b_metrics`."""
    import os
    rid = (os.environ.get("HUB_REPORT_ID") or "").strip()
    if office and rid == "{}_metrics".format(office):
        return rid
    return "b2b_metrics"


def _todays_manifest(manifest_id: str = "b2b_metrics"):
    """Today's manifest for this run, or None if there isn't one from today.

    Yesterday's must never be merged into: it would resurrect yesterday's
    missing sections into today's verdict."""
    try:
        from automations.shared import run_manifest
        m = run_manifest.read_manifest(manifest_id)
    except Exception:  # noqa: BLE001
        return None
    if not m:
        return None
    if (m.get("run_ts") or "")[:10] != dt.date.today().isoformat():
        return None
    return m


def _write_manifest(per_office: list, *, scoped: bool = False,
                    office: Optional[str] = None) -> None:
    """Persist section-level completeness so the orchestrator's reconciler can
    turn a silent partial post into an INCOMPLETE alert (the AT&T Order Log went
    missing 2026-07-26 and nothing paged Megan). Additive: the runner already
    KNOWS `present`/`missed` per office — this just records it. No Slack effect.

    `per_office` is a list of dicts: {key, present:[id], missed:[id],
    deferred:[id], failed:bool} where `failed` marks an office whose whole run
    raised (no parent posted) and `deferred` names the sections that held back on
    ORDERLOG freshness (they drive the alert hold, NOT what's recorded).

      succeeded  -> "<office>: <section>" for each present section
      failed     -> "<office>: <section>" for each missed section
      kind       -> "section"
      retry_args -> ["--all", "--post"]  (a re-post skips items already in the
                    thread state, so it backfills ONLY the missing sections)

    A FULL run speaks for every section, so it just states the result. A SCOPED
    (--only) run speaks for the sections it ran and nothing else, so it MERGES:
    sections it didn't touch keep whatever the full run said about them, and the
    ones it did are replaced by what just happened.

    WHY MERGE, and not skip (Megan 2026-08-25): a --only run used to write no
    manifest at all — `publishable` gated this call, and it is false for any
    --only run. Skipping stopped a one-section run from clobbering the full run's
    result, and it did, but it also meant the re-run that FIXED the section never
    cleared it. The manifest kept naming `carlos: order_tiered_bonus` as missing,
    so the report kept verifying INCOMPLETE and kept asking for the same repair,
    and Carlos's 8/25 thread collected a duplicate Activation Rate and TWO extra
    Customer Churns before anyone could tell the alert was describing a problem
    that no longer existed. Same defect, same morning, as the one 31db227 fixed
    for daily_metrics. A scoped repair has to be able to close the day out.
    [[feedback_recheck_state_before_delivering]]

    Best-effort: a manifest write must NEVER fail the report. `ok` is true only
    when nothing missed across every office; a partial run records failed[] which
    the manifest verifier renders as INCOMPLETE with the named sections."""
    try:
        from automations.shared import run_manifest
        succeeded, failed = [], []
        for po in per_office:
            key = po["key"]
            for sid in po.get("present", []):
                succeeded.append("{}: {}".format(key, sid))
            for sid in po.get("missed", []):
                # Name the office-run crash distinctly from a single dropped section.
                tag = "{}: {} (office run failed)".format(key, sid) if po.get("failed") \
                    else "{}: {}".format(key, sid)
                failed.append(tag)
        if scoped:
            prior = _todays_manifest(_manifest_id(office))
            if prior is None:
                # Nothing from today to merge into — the full run never reached
                # its summary. A one-section run can't vouch for the others, so
                # leave the state alone rather than invent one.
                print("  (scoped run: no b2b_metrics manifest from today, "
                      "leaving it untouched)")
                return
            ran = {_entry_base(e) for e in succeeded + failed}
            succeeded = [e for e in (prior.get("succeeded") or [])
                         if _entry_base(e) not in ran] + succeeded
            failed = [e for e in (prior.get("failed") or [])
                      if _entry_base(e) not in ran] + failed
        n = len(failed)
        note = "" if not n else "{} section(s) missing from the thread".format(n)
        after = _alert_after_for(per_office)
        if after:
            note += " — DEFERRED on ORDERLOG freshness; the 8:30 floor pass " \
                    "posts them (no alert before {})".format(after[11:16])
        mid = _manifest_id(office)
        retry = (["--office", office, "--post"] if mid != "b2b_metrics"
                 else ["--all", "--post"])
        run_manifest.write_manifest(
            mid, failed=failed, succeeded=succeeded,
            retry_args=retry, kind="section", note=note,
            alert_after=after)
    except Exception:  # noqa: BLE001 — never let bookkeeping sink the report
        pass


def _office_channels_label(o: B2BOffice) -> str:
    """'Office — #chan1 + #chan2' for the Hub card's per-office checklist row —
    every channel this office posts into (fan-out plans, else primary +
    mirrors), so a newly added channel is visible on the card (Megan
    2026-08-20)."""
    plans = getattr(o, "channel_plans", ()) or ()
    names = [(p.get("channel_name") or p.get("channel_id") or "").strip()
             for p in plans]
    names = [n for n in names if n]
    if not names:
        names = [o.channel_name] if o.channel_name else []
        for _cid, _n in (getattr(o, "mirror_channels", ()) or ()):
            if _n and _n not in names:
                names.append(_n)
    return "{} — {}".format(o.label, " + ".join(names)) if names else o.label


_STATUS_FILE = Path(__file__).resolve().parents[2] / "output" / "b2b_metrics" / "_posted_today.json"


def _record_office_status(o: B2BOffice, *, ok: bool, error: str = "") -> None:
    """Best-effort per-office ✅/❌ row for the Hub card (same shape the
    office_metrics + tracker cards use: {date, channels: [{label, ok,
    error}]}). Read-modify-write keyed by the office's row label; resets on a
    new day; never fails the run."""
    try:
        import json as _json
        _STATUS_FILE.parent.mkdir(parents=True, exist_ok=True)
        today = dt.date.today().isoformat()
        data = {}
        if _STATUS_FILE.exists():
            try:
                data = _json.loads(_STATUS_FILE.read_text(encoding="utf-8"))
            except (ValueError, OSError):
                data = {}
        if data.get("date") != today:
            data = {"date": today, "channels": []}
        key = _office_channels_label(o)
        rows = [r for r in (data.get("channels") or []) if r.get("label") != key]
        rows.append({"label": key, "ok": bool(ok), "error": (error or "")[:200]})
        data["channels"] = rows
        _STATUS_FILE.write_text(_json.dumps(data, indent=2), encoding="utf-8")
    except Exception:  # noqa: BLE001 — the checklist must never fail a run
        pass


def header_title(o: B2BOffice, day: dt.date) -> str:
    return "{} {:02d}/{:02d}/{}".format(THREAD_TITLE, day.month, day.day, day.year)


def header_text(o: B2BOffice, day: dt.date) -> str:
    # short_header (Carlos 2026-09-05): parent = title + date only; the
    # section list posts as the thread's first reply (contents_text) instead.
    if o.short_header:
        return "*{}*".format(header_title(o, day))
    lines = ["*{}*".format(header_title(o, day))]
    lines += ["{} {}".format(i["emoji"], i["title"])
              for i in expected_items(o)]
    return "\n".join(lines)


def _delete_prior_upload(client, chan: str, thread_ts: str, filenames: set,
                         day: dt.date, log=print) -> int:
    """--replace: delete THIS bot's earlier upload(s) of the same file name(s)
    in this thread today, so the corrected image takes its place instead of
    landing as a second copy. Lucy can't read these channels' history, but
    files.list shows her own uploads + the rooms they're in, and files.info
    says which thread. Raises if the lookup itself fails — the caller then
    posts nothing rather than a duplicate."""
    me = client.auth_test().get("user_id")
    oldest = int(dt.datetime.combine(day, dt.time(0, 0)).timestamp())
    found, page = [], 1
    while True:
        resp = client.files_list(user=me, ts_from=str(oldest), count=100,
                                 page=page)
        for f in resp.get("files", []):
            rooms = ((f.get("channels") or []) + (f.get("groups") or [])
                     + (f.get("ims") or []))
            if chan in rooms and f.get("name") in filenames:
                found.append(f["id"])
        paging = resp.get("paging") or {}
        if page >= int(paging.get("pages") or 1):
            break
        page += 1
    deleted = 0
    for fid in found:
        info = client.files_info(file=fid).get("file") or {}
        posts = [pm for sh in (info.get("shares") or {}).values()
                 for ch, pms in sh.items() if ch == chan for pm in pms]
        if not any(pm.get("thread_ts") == thread_ts for pm in posts):
            continue                      # same name, some other thread/day
        client.files_delete(file=fid)
        for pm in posts:
            if pm.get("thread_ts") == thread_ts and pm.get("ts"):
                try:
                    client.chat_delete(channel=chan, ts=pm["ts"])
                except Exception:  # noqa: BLE001 — files_delete may take it
                    pass
        deleted += 1
        log("  [{}] replaced: deleted earlier {}".format(chan, info.get("name")))
    return deleted


def refresh_header(o: B2BOffice, day: dt.date, log=print) -> int:
    """Rewrite today's PARENT post in place so its section list matches what
    the thread now carries (Megan 2026-11-13: a section added mid-day landed
    in the thread but the header didn't list it). Edits only; never posts a
    new parent. Returns how many headers were updated."""
    from automations.shared import slack_metrics_post as smp
    import automations.b2b_quality.run as bq
    client = smp._client()
    targets = [o.channel_id] + [c for c, _n in o.mirror_channels
                                if c != o.channel_id]
    n = 0
    for chan in targets:
        ts = bq._load_state(day, chan).get("thread_ts")
        if not ts:
            log("  [{}] no thread today — nothing to refresh".format(chan))
            continue
        client.chat_update(channel=chan, ts=ts, text=header_text(o, day))
        log("  [{}] header refreshed (ts={})".format(chan, ts))
        n += 1
    return n


def contents_text(o: B2BOffice) -> str:
    """The section list a short_header office posts INSIDE the thread."""
    return "\n".join("{} {}".format(i["emoji"], i["title"])
                     for i in expected_items(o))


# Offices that get the Revenue Board WITHOUT the rest of Carlos's rep_boards
# set (Jamis 2026-10-06, via Carlos: "jamis said he asked for the revenue
# board"). It's first in ITEMS, so it opens their thread like Carlos's.
# Darius 2026-12-23: Jamis asked for his thread to be the "same as me".
REVENUE_BOARD_OFFICES = {"jamis", "darius"}

# Offices that asked for the Fiber CRU Activation Rate section (activation
# board filtered to NEW INTERNET + CRU). Eveliz 2026-10-06.
FIBER_CRU_OFFICES = {"eveliz"}

# 📆 Activations Scheduled Today (Raf 2026-11-10). ON since Eve 11/10 ("prendelo
# para b2b tambien"): posts in every B2B thread. False takes it back out of the
# 4am threads; `--only activations_today` still runs it for a DM sample.
ACTIVATIONS_TODAY_LIVE = True


def expected_items(o: B2BOffice) -> list:
    """The sections this office's parent post ENUMERATES — the completeness
    contract. Used both to build the header and to reconcile expected-vs-actual,
    so the two can never drift. Items that post even when blank
    (`post_when_blank`, e.g. Out of Bounds) ARE expected — an empty-but-posted
    section still lands in the thread, so it's never a miss.

    Order + inclusion come from the office's Thread Builder plan
    (thread_plans.json) when one exists — a saved plan lists exactly the included
    section ids in post order and may even re-add a section skip_views drops. With
    NO plan (the default), this is byte-for-byte the old behavior: every ITEM
    except the ones this office gates out via `skip_views`."""
    from automations.shared import thread_plans as tp
    default = [i for i in ITEMS if i["id"] not in o.skip_views
               and (i["id"] != "activations_today" or ACTIVATIONS_TODAY_LIVE)
               and (i["id"] not in ("churn_by_rep", "activation_revenue",
                                    "revenue_board", "pending_orders")
                    or o.rep_boards
                    or (i["id"] == "revenue_board"
                        and o.key in REVENUE_BOARD_OFFICES))
               and (i["id"] != "fiber_cru_activation"
                    or o.key in FIBER_CRU_OFFICES)
               and (i["id"] != "knocks" or bool(o.knocks_office))]
    # rep_boards offices post in CARLOS'S ORDER (2026-09-14, dictated in
    # full): money first, then activations, then churn (customer churn ahead
    # of the rate boards), then the log. sales_metrics went unmentioned in
    # his list — kept at #2 rather than silently dropped. Sections not named
    # here append at the end, so a future ITEMS addition can never vanish.
    if o.rep_boards:
        want = ["revenue_board", "sales_metrics", "order_tiered_bonus",
                "activation_overview", "activation_revenue",
                "activation_rate", "activation_by_rep", "pending_orders",
                "customer_churn",
                "churn_wireless", "churn_by_rep", "order_log",
                "out_of_bounds"]
        rank = {sid: i for i, sid in enumerate(want)}
        default.sort(key=lambda it: rank.get(it["id"], len(want)))
    # KNOCKS LEFT THIS THREAD for the offices on Lucy ECO (Raf 2026-12-13): they
    # have their own "Daily Knocks + Weekly Knocks" thread in the same room
    # (icd_alerts.knocks_morning). An office not on ECO keeps the section here.
    return [i for i in tp.resolve_sections("b2b", o.key, ITEMS, default,
                                           id_key="id")
            if i["id"] != "knocks" or not _own_knocks_thread(o.key)]


def _own_knocks_thread(key: str) -> bool:
    try:
        from automations.icd_alerts import knocks_morning
        return knocks_morning.covers(key)
    except Exception:  # noqa: BLE001 — unsure: keep the section where it was
        return False


def expected_ids(o: B2BOffice) -> list:
    return [i["id"] for i in expected_items(o)]


# --- "has this office ever had data for this section?" -----------------------
# The discriminator between a NEW office that has nothing yet and a working
# section that broke. Both render blank; they need opposite handling.
#
# Megan 2026-08-17 asked for a blank render to page ("I also should have been
# alerted"), and that stays true for a section that HAS produced data. But
# Sabrina (onboarded 2026-08-26) was enrolled in wireless/INT/AIR churn before
# her office had any, so all three rendered blank, and the same-day cost was:
# a silent hole in her thread, a 🚨 incident, and the ONE shared b2b-metrics Hub
# card reading "partial" for Carlos, Atef and Jamis too — every morning, forever,
# until somebody remembered to go and re-enrol her. Megan 2026-08-27: "if there
# isn't data yet, it should just say that and then when the data comes in start
# posting it. We can't remember to go in and check to add all metrics."
#
# Lives under output/ (git-ignored, machine-local) — b2b_metrics only ever runs
# on Lucy 2, so one machine owns it. It is written on every successful post, so
# a lost file self-heals on the next good day; the only cost of losing it is that
# a section which breaks THAT SAME day reads as never-having-data and stays quiet
# once. Deliberately that direction: the alternative (assume everything has had
# data) would page for every genuinely-new office, which is the bug being fixed.
_EVER_POSTED = REPO_ROOT / "output" / "b2b_metrics" / "_ever_posted.json"

# Thread-state key for the "no data yet" NOTE of a section. The real section id
# must never land in `posted` (see the note loop in run()), so the note gets its
# own key — and every reader of the thread state has to know the difference.
_NODATA_SUFFIX = "__nodata"


def _nodata_key(section_id: str) -> str:
    return "{}{}".format(section_id, _NODATA_SUFFIX)


def _load_ever_posted() -> dict:
    try:
        return json.loads(_EVER_POSTED.read_text())
    except Exception:  # noqa: BLE001 — missing/corrupt is "nothing recorded yet"
        return {}


def _slice_is_plausible(o: B2BOffice, section_id: str, log=print) -> bool:
    """Could this office's filter value match Tableau AT ALL for this section?

    "No data yet" is a promise that the office is NEW, not that the report is
    broken — so it must never be the answer when the slice value itself cannot
    match. Sabrina cost nine days to that (2026-08-26 → 09-04): her
    `owner_office` was recorded as `Sabrina Alicea Alisei Inc.` while Tableau
    spells it `SABRINA ALICEA [alisei, inc.]`. Every churn board came back
    blank, the quiet path called it a new office with nothing to show, and
    nobody looked. It was a typo wearing a friendlier label — and her Activation
    Rate, which slices on the same field, was wrong the whole time too.

    The check is deliberately SHAPE-only and deliberately narrow: Tableau's
    "Owner & Office" values are `NAME [office]`, so a value carrying no bracket
    is one nothing can ever match. It does NOT try to verify the name is the
    right person — that needs Tableau, and a probe that reaches the network here
    would turn every new office's first morning into a slow one.

    Sections that slice on plain "Owner Name" (Sales Metrics, Out of Bounds) are
    unaffected: that field takes a bare name, so there is no shape to check and
    this returns True for them.

    Returns True when nothing is provably wrong — the safe direction. A false
    "plausible" only restores today's behaviour; a false "implausible" would
    page a genuinely new office, which is the noise this whole path exists to
    avoid."""
    from automations.b2b_metrics.offices import OWNER_OFFICE_FIELD, VIEW_META
    # An override view captured AS-IS sends no slice at all (the exact condition
    # capture._sliced_url branches on), so its value is never on the wire and
    # judging it would be judging something unused. Carlos is precisely this:
    # his churn rides CarlosLocalOfficeEXPANDEDCHURN and his `owner_office` is
    # deliberately blank — flagging him would be a wrong answer about a section
    # that works.
    if o.is_override(section_id) and section_id not in o.slice_overrides:
        return True
    field = (VIEW_META.get(section_id) or {}).get("filter_field", "")
    if field != OWNER_OFFICE_FIELD:
        return True                     # sliced on a bare name — nothing to check
    value = (o.slice_value(field) or "").strip()
    if "[" in value and "]" in value:
        return True
    log("  ⚠ [{}] {}'s {} is {!r} — Tableau spells these 'NAME [office]', so "
        "this value can never match and the blank is a MISCONFIGURATION, not a "
        "new office.".format(section_id, o.key, OWNER_OFFICE_FIELD, value))
    return False


def has_ever_posted(office_key: str, section_id: str) -> bool:
    return bool(_load_ever_posted().get(office_key, {}).get(section_id))


def record_ever_posted(office_key: str, section_id: str, day) -> None:
    """Best-effort — never let bookkeeping cost a post that already happened."""
    try:
        blob = _load_ever_posted()
        blob.setdefault(office_key, {})[section_id] = (
            day.isoformat() if hasattr(day, "isoformat") else str(day))
        _EVER_POSTED.parent.mkdir(parents=True, exist_ok=True)
        _EVER_POSTED.write_text(json.dumps(blob, indent=2, sort_keys=True))
    except Exception:  # noqa: BLE001
        pass


def _out_dir(o: B2BOffice) -> Path:
    d = REPO_ROOT / "output" / "b2b_metrics" / o.key
    d.mkdir(parents=True, exist_ok=True)
    return d


def _dm_captures(captured: dict, user: str, o: B2BOffice, day: dt.date,
                 log=print) -> None:
    """DM the captured artifacts to ONE user for review (dry-run only). Rejects
    channel ids so a preview can never become a channel post."""
    from automations.shared import slack_metrics_post as smp
    u = (user or "").strip()
    if not u.upper().startswith("U"):
        raise ValueError("refusing: {!r} is not a user id".format(u))
    exp = expected_items(o)
    # + a pre-launch section run by --only (not in the live list yet).
    for item in exp + [i for i in ITEMS if i["id"] in captured and i not in exp]:
        path = captured.get(item["id"])
        if not path:
            continue
        for p in (path if isinstance(path, (list, tuple)) else [path]):
            smp.dm_user_with_file(
                p, user=u, file_name=p.name,
                comment="{} *{}* — B2B Metrics preview ({}). Not posted.".format(
                    item["emoji"], item["title"], o.label))
        log("  DM'd {}".format(item["id"]))


def run(o: B2BOffice, *, post: bool, only: str = None, dm: str = None,
        channel_override: str = None, today: dt.date = None, force: bool = False,
        new_thread: bool = False, replace: bool = False, log=print) -> dict:
    # --replace re-posts a section that is already in the thread, deleting
    # the earlier copy first — so it implies force for what it touches.
    force = force or replace
    today = today or dt.date.today()
    out_dir = _out_dir(o)
    # Capture/post in the SAME resolved order the header enumerates (plan-aware,
    # or today's ITEMS-minus-skip_views default). --only narrows to one section.
    items = [i for i in expected_items(o) if not only or i["id"] == only]
    if only == "activations_today" and not items:      # pre-launch sample
        items = [i for i in ITEMS if i["id"] == only]

    log("B2B Metrics — {} — {}  ({})".format(
        o.label, today, "POST" if post else "DRY-RUN"))
    log("  header: {}".format(header_title(o, today)))

    # Pre-capture skip (retry/floor passes): drop any item already in EVERY
    # target thread today, so a later pass re-pulls the ~120MB ORDERLOG export
    # and re-shoots the Tableau images ONLY for the still-missing sections
    # (normally just the deferred order-log), not the whole thread. Cheap: thread
    # state is a Sheet read, no Slack client. Skipped under --force (which exists
    # to re-post) and --channel (a verification post with its own scratch thread).
    if (post and not force and not new_thread and not channel_override
            and not getattr(o, "channel_plans", ())):
        import automations.b2b_quality.run as _bq
        _tgts = [o.channel_id] + [c for c, _n in o.mirror_channels
                                  if c != o.channel_id]
        _done = [set(_bq._load_state(today, c).get("posted") or []) for c in _tgts]
        _done_all = set.intersection(*_done) if _done else set()
        if _done_all:
            _skip = [i["id"] for i in items if i["id"] in _done_all]
            items = [i for i in items if i["id"] not in _done_all]
            if _skip:
                log("  already in every thread — skip capture: {}".format(
                    ", ".join(_skip)))
        if not items:
            # SCOPE: a --only pass speaks for the section it ran and NOTHING
            # else. This used to report on every expected section, so a
            # one-section repair that found its section already posted rewrote
            # the office's whole record — and _write_manifest's scoped merge
            # believed it (2026-08-28: `--only out_of_bounds` re-flagged
            # Sabrina's three no-data churns as missing and paged for them).
            _exp = [i["id"] for i in expected_items(o)
                    if not only or i["id"] == only]
            # A section whose "no data yet" NOTE is in the thread is NOT a miss.
            # Its real id deliberately stays OUT of `posted` (so the section is
            # attempted again tomorrow and notices the day data arrives), which
            # left it looking permanently missing from here — the one place that
            # reads the thread state instead of running the capture.
            _nd = {s[:-len(_NODATA_SUFFIX)] for s in _done_all
                   if s.endswith(_NODATA_SUFFIX)}
            log("  nothing new — every expected section already in today's thread")
            return {"thread_ts": None, "posted": [], "deferred": [],
                    "no_data": [i for i in _exp if i in _nd],
                    "present": [i for i in _exp if i in _done_all],
                    "missed": [i for i in _exp
                               if i not in _done_all and i not in _nd]}

    # 1) capture everything first (so a capture crash never leaves a
    #    half-posted thread), continue-on-failure.
    captured = {}
    deferred = []       # sections held back on ORDERLOG freshness (not failures)
    no_data = []        # sections this office has never had data for (not failures)
    empty_day = {}      # section id -> note text: a PROVEN-empty day (not a miss)
    for item in items:
        try:
            # `today` reaches the capture so --today moves the WEEK too, not
            # just the thread it posts into. Without it a backfill run pinned
            # whatever week the wall clock said and quietly rendered a
            # different week than the thread it was landing in.
            path = item["capture"](o, out_dir, log, today)
            captured[item["id"]] = path
            log("  [{}] {}".format(
                item["id"],
                " + ".join(p.name for p in path)
                if isinstance(path, (list, tuple))
                else (path.name if path else "no artifact")))
        except NoKnocksLogged as nk:
            # Proven zero: the pull finished and nobody knocked. One line in
            # the thread (like the D2D "No data available"), never a blank board.
            day = nk.args[0]
            log("  [{}] no knocks logged {} (verified empty)".format(
                item["id"], day))
            captured[item["id"]] = None
            empty_day[item["id"]] = "{} *{}* — {} {} — no knocks logged".format(
                item["emoji"], item["title"], day.strftime("%b"), day.day)
        except OrderLogNotFresh as nf:
            # Not a failure — the extract just hasn't landed. A later floor pass
            # posts it once it's in. Logged as DEFERRED so it doesn't read as a
            # crash (and doesn't spew a traceback).
            log("  [{}] DEFERRED — {}".format(item["id"], nf))
            captured[item["id"]] = None
            deferred.append(item["id"])
        except WeekFilterNotApplied as wf:
            # A REAL miss, not a deferral: the view rendered a week we didn't ask
            # for, so the image can't be trusted. One line, no traceback — the
            # message already says everything. It stays out of `deferred`, so
            # _alert_after_for pages immediately instead of waiting on the floor
            # pass. post_when_blank does NOT rescue this: it exists for a
            # verified-empty week, not an unverifiable one.
            log("  [{}] SKIPPED (wrong week): {}".format(item["id"], wf))
            captured[item["id"]] = None
        except BlankRender as br:
            # Two very different things render blank, and they need opposite
            # handling — see _EVER_POSTED above.
            captured[item["id"]] = None
            week = None
            if item["id"] in WEEK_SALES_SECTIONS:
                week = week_proven_empty(o, out_dir, log=log, today=today)
            if week:
                # No sales yet this week, proven by the order log: one line in
                # the thread, like a day with no knocks. Not a miss.
                span = " \u2013 ".join("{} {}".format(d.strftime("%b"), d.day)
                                    for d in sorted(set(week)))
                log("  [{}] no sales {} (proven by the order log)".format(
                    item["id"], span))
                empty_day[item["id"]] = "{} *{}* \u2014 no sales yet this week " \
                    "({})".format(item["emoji"], item["title"], span)
            elif has_ever_posted(o.key, item["id"]):
                # This section HAS produced data for this office and now doesn't:
                # a real regression. Unchanged loud path — a reportable miss that
                # lands in `missed` -> _write_manifest -> the 🚨 in
                # #claudecorrections-and-requests (Megan 2026-08-17). Deliberately
                # NOT deferred, so it pages now, not after the floor pass.
                log("  [{}] SKIPPED (blank render): {}".format(item["id"], br))
            elif _slice_is_plausible(o, item["id"], log=log):
                # Never had data here: the office is new to this section, not
                # broken. Say so in the thread, don't page, don't drag the shared
                # Hub card — and keep attempting it every morning, so the day the
                # data arrives it posts itself with nobody re-enrolling anything.
                log("  [{}] NO DATA YET (never posted for {}) — {}".format(
                    item["id"], o.key, br))
                deferred.append(item["id"])
                no_data.append(item["id"])
            else:
                # The quiet path REFUSED it — this office's slice value can't
                # match Tableau, so "no data yet" would be a lie that costs
                # nobody's attention and never heals. Page it like the
                # regression it is. See _slice_is_plausible.
                log("  [{}] SKIPPED (blank render, and this office's slice "
                    "value looks wrong — NOT 'no data yet'): {}".format(
                        item["id"], br))
        except Exception as e:  # noqa: BLE001 — one item must not kill the rest
            if item["id"] == "knocks" and "access request pending" in str(e):
                # OWNERVILLE ACCESS NOT GRANTED YET (2026-11-13, Sabrina). Our
                # office-access request still says "Request Sent", so there is
                # nothing we can pull until the owner approves it. That is the
                # same situation as an office new to a section: say "no data
                # yet" in the thread, don't page, and keep trying every
                # morning — the day access lands it posts by itself. Same call
                # the intraday knocks made (knocks_intraday.run.access_pending).
                log("  [knocks] NO DATA YET — ownerville access request still "
                    "pending for {}".format(o.knocks_office))
                captured[item["id"]] = None
                deferred.append(item["id"])
                no_data.append(item["id"])
                continue
            log("  [{}] FAILED:".format(item["id"]))
            for ln in traceback.format_exc().splitlines()[-6:]:
                log("      " + ln[:180])
            captured[item["id"]] = None

    if not post:
        ready = [k for k, v in captured.items() if v]
        for sid, text in empty_day.items():
            log("  [{}] would post: {}".format(sid, text))
        log("")
        log("  DRY-RUN — captured {}/{}: {}".format(
            len(ready), len(items), ", ".join(ready)))
        if no_data:
            log("  NO DATA YET (would post a note, not an image): {}".format(
                ", ".join(no_data)))
        if dm:
            _dm_captures(captured, dm, o, today, log=log)
        return {"captured": ready, "posted": [], "deferred": deferred,
                "no_data": no_data}

    # 2) post — reuse b2b_quality's thread_state so we join the SAME thread and
    #    survive this channel's no-history-read limitation.
    from automations.shared import slack_metrics_post as smp
    import automations.b2b_quality.run as bq
    client = smp._client()
    # channel_override lets a VERIFICATION post go to a scratch/DM instead of
    # the office's real channel — proves the full threaded post path without
    # touching Carlos's live thread. A DM user id (U…) is opened into a channel.
    cid = o.channel_id
    # chan_items: channel_id -> set(item ids to post there). None = post every
    # captured item to every target (mirror behaviour / single channel).
    chan_items = None
    if channel_override:
        cid = (client.conversations_open(users=channel_override)["channel"]["id"]
               if channel_override.upper().startswith("U") else channel_override)
        log("  channel OVERRIDE -> {}".format(cid))
        targets = [cid]                 # a verification post goes ONLY there
    elif getattr(o, "channel_plans", ()):
        # FAN-OUT: each channel gets ONLY its enrolled metrics' sections. A section
        # NO plan claims and that the owner didn't enroll is NOT posted (the post
        # loop skips any item outside every channel's set). Only ALWAYS-ON sections
        # (Out of Bounds posts even when empty) fall through to the primary channel.
        from automations.b2b_metrics.offices import items_for_report_keys
        _ALWAYS_ON = {"out_of_bounds", "knocks"}
        chan_items, claimed = {}, set()
        for p in o.channel_plans:
            ids = items_for_report_keys(p.get("report_keys") or [])
            chan_items[p["channel_id"]] = set(ids)
            claimed |= ids
        fallthrough = (_ALWAYS_ON & {i["id"] for i in items}) - claimed
        if fallthrough:
            chan_items.setdefault(cid, set()).update(fallthrough)
        targets = list(chan_items.keys())
        log("  fan-out -> {} channels".format(len(targets)))
    else:
        # MIRRORS get the SAME captured set. Slack threads are per-channel, so
        # each target keeps its own daily thread + its own posted-state (dedup is
        # per channel). Captures already happened above, so a mirror costs one
        # upload per item — no extra Tableau work.
        targets = [cid] + [c for c, _name in o.mirror_channels if c != cid]

    posted = []
    per_chan_posted = []      # set of item ids in each target's thread
    first_ts = None
    for chan in targets:
        state = bq._load_state(today, chan)
        already = list(state.get("posted") or [])
        ts = state.get("thread_ts") or bq.find_thread_ts(client, chan, today)
        # --new-thread: abandon the stored thread and open a fresh one. Needed
        # when the stored ts no longer names a live message in THIS channel —
        # a deleted parent, or a ts that belongs to another channel. Slack does
        # not error on that: files_upload_v2 quietly drops thread_ts and the
        # section lands at CHANNEL ROOT, so the thread silently unravels into
        # loose images (Jamis, 2026-08-01). We can't detect it by reading —
        # Lucy's token can't read these channels — so this is the manual lever.
        if new_thread:
            log("  [{}] --new-thread: ignoring stored ts={}".format(chan, ts))
            ts, already = None, []
        if not ts:
            ts = client.chat_postMessage(
                channel=chan, text=header_text(o, today)).get("ts")
            bq._save_state(today, chan, ts, already)
            log("  [{}] opened thread ts={}".format(chan, ts))
            if o.short_header:
                # The section list lives inside the thread now. Posted only at
                # thread creation, so retry passes never repeat it; best-effort
                # because a missing contents line must never sink the sections.
                try:
                    client.chat_postMessage(channel=chan, thread_ts=ts,
                                            text=contents_text(o))
                except Exception as e:  # noqa: BLE001
                    log("  [{}] contents reply failed: {}".format(chan, e))
        if first_ts is None:
            first_ts = ts
        for item in items:
            # Fan-out: only post this channel's own sections (chan_items is None in
            # the mirror/single case → every item goes to every target as before).
            if chan_items is not None and item["id"] not in chan_items.get(chan, set()):
                continue
            path = captured.get(item["id"])
            if not path:
                continue
            if item["id"] in already and not force:
                log("  [{}] {} already in thread — skip".format(chan, item["id"]))
                continue
            caption = "{} *{}*".format(item["emoji"], item["title"])
            # A section may be a PAIR of images (pending_orders splits past
            # 20 rows — Carlos 2026-09-13); both ride ONE message so the
            # thread stays one reply per section and dedup stays one id.
            paths = list(path) if isinstance(path, (list, tuple)) else [path]
            if replace and item["id"] in already:
                try:
                    n_del = _delete_prior_upload(client, chan, ts,
                                                 {p.name for p in paths},
                                                 today, log=log)
                except Exception as e:  # noqa: BLE001
                    n_del, why = 0, str(e)[:160]
                else:
                    why = "earlier copy not found in this thread"
                if not n_del:
                    # Couldn't find/delete the old one: post NOTHING rather
                    # than a second copy next to it.
                    log("  [{}] {} replace FAILED, not reposting: {}".format(
                        chan, item["id"], why))
                    continue
            client.files_upload_v2(
                channel=chan, thread_ts=ts, initial_comment=caption,
                file_uploads=[{"file": str(p), "filename": p.name}
                              for p in paths])
            posted.append(item["id"])
            already.append(item["id"])
            bq._save_state(today, chan, ts, already)  # after EACH, crash-safe
            # From now on a BLANK render of this section for this office is a
            # REGRESSION, not a new office with nothing yet — so it pages.
            record_ever_posted(o.key, item["id"], today)
            time.sleep(POST_SETTLE_SEC)               # let Slack finalize this
            log("  [{}] {} posted".format(chan, item["id"]))

        # A PROVEN-EMPTY day (knocks: the pull finished, nobody knocked) is
        # different from "no data yet": the section IS delivered — its one line
        # is the answer — so the real id goes into today's posted state and
        # counts as present. Retry passes then don't re-pull it all morning.
        for sid, text in empty_day.items():
            if chan_items is not None and sid not in chan_items.get(chan, set()):
                continue
            if sid in already and not force:
                continue
            try:
                client.chat_postMessage(channel=chan, thread_ts=ts, text=text)
            except Exception as e:  # noqa: BLE001
                log("  [{}] {} empty-day line failed: {}".format(
                    chan, sid, str(e)[:120]))
                continue
            already.append(sid)
            bq._save_state(today, chan, ts, already)
            log("  [{}] {} empty-day line posted".format(chan, sid))

        # A section with no data yet gets ONE line rather than a silent gap, so
        # the thread explains itself to the office reading it. Tracked under a
        # SEPARATE '<id>__nodata' key: the real section id must stay OUT of
        # `already`, or the pre-capture dedup would skip it tomorrow and it would
        # never notice the data arriving — the whole point of this path.
        for sid in no_data:
            if chan_items is not None and sid not in chan_items.get(chan, set()):
                continue
            note_key = _nodata_key(sid)
            if note_key in already and not force:
                continue
            meta = next((i for i in items if i["id"] == sid), None)
            if not meta:
                continue
            try:
                client.chat_postMessage(
                    channel=chan, thread_ts=ts,
                    text="{} *{}* — no data yet for this office. It will post "
                         "automatically on the first day there is data; nothing "
                         "to do.".format(meta["emoji"], meta["title"]))
            except Exception as e:  # noqa: BLE001 — a note must never sink a run
                log("  [{}] {} no-data note failed: {}".format(
                    chan, sid, str(e)[:120]))
                continue
            already.append(note_key)
            bq._save_state(today, chan, ts, already)
            log("  [{}] {} no-data note posted".format(chan, sid))
        per_chan_posted.append(set(already))
    ts = first_ts

    # Completeness across EVERY target (primary + mirrors): an item counts as
    # present only if it's in ALL their threads, so a mirror that missed one still
    # reads as partial rather than green. Drives the card pill: all present ->
    # green, some missed -> orange (partial), none present -> red (failed).
    all_present = (set.intersection(*per_chan_posted) if per_chan_posted else set())
    present = [i["id"] for i in items if i["id"] in all_present]
    # `no_data` is NOT a miss. An office that has never had data for a section
    # has nothing to deliver, so counting it would turn the ONE shared
    # b2b-metrics card "partial" for every office — Carlos, Atef and Jamis went
    # amber all day on 2026-08-27 because Sabrina, onboarded the night before,
    # had no churn yet. It still isn't `present` (nothing was posted), so it is
    # reported on its own and stays out of both buckets.
    _nd = set(no_data)
    missed = [i["id"] for i in items
              if i["id"] not in all_present and i["id"] not in _nd]
    if missed:
        log("  MISSED (not in every thread): {}".format(", ".join(missed)))
    if no_data:
        log("  NO DATA YET (noted in thread, not a miss): {}".format(
            ", ".join(no_data)))
    return {"thread_ts": ts, "posted": posted, "present": present,
            "missed": missed, "deferred": deferred, "no_data": no_data}


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="b2b_metrics.runner")
    ap.add_argument("--office", default=None)
    ap.add_argument("--all", dest="all_offices", action="store_true",
                    help="run EVERY office in the table (the morning batch); one "
                         "office failing doesn't stop the rest, and a single Hub "
                         "publish reflects all of them.")
    ap.add_argument("--post", action="store_true",
                    help="capture AND post (default: capture only)")
    ap.add_argument("--dry-run", action="store_true",
                    help="capture to output/, no post (explicit form of default)")
    ap.add_argument("--only", default=None, help="run a single item by id")
    ap.add_argument("--dm", default=None, metavar="USER_ID",
                    help="DM the captured artifacts to ONE user for review (dry-run)")
    ap.add_argument("--channel", default=None, metavar="ID_OR_USER",
                    help="post to THIS channel/DM instead of the office's real "
                         "channel (verification of the post path)")
    ap.add_argument("--no-crop", action="store_true",
                    help="skip crop-to-last-rep on Churn/Activation (diagnostic — "
                         "shows the full captured image)")
    ap.add_argument("--replace", action="store_true",
                    help="with --post: delete today's earlier copy of each "
                         "section in the thread, then post the new one")
    ap.add_argument("--refresh-header", action="store_true",
                    help="edit today's parent post(s) so the section list "
                         "matches the current items; posts nothing new")
    ap.add_argument("--check", action="store_true",
                    help="validate the office table and exit")
    ap.add_argument("--probe-week", action="store_true",
                    help="DIAGNOSTIC: load the week-pinned view once per URL "
                         "variant and report which one actually moves the week. "
                         "Captures nothing, posts nothing.")
    ap.add_argument("--probe-dump", action="store_true",
                    help="with --probe-week: skip the variants and DUMP the "
                         "loaded view's text + labelled controls (tagged TXT| "
                         "LBL| SEL| for logtail), to find the week control when "
                         "no URL filter moves it.")
    ap.add_argument("--probe-filters", action="store_true",
                    help="with --probe-week: open EACH quick filter on the "
                         "dashboard and print the field its options belong to, "
                         "so the week dropdown can be told apart from the "
                         "'(All)' ones that share a similar option list.")
    ap.add_argument("--probe-csv", action="store_true",
                    help="DIAGNOSTIC: fetch the view's DIRECT .csv for the "
                         "target week, the next week and the prior one, and "
                         "print the rows. Proves whether the week filter "
                         "applies on the data path (it can't inherit the "
                         "signed-in user's remembered view state).")
    ap.add_argument("--probe-url", action="append", default=[],
                    metavar="CSV_URL",
                    help="DIAGNOSTIC: fetch this direct .csv view URL (repeat "
                         "for more) and print its header + the rows matching "
                         "--probe-needle. Posts nothing.")
    ap.add_argument("--probe-needle", default="hidalgo")
    ap.add_argument("--new-thread", action="store_true",
                    help="abandon today's stored thread and open a fresh one "
                         "(use when the parent was deleted or the sections "
                         "landed at channel root instead of in the thread)")
    ap.add_argument("--force", action="store_true",
                    help="re-post even items already in today's thread state "
                         "(backfill a fixed item over a bad one). Pair with "
                         "--only so ONLY that item re-posts, not the whole thread.")
    ap.add_argument("--require-fresh", action="store_true",
                    help="EARLY/scheduled passes: DEFER the order-log sections "
                         "(#8 Order Log, #9 Activation Report Overview) when the "
                         "ORDERLOG extract hasn't reached the prior completed day, "
                         "so a stale log isn't posted. The 8 non-order-log items "
                         "post regardless. A later FLOOR pass (this flag OMITTED) "
                         "posts whatever the extract has, so the sections are "
                         "never permanently absent — mirrors box_order_log's 7:00 "
                         "--require-fresh + 8:30 floor.")
    ap.add_argument("--today", default=None, metavar="YYYY-MM-DD")
    args = ap.parse_args(argv)

    if args.no_crop:
        import os
        os.environ["B2B_SKIP_CROP"] = "1"


    if args.require_fresh:
        import os
        os.environ["B2B_REQUIRE_FRESH"] = "1"

    # --dry-run WINS over --post. It used to be documented as merely "the
    # explicit form of the default", which is only true when nothing else
    # supplied --post — and the orchestrator's base_args for this report ARE
    # `--all --post`. So `lucy rerun b2b_metrics --office jamis --dry-run`
    # (the command workflows/add-b2b-office.md tells you to run to VERIFY an
    # office) appended --dry-run to --post and posted for real, into live
    # office channels. Nobody typing --dry-run means "post anyway".
    if args.dry_run and args.post:
        print("  [--dry-run overrides --post — capturing only, nothing will "
              "be posted]")
        args.post = False

    if args.check:
        problems = _off.validate()
        print("office table:", "CLEAN" if not problems else "PROBLEMS")
        for p in problems:
            print("  - " + p)
        return 1 if problems else 0

    _off.assert_valid()

    if args.probe_url:
        from automations.b2b_metrics import capture as _cap
        return _cap.probe_urls(args.probe_url, args.probe_needle)

    if args.probe_csv:
        from automations.b2b_metrics import capture as _cap
        return _cap.probe_csv(_off.get(args.office or "carlos"),
                              today=(dt.date.fromisoformat(args.today)
                                     if args.today else None))

    if args.probe_week:
        # One office only — the probe is about the VIEW, not the roster, and
        # every office reads the same OutofBoundsReport.
        from automations.b2b_metrics import capture as _cap
        return _cap.probe_week(_off.get(args.office or "carlos"),
                               dump=("filters" if args.probe_filters
                                     else args.probe_dump),
                               today=(dt.date.fromisoformat(args.today)
                                      if args.today else None))

    if not args.office and not args.all_offices:
        print("items (in order):")
        for i in ITEMS:
            print("  {} {}".format(i["emoji"], i["title"]))
        print("\noffices:", ", ".join(_off.ORDER))
        return 0

    # Before a LIVE post, pull the latest Thread Builder edits from the shared
    # sheet into thread_plans.json so today's threads match what the admin set
    # (Megan 2026-07-27 "reference it each morning to make sure it's accurate").
    # Best-effort: no creds / a sheet hiccup just leaves the committed plans in
    # place — it must never block the morning post. Skipped on dry-run/preview.
    if args.post:
        try:
            from automations.thread_builder import sync as _tb_sync
            _tb_sync.sync(verbose=False)
        except Exception:  # noqa: BLE001 — sync must never break the report
            pass

    today = dt.date.fromisoformat(args.today) if args.today else dt.date.today()
    # An EXPLICIT --office wins over --all. The orchestrator's base_args for
    # this report are `--all --post`, and mini_control appends your flags to
    # them — so `lucy rerun b2b_metrics --office carlos --only out_of_bounds
    # --post --force` used to re-post that section into EVERY office's channel,
    # Atef's and Jamis's included. Naming one office has to mean one office.
    office_keys = ([args.office] if args.office
                   else (list(_off.ORDER) if args.all_offices else [None]))
    if args.refresh_header:
        # Edit-only: returns BEFORE any capture/post, even though the
        # orchestrator's base args carry --post.
        for k in office_keys:
            if k:
                refresh_header(_off.get(k), today)
        return 0
    # Publish to the Hub only for a REAL post run of the office's own channel —
    # not --dry-run, not a --channel verification post, and not a single-item
    # --only run (which would flip the whole card green off one item). One publish
    # for the batch (the ONE 'b2b-metrics' card covers every office).
    publishable = args.post and not args.channel and not args.only

    # The MANIFEST is a wider gate than the Hub card on purpose (Megan
    # 2026-08-25). A --only run must not flip the whole card off one item — that
    # is what `publishable` protects — but it DOES know the truth about the
    # section it just re-posted, and that truth is the only thing that can clear
    # the section from today's manifest. Gating both on `publishable` meant the
    # repair could never close the day: see _write_manifest's WHY MERGE note.
    # Still excludes --dry-run and a --channel verification post, neither of
    # which speaks for the office's real thread.
    records_manifest = args.post and not args.channel
    scoped = bool(args.only)

    # Open a live 'running' pill so the card PULSES while the offices post — gated
    # on the SAME `publishable` as the _publish_hub close below, so a --channel /
    # --only / dry run never opens a row that then never closes (Megan 2026-07-29).
    if publishable:
        _publish_running()

    statuses = []
    per_office = []     # {key, present, missed, failed} — feeds the run-manifest
    # See _budget_deadline: stop starting offices we can't finish inside the
    # orchestrator's cap, instead of being SIGKILLed with nothing recorded.
    deadline = _budget_deadline()
    slowest_office_sec = 0.0
    out_of_time = False
    for key in office_keys:
        o = _off.get(key)
        if deadline is not None and not out_of_time and per_office:
            # Only AFTER an office has finished — the first one always runs, so
            # a too-small budget still produces a thread rather than nothing.
            # The yardstick is the SLOWEST office so far, not an average: the
            # cost per office varies 3x (Carlos 7 min, Atef 20 min on
            # 2026-09-04) and an average would keep starting offices that then
            # get killed, which is the failure this exists to end.
            need = max(slowest_office_sec, _MIN_OFFICE_SEC)
            left = deadline - time.monotonic()
            if left < need:
                out_of_time = True
                print("\n⏱ OUT OF TIME — {:.0f}s of budget left, the slowest "
                      "office so far needed {:.0f}s. Stopping here so the "
                      "manifest still gets written; the remaining office(s) "
                      "are recorded as missing and the retry backfills only "
                      "them.".format(max(left, 0), need))
        if out_of_time:
            # Not a crash and not a blank: this office was never attempted. It
            # is recorded exactly like a crashed office (every expected section
            # missing) so the manifest names the sections and the `--all --post`
            # retry — which skips whatever is already in each thread — comes
            # back for precisely these.
            statuses.append("failed")
            unstarted = [args.only] if args.only else expected_ids(o)
            per_office.append({"key": key, "present": [], "missed": unstarted,
                               "deferred": [], "no_data": [], "failed": True})
            if args.post:
                _record_office_status(
                    o, ok=False, error="not started — the run ran out of its "
                                       "time budget")
            print("  [{}] NOT STARTED (out of time) — {} section(s) recorded "
                  "as missing".format(key, len(unstarted)))
            continue
        _office_started = time.monotonic()
        try:
            res = run(o, post=args.post, only=args.only, dm=args.dm,
                      channel_override=args.channel, today=today, force=args.force,
                      new_thread=args.new_thread, replace=args.replace)
            print("\nresult ({}):".format(key), res)
            missed = res.get("missed") or []
            present = res.get("present") or []
            statuses.append("success" if not missed
                            else ("partial" if present else "failed"))
            per_office.append({"key": key, "present": present, "missed": missed,
                               "deferred": res.get("deferred") or [],
                               "no_data": res.get("no_data") or [],
                               "failed": False})
            if args.post:
                _record_office_status(
                    o, ok=not missed,
                    error=("missed: " + ", ".join(missed)) if missed else "")
        except Exception:
            statuses.append("failed")
            if args.post:
                _record_office_status(o, ok=False, error="run crashed — see log")
            # The whole office run raised BEFORE (or mid) posting — treat every
            # section it was supposed to post as missing, so the manifest names
            # them rather than recording an empty (falsely-clean) office.
            # A SCOPED run only ever attempted its one section, so that is all it
            # may report missing: claiming the full set here would merge over
            # sections this run never touched and re-open a day that was clean.
            crashed_ids = [args.only] if args.only else expected_ids(o)
            per_office.append({"key": key, "present": [],
                               "missed": crashed_ids, "deferred": [],
                               "failed": True})
            if not args.all_offices:      # single-office: fail loud as before
                if records_manifest:
                    _write_manifest(per_office, scoped=scoped, office=args.office)
                if publishable:
                    _publish_hub("failed")
                raise
            traceback.print_exc()         # --all: one office must not kill the rest
        finally:
            # A crashed office still teaches us what an office can cost — it may
            # have burned twenty minutes of Tableau before it raised.
            slowest_office_sec = max(slowest_office_sec,
                                     time.monotonic() - _office_started)

    if records_manifest:
        # Record section-level completeness for the orchestrator's reconciler
        # (drives the INCOMPLETE / missing-section alert once verify is wired).
        _write_manifest(per_office, scoped=scoped, office=args.office)
    if publishable:
        # Green only if EVERY office fully posted; orange if some did; red if none.
        if all(s == "success" for s in statuses):
            status = "success"
        elif any(s in ("success", "partial") for s in statuses):
            status = "partial"
        else:
            status = "failed"
        _publish_hub(status)
    # Non-zero ONLY when an office fully failed (no parent / nothing posted) — that
    # routes to the orchestrator's FAILED/retry path. A partial run (some sections
    # missed but the thread exists) stays exit 0; its manifest failed[] drives the
    # INCOMPLETE alert instead, so a single dropped section doesn't trigger a full
    # Tableau re-auth retry of a report that mostly worked.
    return 2 if any(s == "failed" for s in statuses) else 0


if __name__ == "__main__":
    raise SystemExit(main())
