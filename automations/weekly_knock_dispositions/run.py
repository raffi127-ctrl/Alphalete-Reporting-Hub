"""Weekly Knock Dispositions — Sunday + Monday runner.

    python -m automations.weekly_knock_dispositions.run             # DRY-RUN
    python -m automations.weekly_knock_dispositions.run --live      # post
    python -m automations.weekly_knock_dispositions.run --office "Rafael Hidalgo"
    python -m automations.weekly_knock_dispositions.run 2026-08-22  # that week
    python -m automations.weekly_knock_dispositions.run --fresh     # re-pull

Dry-run is the DEFAULT — a bare run pulls + renders to output/ and cannot
post by accident (--live opts in; the two flags are mutually exclusive).

The date positional is ANY day inside the wanted Mon–Sat window; no date
means the completed week (shared.report_week — on Sunday that's the Mon–Sat
that just ended, and a Monday run still resolves to the same week, not the
empty new one).

RUNS TWICE, SAME WEEK (Raf 2026-11-16: "It should be posted Monday as welll
for the weekly view please"). Sunday posts the board into Sunday's Metrics
thread; Monday posts THE SAME week's board into Monday's. Monday's daily
🚪 Total Knocks board covers Sunday, which nobody knocks, so it always reads
"No data available" — without the Monday pass the Monday thread carries no
knock content at all, which is how Cyrus Wade's office read as missing it.
Monday costs almost nothing: every office is already in knock_week_cache
from Sunday (keyed by (office, saturday), shared across days on purpose), so
no ownerville session opens. Cadence lives in day_orchestrator/
schedule_config.json — weekdays [6, 0].

Order of work: the org-wide PSS crosstab downloads FIRST in its own Tableau
session, then ONE ownerville session (own Chrome profile — the shared one is
first-come-first-served) walks the offices. One office failing never aborts
the rest; the manifest says exactly who's missing and the retry re-runs only
them.

Each office's pull goes through shared.knock_week_cache, which the captainship
drafts build (order 24, same week, ~50 owner-slots) writes into hours earlier
on Sunday — so most offices here cost nothing, and a run where every office is
cached never opens ownerville at all. --fresh bypasses the reads.
"""
from __future__ import annotations

import argparse
import datetime as dt
import os
import sys
from pathlib import Path

try:
    sys.stdout.reconfigure(encoding="utf-8")
except Exception:  # noqa: BLE001
    pass

from automations.shared import knock_kpis
from automations.shared.report_week import week_ending
from automations.total_knocks import guests as GUESTS
from automations.total_knocks.pull import central_today
from automations.weekly_knock_dispositions import apps as A
from automations.weekly_knock_dispositions import board as B
from automations.weekly_knock_dispositions import pull as P
from automations.weekly_knock_dispositions import teams as TEAMS
from automations.weekly_knock_dispositions.offices import (
    enabled, for_this_login, key_of, own_office_owner)

REPORT_ID = "weekly_knock_dispositions"
# NO card of its own (Megan 2026-08-22): the Sunday board reports onto the
# shared Metrics card — same card daily_metrics + the office runner publish
# to. The curated map in day_orchestrator/hub_publish.py points this
# report_id there too, so the orchestrator pill can't auto-create a dupe.
CARD_ID = "office-metrics"
CARD_NAME = "Weekly Knock Dispositions"
ESTIMATED_MINUTES = 90   # ~12 offices × (6 day pulls + 6 gap calls) + 1 crosstab

REPORT_BREAKDOWN = """\
Every Sunday — and again Monday, same week, into Monday's thread — for each
configured office (offices.py):
1. Downloads ONE org-wide rep-level PRODUCT SALES SUMMARY crosstab
   (DailyRepBDreportpull) for the completed Mon–Sat week.
2. In one ownerville session: Disposition by Rep filtered to Mon–Sat via
   URL (?startDate/endDate), plus 6 daily Time Tracker calls for gap
   minutes. Talk-to = every disposition EXCEPT No answer / Inaccessible
   (Raf's rule, verified against his own sheet).
3. Renders one board per office — Rep | Total Talk To's | Avg/Day (÷6)
   | Total Apps | Avg Talk To's per App | First/Last Knock | Avg Gap/Day
   | Total Gap Hours — plus an OFFICE TOTALS row.
4. Posts each board as Lucy into that office's "Daily Knocks + Weekly Knocks"
   thread for the day it runs — Raf + Chan Park share #alphalete-sales
   (Raf 2026-08-22); every enrolled knocks/gaps office posts in its own
   metrics channel (LIVE-WIDE per Raf, same day). Structural skips (cross-
   workspace, an NDS office with no knocks and no sales) log and never
   fail the run.
   Needs a browser login? YES (warm ownerville session — runs on Lucy 1)."""
INCIDENT_KEY = f"standalone-{REPORT_ID}"     # prefix is load-bearing (notify)
# Raf 2026-08-22 (via Megan): the boards go into the EXISTING daily Metrics
# thread ("Metrics for: <date>"), not a thread of their own — Sunday's board
# reads as one more metric in the morning stack.
# MOVED 2026-12-13 (Raf's Loom): into the office's "Daily Knocks + Weekly
# Knocks" thread, with the daily board. Tue–Sat the week so far is posted there
# by automations.knocks_running_week.
THREAD_NAME = "Daily Knocks + Weekly Knocks"  # for log/manifest wording only
MEGAN = "U04G5HJBGFN"                        # --preview DM recipient
# NEW-report banner on the Metrics header, first two Sundays only (Megan
# 2026-08-22: "a NEW notification in the header thread for just tomorrow
# and next week"). 8/23 + 8/30 fire; from 9/6 the header is back to normal.
NEW_BADGE_UNTIL = dt.date(2026, 8, 31)
NEW_BADGE_LINE = ":new: 📋 *Weekly Knock Dispositions* — every Sunday"

OUT_DIR = Path("output") / "weekly_knock_dispositions"
# Own Chrome profile — the shared .browser_profile is first-come-first-served
# and this run may overlap other browser reports (same escape hatch
# other_office_knocks uses; login comes from the shared storage_state).
PROFILE_DIR = (Path(__file__).resolve().parents[1] / "uploaded"
               / ".browser_profile_weekly_knock_dispo")


def _slug(name: str) -> str:
    return "".join(c if c.isalnum() else "_" for c in name.lower()).strip("_")


def _cross_ws_token_path(cfg: dict) -> Path | None:
    """Where a cross-workspace office's own bot token lives on this machine
    (trang → FRESH SUCCESS), or None for an office that posts as Lucy. Same
    file the office runner reads."""
    tf = cfg.get("slack_token_file")
    if not tf:
        return None
    return Path.home() / ".config" / "recruiting-report" / tf


def _cross_ws_token(cfg: dict):
    """None (posts as Lucy) | Path (cross-workspace, token present) | "skip"
    (cross-workspace, token missing on this machine = structural skip, never a
    red card).

    Pulled out of the office loop so the cache sweep can ask the SAME question
    before deciding whether to open an ownerville session at all — an office
    that's going to be skipped must not be the reason Chrome launches."""
    p = _cross_ws_token_path(cfg)
    if p is None:
        return None
    return p if p.exists() else "skip"


def _week(anchor: dt.date | None) -> tuple[dt.date, dt.date, dt.date]:
    """(monday, saturday, we_sunday) for the board's window."""
    sunday = (week_ending(anchor) if anchor
              else week_ending(central_today() - dt.timedelta(days=1)))
    return sunday - dt.timedelta(days=6), sunday - dt.timedelta(days=1), sunday


def _retry_args(offices: list[str]) -> list[str]:
    out = ["--live"]
    for o in offices:
        out += ["--office", o]
    return out


def _write_manifest(all_names: list[str], ran: list[str],
                    failed: list[str], note_extra: str = "") -> None:
    """Best-effort record for the Hub card + failure alert. A scoped re-run
    (--office X) merges into today's manifest, same rules as
    other_office_knocks."""
    try:
        from automations.shared import run_manifest as _rm
        ok = [o for o in ran if o not in failed]
        if set(ran) != set(all_names):          # scoped re-run → merge
            prior = _rm.read_manifest(REPORT_ID) or {}
            if str(prior.get("run_ts") or "").startswith(
                    dt.date.today().isoformat()):
                failed = [o for o in prior.get("failed", [])
                          if o not in ran] + failed
                ok = [o for o in prior.get("succeeded", [])
                      if o not in ran] + ok
        rem = None
        if failed:
            rem = _rm.make_remediation(
                reason=f"{len(failed)} office(s) missing from today's "
                       f"{THREAD_NAME} thread in #alphalete-sales: "
                       f"{', '.join(failed)}.",
                fix="Re-run ONLY the missing office(s): "
                    f"lucy rerun {REPORT_ID} " + " ".join(_retry_args(failed)),
                message=f"Today's {THREAD_NAME} thread is missing "
                        f"{', '.join(failed)}. Usual causes: ownerville "
                        "session/impersonation, or the PSS crosstab pull — "
                        "the run log names which.")
        _rm.write_manifest(
            REPORT_ID, kind="office", failed=failed, succeeded=ok,
            retry_args=(_retry_args(failed) if failed else []),
            note=(f"{len(ok)}/{len(set(ok) | set(failed))} office board(s) "
                  f"posted to the {THREAD_NAME} thread"
                  + (f"; ⚠ MISSING: {', '.join(failed)}" if failed else "")
                  + note_extra),
            remediation=rem)
    except Exception:  # noqa: BLE001 — manifest must never fail the run
        pass


def _publish_outcome(status: str, headline: str, details: list[str], *,
                     started_at=None, dry_run: bool = False) -> None:
    """Hub run row + corrections alert, both best-effort (indeed_source_report
    pattern). Skipped on --dry-run; pill row skipped under the orchestrator."""
    if dry_run:
        return
    import os
    if not os.environ.get("HUB_REPORT_ID"):
        try:
            from automations.shared import hub_activity
            hub_activity.log_completed(CARD_ID, CARD_NAME, status=status,
                                       started_at=started_at)
        except Exception:  # noqa: BLE001 — reporting never sinks the report
            pass
    try:
        if status == "success":
            from automations.shared import incident_thread as _inc
            _inc.resolve_if_open(INCIDENT_KEY, what=f"*{CARD_NAME}*",
                                 detail="Clean run — every office posted.")
        else:
            from automations.day_orchestrator import notify
            notify.post_alert(headline, details, tag=INCIDENT_KEY,
                              incident=INCIDENT_KEY, label=f"*{CARD_NAME}*")
    except Exception as e:  # noqa: BLE001 — Slack must not fail the run
        print(f"  (corrections post skipped: {e})", flush=True)


def _append_header_line(smp, thread_ts: str, line: str, marker: str) -> None:
    """Append `line` to a thread's parent message unless `marker` is already
    in it. Idempotent and best-effort — every header is posted by the same
    Lucy user token this report posts with, so chat_update on it is allowed
    regardless of which report created it."""
    try:
        client = smp._client()
        chan = smp.CHANNEL_ID
        cur = client.conversations_replies(channel=chan, ts=thread_ts,
                                           limit=1)
        msgs = cur.get("messages") or []
        text = (msgs[0].get("text") or "") if msgs else ""
        if not text or marker in text:
            return
        client.chat_update(channel=chan, ts=thread_ts, text=text + line)
        print(f"[wkd]   header tagged: {marker}", flush=True)
    except Exception as e:  # noqa: BLE001 — a banner must never fail the run
        print(f"[wkd]   ⚠ header tag skipped: {type(e).__name__}: "
              f"{str(e)[:120]}", flush=True)


def _tag_thread_header(smp, cfg: dict, thread_ts: str,
                       slack_today: dt.date) -> None:
    """The header lines this report owns. Metrics headers: the :new: banner,
    first two Sundays only. Named threads (Chan's 'Knocks for other
    offices'): a permanent Sunday line saying his weekly board is in the
    replies (Megan 2026-08-23) — that header is rebuilt daily by
    other_office_knocks, which doesn't know about this report."""
    if cfg.get("b2b"):
        return      # the ICD knocks poster owns that thread's header
    if cfg.get("thread_title"):
        _append_header_line(
            smp, thread_ts,
            f"\n📋 Weekly Knock Dispositions — {cfg['name']} (Sun + Mon)",
            f"Weekly Knock Dispositions — {cfg['name']}")
    elif slack_today <= NEW_BADGE_UNTIL:
        _append_header_line(smp, thread_ts, "\n\n" + NEW_BADGE_LINE,
                            "Weekly Knock Dispositions")


def _print_board(office: str, rows: list[list[str]],
                 dispo_cols: list[str] | None = None,
                 gaps_only: bool = False) -> None:
    print(f"\n=== {office} ===")
    print("  " + " | ".join(B.headers_for(dispo_cols, gaps_only)))
    for r in rows:
        print("  " + " | ".join(r))


def fix_headers(only: list[str] | None = None) -> int:
    """Tag today's thread headers ONLY — no pulls, no board posts. For
    patching a header after the boards already went out (e.g. today's
    'Knocks for other offices' header predates the Chan line)."""
    from automations.shared import slack_metrics_post as smp
    slack_today = central_today()
    for cfg in enabled(only):
        if cfg.get("slack_token_file"):
            continue                      # cross-ws headers: theirs to own
        keep_chan, keep_label = smp.CHANNEL_ID, smp.HEADER_LABEL
        try:
            if cfg.get("channel_id"):
                smp.CHANNEL_ID = cfg["channel_id"]
                smp.HEADER_LABEL = cfg.get("header_label", "")
            if cfg.get("thread_title"):
                ts = smp.find_named_thread_ts(smp._client(),
                                              cfg["thread_title"],
                                              slack_today)
            else:
                ts = smp.find_named_thread_ts(
                    smp._client(), smp.knocks_thread_title(), slack_today)
            if not ts:
                print(f"[wkd] ⤳ {cfg['name']}: no header thread today — "
                      "nothing to tag.", flush=True)
                continue
            _tag_thread_header(smp, cfg, ts, slack_today)
        finally:
            smp.CHANNEL_ID, smp.HEADER_LABEL = keep_chan, keep_label
    print("[wkd] ✅ header pass done.", flush=True)
    return 0


def run(anchor: dt.date | None = None, *, only: list[str] | None = None,
        dry_run: bool = True, preview_dm: str | None = None,
        fresh: bool = False, no_teams: bool = False) -> int:
    started_at = dt.datetime.now()
    offices = for_this_login(enabled(only), own_office_owner())
    all_names = [key_of(o) for o in enabled(None)]
    # A run of ONLY own-run offices (Carlos's B2B boards, their own Lucy 2
    # entry) files its manifest + incident under THEIR report id, so a clean
    # Carlos run can never close the Lucy 1 run's ticket, or the reverse.
    global REPORT_ID, INCIDENT_KEY, CARD_ID
    _own = {o.get("report_id") for o in offices}
    if offices and len(_own) == 1 and None not in _own:
        REPORT_ID = _own.pop()
        INCIDENT_KEY = f"standalone-{REPORT_ID}"
        # A hand run (no orchestrator) logs to the same card hub_publish maps
        # this report to — Carlos's B2B Dispositions, not the Metrics card.
        CARD_ID = next((o["hub_card"] for o in offices
                        if o.get("hub_card")), CARD_ID)
        all_names = [key_of(o) for o in offices]
    monday, saturday, we_sunday = _week(anchor)
    print(f"[wkd] {CARD_NAME} — {monday} → {saturday} "
          f"({len(offices)} office(s): "
          f"{', '.join(o['name'] for o in offices)}) — "
          f"{'DRY-RUN' if dry_run else 'LIVE'}", flush=True)

    # Terminated-ICD guard (standing rule): flag, never block.
    term_flag = None
    try:
        from automations.shared.terminated_icds import alert_terminated
        _, term_flag = alert_terminated([o["name"] for o in offices],
                                        CARD_NAME)
    except Exception:  # noqa: BLE001
        pass

    # --- 1. The org-wide PSS crosstab, once for every office ---------------
    pss_path = None
    try:
        # Only when a board in this run reads it — a B2B-only run (Carlos's
        # campaign boards) has no apps column, so no Tableau session at all.
        if any(o.get("pss_owner") is not None or o.get("nds_owner")
               for o in offices):
            pss_path = A.download(we_sunday)
    except Exception as e:  # noqa: BLE001 — apps go blank, boards still post
        print(f"[wkd] ⚠ PSS crosstab failed ({type(e).__name__}: "
              f"{str(e)[:160]}) — apps columns will be blank, boards flagged "
              "INCOMPLETE.", flush=True)
    # NDS offices' sales live in the NDS workbook (offices.nds_owner) — one
    # download for all of them, only when this run has one.
    nds_path = (A.nds_crosstab_today()
                if any(o.get("nds_owner") for o in offices) else None)

    from automations.focus_office_att.aliases import load_aliases
    aliases_raw = load_aliases()
    try:
        aliases_map = dict(aliases_raw)
    except Exception:  # noqa: BLE001
        aliases_map = {}

    # --- 2a. One ownerville session: PULL every office first ---------------
    # (render comes after, so a host board can append ANOTHER office's
    # totals for comparison — COMPARE_TOTALS.)
    from contextlib import ExitStack

    from automations.shared import knock_week_cache as KWC
    from automations.shared.tableau_patchright import ownerville_session
    from automations.weekly_knock_dispositions.offices import (
        all_offices, compare_targets)
    pulled: dict[str, tuple[dict, list, list]] = {}  # name → (cfg, rows, cols)
    compare_pulled: dict[str, tuple[dict, list, list]] = {}  # data-only
    boards: list[tuple[dict, Path | None, str]] = []  # (cfg, png, comment_extra)
    failed: list[str] = []
    skipped: list[str] = []     # structural (cross-ws / NDS) — never "failed"

    # --- the shared week cache (automations/shared/knock_week_cache.py) -----
    # The captainship drafts build (order 24) walks ~50 owner-slots through
    # the SAME P.pull_office_week for the SAME Mon–Sat week and runs BEFORE
    # this report on Sunday, so most of these offices are already pulled by
    # the time we get here. Sweeping the cache up front (rather than only
    # checking inside the loop) buys the session economy below: a run where
    # every office already sits in the cache never opens ownerville at all.
    # --fresh skips the reads — writes still happen, so a corrected re-pull
    # replaces what the next reader sees.
    _by_name = {o["name"]: o for o in all_offices()}

    def _targets(cfg: dict) -> list[str]:
        # No D2D comparison row on a B2B board (same call as the captainship
        # B2B boards, cb7bdb8b: "no chan line").
        return [] if cfg.get("b2b") else compare_targets(key_of(cfg))

    _wanted_compare = {other for cfg in offices
                       for other in _targets(cfg)
                       if other in _by_name}
    _in_scope = {key_of(o) for o in offices}
    cache_hits: dict[str, tuple[list, list]] = {}
    if not fresh:
        for _n in sorted(_in_scope | _wanted_compare):
            hit = KWC.get(_n, saturday, aliases=aliases_raw)
            if hit is not None:
                cache_hits[_n] = hit
    # A structurally-skipped office (cross-workspace token missing on this
    # machine) is never pulled, so it must not be what keeps the session open
    # — otherwise a fully-cached run on a machine without trang's FRESH
    # SUCCESS token still launches Chrome for nothing.
    need_live = any(key_of(o) not in cache_hits and _cross_ws_token(o) != "skip"
                    for o in offices) or any(
        n not in cache_hits and n not in _in_scope for n in _wanted_compare)
    if cache_hits:
        print(f"[wkd] week cache: {len(cache_hits)} office(s) already pulled "
              f"for {saturday}" + ("" if need_live else
                                   " — every office cached, no ownerville "
                                   "session needed"), flush=True)

    try:
        # ExitStack, not a bare `with`: the session opens ONLY when something
        # actually needs a live pull (page stays None otherwise). A failure to
        # open still raises inside this try, so the "ownerville session
        # failed" alert path below is unchanged.
        with ExitStack() as stack:
            page = (stack.enter_context(ownerville_session(
                        verbose=True, profile_dir=PROFILE_DIR))
                    if need_live else None)
            for cfg in offices:
                name = key_of(cfg)
                try:
                    tok_path = _cross_ws_token(cfg)
                    if tok_path == "skip":
                        print(f"[wkd] ⤳ {name}: cross-workspace token missing "
                              f"({_cross_ws_token_path(cfg)}) — SKIPPED.",
                              flush=True)
                        skipped.append(name)
                        continue
                    if tok_path:
                        cfg["_token_path"] = tok_path
                    if name in cache_hits:
                        ov_rows, dispo_cols = cache_hits[name]
                        print(f"[wkd] {name}: from week cache", flush=True)
                    else:
                        ov_rows, dispo_cols = P.pull_office_week(
                            page, cfg, aliases_raw, monday, saturday)
                        KWC.put(name, saturday, ov_rows, dispo_cols,
                                aliases=aliases_raw)
                    # Reps knocking under this office who belong to another
                    # owner come off its board here — after the cache, so a
                    # cached week is filtered too, and before anything is
                    # computed, so the OFFICE TOTALS, the per-rep averages and
                    # the team bands all cover the reps actually listed.
                    # (Carlos's fourteen on Raf's ownerville, 2026-09-25.)
                    # THE WEEKLY BOARD DOES NOT YET DRAW THEIR OWN — their
                    # apps come off this office's PSS owner, so a guest board
                    # here would need its own apps slice first. The daily and
                    # intraday boards do (total_knocks.guest_board).
                    ov_rows, _guested = GUESTS.split(
                        name, ov_rows,
                        logfn=lambda m: print(f"[wkd] {m}", flush=True))
                    pulled[name] = (cfg, ov_rows, dispo_cols)
                except Exception as e:  # noqa: BLE001 — one office ≠ the run
                    print(f"[wkd] ❌ {name} failed: {type(e).__name__}: "
                          f"{str(e)[:200]}", flush=True)
                    failed.append(name)
            # COMPARE_TOTALS targets outside the run's scope (e.g. a scoped
            # `--office "Rafael Hidalgo"` rerun): pull their DATA too — the
            # comparison row needs it — but never render/post them. Chan Park
            # rides EVERY board (COMPARE_TOTALS_EVERYONE), so on a scoped
            # rerun this is the pull the week cache most reliably saves.
            for cfg in offices:
                for other in _targets(cfg):
                    if other in pulled or other in compare_pulled:
                        continue
                    o_cfg = _by_name.get(other)
                    if not o_cfg:
                        continue
                    try:
                        if other in cache_hits:
                            o_rows, o_cols = cache_hits[other]
                            print(f"[wkd] {other}: from week cache "
                                  "(comparison only)", flush=True)
                        else:
                            o_rows, o_cols = P.pull_office_week(
                                page, o_cfg, aliases_raw, monday, saturday)
                            KWC.put(other, saturday, o_rows, o_cols,
                                    aliases=aliases_raw)
                            print(f"[wkd] pulled {other} for comparison only",
                                  flush=True)
                        compare_pulled[other] = (o_cfg, o_rows, o_cols)
                    except Exception as e:  # noqa: BLE001
                        print(f"[wkd] ⚠ comparison pull {other} failed: "
                              f"{type(e).__name__}: {str(e)[:160]}",
                              flush=True)
    except Exception as e:  # noqa: BLE001 — the session itself never opened
        print(f"[wkd] ❌ ownerville session failed: {type(e).__name__}: {e}",
              flush=True)
        failed = [key_of(o) for o in offices]
        if not dry_run:
            _write_manifest(all_names, failed, failed)
            _publish_outcome("failed", f"{CARD_NAME} — ownerville session "
                             "failed", [str(e)[:300]], started_at=started_at)
        return 1

    # --- 2b. Compute + render, with cross-office comparison rows -----------
    # (compare_targets / all_offices imported with the cache sweep above.)
    apps_cache: dict[str, tuple[dict | None, str]] = {}
    # One sales-board read per office, and only for an office that HAS one
    # (teams.SALES_BOARDS) — everybody else keeps the ungrouped board with no
    # extra Sheets call at all.
    teams_cache: dict[str, object] = {}

    def _office_teams(name: str):
        if no_teams:
            return None
        if name not in teams_cache:
            teams_cache[name] = TEAMS.load(name, saturday)
        return teams_cache[name]

    def _office_apps_status(cfg: dict):
        name = cfg["name"]
        if name not in apps_cache:
            apps_cache[name] = A.office_apps(cfg, pss_path, nds_path,
                                             aliases_map, we_sunday)
        return apps_cache[name]

    def _office_apps(cfg: dict):
        return _office_apps_status(cfg)[0]

    for name, (cfg, ov_rows, dispo_cols) in pulled.items():
        try:
            gaps_only = B.is_gaps_only(ov_rows)
            office_apps, apps_status = _office_apps_status(cfg)
            office_apps = A.add_tmobile_sales(ov_rows, office_apps)
            extra = ""
            if gaps_only:
                extra = " — knock times + gaps (wireless office)"
            elif apps_status == A.APPS_UNWIRED:
                extra = " — ⚠ INCOMPLETE: apps not wired"
            elif apps_status == A.APPS_UNAVAILABLE:
                extra = " — ⚠ INCOMPLETE: apps unavailable"
            if not ov_rows and not office_apps:
                if cfg.get("pss_owner") is None and not cfg.get("b2b"):
                    # NDS (pss_owner None, nds_owner set): no knocks and no
                    # sales → skipped, as before the NDS sales were wired.
                    # If its sales pull failed, that is a retry, not a skip.
                    if apps_status == A.APPS_UNAVAILABLE:
                        print(f"[wkd] ❌ {name}: no knock data and its sales "
                              "pull failed — not posted, retry.", flush=True)
                        failed.append(name)
                    else:
                        print(f"[wkd] ⤳ {name}: no disposition or Time "
                              "Tracker data + no sales — SKIPPED.", flush=True)
                        skipped.append(name)
                    continue
                # Visible absence, never a blank board (standing rule).
                boards.append((cfg, None, extra))
                continue
            # Broken up by team when the office's sales board can say who
            # is on what (Raf 2026-09-13); the flat board otherwise — the
            # team split is an improvement to the board, never a reason an
            # office doesn't get its Sunday post.
            book = _office_teams(name)
            # Comparison rows are built BEFORE the board so they can also be
            # repeated above every team band (Raf 2026-09-13, "can Chans
            # numbers be added above each team name as well please").
            compare_rows: list[list[str]] = []
            _lookup = {**pulled, **compare_pulled}
            for other in _targets(cfg):
                if other in _lookup and not gaps_only:
                    o_cfg, o_rows, _ = _lookup[other]
                    compare_rows.append(B.totals_row(
                        o_rows, A.add_tmobile_sales(
                            o_rows, _office_apps(o_cfg)), dispo_cols,
                        label=f"{other.upper()} TOTALS"))
            rows = (B.compute_rows_by_team(ov_rows, office_apps, dispo_cols,
                                           book, compare_rows) if book
                    else B.compute_rows(ov_rows, office_apps, dispo_cols))
            # TEMPORARY comparison rows (offices.COMPARE_TOTALS — delete
            # the entry there to remove): the other office's totals, summed
            # against THIS board's columns. They sit at the TOP of the board
            # since Raf's 2026-08-30 ask ("make sure Chan's numbers are at the
            # top … for mine and everyone else's") — they used to ride under
            # OFFICE TOTALS. The daily boards have always put them on top;
            # this is the weekly one catching up.
            n_totals = 1
            # index 0: ABOVE this office's own TOTALS, matching the daily
            # board (Megan 2026-08-30, "under chan's row").
            rows[0:0] = compare_rows
            # Office name in title/comment only when the board lands
            # somewhere that isn't the office's own thread (Chan) — saying
            # it in their own channel is redundant (Megan 2026-08-23).
            title_office = (cfg.get("board_title")
                            or (name if cfg.get("thread_title") else ""))
            out_dir = OUT_DIR / _slug(name)
            png = B.render(title_office, monday, saturday, rows, out_dir,
                           dispo_cols, gaps_only=gaps_only,
                           n_totals=n_totals,
                           n_compare_top=len(compare_rows),
                           no_apps=bool(cfg.get("b2b")),
                           # Raf's green / gray / red KPIs (2026-10-20).
                           kpis=knock_kpis.for_office(name))
            boards.append((cfg, png, extra))
            # The same week's OFFICE TOTALS, next to the PNG, for
            # weekly_knocks_focus — it writes them into the office's Focus
            # Report tab and pastes this PNG there (Rafael via Eve,
            # 2026-09-14). Best-effort: a board post never waits on it.
            try:
                import json as _json
                (out_dir / f"weekly_knock_dispositions_{saturday.isoformat()}"
                           ".json").write_text(_json.dumps({
                    "office": name, "monday": monday.isoformat(),
                    "saturday": saturday.isoformat(),
                    "headers": B.headers_for(dispo_cols, gaps_only),
                    # By LABEL, not index: comparison rows sit above it and
                    # team bands (Raf 2026-09-13) below.
                    "totals": next((r for r in rows if len(r) > 1
                                    and r[1] == B.TOTALS_LABEL),
                                   rows[len(compare_rows)]),
                    # Every row (reps + totals), for the NDS week-over-week
                    # comparison (nds_oof/week_compare.py, Carlos 2026-11-02).
                    "rows": [[str(c) for c in r] for r in rows],
                }, ensure_ascii=False), encoding="utf-8")
            except Exception as e:  # noqa: BLE001
                print(f"[wkd]   ⚠ totals json not saved for {name}: "
                      f"{type(e).__name__}: {str(e)[:120]}", flush=True)
            if (not gaps_only and apps_status == A.APPS_UNAVAILABLE
                    and name not in failed):
                failed.append(name)     # retry posts the full board
            _print_board(name, rows, dispo_cols, gaps_only=gaps_only)
            print(f"[wkd] rendered {name} -> {png}", flush=True)
        except Exception as e:  # noqa: BLE001 — one office ≠ the run
            print(f"[wkd] ❌ {name} render failed: {type(e).__name__}: "
                  f"{str(e)[:200]}", flush=True)
            if name not in failed:
                failed.append(name)

    span = f"{monday.strftime('%b')} {monday.day}–{saturday.day}"

    if dry_run:
        print("[wkd] --dry-run — rendered only, NO channel post.", flush=True)
        for cfg, png, extra in boards:
            what = str(png) if png else "'No data available' line"
            where = cfg.get("channel_name") or "#alphalete-sales"
            print(f"[wkd]   would post: {key_of(cfg)} → {where} Metrics "
                  f"thread: {what}{extra}", flush=True)
        if preview_dm:
            # DM the rendered board(s) to Megan as Lucy — the gated-preview
            # path, so she can see the real image without a channel post.
            from automations.shared import slack_metrics_post as smp
            for cfg, png, extra in boards:
                if png is None:
                    continue
                try:
                    # as_bot=False: Lucy 1 has no BOT token file — its xoxp
                    # USER token IS Lucy, so the DM still arrives from Lucy
                    # (the bot-token path crashed the first preview,
                    # 2026-08-22). A DM problem never fails the run.
                    resp = smp.dm_user_with_file(
                        Path(png), user=preview_dm, as_bot=False,
                        comment=f"📋 PREVIEW — {CARD_NAME} — "
                                f"{cfg.get('board_title') or key_of(cfg)} — "
                                f"{span}{extra} (dry-run; nothing posted to "
                                "the channel)",
                        file_name=f"{Path(png).stem}_{_slug(key_of(cfg))}.png")
                    print(f"[wkd]   preview DM {key_of(cfg)}: "
                          f"{'✅' if resp.get('ok') else resp}", flush=True)
                except Exception as e:  # noqa: BLE001
                    print(f"[wkd]   ⚠ preview DM {key_of(cfg)} failed: "
                          f"{type(e).__name__}: {str(e)[:160]}", flush=True)
        print(f"[wkd] {'⚠' if failed else '✅'} finished (dry-run)"
              + (f" — failed: {', '.join(failed)}" if failed else "")
              + (f" — skipped: {', '.join(skipped)}" if skipped else ""),
              flush=True)
        return 1 if failed else 0

    if not boards:
        print("[wkd] ❌ nothing to post — every office failed.", flush=True)
        _write_manifest(all_names, [key_of(o) for o in offices], failed)
        _publish_outcome("failed", f"{CARD_NAME} — nothing posted",
                         [f"Every office failed: {', '.join(failed)}"],
                         started_at=started_at)
        return 1

    # --- 3. Post into each office's EXISTING Metrics thread (today's) ------
    # (Raf 2026-08-22: no thread of its own — the board is one more metric in
    # the morning stack.) slack_today is the RUN day, so Sunday's pass lands
    # in Sunday's thread and Monday's in Monday's — the same week's board in
    # both, never a second copy in one thread. ensure_metrics_thread is
    # find-or-create with the exact header daily_metrics posts, so whichever
    # report gets there first opens the one thread and the other reuses it. Per-office
    # channels (enrolled offices) post into THEIR thread by overriding the
    # smp module channel/label around the calls — the same values the office
    # runner injects via env for its subprocesses.
    from automations.shared import slack_metrics_post as smp
    slack_today = central_today()
    for cfg, png, extra in boards:
        name = key_of(cfg)
        keep_chan, keep_label = smp.CHANNEL_ID, smp.HEADER_LABEL
        keep_tok = os.environ.get("SLACK_USER_TOKEN")
        try:
            if cfg.get("channel_id"):
                smp.CHANNEL_ID = cfg["channel_id"]
                smp.HEADER_LABEL = cfg.get("header_label", "")
            if cfg.get("_token_path"):
                # Cross-workspace: _client() reads SLACK_USER_TOKEN per call,
                # so this office's posts (thread + banner + image) all ride
                # its own workspace token; restored in the finally.
                os.environ["SLACK_USER_TOKEN"] = cfg["_token_path"].read_text(
                    encoding="utf-8-sig").strip()
            if cfg.get("thread_title"):
                # Chan: his board rides the same named thread his daily
                # knocks post to ('Knocks for other offices'), not the
                # Metrics thread. other_office_knocks (order 11) normally
                # opens it before we run; ensure_named_thread reuses it.
                head = smp.ensure_named_thread(
                    cfg["thread_title"], slack_today,
                    lines=(None if cfg.get("b2b") else
                           [f":door: {name} — weekly knock dispositions"]),
                    channel_id=cfg.get("channel_id") or None)
            else:
                # Its own thread, beside the daily board (Raf 2026-12-13:
                # "move it out of the metrics posting").
                head = smp.ensure_knocks_thread(slack_today)
            thread_ts = head.get("thread_ts")
            if not thread_ts:
                print(f"[wkd] ❌ {name}: couldn't open the "
                      f"{cfg.get('thread_title') or THREAD_NAME} thread in "
                      f"{cfg.get('channel_name') or '#alphalete-sales'}: "
                      f"{head}", flush=True)
                if name not in failed:
                    failed.append(name)
                continue
            _tag_thread_header(smp, cfg, thread_ts, slack_today)
            # Office name only where the board isn't in the office's own
            # thread (Chan's rides a shared thread) — redundant otherwise
            # (Megan 2026-08-23).
            _who = (f"{cfg['board_title']} — " if cfg.get("board_title")
                    else f"{name} — " if cfg.get("thread_title") else "")
            comment = f"📋 {CARD_NAME} — {_who}{span}{extra}"
            if term_flag:
                comment += f"\n{term_flag}"
            if png is None:
                resp = smp.post_reply_text_only(
                    f"{comment} — No data available",
                    today=slack_today, thread_ts=thread_ts)
            else:
                resp = smp.post_reply_with_image(
                    Path(png), comment=comment, today=slack_today,
                    thread_ts=thread_ts, wait_visible=True,
                    file_name=f"{Path(png).stem}_{_slug(name)}.png")  # name = key
            for extra_ch in (cfg.get("also_channels") or []):
                if png is None or not resp.get("ok"):
                    break
                # Loose, not threaded — the room's own shape for his daily
                # boards (only #a-players-b2b threads them).
                try:
                    r2 = smp.post_reply_with_image(
                        Path(png), comment=comment, today=slack_today,
                        channel_id=extra_ch, top_level=True,
                        wait_visible=True,
                        file_name=f"{Path(png).stem}_{_slug(name)}.png")
                except Exception as e:  # noqa: BLE001
                    r2 = {"ok": False, "error": f"{type(e).__name__}: {e}"}
                if not r2.get("ok"):
                    print(f"[wkd] ⚠ {name}: post to {extra_ch} failed: "
                          f"{str(r2)[:160]}", flush=True)
                    resp = r2
            if resp.get("ok"):
                print(f"[wkd] ✅ posted {name}.", flush=True)
            else:
                print(f"[wkd] ⚠ Slack response for {name}: {resp}",
                      flush=True)
                if name not in failed:
                    failed.append(name)
        except Exception as e:  # noqa: BLE001 -- one office's room never
            # costs the offices after it their board, nor the manifest
            # (2026-11-08: Oren's held room crashed the run after Nigel).
            print(f"[wkd] ❌ {name}: post failed: {type(e).__name__}: "
                  f"{str(e)[:200]}", flush=True)
            if name not in failed:
                failed.append(name)
        finally:
            smp.CHANNEL_ID, smp.HEADER_LABEL = keep_chan, keep_label
            if keep_tok is None:
                os.environ.pop("SLACK_USER_TOKEN", None)
            else:
                os.environ["SLACK_USER_TOKEN"] = keep_tok

    ran = [key_of(o) for o in offices if key_of(o) not in skipped]
    # Structural skips aren't "expected" either — else every full run would
    # look like a scoped re-run to the manifest merge.
    _write_manifest([n for n in all_names if n not in skipped], ran, failed,
                    note_extra=(f"; ⤳ skipped (not wired): "
                                f"{', '.join(skipped)}" if skipped else ""))
    _publish_outcome(
        "success" if not failed else "failed",
        f"{CARD_NAME} — {len(failed)} office(s) missing",
        [f"Missing: {', '.join(failed)}"] if failed else [],
        started_at=started_at)
    print(f"[wkd] {'⚠' if failed else '✅'} finished"
          + (f" — failed: {', '.join(failed)}" if failed else "")
          + (f" — skipped: {', '.join(skipped)}" if skipped else ""),
          flush=True)
    return 1 if failed else 0


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(
        prog="weekly_knock_dispositions",
        description="Sunday + Monday per-rep knock/talk-to productivity "
                    "board(s) → #alphalete-sales.")
    ap.add_argument("date", nargs="?", default=None,
                    help="any day inside the wanted Mon–Sat week "
                         "(default: the completed week)")
    ap.add_argument("--office", action="append", default=None,
                    help="run ONE configured office (repeatable)")
    ap.add_argument("--dry-run", action="store_true",
                    help="pull + render to output/, NO Slack post (default)")
    ap.add_argument("--live", action="store_true",
                    help="pull + render + POST into today's Metrics "
                         "thread(s)")
    ap.add_argument("--preview", action="store_true",
                    help="dry-run, then DM the rendered board(s) to Megan "
                         "as Lucy (no channel post)")
    ap.add_argument("--preview-to", default=None, metavar="SLACK_USER_ID",
                    help="with --preview: DM this Slack user instead of "
                         "Megan (e.g. Eve checking a sample before it goes "
                         "to the office owner)")
    ap.add_argument("--fix-headers", action="store_true",
                    help="tag today's thread headers only — no pulls, no "
                         "board posts (safe after boards already went out)")
    ap.add_argument("--no-teams", action="store_true",
                    help="draw the flat board — skip the sales-board read "
                         "that breaks the reps up by team")
    ap.add_argument("--fresh", action="store_true",
                    help="ignore the shared week cache and re-pull every "
                         "office from ownerville (the cache is still WRITTEN, "
                         "so the corrected data is what everyone else reads)")
    ap.add_argument("--apps-mix", action="store_true",
                    help="READ-ONLY: each NDS office's apps by product type "
                         "and its order-log lines by kind (tablets, "
                         "upgrades ...) — posts nothing, even with --live")
    args = ap.parse_args(argv)
    if args.fix_headers:
        return fix_headers(args.office)
    if args.apps_mix:
        from automations.weekly_knock_dispositions import apps_mix
        anchor = (dt.datetime.strptime(args.date, "%Y-%m-%d").date()
                  if args.date else None)
        return apps_mix.run(enabled(args.office), *_week(anchor))
    if args.live and args.dry_run:
        # `lucy rerun` appends extra args AFTER the scheduler entry's
        # base_args (--live), so the safe probe arrives as `--live --dry-run`.
        # The safe flag wins — treating this as an error failed the very
        # first mini dry-run (2026-08-22, exit 2 → incident).
        print("[wkd] both --live and --dry-run given — dry-run wins.",
              flush=True)
    anchor = (dt.datetime.strptime(args.date, "%Y-%m-%d").date()
              if args.date else None)
    return run(anchor, only=args.office,
               dry_run=(args.dry_run or args.preview or not args.live),
               preview_dm=((args.preview_to or MEGAN) if args.preview
                           else None),
               fresh=args.fresh, no_teams=args.no_teams)


if __name__ == "__main__":
    raise SystemExit(main())
